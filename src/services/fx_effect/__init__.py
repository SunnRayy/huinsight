"""Currency effect (Program DCY WS-3; docs/api-specs/fx-effect.md, ADR-030 §3).

``compute_fx_effect`` and ``compute_series`` answer the two read-only endpoints;
``build_fx_snapshot`` is the ``metrics.fx_snapshot`` a sync records. ``PeriodError`` marks a
request the contract refuses (HTTP 400).
"""
from src.services.fx_effect.engine import compute_fx_effect, compute_series
from src.services.fx_effect.periods import PeriodError
from src.services.fx_effect.snapshot import build_fx_snapshot

__all__ = ["compute_fx_effect", "compute_series", "build_fx_snapshot", "PeriodError"]
