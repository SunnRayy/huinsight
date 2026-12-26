"""Thin HTTP router for LLM model chain health check (Phase 3B P4).

Mounted separately from ``src/api/routes/settings.py`` so ``settings.py`` stays
untouched (preserving ``scripts/.baseline-llmclient.txt`` line pins).
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter
from pydantic import BaseModel

from src.api.routes._errors import api_error_response
from src.database.connector import resolve_db_path
from src.services.llm_health import check_llm_chain_health
from src.storage.gcs_flush import mark_dirty

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/settings", tags=["settings"])


class LLMHealthCheckRequest(BaseModel):
    live_probe: bool = True


@router.get("/llm/health-check")
async def get_llm_health_check():
    """Static readiness check of configured Primary -> Fallbacks chain + recent runs."""
    try:
        db_path = resolve_db_path()
        return await asyncio.to_thread(check_llm_chain_health, False, db_path)
    except Exception as exc:
        logger.exception("GET /settings/llm/health-check failed")
        return api_error_response(exc, context="llm_health_check")


@router.post("/llm/health-check")
async def post_llm_health_check(body: LLMHealthCheckRequest = LLMHealthCheckRequest()):
    """Run live connectivity probes across ready models in active chain (no Depends(get_db) held)."""
    try:
        db_path = resolve_db_path()
        result = await asyncio.to_thread(check_llm_chain_health, body.live_probe, db_path)
        if body.live_probe and any(
            step.get("probe_status") in ("ok", "error") for step in result.get("chain", [])
        ):
            mark_dirty()
        return result
    except Exception as exc:
        logger.exception("POST /settings/llm/health-check failed")
        return api_error_response(exc, context="llm_health_check")
