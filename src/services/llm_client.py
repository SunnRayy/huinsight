"""
LLM Client — wraps litellm with model fallback chain, JSON parsing, and fire-and-forget usage logging.

Usage:
    client = LLMClient()
    response = client.complete(system_prompt="...", user_prompt="...", expect_json=True, report_type="brief")
    if response.success:
        data = response.content_json  # dict, if expect_json=True
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

from src.services.llm_truncation import (  # noqa: F401 — re-exported
    THINKING_MIN_CAP, THINKING_PROVIDERS, TRUNCATION_RETRY_CAP, LLMTruncatedError,
    _parse_json, complete_json_within_cap, usage_counts,
)

logger = logging.getLogger(__name__)

# Fallback pricing only (USD per 1,000 tokens) for models litellm cannot price.
_PRICING: dict[str, dict[str, float]] = {
    "claude-sonnet-5": {"input": 0.002, "output": 0.010},
    "deepseek-chat": {"input": 0.00014, "output": 0.00028},
}

_WARNED_UNPRICED: set[str] = set()

_API_KEY_VARS = ["GEMINI_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY"]
_PROVIDER_API_KEY_VARS = {
    "gemini": "GEMINI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}


@dataclass
class LLMResponse:
    content: str                        # raw text response
    content_json: Optional[dict]        # parsed JSON if expect_json=True, else None
    model_used: str                     # which model actually responded
    usage: dict                         # {prompt_tokens, completion_tokens, total_tokens}
    success: bool
    error: Optional[str]
    primary_model: str = ""
    fallback_used: bool = False
    attempted_models: list[str] = field(default_factory=list)
    duration_ms: int = 0


class LLMAllModelsFailedError(RuntimeError):
    """Raised when every configured LLM model attempt fails."""


def llm_keys_configured() -> bool:
    """True if at least one provider API key is present in the environment."""
    return any(os.environ.get(k) for k in _API_KEY_VARS)


class LLMClient:
    """Stateless LLM client with model fallback chain and usage logging."""

    def __init__(self, settings_path: str = "config/settings.yaml", db_path: Optional[str] = None):
        try:
            from dotenv import load_dotenv
            load_dotenv()
        except ImportError:
            pass

        from src.config import _resolve_config_file  # noqa: PLC0415

        with open(_resolve_config_file(Path(settings_path))) as f:
            settings = yaml.safe_load(f) or {}

        llm_cfg = settings.get("llm", {}) or {}
        self._primary: str = llm_cfg.get("primary_model", "gemini/gemini-2.5-flash")
        self._fallbacks: list[str] = list(llm_cfg.get("fallback_models", []) or [])
        self._temperature: float = float(llm_cfg.get("temperature", 0.7))
        self._max_tokens: int = int(llm_cfg.get("max_output_tokens", 4096))

        from src.database.connector import resolve_db_path as _resolve_db_path  # noqa: PLC0415

        if db_path is not None:
            self._db_path: str = str(db_path)
        else:
            db_cfg = settings.get("database", {}) or {}
            self._db_path = _resolve_db_path(db_cfg.get("path", "data/unified.duckdb"))

    def is_available(self) -> bool:
        """Return True if at least one LLM API key environment variable is set."""
        return llm_keys_configured()

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        expect_json: bool = False,
        report_type: str = "unknown",
    ) -> LLMResponse:
        """Call the LLM with a fallback chain, recording run metadata and usage."""
        import litellm  # deferred import — not available in test environments without it

        started = time.perf_counter()
        models_to_try = [self._primary] + [m for m in self._fallbacks if m != self._primary]
        available_models = self._filter_models_with_available_keys(models_to_try)
        attempted_models: list[str] = []
        last_error: Optional[Exception] = None

        if not available_models:
            last_error = RuntimeError("No configured LLM models have available API keys")

        for model in available_models:
            attempted_models.append(model)
            try:
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ]

                def _call(max_tokens: int, timeout: int, _model=model, _messages=messages):
                    return litellm.completion(
                        model=_model,
                        messages=_messages,
                        max_tokens=max_tokens,
                        timeout=timeout,
                        **self._sampling_kwargs(_model),
                    )

                cap = self._max_tokens_for(model)
                if expect_json:
                    raw = complete_json_within_cap(
                        _call,
                        model,
                        cap,
                        lambda r, _m=model: self._log_usage(
                            report_type=report_type,
                            model_used=_m,
                            success=False,
                            error_message="output cut off at the token cap",
                            primary_model=self._primary,
                            fallback_used=(_m != self._primary),
                            duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
                            **usage_counts(r),
                        ),
                    )
                else:
                    raw = _call(cap, 120)

                content_str: str = raw.choices[0].message.content or ""
                usage_obj = getattr(raw, "usage", None)
                prompt_tokens = int(getattr(usage_obj, "prompt_tokens", 0) or 0)
                completion_tokens = int(getattr(usage_obj, "completion_tokens", 0) or 0)
                total_tokens = int(getattr(usage_obj, "total_tokens", 0) or 0)
                usage_dict = {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total_tokens,
                }
                content_json = _parse_json(content_str) if expect_json else None
                duration_ms = max(0, int((time.perf_counter() - started) * 1000))
                fallback_used = model != self._primary
                result = LLMResponse(
                    content=content_str,
                    content_json=content_json,
                    model_used=model,
                    usage=usage_dict,
                    success=True,
                    error=None,
                    primary_model=self._primary,
                    fallback_used=fallback_used,
                    attempted_models=list(attempted_models),
                    duration_ms=duration_ms,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("LLM model %s failed: %s", model, exc)
                last_error = exc
                continue

            try:
                self._log_usage(
                    report_type=report_type,
                    model_used=model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    success=True,
                    error_message=None,
                    primary_model=self._primary,
                    fallback_used=fallback_used,
                    duration_ms=duration_ms,
                )
            except Exception as log_exc:  # noqa: BLE001
                logger.warning("LLM usage logging failed (non-fatal): %s", log_exc)

            return result

        duration_ms = max(0, int((time.perf_counter() - started) * 1000))
        error_msg = str(last_error)
        try:
            self._log_usage(
                report_type=report_type,
                model_used=self._primary,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                success=False,
                error_message=error_msg,
                primary_model=self._primary,
                fallback_used=False,
                duration_ms=duration_ms,
            )
        except Exception as log_exc:  # noqa: BLE001
            logger.warning("LLM usage logging failed (non-fatal): %s", log_exc)
        raise LLMAllModelsFailedError(f"All LLM models failed. Last error: {last_error}")

    def probe_model(self, model: str, timeout: int = 15) -> dict:
        """Minimal connectivity probe for one configured model; logs under ``health_check``."""
        import litellm  # noqa: PLC0415

        started = time.perf_counter()
        try:
            raw = litellm.completion(
                model=model,
                messages=[{"role": "user", "content": "Reply with OK"}],
                max_tokens=5,
                timeout=timeout,
            )
            latency_ms = max(0, int((time.perf_counter() - started) * 1000))
            counts = usage_counts(raw)
            self._log_usage(
                report_type="health_check",
                model_used=model,
                prompt_tokens=counts["prompt_tokens"],
                completion_tokens=counts["completion_tokens"],
                total_tokens=counts["total_tokens"],
                success=True,
                error_message=None,
                primary_model=self._primary,
                fallback_used=(model != self._primary),
                duration_ms=latency_ms,
            )
            return {"ok": True, "latency_ms": latency_ms, "error_type": None}
        except Exception as exc:  # noqa: BLE001
            latency_ms = max(0, int((time.perf_counter() - started) * 1000))
            err_type = type(exc).__name__
            self._log_usage(
                report_type="health_check",
                model_used=model,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                success=False,
                error_message=err_type,
                primary_model=self._primary,
                fallback_used=(model != self._primary),
                duration_ms=latency_ms,
            )
            return {"ok": False, "latency_ms": latency_ms, "error_type": err_type}

    def _sampling_kwargs(self, model: str) -> dict:
        """Omit temperature for Anthropic models (Claude rejects non-default temperature)."""
        if model.partition("/")[0] == "anthropic":
            return {}
        return {"temperature": self._temperature}

    def _max_tokens_for(self, model: str) -> int:
        if model.partition("/")[0] in THINKING_PROVIDERS:
            return max(self._max_tokens, THINKING_MIN_CAP)
        return self._max_tokens

    def _estimate_cost(self, model: str, prompt_tokens: int, completion_tokens: int) -> Optional[float]:
        if not prompt_tokens and not completion_tokens:
            return 0.0
        try:
            import litellm  # noqa: PLC0415

            in_cost, out_cost = litellm.cost_per_token(
                model=model, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens
            )
            return float(in_cost) + float(out_cost)
        except Exception as exc:  # noqa: BLE001
            reason = type(exc).__name__
        pricing = _PRICING.get(model) or _PRICING.get(model.split("/")[-1])
        if pricing is not None:
            return (prompt_tokens / 1000.0) * pricing["input"] + (completion_tokens / 1000.0) * pricing["output"]
        if model not in _WARNED_UNPRICED:
            _WARNED_UNPRICED.add(model)
            logger.warning("No known price for LLM model %s (%s); storing cost as unknown (NULL)", model, reason)
        return None

    def _log_usage(
        self,
        report_type: str,
        model_used: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        success: bool,
        error_message: Optional[str],
        primary_model: Optional[str] = None,
        fallback_used: Optional[bool] = None,
        duration_ms: Optional[int] = None,
    ) -> None:
        """Fire-and-forget usage logging to DuckDB llm_usage table. Never raises."""
        try:
            from src.database.connector import connect_writable_with_retry  # noqa: PLC0415

            cost = self._estimate_cost(model_used, prompt_tokens, completion_tokens)
            with connect_writable_with_retry(self._db_path, wait_seconds=5.0) as db:
                cols = {str(r[1]) for r in db.execute("PRAGMA table_info('llm_usage')").fetchall()}
                if "primary_model" in cols:
                    db.execute(
                        """
                        INSERT INTO llm_usage
                            (report_type, model_used, prompt_tokens, completion_tokens,
                             total_tokens, cost_estimate_usd, success, error_message,
                             primary_model, fallback_used, duration_ms)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        [
                            report_type, model_used, prompt_tokens, completion_tokens,
                            total_tokens, cost, success, error_message,
                            primary_model, fallback_used, duration_ms,
                        ],
                    )
                else:
                    db.execute(
                        """
                        INSERT INTO llm_usage
                            (report_type, model_used, prompt_tokens, completion_tokens,
                             total_tokens, cost_estimate_usd, success, error_message)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        [
                            report_type, model_used, prompt_tokens, completion_tokens,
                            total_tokens, cost, success, error_message,
                        ],
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM usage logging failed (non-fatal): %s", exc)

    def _filter_models_with_available_keys(self, models: list[str]) -> list[str]:
        """Skip providers missing API keys when some other provider keys are available."""
        if not self.is_available():
            return models
        filtered: list[str] = []
        for model in models:
            env_var = self._api_key_var_for_model(model)
            if env_var and not os.environ.get(env_var):
                logger.info("Skipping LLM model %s because %s is not set", model, env_var)
                continue
            filtered.append(model)
        return filtered

    def _api_key_var_for_model(self, model: str) -> Optional[str]:
        provider, _, _name = model.partition("/")
        if not provider:
            return None
        return _PROVIDER_API_KEY_VARS.get(provider)
