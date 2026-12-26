"""Cross-check audit, verdict mismatch diagnostics, and memo update proposal endpoints."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from src.services.money.reporting import ReportingCurrencyError

from .helpers import _facade
from .schemas import CrossCheckRequest, MemoProposalRequest

router = APIRouter()


@router.post("/review/cross-check")
async def post_cross_check_audit(
    body: CrossCheckRequest,
    currency: Optional[str] = Query(default=None),
):
    """Generate an LLM cross-check audit of insights vs. trade outcomes for a period.

    Validates date formats, caps window/insight/trade counts via build_cross_check_context,
    persists to ai_reports, and returns {audit_markdown, summary, model_used, generated_at, report_id}.
    """
    f = _facade()
    # Validate date format
    try:
        period_start = date.fromisoformat(body.period_start)
        period_end = date.fromisoformat(body.period_end)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid date format: {exc}")

    if (not_configured := f._llm_not_configured_response()) is not None:
        return not_configured

    # Open a DatabaseConnector so context builder gets its expected interface
    from src.database.connector import DatabaseConnector as _DBConnector
    try:
        db = _DBConnector(f._get_db_path())
        try:
            result = f.generate_cross_check_audit(
                db=db,
                period_start=period_start,
                period_end=period_end,
                model=body.model,
                currency=currency,
            )
        finally:
            db.close()
    except (HTTPException, ReportingCurrencyError):
        raise
    except Exception as exc:
        f.logger.exception("review/cross-check failed")
        raise HTTPException(status_code=500, detail=str(exc))

    f.mark_dirty()
    return result


@router.get("/diagnostics/verdict-mismatch-rate")
async def get_verdict_mismatch_rate(since: str = Query(..., description="YYYY-MM-DD cutoff date")):
    """Return threshold↔keyword verdict mismatch rate aggregated since the given date.

    Reads from verdict_audit (INSERT-only log written by score_single_trade).
    Returns {since, total_scored, threshold_keyword_mismatch_count, mismatch_rate_pct}.
    Returns 0/0/0.0 if no audit rows exist in the window.
    """
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN mismatch THEN 1 ELSE 0 END) AS mismatch_count
                FROM verdict_audit
                WHERE created_at >= ?
                """,
                [since],
            ).fetchone()
        finally:
            conn.close()
    except HTTPException:
        raise
    except Exception as exc:
        f.logger.exception("diagnostics/verdict-mismatch-rate failed")
        raise HTTPException(status_code=500, detail=str(exc))

    total = int(row[0]) if row and row[0] is not None else 0
    mismatch_count = int(row[1]) if row and row[1] is not None else 0
    mismatch_rate = round((mismatch_count / total) * 100, 2) if total > 0 else 0.0

    return {
        "since": since,
        "total_scored": total,
        "threshold_keyword_mismatch_count": mismatch_count,
        "mismatch_rate_pct": mismatch_rate,
    }


@router.post("/memos/{memo_id}/propose-updates")
async def post_memo_propose_updates(
    memo_id: int,
    body: MemoProposalRequest = MemoProposalRequest(),
    currency: Optional[str] = Query(default=None),
):
    """Generate LLM-proposed edits to a strategy memo grounded in the latest cross-check audit.

    Does NOT mutate strategy_memos — returns proposals for user review.
    The user accepts/rejects each clause and calls PUT /strategy/memos/{id} to apply.
    Returns {proposals, report_id, model_used, memo_id, generated_at}.
    """
    f = _facade()
    if (not_configured := f._llm_not_configured_response()) is not None:
        return not_configured
    from src.database.connector import DatabaseConnector as _DBConn

    db = _DBConn(f._get_db_path())
    try:
        result = f.propose_memo_updates(
            db=db,
            memo_id=memo_id,
            audit_report_id=body.audit_report_id,
            currency=currency,
        )
    except (HTTPException, ReportingCurrencyError):
        raise
    except Exception as exc:
        f.logger.exception("memos/%s/propose-updates failed", memo_id)
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        db.close()

    if "error" in result:
        status = 404 if "not found" in result["error"] else 422
        raise HTTPException(status_code=status, detail=result["error"])

    f.mark_dirty()
    return result
