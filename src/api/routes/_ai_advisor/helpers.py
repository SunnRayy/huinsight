"""Shared helpers and façade resolver for AI Advisor route submodules."""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Dict, Optional

import duckdb
from fastapi.responses import JSONResponse


def _facade():
    """Return the ``src.api.routes.ai_advisor`` façade module lazily.

    All patchable dependencies (``_DB_PATH``, ``duckdb``, ``mark_dirty``,
    ``llm_keys_configured``, ``score_single_trade``, ``generate_cross_check_audit``,
    ``propose_memo_updates``, ``adapt_stored_content_json``,
    ``load_verification_config``, etc.) are looked up through the façade so
    existing tests patching ``src.api.routes.ai_advisor.<symbol>`` work unchanged.
    """
    import src.api.routes.ai_advisor as _mod

    return _mod


def _resolved_request_language(request_language: Optional[str]) -> str:
    """Resolve the output language for a generation request.

    Resolved HERE rather than deeper down so the router owns the only place a
    request locale enters the pipeline, and so the resolved value is what the
    generator persists into `context_config_json`.
    """
    from src.services.ai_advisor.language_resolver import resolve_language  # noqa: PLC0415

    resolution = resolve_language(request_language=request_language)
    _facade().logger.info(
        "AI advisor output language: %s (source=%s%s)",
        resolution["language"],
        resolution["source"],
        f", reason={resolution['fallback_reason']}" if resolution["fallback_reason"] else "",
    )
    return resolution["language"]


def _resolved_db_language(conn) -> str:
    """Resolve the language using an already-open connection."""
    from src.services.ai_advisor.language_resolver import resolve_language  # noqa: PLC0415

    return resolve_language(conn)["language"]


def _llm_not_configured_response() -> Optional[JSONResponse]:
    """Rule 12 envelope for "no key configured", or None when a key is set.

    Checked before any context building or model call so a keyless install gets
    an explanation instead of a bare 503 after a pointless fallback walk.
    """
    f = _facade()
    if f.llm_keys_configured():
        return None
    return JSONResponse(
        status_code=503,
        content={"error": {"code": f.LLM_NOT_CONFIGURED_CODE, "message": f._LLM_NOT_CONFIGURED_MESSAGE}},
    )


def _ai_advisor_error_response(exc: Exception) -> JSONResponse:
    """Rule 12 envelope for a failed generation. Never echoes str(exc)."""
    f = _facade()
    if isinstance(exc, f.LLMAllModelsFailedError) and "output limit" in str(exc):
        # llm_truncation.LLMTruncatedError: fixed wording, no provider text echoed.
        return JSONResponse(
            status_code=503,
            content={"error": {
                "code": "llm_output_cut_off",
                "message": "The model ran out of output room before finishing, so nothing was saved. "
                           "Try again, or shorten the context.",
            }},
        )
    if isinstance(exc, f.LLMAllModelsFailedError):
        return JSONResponse(
            status_code=503,
            content={"error": {
                "code": "llm_unavailable",
                "message": "Every configured LLM model failed. Check the backend log and the provider status.",
            }},
        )
    return f.api_error_response(exc, context="ai_advisor")


def _normalize_render_estimate_config(context_config: Dict[str, Any]) -> Dict[str, Any]:
    tiers = context_config.get("tiers", {}) or {}
    estimate_config: Dict[str, Any] = {}
    for tier_name in ("identity", "portfolio", "market", "strategy", "transactions"):
        tier_cfg = dict(tiers.get(tier_name, {}))
        estimate_config[tier_name] = {
            "enabled": bool(tier_cfg.get("enabled", False)),
            "detail": tier_cfg.get("detail", "summary"),
        }
        if tier_name == "transactions":
            estimate_config[tier_name]["timeframe"] = tier_cfg.get("timeframe", "14d")
    if "timeframe" in context_config:
        estimate_config["timeframe"] = context_config["timeframe"]
    return estimate_config


def _get_db_path() -> str:
    f = _facade()
    runtime_path = os.getenv("UIS_DB_PATH") or str(f._DB_PATH)
    return f._resolve_db_path(runtime_path)


def _json_or_none(text):
    """A stored JSON column as an object; None when absent or not JSON (old rows, hand-edited rows)."""
    try:
        return json.loads(text) if text else None
    except (TypeError, ValueError):
        return None


def _table_has_column(conn: duckdb.DuckDBPyConnection, table_name: str, column_name: str) -> bool:
    try:
        columns = conn.execute(f"PRAGMA table_info('{table_name}')").fetchall()
    except Exception:
        return False
    return any(str(column[1]) == column_name for column in columns)


def _serialize_trade_row(row: tuple, col_names: list[str]) -> dict[str, Any]:
    """Convert a trade_logs row-tuple + column name list into a JSON-ready dict."""
    d: dict[str, Any] = {}
    for name, val in zip(col_names, row):
        if isinstance(val, datetime):
            d[name] = val.isoformat(timespec="microseconds")
        elif hasattr(val, "isoformat"):
            # date objects
            d[name] = val.isoformat()
        else:
            d[name] = val
    return d


def _fetch_trade_row(conn: duckdb.DuckDBPyConnection, trade_id: int) -> dict[str, Any] | None:
    """Return a single trade_logs row as a dict, or None if not found."""
    cols = [
        "id", "log_date", "asset_id", "asset_name", "action",
        "price", "quantity", "amount", "currency",
        "decision_reason", "suggestion_source",
        "verification_status", "verification_result", "verification_date",
        "verification_block_reason", "verdict", "outcome_pct", "updated_at",
    ]
    select_cols = ", ".join(cols)
    row = conn.execute(
        f"SELECT {select_cols} FROM trade_logs WHERE id = ?",
        [trade_id],
    ).fetchone()
    if row is None:
        return None
    return _serialize_trade_row(row, cols)
