"""Scenario Context Export 2.0 domain service (docs/api-specs/mcp-and-scenario-packs.md Section C).

Imports all pack submodules at module level so ``freeze_clock`` fixtures in API tests freeze
every submodule before the first request. Zero FastAPI imports; zero ``*_cny`` string literals.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional

from src.services.ai_advisor.language_resolver import canonical_language, resolve_language_code
from src.services.light_ledger.clock import app_today
from src.services.money.reporting import ENVELOPE_PAIR, ReportingContext, cny_context
from src.services.scenario_packs import (  # noqa: F401 — eager imports for freeze_clock
    _common,
    monthly_check_pack,
    quarterly_pack,
    risk_pack,
    single_asset_pack,
)
from src.services.scenario_packs._common import (
    PACK_DESCRIPTORS,
    PACK_IDS,
    SCENARIO_PACK_IDS,
    ScenarioPackError,
    ScenarioPackNotFoundError,
    ScenarioPackResult,
    list_candidate_assets,
    pack_filename,
    safe_asset_slug,
)


def list_scenario_packs(db: Any) -> Dict[str, Any]:
    """Return the 5-pack catalog and held-first candidate assets (ZERO money fields)."""
    return {
        "packs": [dict(p) for p in PACK_DESCRIPTORS],
        "candidate_assets": list_candidate_assets(db),
    }


def generate_scenario_pack(
    db: Any,
    *,
    pack: str,
    asset_id: Optional[str] = None,
    language: Optional[str] = None,
    ctx: Optional[ReportingContext] = None,
    today: Optional[date] = None,
    settings: Optional[Dict[str, Any]] = None,
) -> ScenarioPackResult:
    """Render one of the 4 Scenario Packs in the requested currency and language."""
    if pack not in SCENARIO_PACK_IDS:
        raise ScenarioPackError("ERR_EXPORT_PACK_INVALID", "Unsupported scenario pack")
    on = today if today is not None else app_today()
    rctx = ctx if isinstance(ctx, ReportingContext) else cny_context(db, today=on)
    rctx.today_rate(ENVELOPE_PAIR)
    lang = canonical_language(language) or resolve_language_code(db, language)
    clean_asset = (asset_id or "").strip() or None

    if pack == "monthly_check":
        md = monthly_check_pack.render_monthly_check_pack(db, language=lang, ctx=rctx, today=on, settings=settings)
    elif pack == "quarterly_north_star":
        md = quarterly_pack.render_quarterly_pack(db, language=lang, ctx=rctx, today=on)
    elif pack == "single_asset_decision":
        md = single_asset_pack.render_single_asset_pack(db, asset_id=clean_asset, language=lang, ctx=rctx, today=on)
    else:
        md = risk_pack.render_risk_pack(db, language=lang, ctx=rctx, today=on, settings=settings)

    return ScenarioPackResult(
        pack=pack,
        language=lang,
        as_of=on.isoformat(),
        filename=pack_filename(pack, on, clean_asset),
        markdown=md,
        asset_id=clean_asset if pack == "single_asset_decision" else None,
    )


__all__ = [
    "PACK_IDS",
    "SCENARIO_PACK_IDS",
    "ScenarioPackError",
    "ScenarioPackNotFoundError",
    "ScenarioPackResult",
    "generate_scenario_pack",
    "list_scenario_packs",
    "pack_filename",
    "safe_asset_slug",
]
