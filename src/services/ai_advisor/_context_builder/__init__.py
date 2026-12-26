"""Domain submodules for the AI Advisor context builder."""

from __future__ import annotations

from typing import Any


def facade() -> Any:
    """Return the ``src.services.ai_advisor.context_builder`` façade module for runtime lookup.

    Submodules look up every dependency, constant and helper the façade exports
    through it, so tests patching ``src.services.ai_advisor.context_builder.<name>`` keep
    working after the split.
    """
    import src.services.ai_advisor.context_builder as m  # noqa: PLC0415

    return m
