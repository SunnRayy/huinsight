"""Pure JSON-safe canonical valuation snapshot serving pipeline (rules-and-watchers.md A6).

Shared by ``GET /valuation/snapshot/latest`` and ``src/services/watchers/valuation_reviews.py`` so
the Valuation UI and high-valuation required-decision engine always evaluate the exact same
D1-overlaid, canonically-deduped, bucket-suppressed rows, with all pandas/numpy scalars and NaNs
scrubbed to native Python types and ``None``.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal
from typing import Any, Optional

import pandas as pd

from src.database.connector import DatabaseConnector
from src.services.valuation.bucket_suppression import apply_bucket_signal_suppression
from src.services.valuation.canonical_underlyings import apply_canonical_signal_dedup
from src.services.valuation.d1_overlay import apply_d1_snapshot_overlay

# Per-row-kind run date (not a holdings authority MAX): this is the valuation
# refresh's own run marker. A holding or watchlist row not written by the latest
# run of its kind is a leftover (sold position, renamed ticker, removed watch
# item) and is excluded. Tracked indexes stay listed with is_stale + their date
# so a failed fetch shows "as of" rather than passing an old value as today's.
_LATEST_SNAPSHOTS_SQL = """
    WITH latest AS (
        SELECT ticker, row_kind, MAX(snapshot_date) AS max_date
        FROM valuation_snapshots
        GROUP BY ticker, row_kind
    ),
    kind_run AS (
        SELECT row_kind, MAX(snapshot_date) AS run_date
        FROM valuation_snapshots
        GROUP BY row_kind
    )
    SELECT vs.id, vs.snapshot_date, vs.ticker, vs.display_name, vs.row_kind,
           vs.linked_ticker, vs.asset_id, vs.asset_class,
           vs.pe_ttm, vs.pe_forward, vs.pb_ratio, vs.peg_ratio,
           vs.fcf_yield, vs.dividend_yield, vs.ev_ebitda, vs.sec_yield,
           COALESCE(vs.pe_ttm_pct, vs.pe_fwd_pct, vs.pb_pct) AS percentile_value,
           CASE
               WHEN vs.pe_ttm_pct IS NOT NULL THEN 'pe_ttm'
               WHEN vs.pe_fwd_pct IS NOT NULL THEN 'pe_forward'
               WHEN vs.pb_pct IS NOT NULL THEN 'pb_ratio'
               ELSE NULL
           END AS percentile_metric,
           vs.pct_years,
           vs.valuation_signal, vs.signal_basis, vs.rate_adjustment_factor,
           vs.data_source, vs.is_estimable, vs.notes, vs.created_at,
           (vs.snapshot_date < k.run_date) AS is_stale
    FROM valuation_snapshots vs
    JOIN latest l ON vs.ticker = l.ticker AND vs.row_kind = l.row_kind AND vs.snapshot_date = l.max_date
    JOIN kind_run k ON vs.row_kind = k.row_kind
    WHERE NOT (vs.row_kind IN ('holding', 'watchlist') AND vs.snapshot_date < k.run_date)
    ORDER BY vs.row_kind, vs.asset_class, vs.ticker
"""


def _scrub(value: Any) -> Any:
    """Convert pandas/numpy scalars, NaN/Inf/NaT/pd.NA, and Decimals to JSON-safe Python values."""
    if value is None:
        return None
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    if isinstance(value, bool):
        return value
    if value is pd.NA or type(value).__name__ == "NaTType":
        return None
    if isinstance(value, pd.Timestamp):
        return None if pd.isna(value) else value.to_pydatetime()
    if hasattr(value, "item") and callable(value.item):
        value = value.item()
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return None if not math.isfinite(value) else value
    if isinstance(value, Decimal):
        fval = float(value)
        return None if not math.isfinite(fval) else fval
    return value


def get_latest_valuation_snapshots(
    db: DatabaseConnector,
    *,
    today: Optional[date] = None,
) -> list[dict[str, Any]]:
    """Return latest valuation snapshots after D1 overlay, canonical dedup, bucket suppression, and NaN scrubbing."""
    df = db.execute(_LATEST_SNAPSHOTS_SQL).df()
    records: list[dict[str, Any]] = [] if df is None or df.empty else [_scrub(r) for r in df.to_dict(orient="records")]
    records = apply_d1_snapshot_overlay(db, records, today=today)
    records = apply_canonical_signal_dedup(records)
    records = apply_bucket_signal_suppression(db, records)
    return [_scrub(r) for r in records]
