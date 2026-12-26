"""Thin API router for Headline Figure Drill-Down endpoints (P2)."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector
from src.services.drilldown import (
    build_lifetime_gain_drilldown,
    build_unrealized_pnl_drilldown,
    build_xirr_drilldown,
)
from src.services.drilldown._common import validate_period, validate_surface
from src.services.money.reporting import ReportingContext, with_envelope

router = APIRouter(prefix="/performance/drilldown", tags=["Performance"])
logger = logging.getLogger(__name__)


@router.get("/lifetime-gain")
async def get_lifetime_gain_drilldown(
    period: str = Query(default="all_time"),
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Drill-down on headline Lifetime Gain (active/closed assets, periods, bridge)."""
    try:
        norm_period = validate_period(period)
    except ValueError as exc:
        return api_error_response(exc, context="headline_drilldown", status_code=422)
    try:
        payload = build_lifetime_gain_drilldown(
            db,
            period=norm_period,
            include_non_rebalanceable=include_non_rebalanceable,
            ctx=ctx,
        )
        return with_envelope(payload, ctx)
    except Exception as exc:
        logger.exception("Lifetime gain drill-down failed")
        return api_error_response(exc, context="headline_drilldown")


@router.get("/unrealized-pnl")
async def get_unrealized_pnl_drilldown(
    period: str = Query(default="all_time"),
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Drill-down on headline Unrealized P&L (losses/gains/cash buckets, class, vintage)."""
    try:
        norm_period = validate_period(period)
    except ValueError as exc:
        return api_error_response(exc, context="headline_drilldown", status_code=422)
    try:
        payload = build_unrealized_pnl_drilldown(
            db,
            period=norm_period,
            include_non_rebalanceable=include_non_rebalanceable,
            ctx=ctx,
        )
        return with_envelope(payload, ctx)
    except Exception as exc:
        logger.exception("Unrealized P&L drill-down failed")
        return api_error_response(exc, context="headline_drilldown")


@router.get("/xirr")
async def get_xirr_drilldown(
    period: str = Query(default="all_time"),
    include_non_rebalanceable: bool = Query(default=False),
    surface: str = Query(default="returns"),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Drill-down on headline XIRR (scope reconciliation, periods, flows, account XIRR)."""
    try:
        norm_period = validate_period(period)
        norm_surface = validate_surface(surface)
    except ValueError as exc:
        return api_error_response(exc, context="headline_drilldown", status_code=422)
    try:
        payload = build_xirr_drilldown(
            db,
            period=norm_period,
            include_non_rebalanceable=include_non_rebalanceable,
            surface=norm_surface,
            ctx=ctx,
        )
        return with_envelope(payload, ctx)
    except Exception as exc:
        logger.exception("XIRR drill-down failed")
        return api_error_response(exc, context="headline_drilldown")
