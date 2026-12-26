"""Strict mock-safe AI run provenance helpers (Phase 3B P4, V237)."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional, Sequence

_TIER_ORDER = ("identity", "portfolio", "market", "strategy", "transactions")


def _opt_str(value: Any) -> Optional[str]:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _opt_bool(value: Any) -> Optional[bool]:
    return value if type(value) is bool else None


def _opt_int(value: Any) -> Optional[int]:
    return value if type(value) is int and value >= 0 else None


def _str_list(value: Any) -> List[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: List[str] = []
    for item in value:
        if isinstance(item, str) and item.strip() and item.strip() not in out:
            out.append(item.strip())
    return out


def _clean_usage(value: Any) -> Optional[Dict[str, int]]:
    if not isinstance(value, Mapping):
        return None
    keys = ("prompt_tokens", "completion_tokens", "total_tokens")
    if not any(k in value for k in keys):
        return None
    parsed: Dict[str, int] = {}
    for k in keys:
        raw = value.get(k, 0)
        if type(raw) is int and raw >= 0:
            parsed[k] = raw
        else:
            return None
    return parsed


def derive_context_sections(
    context_config: Optional[Mapping[str, Any]],
    *,
    reviewed_context_text: Optional[str] = None,
) -> List[str]:
    """Derive ordered context section IDs from ``context_config`` and owner-edit state."""
    sections: List[str] = []
    cfg = context_config if isinstance(context_config, Mapping) else {}
    if cfg.get("include_rule_exceptions") is True:
        sections.append("rule_exceptions")
    tiers = cfg.get("tiers") if isinstance(cfg.get("tiers"), Mapping) else {}
    for tier_name in _TIER_ORDER:
        tier_cfg = tiers.get(tier_name)
        if isinstance(tier_cfg, Mapping) and tier_cfg.get("enabled") is True:
            sections.append(tier_name)
    if cfg and cfg.get("include_valuation_context", True) is True:
        sections.append("valuation")
    if cfg and cfg.get("include_technical_context", True) is True:
        sections.append("technical")
    if cfg.get("include_realtime") is True:
        sections.append("realtime")
    if reviewed_context_text is not None:
        sections.append("owner_edited")
    return sections


def extract_run_meta(
    response: Any,
    *,
    context_config: Optional[Mapping[str, Any]] = None,
    reviewed_context_text: Optional[str] = None,
    context_sections: Optional[Sequence[str]] = None,
    chunk_count: Optional[int] = None,
    failed_chunks: Optional[int] = None,
) -> Dict[str, Any]:
    """Extract strict-typed ``AIRunMeta`` from an ``LLMResponse`` (safe with mocks/stubs)."""
    model_used = _opt_str(getattr(response, "model_used", None))
    primary_model = _opt_str(getattr(response, "primary_model", None))
    fallback_used = _opt_bool(getattr(response, "fallback_used", None))
    if fallback_used is None and model_used is not None and primary_model is not None:
        fallback_used = model_used != primary_model
    attempted_models = _str_list(getattr(response, "attempted_models", None))
    duration_ms = _opt_int(getattr(response, "duration_ms", None))
    usage = _clean_usage(getattr(response, "usage", None))

    sections = (
        _str_list(list(context_sections))
        if context_sections is not None
        else derive_context_sections(context_config, reviewed_context_text=reviewed_context_text)
    )
    meta: Dict[str, Any] = {
        "model_used": model_used,
        "primary_model": primary_model,
        "fallback_used": fallback_used,
        "attempted_models": attempted_models,
        "context_sections": sections,
        "duration_ms": duration_ms,
        "usage": usage,
    }
    if chunk_count is not None:
        meta["chunk_count"] = int(chunk_count)
    if failed_chunks is not None:
        meta["failed_chunks"] = int(failed_chunks)
    return meta


def merge_run_metas(
    metas: Sequence[Mapping[str, Any]],
    *,
    context_sections: Optional[Sequence[str]] = None,
    chunk_count: Optional[int] = None,
    failed_chunks: Optional[int] = None,
) -> Dict[str, Any]:
    """Aggregate run metadata across retry attempts or multi-chunk parses."""
    attempted: List[str] = []
    primary_model: Optional[str] = None
    model_used: Optional[str] = None
    fallback_vals: List[bool] = []
    durations: List[int] = []
    prompt_tot = completion_tot = total_tot = 0
    has_usage = False
    sections: List[str] = []

    for m in metas:
        pm = _opt_str(m.get("primary_model"))
        if pm and primary_model is None:
            primary_model = pm
        mu = _opt_str(m.get("model_used"))
        if mu:
            model_used = mu
        fb = _opt_bool(m.get("fallback_used"))
        if fb is not None:
            fallback_vals.append(fb)
        for model in _str_list(m.get("attempted_models")):
            if model not in attempted:
                attempted.append(model)
        dur = _opt_int(m.get("duration_ms"))
        if dur is not None:
            durations.append(dur)
        u = _clean_usage(m.get("usage"))
        if u is not None:
            has_usage = True
            prompt_tot += u["prompt_tokens"]
            completion_tot += u["completion_tokens"]
            total_tot += u["total_tokens"]
        for sec in _str_list(m.get("context_sections")):
            if sec not in sections:
                sections.append(sec)

    fallback_used: Optional[bool] = (
        True if any(fallback_vals) else (False if fallback_vals else None)
    )
    out: Dict[str, Any] = {
        "model_used": model_used,
        "primary_model": primary_model,
        "fallback_used": fallback_used,
        "attempted_models": attempted,
        "context_sections": _str_list(list(context_sections)) if context_sections is not None else sections,
        "duration_ms": sum(durations) if durations else None,
        "usage": (
            {"prompt_tokens": prompt_tot, "completion_tokens": completion_tot, "total_tokens": total_tot}
            if has_usage
            else None
        ),
    }
    if chunk_count is not None:
        out["chunk_count"] = int(chunk_count)
    if failed_chunks is not None:
        out["failed_chunks"] = int(failed_chunks)
    return out


def run_meta_from_row(
    *,
    model_used: Any,
    primary_model: Any = None,
    fallback_used: Any = None,
    attempted_models_json: Any = None,
    context_sections_json: Any = None,
    duration_ms: Any = None,
    usage: Any = None,
) -> Dict[str, Any]:
    """Reconstruct ``AIRunMeta`` from stored DB columns without fabricating legacy values."""
    def _parse_list(raw: Any) -> List[str]:
        if not raw:
            return []
        if isinstance(raw, list):
            return _str_list(raw)
        try:
            return _str_list(json.loads(raw))
        except (TypeError, ValueError):
            return []

    return {
        "model_used": _opt_str(model_used),
        "primary_model": _opt_str(primary_model),
        "fallback_used": _opt_bool(fallback_used),
        "attempted_models": _parse_list(attempted_models_json),
        "context_sections": _parse_list(context_sections_json),
        "duration_ms": _opt_int(duration_ms),
        "usage": _clean_usage(usage),
    }


def run_meta_db_values(run_meta: Mapping[str, Any]) -> Dict[str, Any]:
    """Convert an ``AIRunMeta`` dict into the 5 V237 ``ai_reports`` column values."""
    attempted = _str_list(run_meta.get("attempted_models"))
    sections = _str_list(run_meta.get("context_sections"))
    return {
        "primary_model": _opt_str(run_meta.get("primary_model")),
        "fallback_used": _opt_bool(run_meta.get("fallback_used")),
        "attempted_models_json": json.dumps(attempted, ensure_ascii=False) if attempted else None,
        "context_sections_json": json.dumps(sections, ensure_ascii=False) if sections else None,
        "duration_ms": _opt_int(run_meta.get("duration_ms")),
    }
