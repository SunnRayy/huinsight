"""Compute verdict and score aggregates for AI advisor trade decisions.

This module is a thin façade: the code lives in ``src/services/_decision_scorer/``.
Submodules look dependencies and helpers up on this module at call time, so
importing or patching ``src.services.decision_scorer.<name>`` works as before.
"""
from __future__ import annotations

import logging
from datetime import date as date, datetime as datetime

from src.services.decision_definitions import VERDICT_WINDOW_DAYS as VERDICT_WINDOW_DAYS

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Re-exported from the domain submodules
# ---------------------------------------------------------------------------
from src.services._decision_scorer.constants import (
    VERIFICATION_STATUSES as VERIFICATION_STATUSES,
    VERDICT_GOOD_CALL as VERDICT_GOOD_CALL,
    VERDICT_REGRET as VERDICT_REGRET,
    VERDICT_BULLET_DODGED as VERDICT_BULLET_DODGED,
    VERDICT_MISSED_OPPORTUNITY as VERDICT_MISSED_OPPORTUNITY,
    VERDICT_NEUTRAL as VERDICT_NEUTRAL,
    _DEFAULT_BAND as _DEFAULT_BAND,
    VERDICT_THRESHOLDS as VERDICT_THRESHOLDS,
    REGRET_KEYWORDS as REGRET_KEYWORDS,
    GOOD_CALL_KEYWORDS as GOOD_CALL_KEYWORDS,
    MISSED_OPPORTUNITY_KEYWORDS as MISSED_OPPORTUNITY_KEYWORDS,
    BULLET_DODGED_KEYWORDS as BULLET_DODGED_KEYWORDS,
    GENERIC_SUGGESTION_SOURCES as GENERIC_SUGGESTION_SOURCES,
    _STRATEGY_MEMOS_HAS_CONTENT_CACHE as _STRATEGY_MEMOS_HAS_CONTENT_CACHE,
    _PROCESS_NON_VALUE_BUCKETS as _PROCESS_NON_VALUE_BUCKETS,
)
from src.services._decision_scorer.scope import (
    _process_verification_flag_enabled as _process_verification_flag_enabled,
    build_trade_display_scope_sql as build_trade_display_scope_sql,
    build_ai_attribution_scope_sql as build_ai_attribution_scope_sql,
    _insights_has_title_column as _insights_has_title_column,
    _table_has_column as _table_has_column,
    _strategy_memos_has_content_col as _strategy_memos_has_content_col,
)
from src.services._decision_scorer.verdict import (
    derive_verdict_suggestion as derive_verdict_suggestion,
    _count_keyword_hits as _count_keyword_hits,
    classify_verdict_from_text as classify_verdict_from_text,
)
from src.services._decision_scorer.outcome import (
    compute_outcome_pct_from_text as compute_outcome_pct_from_text,
    _to_date as _to_date,
    _extract_market_code as _extract_market_code,
    _resolve_market_codes as _resolve_market_codes,
    _lookup_close_price as _lookup_close_price,
    compute_outcome_to_date as compute_outcome_to_date,
    compute_outcome_pct_from_prices as compute_outcome_pct_from_prices,
    _extract_trade_ticker as _extract_trade_ticker,
)
from src.services._decision_scorer.matching import match_trades_to_insights as match_trades_to_insights
from src.services._decision_scorer.scoring import (
    _log_verdict_audit as _log_verdict_audit,
    score_single_trade as score_single_trade,
    score_all_trades as score_all_trades,
)
from src.services._decision_scorer.aggregates import (
    compute_adoption_funnel as compute_adoption_funnel,
    compute_leaderboard as compute_leaderboard,
)
