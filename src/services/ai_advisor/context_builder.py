"""ContextBuilder: assembles context blocks for AI Advisor LLM prompts.

This module is a thin façade: the code lives in ``src/services/ai_advisor/_context_builder/``.
Submodules look dependencies and helpers up on this module at call time, so
importing or patching ``src.services.ai_advisor.context_builder.<name>`` works as before.
"""
from __future__ import annotations

import logging
from datetime import date as date, datetime as datetime

from src.database.connector import (
    DatabaseConnector as DatabaseConnector,
    connect_readonly_with_retry as connect_readonly_with_retry,
    resolve_db_path as resolve_db_path,
)
from src.services.ai_advisor.context_money import (
    Money as Money,
    amounts_line as amounts_line,
    asset_allocation as asset_allocation,
    asset_position as asset_position,
    native_column as native_column,
    total_sums_sql as total_sums_sql,
    use_currency as use_currency,
)
from src.services.ai_advisor.fx_context import (
    CURRENCY_LABELS as CURRENCY_LABELS,
    build_currency_block as build_currency_block,
)
from src.services.ai_advisor.section_ids import SUPPORTED_LANGUAGES as SUPPORTED_LANGUAGES
from src.services.allocation_targets import load_active_profile_targets as load_active_profile_targets
from src.services.context_facts import (
    LATEST_VALUATIONS_CTE as LATEST_VALUATIONS_CTE,
    build_context_allocation as build_context_allocation,
    format_account_risk as format_account_risk,
    short_market_history as short_market_history,
)
from src.services.investment_returns import (
    build_investment_returns as build_investment_returns,
    format_account_returns as format_account_returns,
)
from src.services.investment_risk import build_investment_risk as build_investment_risk
from src.services.portfolio_semantics import (
    build_portfolio_summary_semantics as build_portfolio_summary_semantics,
    fetch_wealthos_active_holdings as fetch_wealthos_active_holdings,
)
from src.services.portfolio_semantics_in_r import (
    active_holdings_in_r as active_holdings_in_r,
    summary_semantics_in_r as summary_semantics_in_r,
)
from src.validation.reader_validator import extract_symbol as extract_symbol

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Re-exported from the domain submodules
# ---------------------------------------------------------------------------
from src.services.ai_advisor._context_builder.labels import (
    _DEFAULT_CONTEXT_LANGUAGE as _DEFAULT_CONTEXT_LANGUAGE,
    _LABELS as _LABELS,
    _resolve_context_language as _resolve_context_language,
    use_language as use_language,
    _label as _label,
)
from src.services.ai_advisor._context_builder.constants import (
    _STANDING_MEMOS as _STANDING_MEMOS,
    _LATEST_PER_ASSET_CTE as _LATEST_PER_ASSET_CTE,
    _TOKEN_ESTIMATES as _TOKEN_ESTIMATES,
    _AI_INSIGHT_LIMITS as _AI_INSIGHT_LIMITS,
    _SUMMARY_PROFILE_CHAR_LIMIT as _SUMMARY_PROFILE_CHAR_LIMIT,
    _SUMMARY_PROFILE_OVERFLOW_GRACE as _SUMMARY_PROFILE_OVERFLOW_GRACE,
)
from src.services.ai_advisor._context_builder.formatting import (
    _insight_date as _insight_date,
    _escape_like as _escape_like,
    _coerce_directives as _coerce_directives,
    _format_analysis_age as _format_analysis_age,
    _transaction_timeframe_sql as _transaction_timeframe_sql,
    _format_trade_label as _format_trade_label,
    _format_quantity as _format_quantity,
    _format_numeric_value as _format_numeric_value,
    _format_currency_value as _format_currency_value,
    _infer_trade_currency as _infer_trade_currency,
)
from src.services.ai_advisor._context_builder.builder import ContextBuilder as ContextBuilder
from src.services.ai_advisor._context_builder.render import render_context as render_context
from src.services.ai_advisor._context_builder.review_period import (
    _REVIEW_REASON_CHARS as _REVIEW_REASON_CHARS,
    _REVIEW_MEMO_TITLE_CHARS as _REVIEW_MEMO_TITLE_CHARS,
    _short as _short,
    _REVIEW_TRADES_WHERE as _REVIEW_TRADES_WHERE,
    review_trade_ids as review_trade_ids,
    format_review_trades as format_review_trades,
    format_review_memos as format_review_memos,
)
from src.services.ai_advisor._context_builder.cross_check import (
    _MAX_PERIOD_DAYS as _MAX_PERIOD_DAYS,
    _MAX_INSIGHTS as _MAX_INSIGHTS,
    _MAX_TRADES as _MAX_TRADES,
    _cross_check_period_trades as _cross_check_period_trades,
    build_cross_check_context as build_cross_check_context,
)
