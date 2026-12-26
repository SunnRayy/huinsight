"""Renders the full prompt context text from a context config."""

from __future__ import annotations

from typing import Optional

from src.services.ai_advisor._context_builder import facade
from src.services.ai_advisor._context_builder.builder import ContextBuilder


def render_context(
    context_builder: ContextBuilder,
    context_config: dict,
    language: Optional[str] = None,
) -> str:
    """Render full prompt context text from a context config.

    ``language`` only selects the top-level "no data" fallback string below —
    the tier blocks themselves already carry whatever language the
    ``context_builder`` was constructed with (``ContextBuilder(language=...)``).
    Callers should pass the same resolved language to both so the fallback
    matches the rest of the rendered text.
    """
    f = facade()
    resolved_language = f._resolve_context_language(language)
    tiers_cfg: dict = context_config.get("tiers", {})
    include_non_rebalanceable = context_config.get("include_non_rebalanceable", True)
    context_blocks: list[str] = []

    if context_config.get("include_rule_exceptions", False):
        try:
            block = context_builder.build_rule_exceptions_context()
            if isinstance(block, str) and block:
                context_blocks.append(block)
        except Exception as e:
            f.logger.warning("Failed to build rule_exceptions context: %s", e)

    for tier_name, tier_cfg in tiers_cfg.items():
        if not tier_cfg.get("enabled", False):
            continue

        detail = tier_cfg.get("detail", "summary")
        try:
            if tier_name == "identity":
                block = context_builder.build_identity_context(detail=detail)
            elif tier_name == "portfolio":
                block = context_builder.build_portfolio_context(
                    detail=detail,
                    include_non_rebalanceable=include_non_rebalanceable,
                )
            elif tier_name == "market":
                block = context_builder.build_market_context(detail=detail)
            elif tier_name == "strategy":
                timeframe = tier_cfg.get("timeframe", "30d")
                block = context_builder.build_strategy_context(timeframe=timeframe)
            elif tier_name == "transactions":
                timeframe = tier_cfg.get("timeframe", "14d")
                block = context_builder.build_transactions_context(timeframe=timeframe, detail=detail)
            else:
                f.logger.debug("Unknown tier '%s', skipping", tier_name)
                continue
            if block:
                context_blocks.append(block)
        except Exception as e:
            f.logger.warning("Failed to build %s context: %s", tier_name, e)

    if context_config.get("include_realtime", False):
        try:
            realtime_block = context_builder.build_realtime_context()
            if realtime_block:
                context_blocks.append(realtime_block)
        except Exception as e:
            f.logger.warning("Failed to build realtime context: %s", e)

    if context_config.get("include_valuation_context", True):
        try:
            valuation_block = context_builder.build_valuation_context()
            if valuation_block:
                context_blocks.append(valuation_block)
        except Exception as e:
            f.logger.warning("Failed to build valuation context: %s", e)

    if context_config.get("include_technical_context", True):
        try:
            technical_block = context_builder.build_technical_context(detail="summary")
            if technical_block:
                context_blocks.append(technical_block)
        except Exception as e:
            f.logger.warning("Failed to build technical context: %s", e)

    if context_blocks:
        return "\n\n".join([f.amounts_line(context_builder, resolved_language), *context_blocks])
    return f._label("context_unavailable_fallback", resolved_language)
