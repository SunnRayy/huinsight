"""Currency effect endpoints (docs/api-specs/fx-effect.md A3, A5). Read-only.

``GET /performance/fx-effect`` — one period, grouped by total, account, class or asset.
``GET /performance/fx-effect/series`` — month by month, the current month last (partial).
A request the contract refuses is a 400 in the Rule 12 error shape. Amounts are in the served
reporting currency R (fx-effect.md A10; ``reporting_context(usd=True)``).
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext, with_envelope
from src.services.fx_effect import PeriodError, compute_fx_effect, compute_series

router = APIRouter(tags=["Performance"])
logger = logging.getLogger(__name__)


@router.get("/performance/fx-effect")
async def get_fx_effect(
    period: Optional[str] = Query(default=None, description="this_month|ytd|1y|all|since_last_sync"),
    from_: Optional[str] = Query(default=None, alias="from", description="month end, YYYY-MM-DD"),
    to: Optional[str] = Query(default=None, description="month end, YYYY-MM-DD; omitted = now"),
    group_by: str = Query(default="total", description="total|account|class|asset"),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """How much of the change came from exchange-rate moves (positive = gain in R)."""
    try:
        return with_envelope(compute_fx_effect(db, period=period, from_=from_, to=to,
                                               group_by=group_by, ctx=ctx), ctx)
    except PeriodError as exc:
        logger.info("fx-effect refused: %s", exc)
        return api_error_response(exc, "fx_effect_request", status_code=400)
    except Exception as exc:
        logger.exception("fx-effect failed")
        return api_error_response(exc, "fx_effect")


@router.get("/performance/fx-effect/series")
async def get_fx_effect_series(
    months: int = Query(default=12, description="1-60"),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Monthly currency effect for a chart, oldest first."""
    try:
        return with_envelope(compute_series(db, months=months, ctx=ctx), ctx)
    except PeriodError as exc:
        logger.info("fx-effect series refused: %s", exc)
        return api_error_response(exc, "fx_effect_request", status_code=400)
    except Exception as exc:
        logger.exception("fx-effect series failed")
        return api_error_response(exc, "fx_effect_series")
