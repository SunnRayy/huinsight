"""AI Advisor settings, context preview, brief, review, insights, and trade routes.

Thin façade mounting domain-cohesive sub-routers from ``src/api/routes/_ai_advisor/``
while preserving all module-level symbols, helpers, schemas, and monkeypatch targets
for backwards compatibility with callers and tests.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Optional

import duckdb
from fastapi import APIRouter

from src.api.routes._errors import api_error_response
from src.database.connector import connect_read_connection
from src.database.connector import resolve_db_path as _resolve_db_path
from src.services import settings_manager
from src.services.ai_advisor.context_money import written_fields
from src.services.ai_advisor.review_generator import generate_cross_check_audit, propose_memo_updates
from src.services.ai_advisor.run_meta import run_meta_from_row
from src.services.ai_advisor.section_ids import adapt_stored_content_json
from src.services.decision_definitions import (
    VERIFIABLE_STATUSES,
    trade_currency_sql,
    verdict_window_passed,
)
from src.services.decision_scorer import (
    VERDICT_BULLET_DODGED,
    VERDICT_GOOD_CALL,
    VERDICT_MISSED_OPPORTUNITY,
    VERDICT_NEUTRAL,
    VERDICT_REGRET,
    compute_outcome_pct_from_prices,
    compute_outcome_to_date,
    derive_verdict_suggestion,
    score_single_trade,
)
from src.services.llm_client import LLMAllModelsFailedError, llm_keys_configured
from src.services.money.reporting import ReportingCurrencyError, with_envelope
from src.services.process_scorer import set_process_checks
from src.services.verification_config import load_verification_config
from src.storage.gcs_flush import mark_dirty

_VALID_VERDICTS = frozenset(
    [VERDICT_GOOD_CALL, VERDICT_REGRET, VERDICT_BULLET_DODGED, VERDICT_MISSED_OPPORTUNITY, VERDICT_NEUTRAL]
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai-advisor", tags=["ai-advisor"])

# Lazily initialized inside run_analysis to avoid binding to a stale event loop
# on Python 3.9 when the module is imported before uvicorn starts its loop.
_analyze_semaphore: Optional[asyncio.Semaphore] = None

_load_settings = settings_manager.load_settings

LLM_NOT_CONFIGURED_CODE = "llm_not_configured"
_LLM_NOT_CONFIGURED_MESSAGE = (
    "No LLM API key is configured. Set GEMINI_API_KEY, DEEPSEEK_API_KEY or "
    "ANTHROPIC_API_KEY for the backend process to enable AI generation."
)

_DB_PATH = Path(_resolve_db_path("data/unified.duckdb"))

# ------------------------------------------------------------------
# Submodule re-exports and router assembly
# ------------------------------------------------------------------

from src.api.routes._ai_advisor.helpers import (
    _ai_advisor_error_response,
    _fetch_trade_row,
    _get_db_path,
    _json_or_none,
    _llm_not_configured_response,
    _normalize_render_estimate_config,
    _resolved_db_language,
    _resolved_request_language,
    _serialize_trade_row,
    _table_has_column,
)
from src.api.routes._ai_advisor.schemas import (
    AnalysisHistoryItem,
    AnalyzableAssetSearchResult,
    AnalyzeRequest,
    BriefGenerateRequest,
    CitationRequest,
    ContextRenderRequest,
    CreateTradeRequest,
    CrossCheckRequest,
    LLMConfig,
    ManualLinkRequest,
    MemoProposalRequest,
    MergeGroupRequest,
    ProcessChecksRequest,
    ReopenVerificationRequest,
    ReviewGenerateRequest,
    ReviewQuestionsRequest,
    RuleLayerRequest,
    UpdateReviewRequest,
    ValidatedCaseRequest,
    VerifyTradeRequest,
)
from src.api.routes._ai_advisor.analyze import (
    analyze_should_trigger,
    get_analysis_by_id,
    get_analysis_history,
    router as _analyze_router,
    run_analysis,
    search_analyzable_assets,
)
from src.api.routes._ai_advisor.behavioral import (
    compute_behavioral_metrics,
    confirm_position_delta,
    get_latest_behavioral_metrics,
    get_position_deltas,
    router as _behavioral_router,
)
from src.api.routes._ai_advisor.brief import (
    generate_brief,
    get_brief,
    get_brief_history,
    get_latest_brief,
    router as _brief_router,
)
from src.api.routes._ai_advisor.context import (
    get_context_preview,
    get_llm_settings,
    get_llm_status,
    render_context_preview,
    router as _context_router,
)
from src.api.routes._ai_advisor.insights import (
    _insight_promote_eligibility,
    _insight_to_dict,
    deduplicate_insights,
    delete_link,
    get_insight_links,
    list_insights,
    merge_insight_group,
    merge_insights,
    post_manual_link,
    promote_insight,
    router as _insights_router,
    similar_insight_groups,
    update_insight,
)
from src.api.routes._ai_advisor.insights_governance import (
    _quarter_bounds,
    add_citation,
    add_validated_case,
    checklist_export,
    insights_governance_report,
    list_citations,
    router as _insights_governance_router,
    set_rule_layer,
)
from src.api.routes._ai_advisor.review import (
    delete_review,
    generate_review,
    generate_review_questions,
    get_latest_review,
    get_review,
    get_review_history,
    router as _review_router,
    update_review,
)
from src.api.routes._ai_advisor.strategy_audit import (
    get_verdict_mismatch_rate,
    post_cross_check_audit,
    post_memo_propose_updates,
    router as _strategy_audit_router,
)
from src.api.routes._ai_advisor.trades import (
    create_trade,
    delete_trade,
    list_trades,
    router as _trades_router,
    search_assets,
)
from src.api.routes._ai_advisor.trades_queue import (
    _PENDING_VERIFICATION_STATUS_MAP,
    list_pending_verification,
    router as _trades_queue_router,
)
from src.api.routes._ai_advisor.trades_verify import (
    reopen_verification,
    router as _trades_verify_router,
    update_process_checks,
    verify_trade,
)

for _sub_router in (
    _context_router,
    _analyze_router,
    _brief_router,
    _strategy_audit_router,
    _review_router,
    _behavioral_router,
    _insights_governance_router,
    _insights_router,
    _trades_queue_router,
    _trades_router,
    _trades_verify_router,
):
    router.include_router(_sub_router)

__all__ = [
    "router", "duckdb", "connect_read_connection", "mark_dirty", "llm_keys_configured",
    "LLMAllModelsFailedError", "LLM_NOT_CONFIGURED_CODE", "ReportingCurrencyError", "with_envelope",
    "api_error_response", "written_fields", "run_meta_from_row", "adapt_stored_content_json",
    "generate_cross_check_audit", "propose_memo_updates", "score_single_trade", "set_process_checks",
    "load_verification_config", "compute_outcome_pct_from_prices", "compute_outcome_to_date",
    "derive_verdict_suggestion", "verdict_window_passed", "trade_currency_sql", "VERIFIABLE_STATUSES",
    "VERDICT_GOOD_CALL", "VERDICT_REGRET", "VERDICT_BULLET_DODGED", "VERDICT_MISSED_OPPORTUNITY",
    "VERDICT_NEUTRAL", "_VALID_VERDICTS", "_DB_PATH", "_analyze_semaphore", "_load_settings",
    "_LLM_NOT_CONFIGURED_MESSAGE", "_PENDING_VERIFICATION_STATUS_MAP", "_resolve_db_path",
    "_get_db_path", "_json_or_none", "_table_has_column", "_resolved_request_language",
    "_resolved_db_language", "_llm_not_configured_response", "_ai_advisor_error_response",
    "_normalize_render_estimate_config", "_serialize_trade_row", "_fetch_trade_row",
    "_insight_promote_eligibility", "_insight_to_dict", "_quarter_bounds",
    "LLMConfig", "CreateTradeRequest", "BriefGenerateRequest", "AnalyzeRequest",
    "AnalysisHistoryItem", "AnalyzableAssetSearchResult", "ContextRenderRequest",
    "VerifyTradeRequest", "ReopenVerificationRequest", "ProcessChecksRequest",
    "ReviewQuestionsRequest", "ReviewGenerateRequest", "UpdateReviewRequest",
    "MergeGroupRequest", "ValidatedCaseRequest", "RuleLayerRequest", "CitationRequest",
    "CrossCheckRequest", "MemoProposalRequest", "ManualLinkRequest",
    "get_llm_settings", "get_llm_status", "get_context_preview", "render_context_preview",
    "run_analysis", "search_analyzable_assets", "analyze_should_trigger", "get_analysis_history",
    "get_analysis_by_id", "generate_brief", "get_latest_brief", "get_brief_history", "get_brief",
    "generate_review_questions", "generate_review", "get_latest_review", "get_review_history",
    "update_review", "delete_review", "get_review", "compute_behavioral_metrics",
    "get_latest_behavioral_metrics", "get_position_deltas", "confirm_position_delta",
    "list_insights", "deduplicate_insights", "similar_insight_groups", "update_insight",
    "promote_insight", "merge_insights", "merge_insight_group", "add_validated_case",
    "set_rule_layer", "add_citation", "list_citations", "insights_governance_report",
    "checklist_export", "search_assets", "create_trade", "list_trades", "delete_trade",
    "list_pending_verification", "verify_trade", "update_process_checks", "reopen_verification",
    "post_cross_check_audit", "get_verdict_mismatch_rate", "post_memo_propose_updates",
    "get_insight_links", "post_manual_link", "delete_link",
]
