"""Insight↔trade cross-check context for the LLM audit prompt (V5.8.0, Step 6)."""

from __future__ import annotations

from datetime import date

from src.database.connector import DatabaseConnector
from src.services.ai_advisor._context_builder import facade

_MAX_PERIOD_DAYS = 90
_MAX_INSIGHTS = 50
_MAX_TRADES = 100


def _cross_check_period_trades(
    db: "DatabaseConnector",
    period_start_str: str,
    period_end_str: str,
) -> tuple[list[dict], list[dict]]:
    """Return (trade_verdicts, pending_trades) for the cross-check window.

    trade_verdicts: every trade with a verdict, so outcomes reach the LLM even
    when the link table has no entry for an insight.
    pending_trades: trades still awaiting verification (no verdict yet), which
    feed the "Pending — verification needed" section.
    """
    try:
        verdict_rows = db.execute(
            """
            SELECT id, log_date, asset_id, action, verdict, outcome_pct,
                   suggestion_source, verification_status, verification_result
            FROM trade_logs
            WHERE log_date BETWEEN ? AND ?
              AND verdict IS NOT NULL
            ORDER BY log_date
            """,
            [period_start_str, period_end_str],
        ).fetchall()
        trade_verdicts = [
            {
                "id": r[0],
                "log_date": str(r[1]),
                "asset_id": r[2],
                "action": r[3],
                "verdict": r[4],
                "outcome_pct": float(r[5]) if r[5] is not None else None,
                "suggestion_source": r[6],
                "verification_status": r[7],
                "verification_result": r[8],
            }
            for r in verdict_rows
        ]
    except Exception:
        trade_verdicts = []

    try:
        pending_rows = db.execute(
            """
            SELECT id, log_date, asset_id, action, suggestion_source, verification_status
            FROM trade_logs
            WHERE log_date BETWEEN ? AND ?
              AND verdict IS NULL
              AND verification_status IN ('pending', 'pending_window', 'unmatched')
            ORDER BY log_date
            """,
            [period_start_str, period_end_str],
        ).fetchall()
        pending_trades = [
            {
                "id": r[0],
                "log_date": str(r[1]),
                "asset_id": r[2],
                "action": r[3],
                "suggestion_source": r[4],
                "verification_status": r[5],
            }
            for r in pending_rows
        ]
    except Exception:
        pending_trades = []

    return trade_verdicts, pending_trades


