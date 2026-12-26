"""Dashboard, WealthOS, audit and risk API routes (the ``Data`` tag).

This module is a thin façade: the code lives in ``src/api/routes/_data/``.
Submodules look dependencies and helpers up on this module at call time, so
importing or patching ``src.api.routes.data.<name>`` works as before.
"""
from __future__ import annotations

import logging
import sqlite3 as sqlite3

from fastapi import APIRouter

from src.api.dependencies import get_db as get_db, reporting_context as reporting_context
from src.api.routes._errors import api_error_response as api_error_response
from src.config import load_config as load_config
from src.database.connector import DatabaseConnector as DatabaseConnector
from src.financial_analysis.metrics import calculate_portfolio_metrics as calculate_portfolio_metrics
from src.financial_analysis.risk_calculator import calculate_portfolio_risk as calculate_portfolio_risk
from src.services.investment_returns import build_investment_returns as build_investment_returns
from src.services.money.holdings_value import (
    RTotal as RTotal,
    r_sums_sql as r_sums_sql,
    round2 as round2,
    share_pct as share_pct,
    value_in_r as value_in_r,
    with_reason as with_reason,
)
from src.services.money.reporting import (
    ReportingContext as ReportingContext,
    ensure_context as ensure_context,
    with_envelope as with_envelope,
)
from src.services.rebalanceable_filter import adjust_balance_sheet_payload as adjust_balance_sheet_payload
from src.sources.registry import get_registry as get_registry

# Derived from registry — reader sources eligible for sold-position close.
# Excludes Financial_Summary_Excel (historical, category != "reader").
_SOLD_CLOSE_CANDIDATE_SOURCES: frozenset = frozenset(
    get_registry().holding_source_systems()
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Data"])

# ---------------------------------------------------------------------------
# Re-exported schemas, helpers & route handlers from domain submodules
# ---------------------------------------------------------------------------
from src.api.routes._data.helpers import (
    _balance_sheet_non_balanceable_adjustment as _balance_sheet_non_balanceable_adjustment,
    _db_exists as _db_exists,
    map_class as map_class,
    _normalize_period as _normalize_period,
    _period_start_date as _period_start_date,
)
from src.api.routes._data.dashboard import (
    get_dashboard_kpi as get_dashboard_kpi,
    _KPI_CASH_SQL as _KPI_CASH_SQL,
    router as _dashboard_router,
)
from src.api.routes._data.audit import (
    get_audit_logs as get_audit_logs,
    get_audit_summary as get_audit_summary,
    get_insights as get_insights,
    router as _audit_router,
)
from src.api.routes._data.allocation import (
    get_compass_report as get_compass_report,
    get_dashboard_allocation as get_dashboard_allocation,
    router as _allocation_router,
)
from src.api.routes._data.wealthos import (
    get_wealthos_assets as get_wealthos_assets,
    get_wealthos_summary as get_wealthos_summary,
    router as _wealthos_router,
)
from src.api.routes._data.history import (
    get_performance_history as get_performance_history,
    _performance_history as _performance_history,
    router as _history_router,
)
from src.api.routes._data.risk_support import (
    CORR_BRIDGED_LOW_CONFIDENCE_SHARE as CORR_BRIDGED_LOW_CONFIDENCE_SHARE,
    CORR_JUMP_ABS_FLOOR as CORR_JUMP_ABS_FLOOR,
    CORR_JUMP_ABS_HARD_CAP as CORR_JUMP_ABS_HARD_CAP,
    CORR_JUMP_K as CORR_JUMP_K,
    CORR_LOW_CONFIDENCE_MARGIN as CORR_LOW_CONFIDENCE_MARGIN,
    CORR_MIN_OVERLAP_PERIODS as CORR_MIN_OVERLAP_PERIODS,
    CORR_STALE_THRESHOLD_DAYS as CORR_STALE_THRESHOLD_DAYS,
    CORR_WINDOW_DAYS as CORR_WINDOW_DAYS,
    CORR_WINSOR_P_HIGH as CORR_WINSOR_P_HIGH,
    CORR_WINSOR_P_LOW as CORR_WINSOR_P_LOW,
    _resolve_stale_class_readers as _resolve_stale_class_readers,
    _with_risk_meta as _with_risk_meta,
)
from src.api.routes._data.risk_metrics import (
    get_risk_metrics as get_risk_metrics,
    router as _risk_metrics_router,
)
from src.api.routes._data.risk_correlation import (
    get_risk_correlation as get_risk_correlation,
    router as _risk_correlation_router,
)

for _sub_router in (
    _dashboard_router,
    _audit_router,
    _allocation_router,
    _wealthos_router,
    _history_router,
    _risk_metrics_router,
    _risk_correlation_router,
):
    router.include_router(_sub_router)
