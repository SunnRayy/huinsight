"""Domain submodules for the ``Data`` (dashboard, WealthOS, audit, risk) API router."""

from __future__ import annotations

from typing import Any


def facade() -> Any:
    """Return the ``src.api.routes.data`` façade module for runtime lookup.

    Submodules look up every dependency, constant and helper the façade exports
    through it (``load_config``, ``sqlite3``, ``calculate_portfolio_risk``, ...),
    so tests patching ``src.api.routes.data.<name>`` keep working after the split.
    """
    import src.api.routes.data as m  # noqa: PLC0415

    return m
