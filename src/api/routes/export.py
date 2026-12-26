"""Export routes: parameterized AI Context (Scenario Packs 2.0) and pack catalog."""
from __future__ import annotations

import io
import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, StreamingResponse

from src.api.dependencies import get_db
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector, is_transient_conflict
from src.services import scenario_packs
from src.services.ai_advisor.language_resolver import resolve_language_code
from src.services.context_generator import MarkdownContextGenerator
from src.services.light_ledger.clock import app_today
from src.services.money.reporting import (
    ENVELOPE_PAIR,
    ReportingCurrencyError,
    build_context,
    resolve_choice,
)
from src.services.scenario_packs import (
    PACK_IDS,
    ScenarioPackError,
    ScenarioPackNotFoundError,
)
from src.services.settings_manager import load_settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/export", tags=["export"])


def _err(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": {"code": code, "message": message}})


@router.get("/scenario-packs")
async def get_scenario_packs(db: DatabaseConnector = Depends(get_db)):
    """List available scenario packs and candidate held/watched assets (non-money)."""
    try:
        return scenario_packs.list_scenario_packs(db)
    except Exception as exc:
        logger.exception("export_scenario_packs failed")
        return api_error_response(
            exc,
            context="export_scenario_packs",
            status_code=503 if is_transient_conflict(exc) else 0,
        )


@router.get("/ai-context")
async def download_ai_context(
    pack: str = Query("full"),
    asset_id: Optional[str] = Query(None),
    language: Optional[str] = Query(None),
    currency: Optional[str] = Query(None),
    db: DatabaseConnector = Depends(get_db),
):
    """Generate and download AI context Markdown in the served currency and scenario pack.

    ``pack == "full"`` short-circuits before language resolution to keep legacy
    ``MarkdownContextGenerator``, unit mocks, and CNY/USD goldens 100% untouched.
    """
    if pack not in PACK_IDS:
        return _err(422, "ERR_EXPORT_PACK_INVALID", "Unsupported scenario pack")
    if pack == "single_asset_decision" and not (asset_id or "").strip():
        return _err(422, "ERR_EXPORT_ASSET_REQUIRED", "asset_id is required for single_asset_decision pack")

    try:
        if pack == "full":
            ctx = build_context(db, resolve_choice(db, currency), usd_ready=True)
            ctx.today_rate(ENVELOPE_PAIR)
            content = MarkdownContextGenerator(db, ctx=ctx).generate()
            filename = f"Personal_Investment_Analysis_Context_{datetime.now().strftime('%Y%m%d')}.md"
            return StreamingResponse(
                io.BytesIO(content.encode("utf-8")),
                media_type="text/markdown",
                headers={
                    "Content-Disposition": f"attachment; filename={filename}",
                    "X-Scenario-Pack": "full",
                    "X-Content-Language": "en",
                    **ctx.headers(),
                },
            )

        on = app_today()
        ctx = build_context(db, resolve_choice(db, currency), usd_ready=True, today=on)
        ctx.today_rate(ENVELOPE_PAIR)
        lang = resolve_language_code(db, language)
        settings = load_settings()
        result = scenario_packs.generate_scenario_pack(
            db,
            pack=pack,
            asset_id=asset_id,
            language=lang,
            ctx=ctx,
            today=on,
            settings=settings,
        )
        return StreamingResponse(
            io.BytesIO(result.markdown.encode("utf-8")),
            media_type="text/markdown",
            headers={
                "Content-Disposition": f"attachment; filename={result.filename}",
                "X-Scenario-Pack": result.pack,
                "X-Content-Language": result.language,
                **ctx.headers(),
            },
        )
    except ReportingCurrencyError:
        raise
    except ScenarioPackNotFoundError as exc:
        return _err(404, exc.code, str(exc))
    except ScenarioPackError as exc:
        return _err(422, exc.code, str(exc))
    except Exception as exc:
        logger.exception("export_ai_context failed")
        return api_error_response(
            exc,
            context="export_ai_context",
            status_code=503 if is_transient_conflict(exc) else 0,
        )
