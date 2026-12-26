"""Domain submodules for the two-phase guided review."""

from __future__ import annotations

from typing import Any


def facade() -> Any:
    """Return the ``src.services.ai_advisor.review_generator`` façade module for runtime lookup.

    Submodules look up every dependency, constant and helper the façade exports
    through it, so tests patching ``src.services.ai_advisor.review_generator.<name>`` keep
    working after the split.
    """
    import src.services.ai_advisor.review_generator as m  # noqa: PLC0415

    return m
