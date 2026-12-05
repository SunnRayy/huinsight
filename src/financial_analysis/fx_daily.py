"""Dated USDCNY observations for the Returns flow path. Derivation reads the cache; only sync fetches.

Thin wrappers over ``src.services.money.fx`` (docs/api-specs/fx-rate.md A3) kept so
``flow_rules`` and ``flow_coverage`` keep their imports and signatures.
"""
from datetime import timedelta

from src.financial_analysis.twr import _to_date
from src.services.money import fx


def lookup_fx(db, event_date):
    """``(observation date, CNY per USD)`` within 5 days before ``event_date``; None = unknown."""
    row = fx.rate(db, "USDCNY", _to_date(event_date))
    return (row.date, row.rate) if row else None


def cache_fred_fx(db, start, end):
    """Store every published DEXCHUS observation in ``[start - 5 days, end]``.

    Uses the A1 official upsert (replaces a live row for the same date). Absent or
    failed observations stay unavailable; there is no current-rate fallback.
    Returns the number of observations fetched (0 on failure).
    """
    result = fx.fetch_official(db, _to_date(start) - timedelta(days=5), _to_date(end),
                               pairs=("USDCNY",))["USDCNY"]
    return 0 if result["error"] else result["fetched"]
