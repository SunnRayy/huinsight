"""Read models for the AI Advisor Decisions log and Reviews scoreboard (Program RVW WS-3/4).

Contract: ``docs/api-specs/advisor-decisions-reviews.md``. Every function here is
read-only (SELECT only) and takes ``today`` from the caller so the verdict-window
transition can be tested with an injected clock.

What a decision is, who judged it, when its verdict window passes and the hit rate
all come from :mod:`src.services.decision_definitions`; nothing is restated here.

``links.review_ids`` comes from ``ai_report_trades`` (V211): the trades each AI review
was generated from, recorded when the review is saved. Reviews saved before V211 have no
rows there, so their trades show ``[]`` (see the "As built" notes in the spec).
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from src.services.decision_definitions import (
    VERIFIABLE_STATUSES,
    VERDICT_BY_OWNER,
    VERDICTS_ALL,
    _columns,
    decision_scope_for,
    decision_summary,
    decision_verdict_counts,
    decision_verdict_queue,
    hit_rate,
    owner_reason_for,
    trade_currency_sql,
    verdict_by_sql,
    verdict_window_passed,
)
from src.services.loss_review_rules import loss_review_counts

STATUS_AWAITING = "awaiting"
STATUS_DUE = "due"
STATUS_JUDGED = "judged"


def verdict_status(verdict: Optional[str], log_date: date, today: date) -> str:
    """judged when a label exists; else due once the verdict window has passed; else awaiting."""
    if verdict is not None:
        return STATUS_JUDGED
    return STATUS_DUE if verdict_window_passed(log_date, today) else STATUS_AWAITING


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)[:10]


def _as_date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _blank_to_none(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    return text if text.strip() else None


# ── GET /advisor/decisions ─────────────────────────────────────────────────


def _optional_col(cols: set[str], name: str) -> str:
    """``t.<name>`` when the column exists (added by a migration), else NULL."""
    return f"t.{name}" if name in cols else "NULL"


def list_decisions(
    db: Any,
    *,
    today: date,
    status: str = "all",
    memo_id: Optional[int] = None,
    asset_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """The decision log, newest first. ``summary`` ignores filters and paging."""
    cols = _columns(db, "trade_logs")
    scope = decision_scope_for(db, "t")
    where = [scope]
    params: list[Any] = []
    if status == STATUS_AWAITING:
        where.append("t.verdict IS NULL")
    elif status == STATUS_JUDGED:
        where.append("t.verdict IS NOT NULL")
    if memo_id is not None:
        if "linked_memo_id" not in cols:
            where.append("FALSE")
        else:
            where.append("t.linked_memo_id = ?")
            params.append(memo_id)
    if asset_id is not None:
        where.append("t.asset_id = ?")
        params.append(asset_id)
    where_sql = " AND ".join(where)

    total_row = db.execute(
        f"SELECT COUNT(*) FROM trade_logs t WHERE {where_sql}", params
    ).fetchone()
    total = int(total_row[0] or 0) if total_row else 0

    linked_memo = _optional_col(cols, "linked_memo_id")
    memo_join = (
        "LEFT JOIN strategy_memos m ON m.id = t.linked_memo_id"
        if "linked_memo_id" in cols
        else "LEFT JOIN strategy_memos m ON FALSE"
    )
    rows = db.execute(
        f"""
        SELECT
            t.id, t.log_date, t.asset_id, t.asset_name, t.action,
            t.amount, {trade_currency_sql(db, 't')},
            CASE WHEN {owner_reason_for(db, 't')} THEN t.decision_reason END,
            {linked_memo}, m.id, m.title, m.memo_date,
            t.suggestion_source,
            t.verdict, {verdict_by_sql('t')},
            t.verification_result, t.outcome_pct, t.verification_date,
            {_optional_col(cols, 'verification_status')},
            t.linked_transaction_id
        FROM trade_logs t
        {memo_join}
        WHERE {where_sql}
        ORDER BY t.log_date DESC, t.id DESC
        LIMIT ? OFFSET ?
        """,
        params + [limit, offset],
    ).fetchall()

    summary_block = decision_summary(db)
    summary = {
        "decision_count": summary_block["decision_count"],
        **decision_verdict_queue(db, today),
        "hit_rate": summary_block["decision_hit_rate"],
    }
    review_ids = _review_ids_by_trade(db, [int(r[0]) for r in rows])
    return {
        "summary": summary,
        "total": total,
        "decisions": [_decision_row(r, today, review_ids.get(int(r[0]), [])) for r in rows],
    }


def _review_ids_by_trade(db: Any, trade_ids: list[int]) -> dict[int, list[int]]:
    """{trade_id: [review ids, newest first]} for one page of rows, in one query.

    Only AI reviews (``ai_reports.report_type = 'review'``) that recorded the trade in
    ``ai_report_trades`` count. A database without those tables (before V211, or a
    schema.sql-only test database, where ``ai_reports`` comes from migration 008) has no links.
    """
    if not trade_ids or not _columns(db, "ai_report_trades") or not _columns(db, "ai_reports"):
        return {}
    placeholders = ", ".join("?" for _ in trade_ids)
    rows = db.execute(
        f"""
        SELECT rt.trade_id, rt.report_id
        FROM ai_report_trades rt
        JOIN ai_reports r ON r.id = rt.report_id
        WHERE r.report_type = 'review' AND rt.trade_id IN ({placeholders})
        ORDER BY r.created_at DESC NULLS LAST, r.id DESC
        """,
        trade_ids,
    ).fetchall()
    out: dict[int, list[int]] = {}
    for trade_id, report_id in rows:
        out.setdefault(int(trade_id), []).append(int(report_id))
    return out


def _decision_row(row: tuple, today: date, review_ids: list[int]) -> dict[str, Any]:
    (
        trade_id, log_date, asset_id, asset_name, action,
        amount, currency,
        reason,
        linked_memo_id, memo_id, memo_title, memo_date,
        source,
        verdict, verdict_by,
        verification_result, outcome_pct, verification_date,
        verification_status,
        transaction_id,
    ) = row
    log_d = _as_date(log_date)
    status = verdict_status(verdict, log_d, today)
    memo = None
    if linked_memo_id is not None and memo_id is not None:
        memo = {"id": int(memo_id), "title": memo_title, "date": _iso(memo_date)}
    verifiable = (verification_status or "pending") in VERIFIABLE_STATUSES
    stored_status = _blank_to_none(verification_status)
    can_match = (
        transaction_id is None
        and verdict is None
        and stored_status in (None, "pending", "unmatched")
    )
    return {
        "id": int(trade_id),
        "date": log_d.isoformat(),
        "asset_id": asset_id,
        "asset_name": _blank_to_none(asset_name),
        "action": action,
        "amount": float(amount) if amount is not None else None,
        "currency": _blank_to_none(currency),
        "verification_status": stored_status,
        "why": {
            "reason": _blank_to_none(reason),
            "memo": memo,
            "source": _blank_to_none(source),
        },
        "verdict": {
            "label": verdict,
            "by": verdict_by,
            "narrative": verification_result if verdict_by == VERDICT_BY_OWNER else None,
            "outcome_pct": float(outcome_pct) if outcome_pct is not None else None,
            "verified_on": _iso(verification_date),
            "status": status,
        },
        "links": {
            "verify": status != STATUS_JUDGED and verifiable,
            "can_match": can_match,
            "transaction_id": int(transaction_id) if transaction_id is not None else None,
            "review_ids": review_ids,
        },
    }


# ── GET /advisor/reviews/scoreboard ────────────────────────────────────────


def _months_back(month_start: date, months: int) -> date:
    """First day of the month ``months`` before ``month_start`` (a first-of-month)."""
    index = month_start.year * 12 + (month_start.month - 1) - months
    return date(index // 12, index % 12 + 1, 1)


def scoreboard(db: Any, *, today: date, months: int = 12) -> dict[str, Any]:
    """Verdicts on decisions whose log_date is in the last ``months`` calendar
    months (current month included), by verdict, by month and by who judged."""
    start = _months_back(today.replace(day=1), months - 1)
    counts = decision_verdict_counts(db, start, today)
    by_verdict = {v: counts[v] for v in VERDICTS_ALL}

    scope = decision_scope_for(db, "t")
    vocab = ", ".join(f"'{v}'" for v in VERDICTS_ALL)
    verdict_cols = ", ".join(f"COUNT(*) FILTER (WHERE t.verdict = '{v}')" for v in VERDICTS_ALL)
    month_rows = db.execute(
        f"""
        SELECT strftime(t.log_date, '%Y-%m') AS month, {verdict_cols}
        FROM trade_logs t
        WHERE {scope} AND t.log_date >= ? AND t.log_date <= ?
        GROUP BY 1
        HAVING COUNT(*) FILTER (WHERE t.verdict IN ({vocab})) > 0
        ORDER BY 1 DESC
        """,
        [start, today],
    ).fetchall()
    months_out = [
        {"month": r[0], **{v: int(r[1 + i] or 0) for i, v in enumerate(VERDICTS_ALL)}}
        for r in month_rows
    ]

    who = db.execute(
        f"""
        SELECT {verdict_by_sql('t')} AS who, COUNT(*)
        FROM trade_logs t
        WHERE {scope} AND t.log_date >= ? AND t.log_date <= ?
          AND t.verdict IN ({vocab})
        GROUP BY 1
        """,
        [start, today],
    ).fetchall()
    by_who = {"owner": 0, "auto": 0}
    for by, n in who:
        if by in by_who:
            by_who[by] = int(n or 0)

    return {
        "window": {"from": start.isoformat(), "to": today.isoformat(), "months": months},
        "hit_rate": hit_rate(by_verdict).as_dict(),
        "by_verdict": by_verdict,
        "by_who": by_who,
        "months": months_out,
        **decision_verdict_queue(db, today),
        # Same function as the loss_review alerts and the AI Brief line (loss-review-loop A7).
        "loss_reviews": loss_review_counts(db, today=today),
    }