def build_cross_check_context(
    db: "DatabaseConnector",
    period_start: date,
    period_end: date,
) -> dict:
    """Build insight↔trade cross-check context for the LLM audit prompt.

    Returns a data dict on success or an error dict (HTTP 422-compatible) if caps exceeded.
    Caps: window ≤ 90 days, insights ≤ 50, linked trades ≤ 100.
    Uses a deterministic dedup CTE to avoid double-counting insight↔trade pairs.
    """
    f = facade()
    # --- Cap 1: window size ---
    current_days = (period_end - period_start).days
    if current_days > f._MAX_PERIOD_DAYS:
        return {
            "error": "period_too_large",
            "max_days": f._MAX_PERIOD_DAYS,
            "current_days": current_days,
        }

    period_start_str = str(period_start)
    period_end_str = str(period_end)

    # --- Cap 2: insights count (fail-fast) ---
    count_row = db.execute(
        "SELECT COUNT(*) FROM insights WHERE insight_date BETWEEN ? AND ?",
        [period_start_str, period_end_str],
    ).fetchone()
    insight_count = count_row[0] if count_row else 0
    if insight_count > f._MAX_INSIGHTS:
        return {
            "error": "too_many_insights",
            "max_insights": f._MAX_INSIGHTS,
            "current": insight_count,
        }

    # --- Fetch insights ---
    insight_rows = db.execute(
        """
        SELECT id, insight_date, content, ai_model, adopted, category
        FROM insights
        WHERE insight_date BETWEEN ? AND ?
        ORDER BY insight_date, id
        """,
        [period_start_str, period_end_str],
    ).fetchall()

    # Trades are fetched independently of insights: a window with no insights
    # can still hold verified and pending trades the audit must see.
    trade_verdicts, pending_trades = f._cross_check_period_trades(db, period_start_str, period_end_str)

    if not insight_rows:
        return {
            "period": {
                "start": period_start_str,
                "end": period_end_str,
                "days": current_days,
            },
            "insights": [],
            "trade_verdicts": trade_verdicts,
            "pending_trades": pending_trades,
            "summary": {
                "total_insights": 0,
                "adopted": 0,
                "rejected": 0,
                "pending": 0,
                "total_linked_trades": 0,
                "total_verified": 0,
                "good_calls": 0,
                "regrets": 0,
            },
        }

    # --- Per-insight aggregation: read from persisted link table if available ---
    # Falls back to the runtime source-match join on pre-V5.10.0 DBs (table absent).
    _use_link_table = False
    try:
        db.execute("SELECT 1 FROM insight_trade_links LIMIT 0")
        _use_link_table = True
    except Exception:
        pass

    if _use_link_table:
        dedup_sql = """
            SELECT
                i.id AS insight_id,
                itl.trade_id AS trade_id,
                0 AS temporal_distance,
                tl.log_date,
                tl.asset_id,
                tl.action,
                tl.verdict,
                tl.outcome_pct,
                tl.verification_result,
                tl.verification_status,
                tl.verification_date
            FROM insights i
            LEFT JOIN insight_trade_links itl ON itl.insight_id = i.id
            LEFT JOIN trade_logs tl ON tl.id = itl.trade_id
            WHERE i.insight_date BETWEEN ? AND ?
            ORDER BY i.id
        """
    else:
        dedup_sql = """
            SELECT
                i.id AS insight_id,
                tl.id AS trade_id,
                ABS(date_diff('day', i.insight_date, tl.log_date)) AS temporal_distance,
                tl.log_date,
                tl.asset_id,
                tl.action,
                tl.verdict,
                tl.outcome_pct,
                tl.verification_result,
                tl.verification_status,
                tl.verification_date
            FROM insights i
            LEFT JOIN trade_logs tl
                ON tl.suggestion_source IS NOT NULL
                AND LOWER(tl.suggestion_source) = LOWER(i.ai_model)
                AND ABS(date_diff('day', i.insight_date, tl.log_date)) <= 3
            WHERE i.insight_date BETWEEN ? AND ?
            ORDER BY i.id, ABS(date_diff('day', i.insight_date, tl.log_date))
        """
    link_rows = db.execute(dedup_sql, [period_start_str, period_end_str]).fetchall()

    # --- Cap 3: total linked trades ---
    non_null_trade_ids = [r[1] for r in link_rows if r[1] is not None]
    total_linked_trades = len(set(non_null_trade_ids))
    if total_linked_trades > f._MAX_TRADES:
        return {
            "error": "too_many_trades",
            "max_trades": f._MAX_TRADES,
            "current": total_linked_trades,
        }

    # --- Group links by insight_id ---
    from collections import defaultdict
    trades_by_insight: dict[int, list[dict]] = defaultdict(list)
    for row in link_rows:
        insight_id, trade_id = row[0], row[1]
        if trade_id is None:
            # LEFT JOIN produced no match — insight has no linked trades
            continue
        trade_dict = {
            "id": trade_id,
            "log_date": str(row[3]) if row[3] is not None else None,
            "asset_id": row[4],
            "action": row[5],
            "verdict": row[6],
            "outcome_pct": float(row[7]) if row[7] is not None else None,
            "verification_result": row[8],
            "verification_status": row[9],
            "verification_date": str(row[10]) if row[10] is not None else None,
        }
        trades_by_insight[insight_id].append(trade_dict)

    # --- Build per-insight list + aggregate ---
    VERDICT_COUNTS_KEYS = ("good_call", "regret", "bullet_dodged", "missed_opportunity")
    insights_out: list[dict] = []
    total_verified = 0
    total_good_calls = 0
    total_regrets = 0
    total_adopted = 0
    total_rejected = 0
    total_pending_adoption = 0

    for row in insight_rows:
        iid, insight_date, content, ai_model, adopted, category = row
        linked = trades_by_insight.get(iid, [])

        # Per-insight aggregation (only over verified trades)
        counts: dict[str, int] = {k: 0 for k in VERDICT_COUNTS_KEYS}
        outcome_pcts: list[float] = []
        pending_count = 0
        for t in linked:
            if t["verdict"] is not None:
                v = t["verdict"]
                if v in counts:
                    counts[v] += 1
                if t["outcome_pct"] is not None:
                    outcome_pcts.append(t["outcome_pct"])
            else:
                pending_count += 1

        avg_outcome = (sum(outcome_pcts) / len(outcome_pcts)) if outcome_pcts else None
        total_verified += sum(counts.values())
        total_good_calls += counts["good_call"]
        total_regrets += counts["regret"]

        if adopted is True:
            total_adopted += 1
        elif adopted is False:
            total_rejected += 1
        else:
            total_pending_adoption += 1

        insights_out.append({
            "id": iid,
            "insight_date": str(insight_date),
            "content": content,
            "ai_model": ai_model,
            "adopted": adopted,
            "category": category,
            "linked_trades": linked,
            "summary": {
                "good_calls": counts["good_call"],
                "regrets": counts["regret"],
                "bullet_dodged": counts["bullet_dodged"],
                "missed": counts["missed_opportunity"],
                "pending": pending_count,
                "avg_outcome_pct": avg_outcome,
            },
        })

    return {
        "period": {
            "start": period_start_str,
            "end": period_end_str,
            "days": current_days,
        },
        "insights": insights_out,
        "trade_verdicts": trade_verdicts,
        "pending_trades": pending_trades,
        "summary": {
            "total_insights": len(insights_out),
            "adopted": total_adopted,
            "rejected": total_rejected,
            "pending": total_pending_adoption,
            "total_linked_trades": total_linked_trades,
            "total_verified": total_verified,
            "good_calls": total_good_calls,
            "regrets": total_regrets,
        },
    }
