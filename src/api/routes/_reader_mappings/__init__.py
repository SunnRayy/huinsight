"""Domain submodules for the reader-mappings (``/settings/sources/{reader}/mappings``) API router."""

from __future__ import annotations

from typing import Any


def facade() -> Any:
    """Return the ``src.api.routes.reader_mappings`` façade module for runtime lookup.

    Submodules look up every dependency, constant and helper the façade exports
    through it (``settings_manager``, ``mark_dirty``, ``load_reader_mappings``, ...),
    so tests patching ``src.api.routes.reader_mappings.<name>`` keep working after the split.
    """
    import src.api.routes.reader_mappings as m  # noqa: PLC0415

    return m
