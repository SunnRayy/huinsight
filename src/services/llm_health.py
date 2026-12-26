"""Active LLM fallback-chain health check & recent run history (Phase 3B P4).

ZERO ``litellm`` imports (Rule 21 / verify.sh [f]): live probes delegate strictly
to ``LLMClient.probe_model(...)``. ZERO FastAPI imports.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from src.database.connector import connect_readonly_with_retry, resolve_db_path
from src.services.llm_client import LLMClient, _PROVIDER_API_KEY_VARS

logger = logging.getLogger(__name__)

DEFAULT_PRIMARY_MODEL = "gemini/gemini-2.5-flash"


def _load_settings_dict(settings_path: Optional[str] = None) -> Dict[str, Any]:
    from src.config import load_config  # noqa: PLC0415

    return (load_config(settings_path) if settings_path else load_config()) or {}


def _iso_utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _iso_ts(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc).isoformat()
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def _evaluate_step(
    *,
    index: int,
    role: str,
    model: str,
    channels: List[Mapping[str, Any]],
    llm_cfg: Mapping[str, Any],
) -> Dict[str, Any]:
    provider, sep, rest = model.partition("/")
    if not sep:
        provider, model_name = "", model
    else:
        model_name = rest

    if channels:
        matched = next(
            (ch for ch in channels if isinstance(ch, Mapping) and str(ch.get("provider") or "").lower() == provider.lower()),
            None,
        )
        channel_found = matched is not None
        channel_name = str(matched.get("name")) if matched and matched.get("name") else None
        channel_enabled = bool(matched.get("enabled", False)) if matched else False
        raw_models = (matched.get("models") or []) if matched else []
        model_listed = any(str(m) in (model_name, model) for m in raw_models) if matched else False
        api_key_env = (
            str(matched.get("api_key_env")).strip()
            if matched and matched.get("api_key_env")
            else _PROVIDER_API_KEY_VARS.get(provider.lower())
        )
        key_configured = bool(api_key_env and os.environ.get(api_key_env))
        if not channel_found:
            config_status = "unlisted_model"
        elif not channel_enabled:
            config_status = "channel_disabled"
        elif not model_listed:
            config_status = "unlisted_model"
        elif not key_configured:
            config_status = "missing_key"
        else:
            config_status = "ready"
    else:
        # Fresh-clone / settings.example.yaml fallback when llm.channels is absent.
        provider_block = llm_cfg.get(provider.lower()) if provider else None
        env_from_cfg = (
            str(provider_block.get("api_key_env")).strip()
            if isinstance(provider_block, Mapping) and provider_block.get("api_key_env")
            else None
        )
        api_key_env = env_from_cfg or _PROVIDER_API_KEY_VARS.get(provider.lower())
        channel_found = api_key_env is not None
        channel_name = provider.capitalize() if provider else None
        channel_enabled = True
        model_listed = True
        key_configured = bool(api_key_env and os.environ.get(api_key_env))
        config_status = "ready" if key_configured else "missing_key"

    return {
        "index": index,
        "role": role,
        "model": model,
        "provider": provider,
        "model_name": model_name,
        "channel_found": channel_found,
        "channel_name": channel_name,
        "channel_enabled": channel_enabled,
        "model_listed_on_channel": model_listed,
        "api_key_env": api_key_env,
        "key_configured": key_configured,
        "config_status": config_status,
        "probe_status": "not_run",
        "probe_latency_ms": None,
        "probe_error_type": None,
    }


def _load_recent_runs(db_path: str, limit: int = 5) -> List[Dict[str, Any]]:
    try:
        with connect_readonly_with_retry(db_path) as db:
            cols = {str(r[1]) for r in db.execute("PRAGMA table_info('llm_usage')").fetchall()}
            if not cols:
                return []
            if "primary_model" in cols:
                rows = db.execute(
                    "SELECT id, report_type, model_used, primary_model, fallback_used, "
                    "COALESCE(total_tokens, 0), duration_ms, success, created_at "
                    "FROM llm_usage "
                    "WHERE COALESCE(report_type, '') != 'health_check' "
                    "ORDER BY created_at DESC, id DESC LIMIT ?",
                    [limit],
                ).fetchall()
                return [
                    {
                        "id": int(r[0]),
                        "report_type": r[1],
                        "model_used": str(r[2]),
                        "primary_model": r[3],
                        "fallback_used": bool(r[4]) if r[4] is not None else None,
                        "total_tokens": int(r[5] or 0),
                        "duration_ms": int(r[6]) if r[6] is not None else None,
                        "success": bool(r[7]),
                        "created_at": _iso_ts(r[8]),
                    }
                    for r in rows
                ]
            rows = db.execute(
                "SELECT id, report_type, model_used, COALESCE(total_tokens, 0), success, created_at "
                "FROM llm_usage "
                "WHERE COALESCE(report_type, '') != 'health_check' "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                [limit],
            ).fetchall()
            return [
                {
                    "id": int(r[0]),
                    "report_type": r[1],
                    "model_used": str(r[2]),
                    "primary_model": None,
                    "fallback_used": None,
                    "total_tokens": int(r[3] or 0),
                    "duration_ms": None,
                    "success": bool(r[4]),
                    "created_at": _iso_ts(r[5]),
                }
                for r in rows
            ]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not load recent llm_usage runs: %s", exc)
        return []


def check_llm_chain_health(
    live_probe: bool = False,
    db_path: Optional[str] = None,
    settings: Optional[Mapping[str, Any]] = None,
    settings_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Evaluate configured Primary -> Fallbacks chain and optionally run live probes."""
    cfg = dict(settings) if settings is not None else _load_settings_dict(settings_path)
    llm_cfg = cfg.get("llm") if isinstance(cfg.get("llm"), Mapping) else {}
    primary = str(llm_cfg.get("primary_model") or DEFAULT_PRIMARY_MODEL).strip() or DEFAULT_PRIMARY_MODEL
    raw_fallbacks = llm_cfg.get("fallback_models") or []
    fallbacks = [str(m).strip() for m in raw_fallbacks if isinstance(m, str) and m.strip() and str(m).strip() != primary]
    ordered_models = [primary] + list(dict.fromkeys(fallbacks))
    channels = [c for c in (llm_cfg.get("channels") or []) if isinstance(c, Mapping)]

    resolved_db = str(db_path) if db_path is not None else resolve_db_path(
        (cfg.get("database") or {}).get("path", "data/unified.duckdb")
    )

    chain: List[Dict[str, Any]] = [
        _evaluate_step(
            index=idx,
            role="primary" if idx == 0 else "fallback",
            model=model,
            channels=channels,
            llm_cfg=llm_cfg,
        )
        for idx, model in enumerate(ordered_models)
    ]

    if live_probe:
        client = (
            LLMClient(settings_path=settings_path, db_path=resolved_db)
            if settings_path is not None
            else LLMClient(db_path=resolved_db)
        )
        for step in chain:
            if step["config_status"] != "ready":
                step["probe_status"] = "skipped"
                continue
            outcome = client.probe_model(step["model"])
            step["probe_status"] = "ok" if outcome.get("ok") else "error"
            step["probe_latency_ms"] = outcome.get("latency_ms")
            step["probe_error_type"] = outcome.get("error_type")

    ready_count = sum(1 for s in chain if s["config_status"] == "ready")
    warnings: List[str] = []
    if not live_probe:
        if ready_count == 0:
            overall_status = "unavailable"
            warnings.append("no_ready_models_in_chain")
        elif chain and chain[0]["config_status"] == "ready":
            overall_status = "healthy"
        else:
            overall_status = "degraded"
            warnings.append("primary_model_not_ready_fallback_available")
    else:
        ok_steps = [s for s in chain if s["probe_status"] == "ok"]
        if not ok_steps:
            overall_status = "unavailable"
            warnings.append("all_probed_models_failed")
        elif chain and chain[0]["probe_status"] == "ok":
            overall_status = "healthy"
        else:
            overall_status = "degraded"
            warnings.append("primary_model_probe_failed_fallback_available")

    recent_runs = _load_recent_runs(resolved_db, limit=5)

    return {
        "checked_at": _iso_utc_now(),
        "live_probe": bool(live_probe),
        "overall_status": overall_status,
        "ready_count": ready_count,
        "total_chain_count": len(chain),
        "primary_model": primary,
        "chain": chain,
        "recent_runs": recent_runs,
        "warnings": warnings,
    }
