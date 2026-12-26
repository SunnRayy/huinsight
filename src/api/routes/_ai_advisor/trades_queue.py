"""Trade verification queue (GET /trades/pending-verification) and status visibility map."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from .helpers import _facade

router = APIRouter()

_PENDING_VERIFICATION_STATUS_MAP = {
    "pending": "COALESCE(verification_status, 'pending') IN ('pending', 'pending_window', 'unmatched') AND verdict IS NULL",
    # T4: hide bulk-imported reader rows that have neither a verdict nor a narrative —
    # these are 2000+ ledger rows that pollute the history with all "—" entries.
    # verification_blocked rows are ALWAYS visible (the Reopen flow needs them even
    # though they carry no verdict and no narrative by definition).
    "verified": """(
        verification_status = 'verification_blocked'
        OR (
            verification_status = 'verified'
            AND (verdict IS NOT NULL OR COALESCE(verification_result,'') != '')
        )
    )""",
    # For status=all: pending + unmatched rows are shown unconditionally (unmatched was
    # visible under the previous 1=1 map); blocked rows always (Reopen flow); verified
    # rows require the display-scope filter above so history is clean while the pending
    # list is unchanged.
    "all": """(
        COALESCE(verification_status, 'pending') IN ('pending', 'pending_window', 'unmatched')
        OR verification_status = 'verification_blocked'
        OR (
            verification_status = 'verified'
            AND (verdict IS NOT NULL OR COALESCE(verification_result,'') != '')
        )
    )""",
}


@router.get("/trades/pending-verification")
async def list_pending_verification(
    since: str = Query(...),
    until: str = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    status: str = Query(default="pending"),
):
    """List trades by verification status within the date range.

    status=pending (default): pending, pending_window, and unmatched.
    status=verified: verified/verification_blocked history (enables Reopen flow).
    status=all: all verification statuses.

    For matured pending rows computes outcome_pct_preview and suggested_verdict.
    Includes linked_insight_id where available.
    """
    f = _facade()
    if status not in _PENDING_VERIFICATION_STATUS_MAP:
        raise HTTPException(status_code=400, detail=f"Invalid status filter {status!r}; must be pending|verified|all")

    # Validate date params
    try:
        since_date = date.fromisoformat(since)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid since date: {since!r}")

    until_str = until or date.today().isoformat()
    try:
        until_date = date.fromisoformat(until_str)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid until date: {until_str!r}")

    status_where = _PENDING_VERIFICATION_STATUS_MAP[status]

    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            cur_sql = f.trade_currency_sql(conn, "t", include_asset_fallback=False)
            linked_tx_col = (
                "t.linked_transaction_id"
                if f._table_has_column(conn, "trade_logs", "linked_transaction_id")
                else "NULL"
            )
            rows = conn.execute(
                f"""
                SELECT t.id, t.log_date, t.asset_id, t.asset_name, t.action,
                       t.price, t.quantity, t.amount, {cur_sql} AS currency,
                       t.decision_reason, t.suggestion_source,
                       t.verification_status, t.updated_at,
                       t.ai_suggestion,
                       t.verdict, t.outcome_pct, t.verification_result, t.verification_date,
                       {linked_tx_col}
                FROM trade_logs t
                WHERE {status_where}
                  AND (t.log_date BETWEEN ? AND ? OR t.verification_status IN ('pending_window', 'unmatched'))
                ORDER BY t.log_date DESC
                LIMIT ?
                """,
                [since_date, until_date, limit],
            ).fetchall()
        finally:
            conn.close()
    except Exception as e:
        f.logger.exception("trades/pending-verification GET failed")
        raise HTTPException(status_code=500, detail=str(e))

    today = date.today()
    items: list[dict[str, Any]] = []

    # Open a second connection for compute_outcome_pct_from_prices and find_linked_insight
    try:
        conn2 = f.connect_read_connection(f._get_db_path())
    except Exception as e:
        f.logger.exception("trades/pending-verification: failed to open second connection")
        raise HTTPException(status_code=500, detail=str(e))

    try:
        from src.services.decision_intelligence import find_linked_insight

        for (
            row_id, log_date, asset_id, asset_name, action,
            price, quantity, amount, currency,
            decision_reason, suggestion_source,
            verification_status, updated_at,
            ai_suggestion,
            db_verdict, db_outcome_pct, verification_result, verification_date_raw,
            linked_transaction_id,
        ) in rows:
            log_date_d: date = log_date if isinstance(log_date, date) else date.fromisoformat(str(log_date)[:10])
            is_matured = f.verdict_window_passed(log_date_d, today)

            outcome_pct_preview: float | None = None
            suggested_verdict: str | None = None

            if is_matured:
                try:
                    outcome_pct_preview = f.compute_outcome_pct_from_prices(
                        conn2, row_id, asset_id or "", action or "", log_date_d
                    )
                    suggested_verdict = f.derive_verdict_suggestion(action or "", outcome_pct_preview)
                    # Neutral suggestion: outcome computable but within band → no directional verdict.
                    # Mirrors the scorer's neutral fallback so the chip shows 中性 instead of "Set manually".
                    if outcome_pct_preview is not None and suggested_verdict is None:
                        suggested_verdict = f.VERDICT_NEUTRAL
                except Exception:
                    f.logger.debug("outcome preview failed for trade_id=%s", row_id)

            # T1: interim "outcome so far" — available for ALL pending/unmatched rows (pre- and post-maturity).
            # Matured rows get both fields; pre-window rows get only the to-date pair.
            # Skipped for verified/blocked history rows: they display the stored outcome_pct,
            # and computing to-date for 100 history rows would add 2 price queries per row.
            outcome_to_date_pct: float | None = None
            outcome_to_date_asof: str | None = None
            if verification_status in ("pending", "pending_window", "unmatched"):
                try:
                    otd = f.compute_outcome_to_date(conn2, asset_id or "", action or "", log_date_d)
                    if otd is not None:
                        outcome_to_date_pct = otd[0]
                        outcome_to_date_asof = otd[1].isoformat()
                except Exception:
                    f.logger.debug("compute_outcome_to_date failed for trade_id=%s", row_id)

            linked_insight_id: int | None = None
            linked_insight_title: str | None = None
            try:
                linked = find_linked_insight(
                    conn2,
                    asset_id,
                    log_date_d,
                    ai_suggestion=ai_suggestion,
                    decision_reason=decision_reason,
                    suggestion_source=suggestion_source,
                )
                if linked and isinstance(linked.get("id"), int):
                    linked_insight_id = linked["id"]
                    linked_insight_title = linked.get("title")
            except Exception:
                f.logger.debug("find_linked_insight failed for trade_id=%s", row_id)

            updated_at_str: str | None = None
            if updated_at is not None:
                if isinstance(updated_at, datetime):
                    updated_at_str = updated_at.isoformat(timespec="microseconds")
                else:
                    updated_at_str = str(updated_at)

            vdate_str: str | None = None
            if verification_date_raw is not None:
                if isinstance(verification_date_raw, date):
                    vdate_str = verification_date_raw.isoformat()
                else:
                    vdate_str = str(verification_date_raw)[:10]

            items.append({
                "id": row_id,
                "log_date": log_date_d.isoformat(),
                "asset_id": asset_id,
                "asset_name": asset_name,
                "action": action,
                "price": float(price) if price is not None else None,
                "quantity": float(quantity) if quantity is not None else None,
                "amount": float(amount) if amount is not None else None,  # native (row 31)
                "currency": currency,
                "decision_reason": decision_reason,
                "suggestion_source": suggestion_source,
                "verification_status": verification_status,
                "linked_transaction_id": int(linked_transaction_id) if linked_transaction_id is not None else None,
                "is_matured": is_matured,
                "outcome_pct_preview": outcome_pct_preview,
                "suggested_verdict": suggested_verdict,
                # T1: interim outcome fields — present for all pending/unmatched rows regardless of maturity.
                "outcome_to_date_pct": outcome_to_date_pct,
                "outcome_to_date_asof": outcome_to_date_asof,
                "linked_insight_id": linked_insight_id,
                "linked_insight_title": linked_insight_title,
                "updated_at": updated_at_str,
                "verdict": db_verdict,
                "outcome_pct": float(db_outcome_pct) if db_outcome_pct is not None else None,
                "verification_result": verification_result,
                "verification_date": vdate_str,
            })
    finally:
        conn2.close()

    return {"items": items}
