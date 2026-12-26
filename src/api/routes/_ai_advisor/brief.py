"""Daily brief generation, latest, history, and detail endpoints."""

from __future__ import annotations

import dataclasses
import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query

from src.services.money.reporting import ReportingCurrencyError

from .helpers import _facade
from .schemas import BriefGenerateRequest

router = APIRouter()

_V237_COLS = ", primary_model, fallback_used, attempted_models_json, context_sections_json, duration_ms"


def _brief_row_to_response(row: tuple, has_v237: bool) -> Dict[str, Any]:
    f = _facade()
    (
        id_, report_type, title, model_used, content_json_str, content_markdown,
        context_cfg_str, created_at, prompt_text, raw_response_text,
    ) = row[:10]
    v237 = row[10:] if has_v237 else (None, None, None, None, None)
    return {
        "id": id_,
        "report_type": report_type,
        "title": title,
        "model_used": model_used,
        # Read-time adapter — rows written before Program BIL hold Chinese
        # section keys and Chinese enum values. Nothing is rewritten; they
        # are mapped to stable IDs on the way out. See section_ids.py.
        "content_json": f.adapt_stored_content_json(json.loads(content_json_str))
        if content_json_str
        else None,
        "content_markdown": content_markdown,
        "context_config": json.loads(context_cfg_str) if context_cfg_str else None,
        "created_at": str(created_at),
        "prompt_text": prompt_text,
        "raw_response_text": raw_response_text,
        "run_meta": f.run_meta_from_row(
            model_used=model_used,
            primary_model=v237[0],
            fallback_used=v237[1],
            attempted_models_json=v237[2],
            context_sections_json=v237[3],
            duration_ms=v237[4],
        ),
        **f.written_fields(f._json_or_none(context_cfg_str)),
    }


@router.post("/brief/generate")
def generate_brief(request: BriefGenerateRequest, currency: Optional[str] = Query(default=None)):
    """Generate a new daily brief using the given context configuration."""
    f = _facade()
    if (not_configured := f._llm_not_configured_response()) is not None:
        return not_configured
    try:
        from src.services.ai_advisor.brief_generator import BriefGenerator

        result = BriefGenerator().generate(
            context_config=request.context_config,
            db_path=f._get_db_path(),
            reviewed_context_text=request.reviewed_context_text,
            language=f._resolved_request_language(request.language),
            currency=currency,
        )
        f.mark_dirty()
        return {**dataclasses.asdict(result), **f.written_fields(result.context_config)}
    except ReportingCurrencyError:
        raise
    except Exception as e:
        f.logger.exception("brief/generate failed")
        return f._ai_advisor_error_response(e)


@router.get("/brief/latest")
async def get_latest_brief():
    """Return the most recent brief, or null if none exists."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            has_v237 = f._table_has_column(conn, "ai_reports", "primary_model")
            v237_cols = _V237_COLS if has_v237 else ""
            row = conn.execute(
                f"""
                SELECT id, report_type, title, model_used, content_json, content_markdown,
                       context_config_json, created_at, prompt_text, raw_response_text{v237_cols}
                FROM ai_reports
                WHERE report_type = 'brief'
                ORDER BY created_at DESC
                LIMIT 1
                """
            ).fetchone()
        finally:
            conn.close()

        if row is None:
            return None
        return _brief_row_to_response(row, has_v237)
    except Exception as e:
        f.logger.exception("brief/latest failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/brief/history")
async def get_brief_history(limit: int = 20):
    """Return brief history metadata (no content_json)."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            has_v237 = f._table_has_column(conn, "ai_reports", "primary_model")
            v237_cols = ", primary_model, fallback_used, duration_ms" if has_v237 else ""
            rows = conn.execute(
                f"""
                SELECT id, title, model_used, created_at, context_config_json{v237_cols}
                FROM ai_reports
                WHERE report_type = 'brief'
                ORDER BY created_at DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
        finally:
            conn.close()

        return [
            {
                "id": r[0],
                "title": r[1],
                "model_used": r[2],
                "created_at": str(r[3]),
                "primary_model": r[5] if has_v237 else None,
                "fallback_used": (bool(r[6]) if r[6] is not None else None) if has_v237 else None,
                "duration_ms": (int(r[7]) if r[7] is not None else None) if has_v237 else None,
                **f.written_fields(f._json_or_none(r[4])),
            }
            for r in rows
        ]
    except Exception as e:
        f.logger.exception("brief/history failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/brief/{brief_id}")
async def get_brief(brief_id: int):
    """Return a specific brief by ID."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            has_v237 = f._table_has_column(conn, "ai_reports", "primary_model")
            v237_cols = _V237_COLS if has_v237 else ""
            row = conn.execute(
                f"""
                SELECT id, report_type, title, model_used, content_json, content_markdown,
                       context_config_json, created_at, prompt_text, raw_response_text{v237_cols}
                FROM ai_reports
                WHERE id = ? AND report_type = 'brief'
                """,
                [brief_id],
            ).fetchone()
        finally:
            conn.close()

        if row is None:
            raise HTTPException(status_code=404, detail=f"Brief {brief_id} not found")
        return _brief_row_to_response(row, has_v237)
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("brief/%d failed", brief_id)
        raise HTTPException(status_code=500, detail=str(e))
