"""Domain submodules for North Star cash-flow classification."""

from __future__ import annotations

from typing import Any


def facade() -> Any:
    """Return the ``src.services.north_star_flows`` façade module for runtime lookup.

    Submodules look up every dependency, constant and helper the façade exports
    through it, so tests patching ``src.services.north_star_flows.<name>`` keep
    working after the split.
    """
    import src.services.north_star_flows as m  # noqa: PLC0415

    return m
