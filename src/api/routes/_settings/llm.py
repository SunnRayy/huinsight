"""LLM channel configuration, key validation, and usage endpoints."""

from __future__ import annotations

import logging
import os
import time

from fastapi import APIRouter

from src.api.routes._errors import ApiErrorResponse, api_error_response
from src.api.routes._settings import facade
from src.api.routes._settings.schemas import (
    ChannelResponse,
    ChannelTestRequest,
    ChannelTestResponse,
    LLMSettingsResponse,
    LLMSettingsUpdate,
)
from src.api.routes.settings_llm_usage import LLMUsageResponse

logger = logging.getLogger(__name__)
router = APIRouter()


def _build_response(settings: dict) -> LLMSettingsResponse:
    f = facade()
    llm = settings.get("llm", {})
    raw_channels = llm.get("channels", [])
    channels = []
    for ch in raw_channels:
        api_key_env = ch.get("api_key_env", "")
        channels.append(
            ChannelResponse(
                name=ch.get("name", ""),
                provider=ch.get("provider", ""),
                enabled=ch.get("enabled", True),
                api_key_env=api_key_env,
                key_status=f.env_manager.get_key_status(api_key_env) if api_key_env else "missing",
                models=ch.get("models", []),
            )
        )
    return LLMSettingsResponse(
        channels=channels,
        primary_model=llm.get("primary_model", ""),
        fallback_models=llm.get("fallback_models", []),
        temperature=llm.get("temperature", 0.7),
        max_output_tokens=llm.get("max_output_tokens", 4096),
        key_source=f.env_manager.key_source(),
        keys_editable=f.env_manager.keys_editable(),
    )


@router.get("/llm", response_model=LLMSettingsResponse)
def get_llm_settings() -> LLMSettingsResponse:
    """Return LLM channel config with key status (never returns raw keys)."""
    f = facade()
    settings = f.settings_manager.load_settings()
    return f._build_response(settings)


@router.put("/llm", response_model=LLMSettingsResponse)
def update_llm_settings(body: LLMSettingsUpdate):
    """Save channel config and runtime params. API keys stored in .env, never in YAML.

    On cloud, keys live in Secret Manager: a request carrying a new key is
    refused with 409 before anything is written, instead of being dropped.
    """
    f = facade()
    offered = {
        f"{ch.provider}/{m}" for ch in body.channels if ch.enabled for m in ch.models
    }
    if body.primary_model not in offered:
        return ApiErrorResponse(
            status_code=422,
            content={"error": {
                "code": "ERR_PRIMARY_MODEL_NOT_IN_CHANNEL",
                "message": (
                    f"Primary model '{body.primary_model}' is not offered by any enabled "
                    "channel. Pick a model offered by an enabled channel. Nothing was saved."
                ),
            }},
        )
    # A model cannot be its own fallback.
    fallback_models = [m for m in body.fallback_models if m != body.primary_model]

    new_keys = [
        (ch.api_key_env, ch.api_key_value)
        for ch in body.channels
        if ch.api_key_value and ch.api_key_value != f._KEY_SENTINEL and ch.api_key_env
    ]
    if new_keys and not f.env_manager.keys_editable():
        names = ", ".join(sorted({env for env, _ in new_keys}))
        return ApiErrorResponse(
            status_code=409,
            content={"error": {
                "code": "ERR_KEYS_MANAGED_EXTERNALLY",
                "message": (
                    f"API keys on this deployment are managed in Secret Manager ({names}). "
                    "Nothing was saved. Add a new secret version, then restart the service."
                ),
            }},
        )

    # 1. Write new API keys to .env (and the running process) where provided
    for env_var, val in new_keys:
        f.env_manager.update_key(env_var, val)

    # 2. Build channels list without the api_key_value field for YAML storage
    channels_for_yaml = [
        {
            "name": ch.name,
            "provider": ch.provider,
            "enabled": ch.enabled,
            "api_key_env": ch.api_key_env,
            "models": ch.models,
        }
        for ch in body.channels
    ]

    # 3. Load current settings and update the llm section
    settings = f.settings_manager.load_settings()
    settings["llm"] = {
        "channels": channels_for_yaml,
        "primary_model": body.primary_model,
        "fallback_models": fallback_models,
        "temperature": body.temperature,
        "max_output_tokens": body.max_output_tokens,
    }
    f.settings_manager.save_settings(settings)
    f.mark_dirty()

    # 4. Return freshly loaded response (confirms actual written state)
    return f._build_response(f.settings_manager.load_settings())


@router.post("/llm/test", response_model=ChannelTestResponse)
def test_channel(body: ChannelTestRequest) -> ChannelTestResponse:
    """Test a single LLM channel. The api_key is used only for this call and never stored.

    With no typed key, tests the key the server is using for api_key_env, so a
    pass means the live configuration works.
    """
    full_model = f"{body.provider}/{body.model}"
    api_key = body.api_key or (os.environ.get(body.api_key_env, "") if body.api_key_env else "")
    if not api_key:
        return ChannelTestResponse(
            success=False,
            model=full_model,
            error="No key to test: enter one, or configure the server key first.",
        )
    start = time.monotonic()
    try:
        # Direct litellm call is intentional: this endpoint tests a user-supplied API key
        # against a specific provider/model, which LLMClient cannot do (it uses configured keys).
        # See AGENTS.md Rule 21 — this is a documented exception.
        import litellm  # noqa: PLC0415, LLMClient-bypass
        litellm.completion(
            model=full_model,
            messages=[{"role": "user", "content": "Respond with OK"}],
            max_tokens=5,
            api_key=api_key,
        )
        latency_ms = int((time.monotonic() - start) * 1000)
        return ChannelTestResponse(success=True, model=full_model, latency_ms=latency_ms)
    except Exception as e:
        latency_ms = int((time.monotonic() - start) * 1000)
        return ChannelTestResponse(
            success=False,
            model=full_model,
            latency_ms=latency_ms,
            error=str(e)[:200],
        )


@router.get("/llm/usage", response_model=LLMUsageResponse)
def get_llm_usage() -> LLMUsageResponse:
    """Aggregate llm_usage table by model. Empty table → valid empty response, NOT an error.

    On a real DB/query exception, returns a Rule-12-compliant 5xx error.
    """
    f = facade()
    try:
        return f.aggregate_llm_usage()
    except Exception as e:
        logger.exception("get_llm_usage failed")
        return api_error_response(e, context="get_llm_usage")
