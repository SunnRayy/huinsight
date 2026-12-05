"""LLM usage aggregation — extracted so tests can import without the full
settings router (which requires python-multipart for file upload routes)."""

from __future__ import annotations

from src.database.connector import connect_read_connection
import logging
import os

from pydantic import BaseModel
from typing import List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class LLMUsageRow(BaseModel):
    model_used: str
    calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    # None when every call's cost is unknown (never 0 for "unknown")
    cost_usd: Optional[float] = None
    unknown_cost_calls: int = 0
    success_calls: int
    failure_calls: int
    last_used: Optional[str] = None


class LLMUsageResponse(BaseModel):
    models: List[LLMUsageRow]
    total_calls: int
    total_tokens: int
    total_cost_usd: float  # sum of KNOWN costs only
    total_unknown_cost_calls: int = 0


# ---------------------------------------------------------------------------
# Core aggregation (importable by tests directly)
# ---------------------------------------------------------------------------


def _db_path() -> str:
    """DB path: UIS_DB_PATH env var → settings-relative fallback.

    Mirrors _history_db_path() in settings.py without importing that module.
    """
    env_override = os.environ.get("UIS_DB_PATH")
    if env_override:
        return env_override
    # Lazy import to avoid circular deps at module load time
    from src.services import settings_manager  # noqa: PLC0415
    return str(settings_manager.SETTINGS_PATH.parent.parent / "data" / "unified.duckdb")


def aggregate_llm_usage() -> LLMUsageResponse:
    """Aggregate llm_usage by model. Empty/missing table → valid empty response.

    On a real DB/query exception this propagates the exception to the caller,
    who is responsible for mapping it to an API error via api_error_response.
    """
    with connect_read_connection(_db_path()) as conn:
        exists = conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_name='llm_usage'"
        ).fetchone()
        if not exists:
            return LLMUsageResponse(models=[], total_calls=0, total_tokens=0, total_cost_usd=0.0)

        rows = conn.execute(
            """
            SELECT
                model_used,
                COUNT(*)                                                  AS calls,
                COALESCE(SUM(prompt_tokens), 0)                           AS prompt_tokens,
                COALESCE(SUM(completion_tokens), 0)                       AS completion_tokens,
                COALESCE(SUM(total_tokens), 0)                            AS total_tokens,
                -- Unknown cost = NULL, or a historic 0 with tokens > 0: older code
                -- stored 0 when the price was unknown, and every provider in use is
                -- paid, so a call with tokens and cost 0 was never really free.
                -- A 0 with zero tokens (failed call) is a genuine 0.
                SUM(CASE WHEN cost_estimate_usd IS NULL
                           OR (cost_estimate_usd = 0 AND COALESCE(total_tokens, 0) > 0)
                         THEN NULL ELSE cost_estimate_usd END)            AS cost_usd,
                COALESCE(SUM(CASE WHEN cost_estimate_usd IS NULL
                           OR (cost_estimate_usd = 0 AND COALESCE(total_tokens, 0) > 0)
                         THEN 1 ELSE 0 END), 0)                           AS unknown_calls,
                COALESCE(SUM(CASE WHEN success THEN 1 ELSE 0 END), 0)     AS success_calls,
                MAX(created_at)                                            AS last_used
            FROM llm_usage
            GROUP BY model_used
            ORDER BY COUNT(*) DESC
            """
        ).fetchall()

    model_rows = [
        LLMUsageRow(
            model_used=r[0],
            calls=int(r[1]),
            prompt_tokens=int(r[2]),
            completion_tokens=int(r[3]),
            total_tokens=int(r[4]),
            cost_usd=float(r[5]) if r[5] is not None and int(r[6]) < int(r[1]) else None,
            unknown_cost_calls=int(r[6]),
            success_calls=int(r[7]),
            failure_calls=int(r[1]) - int(r[7]),
            last_used=r[8].isoformat() if r[8] is not None else None,
        )
        for r in rows
    ]

    return LLMUsageResponse(
        models=model_rows,
        total_calls=sum(m.calls for m in model_rows),
        total_tokens=sum(m.total_tokens for m in model_rows),
        total_cost_usd=sum(m.cost_usd or 0.0 for m in model_rows),
        total_unknown_cost_calls=sum(m.unknown_cost_calls for m in model_rows),
    )
