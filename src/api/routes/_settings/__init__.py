"""Domain submodules for the ``/settings`` API router."""

from __future__ import annotations

from typing import Any


def facade() -> Any:
    """Return the ``src.api.routes.settings`` façade module for runtime lookup.

    Submodules resolve patchable dependencies (``settings_manager``,
    ``env_manager``, ``mark_dirty``, ``upload_source_to_gcs``, etc.) through
    the façade so tests patching ``src.api.routes.settings.<name>`` keep
    working identically after the split.
    """
    import src.api.routes.settings as m  # noqa: PLC0415

    return m
