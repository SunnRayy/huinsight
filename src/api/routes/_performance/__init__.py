"""Domain submodules for the ``Performance`` API router."""

from __future__ import annotations

from typing import Any


def facade() -> Any:
    """Return the ``src.api.routes.performance`` façade module for runtime lookup.

    Submodules look up every dependency, constant and helper the façade exports
    through it (``mark_dirty``, ``fetch_included_asset_ids``, ...),
    so tests patching ``src.api.routes.performance.<name>`` keep working after the split.
    """
    import src.api.routes.performance as m  # noqa: PLC0415

    return m
