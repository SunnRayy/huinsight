"""What changed since the last sync (docs/api-specs/since-last-sync.md). Read-only.

``GET /performance/since-last-sync`` — the net-worth bridge, P&L and forecast steps between the
latest sync and the previous one (A1). Amounts in the served reporting currency R; errors in the
Rule 12 shape.
"""
import logging

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext, with_envelope
from src.services.since_last_sync import compute_since_last_sync

router = APIRouter(tags=["Performance"])
logger = logging.getLogger(__name__)


@router.get("/performance/since-last-sync")
async def get_since_last_sync(
    include_non_rebalanceable: bool = Query(default=False, description="the Dashboard scope switch"),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Why net worth, P&L and the forecast moved between the last two syncs."""
    try:
        return with_envelope(compute_since_last_sync(
            db, include_non_rebalanceable=include_non_rebalanceable, ctx=ctx), ctx)
    except Exception as exc:
        logger.exception("since-last-sync failed")
        return api_error_response(exc, "since_last_sync")
