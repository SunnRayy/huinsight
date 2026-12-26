"""LLM settings, availability status, and context preview/render endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from src.services.money.reporting import ReportingCurrencyError

from .helpers import _facade
from .schemas import ContextRenderRequest, LLMConfig

router = APIRouter()


@router.get("/settings/llm", response_model=LLMConfig)
async def get_llm_settings():
    """Return current LLM configuration from settings.yaml."""
    f = _facade()
    settings = f._load_settings()
    llm = settings.get("llm", {})
    if not llm:
        raise HTTPException(status_code=404, detail="llm section not found in settings.yaml")
    return LLMConfig(
        primary_model=llm.get("primary_model", ""),
        fallback_models=llm.get("fallback_models", []),
        temperature=float(llm.get("temperature", 0.7)),
        max_output_tokens=int(llm.get("max_output_tokens", 4096)),
    )


@router.get("/llm-status")
async def get_llm_status():
    """Whether any LLM provider key is configured — lets the UI disable Generate
    buttons up front instead of failing after a click. Reports presence only;
    never key values."""
    return {"configured": _facade().llm_keys_configured()}


@router.get("/context/preview")
async def get_context_preview(
    tiers: Optional[str] = Query(default=None),
    detail_identity: Optional[str] = Query(default="summary"),
    detail_portfolio: Optional[str] = Query(default="summary"),
    detail_market: Optional[str] = Query(default="summary"),
    detail_strategy: Optional[str] = Query(default="summary"),
    detail_transactions: Optional[str] = Query(default=None),
    timeframe: Optional[str] = Query(default="14d"),
    currency: Optional[str] = Query(default=None),
):
    """Return token estimates for each context tier given the requested detail levels."""
    f = _facade()
    try:
        from src.services.ai_advisor.context_builder import ContextBuilder, use_currency

        cb = ContextBuilder()
        enabled_set = set(tiers.split(",")) if tiers else None
        transactions_detail = detail_transactions if detail_transactions is not None else "summary"
        config = {
            "identity":     {"enabled": enabled_set is None or "identity" in enabled_set, "detail": detail_identity},
            "portfolio":    {"enabled": enabled_set is None or "portfolio" in enabled_set, "detail": detail_portfolio},
            "market":       {"enabled": enabled_set is None or "market" in enabled_set, "detail": detail_market},
            "strategy":     {"enabled": enabled_set is None or "strategy" in enabled_set, "detail": detail_strategy},
            "transactions": {"enabled": enabled_set is None or "transactions" in enabled_set, "detail": transactions_detail, "timeframe": timeframe},
        }
        try:
            use_currency(cb, currency)  # validates ?currency= (422); the estimate holds no amounts
            return cb.estimate_tokens(config)
        finally:
            cb.close()
    except ReportingCurrencyError:
        raise
    except Exception as e:
        f.logger.exception("context/preview failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/context/render")
async def render_context_preview(
    request: ContextRenderRequest,
    currency: Optional[str] = Query(default=None),
):
    """Render the exact context text that would be sent to the LLM, amounts in the served currency R
    (``?currency=``, text-outputs-currency.md T10); the body carries the reporting envelope."""
    f = _facade()
    try:
        from src.services.ai_advisor import context_builder as context_builder_module
        from src.services.ai_advisor.review_generator import (
            build_review_prompt_text,
            load_insight_library_text,
            review_context_config,
        )

        lang = f._resolved_request_language(request.language)
        is_review = request.report_type == "review"
        # Review sends period-scoped memos instead of the strategy tier (same as generate_review).
        if is_review:
            render_config = review_context_config(request.context_config)
        elif request.report_type == "brief":
            render_config = dict(request.context_config)
            render_config.setdefault("include_rule_exceptions", True)
        else:
            render_config = request.context_config
        cb = context_builder_module.ContextBuilder()
        try:
            context_builder_module.use_language(cb, lang)
            context_builder_module.use_currency(cb, currency)
            context_text = context_builder_module.render_context(cb, render_config, language=lang)
            trades_text = None
            memos_text = None
            if is_review and request.period_start and request.period_end:
                trades_text = cb.build_review_trade_summary(
                    request.period_start,
                    request.period_end,
                )
                memos_text = cb.build_review_memo_context(
                    request.period_start,
                    request.period_end,
                )
            token_estimate = cb.estimate_tokens(
                f._normalize_render_estimate_config(request.context_config)
            )
        finally:
            cb.close()
        if is_review:
            context_text = build_review_prompt_text(
                context_section=context_text,
                period_start=request.period_start or "",
                period_end=request.period_end or "",
                questions_answers=request.questions_answers,
                trades_text=trades_text,
                language=lang,
                memos_text=memos_text,
                insights_text=load_insight_library_text(f._get_db_path(), lang),
            )
        return f.with_envelope({
            "report_type": request.report_type,
            "context_text": context_text,
            "token_estimate": token_estimate,
            "warnings": [],
        }, cb._ctx)
    except ReportingCurrencyError:
        raise
    except Exception as e:
        f.logger.exception("context/render failed")
        raise HTTPException(status_code=500, detail=str(e))
