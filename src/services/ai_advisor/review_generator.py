"""ReviewGenerator: two-phase guided review (questions → answers → summary).

This module is a thin façade: the code lives in ``src/services/ai_advisor/_review_generator/``.
Submodules look dependencies and helpers up on this module at call time, so
importing or patching ``src.services.ai_advisor.review_generator.<name>`` works as before.
"""
from __future__ import annotations

import logging
from datetime import date as date_type  # noqa: F401 — re-export
from datetime import datetime as datetime

import duckdb as duckdb

from src.database.connector import (
    connect_read_connection as connect_read_connection,
    connect_readonly_with_retry as connect_readonly_with_retry,
    resolve_db_path as resolve_db_path,
)
from src.services.ai_advisor.context_builder import (
    ContextBuilder as ContextBuilder,
    build_cross_check_context as build_cross_check_context,
    format_review_memos as format_review_memos,
    format_review_trades as format_review_trades,
    render_context as render_context,
    review_trade_ids as review_trade_ids,
    use_currency as use_currency,
    use_language as use_language,
)
from src.services.ai_advisor.context_money import (
    Money as Money,
    context_on as context_on,
    written_fields as written_fields,
    written_keys as written_keys,
    written_keys_for_db as written_keys_for_db,
)
from src.services.ai_advisor.insight_manager import (
    bridge_ai_insights_to_decision_hub as bridge_ai_insights_to_decision_hub,
)
from src.services.ai_advisor.insight_reinforcement import (
    format_insight_library as format_insight_library,
    insight_items as insight_items,
    reinforce as reinforce,
    resolve_assets as resolve_assets,
    split_insight_items as split_insight_items,
    title_and_body as title_and_body,
)
from src.services.ai_advisor.language_resolver import resolve_language_code as resolve_language_code
from src.services.ai_advisor.prompts import (
    CROSS_CHECK_AUDIT_PROMPT as CROSS_CHECK_AUDIT_PROMPT,
    MEMO_UPDATE_PROPOSAL_PROMPT as MEMO_UPDATE_PROPOSAL_PROMPT,
    REVIEW_SECTION_IDS as REVIEW_SECTION_IDS,
    get_review_questions_system_prompt as get_review_questions_system_prompt,
    get_review_system_prompt as get_review_system_prompt,
    section_placeholder as section_placeholder,
)
from src.services.ai_advisor.review_mistakes import normalize_review_mistakes as normalize_review_mistakes
from src.services.ai_advisor.run_meta import (
    extract_run_meta as extract_run_meta,
    run_meta_db_values as run_meta_db_values,
)
from src.services.ai_advisor.section_ids import (
    DEFAULT_LANGUAGE as DEFAULT_LANGUAGE,
    normalize_section_keys as normalize_section_keys,
    section_label as section_label,
)
from src.services.llm_client import LLMAllModelsFailedError as LLMAllModelsFailedError, LLMClient as LLMClient

REVIEW_SECTION_KEYS = REVIEW_SECTION_IDS  # backwards-compatible alias

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Re-exported from the domain submodules
# ---------------------------------------------------------------------------
from src.services.ai_advisor._review_generator.models import Question as Question, ReviewResult as ReviewResult
from src.services.ai_advisor._review_generator.scaffold import (
    _FALLBACK_QUESTIONS_BY_LANG as _FALLBACK_QUESTIONS_BY_LANG,
    _NO_TRADES_QUESTIONS_BY_LANG as _NO_TRADES_QUESTIONS_BY_LANG,
    _FALLBACK_QUESTIONS as _FALLBACK_QUESTIONS,
    _QUESTION_SCAFFOLD as _QUESTION_SCAFFOLD,
    _REVIEW_SCAFFOLD as _REVIEW_SCAFFOLD,
    _resolve_generation_language as _resolve_generation_language,
)
from src.services.ai_advisor._review_generator.generator import ReviewGenerator as ReviewGenerator
from src.services.ai_advisor._review_generator.rendering import (
    _normalize_review_payload as _normalize_review_payload,
    _render_north_star_markdown as _render_north_star_markdown,
    _REVIEW_MARKDOWN_LABELS as _REVIEW_MARKDOWN_LABELS,
    _build_content_markdown as _build_content_markdown,
)
from src.services.ai_advisor._review_generator.prompt import (
    build_review_prompt_text as build_review_prompt_text,
    load_insight_library_text as load_insight_library_text,
    review_context_config as review_context_config,
)
from src.services.ai_advisor._review_generator.period_data import (
    _load_trades_text as _load_trades_text,
    _load_memos_text as _load_memos_text,
    _load_review_trade_ids as _load_review_trade_ids,
)
from src.services.ai_advisor._review_generator.storage import (
    _save_to_db as _save_to_db,
    _save_cross_check_to_db as _save_cross_check_to_db,
)
from src.services.ai_advisor._review_generator.cross_check import (
    _extract_lessons_to_insights as _extract_lessons_to_insights,
    generate_cross_check_audit as generate_cross_check_audit,
)
from src.services.ai_advisor._review_generator.memo_updates import propose_memo_updates as propose_memo_updates
