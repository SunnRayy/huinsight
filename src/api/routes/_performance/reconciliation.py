"""Lifetime bridge, sync log and flow-review endpoints."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, get_writable_db, reporting_context
from src.api.routes._performance import facade
from src.api.routes._performance.schemas import FlowReviewDecision
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext

router = APIRouter()


@router.get("/performance/lifetime-bridge")
async def get_lifetime_bridge(
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Overview lifetime P&L reconciled to the Returns investment gain, line by line, in R
    (returns-in-usd.md A7; all or nothing in USD)."""
    f = facade()
    from src.services.pnl.bridge import build_lifetime_bridge
    try:
        return f.with_envelope(build_lifetime_bridge(
            db, include_non_rebalanceable=include_non_rebalanceable, ctx=ctx), ctx)
    except Exception:
        f.logger.exception("lifetime bridge failed")  # the detail stays in the log, never the body
        return f.with_envelope({"available": False, "reason": "computation_failed"}, ctx)


@router.get("/performance/sync-log")
async def get_sync_log(limit: int = Query(default=20, ge=1, le=200), db: DatabaseConnector = Depends(get_db)):
    """Append-only sync log, newest first, with the ledger files changed since the previous row."""
    f = facade()
    from src.services.sync_metrics_log import list_sync_metrics
    try:
        return {"items": list_sync_metrics(db, limit)}
    except Exception as e:
        f.logger.exception("performance/sync-log failed")
        return f.api_error_response(e, context="sync_log")


@router.get('/performance/flow-review')
async def get_flow_review(db: DatabaseConnector = Depends(get_db)):
    f = facade()
    from src.financial_analysis.flow_coverage import coverage_review_items, frozen_end
    try:
        after = frozen_end(db)
        return {'items': coverage_review_items(db) if after else [], 'frozen_coverage_end': after}
    except Exception as exc:
        f.logger.exception('Flow review failed')
        return f.api_error_response(exc, context='flow_review')


@router.put('/performance/flow-review/{key}')
async def put_flow_review(key: str, body: FlowReviewDecision, db: DatabaseConnector = Depends(get_writable_db)):
    f = facade()
    from src.financial_analysis.flow_coverage import coverage_review_items, frozen_end
    try:
        after = frozen_end(db)
        if key.startswith(('no-activity:', 'fs-ok:')) and body.decision != 'internal':
            return f.api_error_response(ValueError('no-activity requires internal'), context='flow_review', status_code=422)
        existing = db.execute('SELECT 1 FROM external_flow_decisions WHERE event_key = ?', [key]).fetchone()
        if existing:
            stored = db.execute('SELECT decision, amount_cny, note FROM external_flow_decisions WHERE event_key = ?', [key]).fetchone()
            if (stored[0], float(stored[1]) if stored[1] is not None else None, stored[2]) != (body.decision, body.amount_cny, body.note):
                return f.api_error_response(ValueError('decision already recorded'), context='flow_review', status_code=422)
            return {'event_key': key, 'decision': stored[0]}
        review_keys = {r['event_key'] for r in coverage_review_items(db)} if after else set()
        if body.decision == 'manual' and key not in review_keys:
            try:
                manual_day = date.fromisoformat(key.split(':')[1]) if key.startswith('manual:') else None
            except (ValueError, IndexError):
                manual_day = None
            if manual_day is None or after is None or manual_day <= after or len(key.split(':')) < 3:
                return f.api_error_response(ValueError('invalid manual key'), context='flow_review', status_code=422)
        elif not existing and (after is None or key not in review_keys):
            return f.api_error_response(ValueError('unknown review key'), context='flow_review', status_code=422)
        inserted = db.execute('''INSERT INTO external_flow_decisions (event_key, decision, amount_cny, note)
                      VALUES (?, ?, ?, ?) ON CONFLICT(event_key) DO NOTHING RETURNING event_key''',
                   [key, body.decision, body.amount_cny, body.note]).fetchone()
        if not inserted:
            return f.api_error_response(ValueError('decision already recorded'), context='flow_review', status_code=422)
        f.mark_dirty()
        return {'event_key': key, 'decision': body.decision}
    except Exception as exc:
        f.logger.exception('Flow review decision failed')
        return f.api_error_response(exc, context='flow_review')
