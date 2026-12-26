"""``ContextBuilder``: connection, language and currency state over the tier mixins."""

from __future__ import annotations

from typing import Any, Optional

from src.services.ai_advisor._context_builder import facade
from src.services.ai_advisor._context_builder.identity import IdentityContextMixin
from src.services.ai_advisor._context_builder.labels import _DEFAULT_CONTEXT_LANGUAGE
from src.services.ai_advisor._context_builder.market import MarketContextMixin
from src.services.ai_advisor._context_builder.portfolio import PortfolioContextMixin
from src.services.ai_advisor._context_builder.strategy import StrategyContextMixin
from src.services.ai_advisor._context_builder.transactions import TransactionsContextMixin
from src.services.ai_advisor.context_money import Money


class ContextBuilder(
    IdentityContextMixin,
    PortfolioContextMixin,
    MarketContextMixin,
    StrategyContextMixin,
    TransactionsContextMixin,
):
    """Assembles context for LLM prompts from DuckDB."""

    # Class-level fallback so instances built via `ContextBuilder.__new__`
    # (bypassing `__init__` — several existing tests do this to avoid a real
    # DB connection) still have a valid `self._language`, defaulting to the
    # pre-existing Chinese scaffolding.
    _language: str = _DEFAULT_CONTEXT_LANGUAGE
    _ctx = None  # a ReportingContext after use_currency(); None = CNY, every call as before (T10.1)

    @property
    def _money(self) -> Money:
        f = facade()
        return f.Money(self._ctx, self._language)

    def __init__(self, language: Optional[str] = None):
        """``language`` selects the rendered block headers/labels.

        None (or an unsupported code) keeps the pre-existing Chinese
        scaffolding — see ``_resolve_context_language``. This is the fixed
        text around the data, never the data values themselves.
        """
        f = facade()
        # Read-only: every query here is a read. A read-write open collides with
        # concurrent read-only requests ("different configuration" 500s on the
        # context preview). Callers that write afterwards must close() first.
        self._db = f.connect_readonly_with_retry()
        self._aia: dict = {}
        self._language = f._resolve_context_language(language)

    def close(self) -> None:
        """Release the DB connection. Call before any write in the same process."""
        db = getattr(self, "_db", None)
        if db is not None and hasattr(db, "close"):
            try:
                db.close()
            except Exception:  # noqa: BLE001 — closing is best-effort
                pass

    def build_rule_exceptions_context(self) -> str:
        """Build deterministic Phase 1-2 rule-exception context block (Brief Rule-Exception Inspector)."""
        from src.services.ai_advisor.rule_exceptions_context import (  # noqa: PLC0415
            build_rule_exceptions_context as _build_rule_exc,
        )
        return _build_rule_exc(self._db, language=self._language, ctx=self._ctx)

    # ------------------------------------------------------------------
    # Token estimation
    # ------------------------------------------------------------------

    def estimate_tokens(self, config: dict) -> dict:
        """Estimate token counts for a given context configuration.

        config example:
        {
            "identity":     {"enabled": True, "detail": "summary"},
            "portfolio":    {"enabled": True, "detail": "detailed"},
            "market":       {"enabled": False, "detail": "summary"},
            "strategy":     {"enabled": True, "detail": "summary"},
            "transactions": {"enabled": True, "detail": "14d"},
            "timeframe":    "14d",  # optional top-level shorthand
        }

        Returns dict with per-tier estimates plus "total".
        """
        f = facade()
        result: dict[str, Any] = {}
        total = 0

        tiers = ["identity", "portfolio", "market", "strategy", "transactions", "technical"]
        for tier in tiers:
            tier_cfg = config.get(tier, {})
            enabled = tier_cfg.get("enabled", False)
            detail = tier_cfg.get("detail", "summary")

            tier_estimates = f._TOKEN_ESTIMATES.get(tier, {})
            if tier == "transactions":
                timeframe = tier_cfg.get("timeframe", config.get("timeframe", "14d"))
                estimated = tier_estimates.get(timeframe, {}).get(detail, 0)
            elif tier == "strategy":
                timeframe = tier_cfg.get("timeframe", "30d")
                estimated = tier_estimates.get(timeframe, 0)
            else:
                estimated = tier_estimates.get(detail, 0)

            result[tier] = {
                "enabled": enabled,
                "detail": detail,
                "estimated_tokens": estimated if enabled else 0,
            }
            if enabled:
                total += estimated

        result["total"] = total
        return result
