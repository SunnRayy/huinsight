"""Performance API routes: summary, gains, by-class, returns, movers and flow review.

This module is a thin façade: the code lives in ``src/api/routes/_performance/``.
Submodules look dependencies and helpers up on this module at call time, so
importing or patching ``src.api.routes.performance.<name>`` works as before.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter

from src.api.dependencies import (
    get_db as get_db,
    get_writable_db as get_writable_db,
    reporting_context as reporting_context,
)
from src.api.routes._errors import api_error_response as api_error_response
from src.database.connector import DatabaseConnector as DatabaseConnector
from src.financial_analysis.attribution import calculate_portfolio_attribution as calculate_portfolio_attribution
from src.services.currency import (
    # The engine now owns the FX + cost-basis math, but external callers still
    # import this name from this module.
    calculate_cost_basis_cny as calculate_cost_basis_cny,
    is_balance_only_holding as is_balance_only_holding,
    is_cash_equivalent_asset as is_cash_equivalent_asset,
)
from src.services.fx_effect.pnl_fields import (
    asset_effects as asset_effects,
    class_fields as class_fields,
    summary_fields as summary_fields,
)
from src.services.investment_returns import build_investment_returns as build_investment_returns
from src.services.money.holdings_value import (
    RTotal as RTotal,
    RValue as RValue,
    r_sums_sql as r_sums_sql,
    round2 as round2,
    sort_key as sort_key,
)
from src.services.money.reporting import (
    ReportingContext as ReportingContext,
    ensure_context as ensure_context,
    with_envelope as with_envelope,
)
from src.services.movers_in_r import (
    add_to_group as add_to_group,
    group_row as group_row,
    impact_sort_key as impact_sort_key,
    mover_row as mover_row,
    mover_value as mover_value,
)
from src.services.pnl import Scope as Scope, compute_portfolio_pnl as compute_portfolio_pnl
from src.services.pnl.in_r import (
    PnlInR as PnlInR,
    add_into as add_into,
    r_add as r_add,
    r_sub as r_sub,
    ratio_pct as ratio_pct,
    reasons as reasons,
    round_to as round_to,
    sum_known as sum_known,
    summary_totals_in_r as summary_totals_in_r,
)
# The pure unrealized-P&L helper was relocated to the service layer
# (src/services/pnl/pnl_math.py) so the engine never imports up from this route.
# It is re-exported here unchanged for backward-compat: position_lots.py and
# tests still import calculate_unrealized_pl_values from this module.
from src.services.pnl.pnl_math import calculate_unrealized_pl_values as calculate_unrealized_pl_values
from src.services.pnl.return_measures import (
    invested_measures as invested_measures,
    pct as pct,
    xirr_pct as xirr_pct,
)
# Pass G 4c-followup: display/classification/PnL helpers extracted to services layer.
# fetch_included_asset_ids and calculate_realized_pnl are also re-exported here for
# backward-compat — external callers (analytics.py, data.py, tests) still import them
# from this module.
from src.services.portfolio_helpers import (
    calculate_realized_pnl as calculate_realized_pnl,
    fetch_included_asset_ids as fetch_included_asset_ids,
    fetch_non_balanceable_asset_ids as fetch_non_balanceable_asset_ids,
    get_display_name as get_display_name,
    is_non_balanceable_class as is_non_balanceable_class,
    resolve_top_class as resolve_top_class,
)
from src.services.taxonomy_display import get_class_name_cn_map as get_class_name_cn_map
from src.storage.gcs_flush import mark_dirty as mark_dirty
from src.validation.reader_validator import extract_symbol as extract_symbol

router = APIRouter(tags=["Performance"])
logger = logging.getLogger(__name__)

# ===========================================================================
# P&L CALCULATION METHOD (read before modifying)
# ===========================================================================
# All P&L is computed in the native currency of each asset:
#   USD assets (Schwab_CSV, RSU_Excel): cost_price_unit and market_price_unit in USD
#   CNY assets (CN Fund, Gold, etc.):  all values in CNY
#
# FX conversion to CNY for display uses TODAY'S rate (constant-FX method).
# NOT the historical rate at each transaction date. This ensures:
#   1. A stable USD asset (e.g. SGOV) never shows a loss due to USD/CNY moves
#   2. XIRR reflects real investment return, not currency timing luck
#
# holdings.market_value is ALWAYS in CNY. Do NOT use
# (market_value - cost_price_unit * quantity) for USD assets — it mixes currencies.
# Use (market_price_unit - cost_price_unit) * quantity * today_fx for USD assets.
#
# Wire transfers (CNY->USD to fund Schwab) are not tracked as transactions.
# They appear only as USD cash balance changes in Schwab holdings.
# ===========================================================================

# ---------------------------------------------------------------------------
# Re-exported schemas, helpers & route handlers from domain submodules
# ---------------------------------------------------------------------------
from src.api.routes._performance.helpers import (
    _assets_with_transactions as _assets_with_transactions,
    CASH_CLASS_SQL_LIST as CASH_CLASS_SQL_LIST,
    CASH_EQUIV_SUBCLASS_SQL_LIST as CASH_EQUIV_SUBCLASS_SQL_LIST,
    _is_balance_only as _is_balance_only,
    LATEST_SNAPSHOT_CTE as LATEST_SNAPSHOT_CTE,
    latest_snapshot_cte as latest_snapshot_cte,
    normalize_period as normalize_period,
    PERIOD_ALL_TIME as PERIOD_ALL_TIME,
    PERIOD_LAST_12M as PERIOD_LAST_12M,
    PERIOD_LAST_1M as PERIOD_LAST_1M,
    PERIOD_LAST_36M as PERIOD_LAST_36M,
    period_start_date as period_start_date,
)
from src.api.routes._performance.schemas import (
    FlowReviewDecision as FlowReviewDecision,
)
from src.api.routes._performance.summary import (
    get_gains_analysis as get_gains_analysis,
    get_performance_summary as get_performance_summary,
    router as _summary_router,
)
from src.api.routes._performance.by_class import (
    get_performance_by_class as get_performance_by_class,
    router as _by_class_router,
)
from src.api.routes._performance.returns import (
    get_performance_attribution as get_performance_attribution,
    get_performance_returns as get_performance_returns,
    get_risk_metrics as get_risk_metrics,
    router as _returns_router,
)
from src.api.routes._performance.movers import (
    get_movers as get_movers,
    router as _movers_router,
    _VALID_LEVELS as _VALID_LEVELS,
    _WINDOW_DAYS as _WINDOW_DAYS,
)
from src.api.routes._performance.reconciliation import (
    get_flow_review as get_flow_review,
    get_lifetime_bridge as get_lifetime_bridge,
    get_sync_log as get_sync_log,
    put_flow_review as put_flow_review,
    router as _reconciliation_router,
)

for _sub_router in (
    _summary_router,
    _by_class_router,
    _returns_router,
    _movers_router,
    _reconciliation_router,
):
    router.include_router(_sub_router)
