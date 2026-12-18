"""Answers cut off at the output-token cap (used by ``llm_client.LLMClient.complete``).

Thinking tokens count toward ``max_tokens`` for current Claude and Gemini models. On 2026-11-16
a Gemini review spent its whole 9,984-token cap, returned 1,400 tokens of JSON, and json_repair
closed the braces: the review was saved with three placeholder sections. A cut-off JSON answer
is therefore retried once with a larger cap and otherwise fails; it is never returned.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Providers whose models think by default, with thinking counted toward max_tokens.
THINKING_PROVIDERS = ("anthropic", "gemini")
THINKING_MIN_CAP = 16000
TRUNCATION_RETRY_CAP = 32000


class LLMTruncatedError(RuntimeError):
    """A JSON answer was cut off at the output-token cap, also after one larger retry."""

    def __init__(self, model: str, cap: int):
        super().__init__(
            f"{model} stopped at the {cap}-token output limit before finishing its answer; "
            "nothing was saved. Shorten the context or raise max_output_tokens."
        )


def cut_off(raw: Any) -> bool:
    """True when the provider says the answer stopped at the output-token cap."""
    try:
        return raw.choices[0].finish_reason == "length"
    except (AttributeError, IndexError, TypeError):
        return False


def usage_counts(raw: Any) -> dict:
    """Token counts of a response, as the keyword arguments of ``LLMClient._log_usage``."""
    usage = getattr(raw, "usage", None)
    return {k: int(getattr(usage, k, 0) or 0)
            for k in ("prompt_tokens", "completion_tokens", "total_tokens")}


def complete_json_within_cap(call: Callable[[int, int], Any], model: str, cap: int,
                             on_cut_off: Callable[[Any], None]) -> Any:
    """Run ``call(max_tokens, timeout)``; retry once with a larger cap when the answer is cut off.

    ``on_cut_off(raw)`` is called for every cut-off response (it was billed, so it is recorded).
    Raises ``LLMTruncatedError`` when the answer is still cut off.
    """
    raw = call(cap, 120)
    if not cut_off(raw):
        return raw
    on_cut_off(raw)
    retry_cap = min(cap * 2, TRUNCATION_RETRY_CAP)
    if retry_cap <= cap:
        raise LLMTruncatedError(model, cap)
    logger.warning("LLM model %s hit the %s-token output cap; retrying with %s", model, cap, retry_cap)
    raw = call(retry_cap, 180)
    if cut_off(raw):
        on_cut_off(raw)
        raise LLMTruncatedError(model, retry_cap)
    return raw
