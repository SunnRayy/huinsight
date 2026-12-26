"""Thin HTTP router for the Monthly-Check Cockpit (docs/api-specs/monthly-check-cockpit.md A1)."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends

from src.api.dependencies import get_db, reporting_context
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector, is_transient_conflict
from src.services.money.reporting import ReportingContext
from src.services.monthly_check import get_monthly_check_snapshot
from src.services.settings_manager import load_settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/monthly-check", tags=["Monthly Check"])


@router.get("")
async def get_monthly_check(
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Complete 5-section monthly-check cockpit snapshot (?currency=CNY|USD)."""
    try:
        settings = load_settings()
        return get_monthly_check_snapshot(db, ctx=ctx, settings=settings)
    except Exception as exc:
        logger.exception("monthly_check failed")
        return api_error_response(
            exc,
            context="monthly_check",
            status_code=503 if is_transient_conflict(exc) else 0,
        )
