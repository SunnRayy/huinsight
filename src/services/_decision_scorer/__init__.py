"""Domain submodules for the decision scorer."""

from __future__ import annotations

from typing import Any


def facade() -> Any:
    """Return the ``src.services.decision_scorer`` façade module for runtime lookup.

    Submodules look up every dependency, constant and helper the façade exports
    through it, so tests patching ``src.services.decision_scorer.<name>`` keep
    working after the split.
    """
    import src.services.decision_scorer as m  # noqa: PLC0415

    return m
