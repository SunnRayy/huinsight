"""Returns, Brinson attribution and investment-account risk endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._performance import facade
from src.api.routes._performance.helpers import PERIOD_ALL_TIME
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext

router = APIRouter()


@router.get("/performance/returns")
async def get_performance_returns(
    period: str = Query(default=PERIOD_ALL_TIME),
    exclude_non_balanceable: bool = Query(default=False),
    include_non_rebalanceable: Optional[bool] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get portfolio return metrics: TWR, MWR (XIRR), and period returns, in R (returns-in-usd.md A1)."""
    f = facade()
    try:
        from src.financial_analysis.flow_coverage import coverage_status
        result = f.build_investment_returns(db, period=f.normalize_period(period), ctx=ctx)
        result['coverage_status'] = coverage_status(db)
        # The chart's point after the last confirmed month-end, and how its figure adds up to the
        # Dashboard's net worth (returns-latest-point.md); never part of TWR or XIRR.
        # Drawn only, so a failure here leaves the returns intact (logged, both keys null).
        from src.services.returns_latest import build_latest_point
        series = result.get('account_series') or []
        result['latest_point'] = result['scope_reconciliation'] = None
        try:
            result.update(build_latest_point(
                db, as_of=result.get('twr_as_of'), last_invested=series[-1]['invested'] if series else None,
                include_non_rebalanceable=bool(include_non_rebalanceable), ctx=ctx))
        except Exception:
            f.logger.exception("performance/returns: latest point unavailable")
        # Corrections to locked months waiting in the uploaded funding workbook
        # (confirmed on the Data Sources page; the Returns tab only links there).
        from src.config import load_config
        from src.financial_analysis.twr_rereview import pending_corrections
        result['locked_history_corrections'] = pending_corrections(db, load_config())
        return f.with_envelope(result, ctx)
    except Exception as e:
        f.logger.exception("Performance returns failed")
        return f.api_error_response(e, context="performance_returns")


@router.get("/performance/attribution")
async def get_performance_attribution(
    period: str = Query(default=PERIOD_ALL_TIME),
    include_non_rebalanceable: Optional[bool] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
):
    """Get Brinson performance attribution by asset class."""
    f = facade()
    try:
        exclude = False
        if isinstance(include_non_rebalanceable, bool):
            exclude = not include_non_rebalanceable
        include_asset_ids = (
            f.fetch_included_asset_ids(db) if exclude else None
        )
        # TODO: Period-aware attribution is not implemented yet; this endpoint is all-time.
        result = f.calculate_portfolio_attribution(db, include_asset_ids=include_asset_ids)
        if result is None:
            return {"error": "Insufficient data for attribution analysis"}

        # Convert decimal returns/effects to percentage points for frontend contract.
        # Weights remain in 0-1 range (frontend handles weight percentage formatting).
        pctpt_fields_top = (
            "portfolio_return",
            "benchmark_return",
            "excess_return",
            "total_allocation_effect",
            "total_selection_effect",
            "total_interaction_effect",
        )
        pctpt_fields_class = (
            "portfolio_return",
            "benchmark_return",
            "allocation_effect",
            "selection_effect",
            "interaction_effect",
            "total_effect",
        )
        for field in pctpt_fields_top:
            if field in result and result[field] is not None:
                result[field] = round(float(result[field]) * 100, 4)
        for cls in result.get("classes", []):
            for field in pctpt_fields_class:
                if field in cls and cls[field] is not None:
                    cls[field] = round(float(cls[field]) * 100, 4)
        return result
    except Exception as e:
        f.logger.exception("attribution failed")
        return f.api_error_response(e, context="attribution")


@router.get("/performance/risk-metrics")
async def get_risk_metrics(
    period: str = Query(default=PERIOD_ALL_TIME),
    exclude_non_balanceable: bool = Query(default=False),
    include_non_rebalanceable: Optional[bool] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Fixed investment-account risk in R; household filters do not change scope."""
    f = facade()
    from src.services.investment_risk import build_investment_risk
    try:
        return f.with_envelope(build_investment_risk(
            db, period=f.normalize_period(period), ctx=ctx), ctx)
    except Exception as e:
        f.logger.exception("Investment-account risk failed")
        return f.api_error_response(e, context="investment_risk")
