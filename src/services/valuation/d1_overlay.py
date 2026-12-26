"""Serving-path D1 overlay for the 3 legacy CSI indexes (BACKLOG P19).

Aligns ``GET /valuation/snapshot/latest``, ``ContextBuilder.build_valuation_context``,
and ``MarkdownContextGenerator._section_5_valuation_dashboard`` to the authoritative
D1 10-year PE-TTM percentiles without mutating ``valuation_snapshots``,
``valuation_history``, or ``compute_percentile`` (docs/api-specs/valuation-d1-engine.md F8).
"""
from __future__ import annotations

import logging
import math
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.database.connector import DatabaseConnector
from src.services.valuation import d1_service

logger = logging.getLogger(__name__)

# Only CN_INDEX rows match: bare 6-digit CN_FUND holdings or CN_STOCK watchlist items
# coded 000016 / 000300 / 000905 must never receive CSI index D1 P/E or signals.
LEGACY_CSI_ASSET_CLASS = "CN_INDEX"

# The 3 legacy CSI index tickers covered by D1. "CSI300" is intentionally excluded.
LEGACY_CSI_TICKER_TO_D1_KEY: Dict[str, str] = {
    "沪深300": "csi_000300",
    "000300": "csi_000300",
    "中证500": "csi_000905",
    "000905": "csi_000905",
    "上证50": "csi_000016",
    "000016": "csi_000016",
}

# Standard percentile signal boundaries matching signal.classify_signal defaults (30/70).
_D1_SIGNAL_LOW_PCT = 30.0
_D1_SIGNAL_HIGH_PCT = 70.0


def resolve_d1_csi_key(ticker: Any, asset_class: Any) -> Optional[str]:
    """Map a ``(ticker, asset_class)`` pair to its D1 series key, requiring ``asset_class == 'CN_INDEX'``."""
    if ticker is None or asset_class != LEGACY_CSI_ASSET_CLASS:
        return None
    return LEGACY_CSI_TICKER_TO_D1_KEY.get(str(ticker).strip())


def classify_d1_signal(percentile: float) -> str:
    """Classify a D1 10-year percentile into LOW / FAIR / HIGH using standard 30/70 bounds."""
    if percentile < _D1_SIGNAL_LOW_PCT:
        return "LOW"
    if percentile > _D1_SIGNAL_HIGH_PCT:
        return "HIGH"
    return "FAIR"


def _is_present_number(value: Any) -> bool:
    return value is not None and not (isinstance(value, float) and math.isnan(value))


def _is_missing_d1_table_error(exc: Exception) -> bool:
    """Return True when *exc* indicates one or more V231 D1 tables are absent."""
    msg = str(exc).lower()
    if "valuation_d1_" not in msg:
        return False
    return (
        type(exc).__name__ == "CatalogException"
        or "does not exist" in msg
        or "catalog error" in msg
    )


def load_d1_csi_map(
    db: DatabaseConnector,
    items: Iterable[Tuple[Any, Any]],
    *,
    today: Optional[date] = None,
) -> Optional[Dict[str, Dict[str, Any]]]:
    """Lazily load D1 CSI rows only when at least one ``(ticker, asset_class)`` is a legacy CSI ``CN_INDEX``.

    Returns:
    - ``None`` when no item matches a legacy CSI ``CN_INDEX`` (no D1 query issued).
    - ``{series_key: d1_row}`` when D1 succeeds.
    - ``{}`` (empty dict) when D1 tables are absent or D1 fails — isolating the failure to the
      3 legacy CSI rows (``d1_unavailable``) without bringing back legacy mid-rank percentiles
      or taking down the rest of the snapshot/context response (spec F7, bucket_suppression pattern).
    """
    if not any(resolve_d1_csi_key(ticker, cls) is not None for ticker, cls in items):
        return None
    try:
        panel = d1_service.get_d1_panel(db, today=today)
    except Exception as exc:
        if _is_missing_d1_table_error(exc):
            logger.warning("d1_overlay: D1 tables unavailable; marking CSI rows d1_unavailable (%s)", exc)
        else:
            logger.exception("d1_overlay: D1 panel lookup failed; marking CSI rows d1_unavailable")
        return {}
    return {row["series_key"]: row for row in panel.get("csi", ())}


def _mark_snapshot_unavailable(row: Dict[str, Any], d1_key: str, *, veto_gate: Any, reason: Any) -> None:
    row["percentile_value"] = None
    row["percentile_metric"] = None
    row["pct_years"] = None
    row["valuation_signal"] = "N/A"
    row["signal_basis"] = None
    row["percentile_method"] = "d1"
    row["d1_series_key"] = d1_key
    row["d1_in_use"] = None
    row["d1_as_of_date"] = None
    row["d1_veto_gate"] = veto_gate
    row["d1_dca_multiplier"] = None
    row["d1_not_in_use_reason"] = reason


def apply_d1_snapshot_overlay(
    db: DatabaseConnector,
    records: List[Dict[str, Any]],
    *,
    today: Optional[date] = None,
) -> List[Dict[str, Any]]:
    """Overlay D1 percentiles and signals onto the 3 legacy CSI ``CN_INDEX`` rows in ``/valuation/snapshot/latest``.

    Preserves ``pb_ratio`` from the legacy snapshot (D1 does not carry PB) and syncs
    ``snapshot_date`` / ``is_stale = False`` when a D1 value is in use. When D1 has no usable
    reading or is unavailable, emits strict honest absence so legacy mid-rank percentiles never
    leak through. Non-CSI rows and non-``CN_INDEX`` rows (e.g. ``CN_FUND``/``CN_STOCK``) are untouched.
    """
    if not records:
        return records
    d1_map = load_d1_csi_map(db, ((r.get("ticker"), r.get("asset_class")) for r in records), today=today)
    if d1_map is None:
        return records

    for row in records:
        d1_key = resolve_d1_csi_key(row.get("ticker"), row.get("asset_class"))
        if d1_key is None:
            continue
        if d1_key not in d1_map:
            _mark_snapshot_unavailable(row, d1_key, veto_gate="incomplete", reason="d1_unavailable")
            continue
        d1_row = d1_map[d1_key]
        in_use = d1_row.get("in_use")
        if in_use in ("auto", "manual"):
            chosen = d1_row[in_use]
            auto_row = d1_row.get("auto")
            pct = round(float(chosen["percentile"]), 2)
            as_of = chosen["as_of_date"]
            row["pe_ttm"] = chosen["pe_ttm"]
            row["percentile_value"] = pct
            row["percentile_metric"] = "pe_ttm"
            row["pct_years"] = auto_row["actual_years"] if auto_row else None
            row["data_source"] = "d1_manual" if in_use == "manual" else auto_row["data_source"]
            row["valuation_signal"] = classify_d1_signal(pct)
            row["signal_basis"] = f"D1 10年 {pct:.2f}% ({as_of})"
            row["snapshot_date"] = as_of
            row["is_stale"] = False
            row["percentile_method"] = "d1"
            row["d1_series_key"] = d1_key
            row["d1_in_use"] = in_use
            row["d1_as_of_date"] = as_of
            row["d1_veto_gate"] = d1_row.get("veto_gate")
            row["d1_dca_multiplier"] = d1_row.get("dca_multiplier")
            row["d1_not_in_use_reason"] = None
        else:
            _mark_snapshot_unavailable(
                row, d1_key, veto_gate=d1_row.get("veto_gate"), reason=d1_row.get("not_in_use_reason")
            )
    return records


def format_valuation_context_row(
    ticker: Any,
    asset_class: Any,
    signal: Any,
    pe_ttm: Any,
    pe_fwd: Any,
    ttm_pct: Any,
    fwd_pct: Any,
    sec_yld: Any,
    snap_date: Any,
    d1_map: Optional[Dict[str, Dict[str, Any]]],
) -> Tuple[str, str, str, Any]:
    """Format ``(val, pct, signal, as_of)`` cells for AI advisor and Markdown valuation tables.

    For the 3 legacy CSI ``CN_INDEX`` rows:
    - Usable (``auto`` or ``manual``): 2-decimal PE-TTM, 2-decimal percentile with explicit
      ``(D1)`` or ``(D1 manual)`` tag, D1-aligned signal, and D1 ``as_of_date``.
    - Unusable (``in_use is None``): honest absence (``n/a (D1 <reason>)``, including
      ``as of <date>`` when an auto reading exists) and ``N/A`` signal.
    - D1 unavailable (``d1_map == {}``): honest absence ``n/a (D1 unavailable)`` and ``N/A``.

    For all other rows (including ``CN_FUND``/``CN_STOCK`` with colliding 6-digit codes),
    preserves legacy formatting while ensuring a ``0.0%`` percentile renders as ``0%``.
    """
    d1_key = resolve_d1_csi_key(ticker, asset_class)
    if d1_map is not None and d1_key is not None:
        if d1_key not in d1_map:
            return ("n/a", "n/a (D1 unavailable)", "N/A", snap_date)
        d1_row = d1_map[d1_key]
        in_use = d1_row.get("in_use")
        if in_use in ("auto", "manual"):
            chosen = d1_row[in_use]
            pe = float(chosen["pe_ttm"])
            pct = float(chosen["percentile"])
            tag = "D1 manual" if in_use == "manual" else "D1"
            return (
                f"PE-TTM {pe:.2f}",
                f"{pct:.2f}% ({tag})",
                classify_d1_signal(pct),
                chosen["as_of_date"],
            )
        reason = d1_row.get("not_in_use_reason") or "no_value"
        auto_row = d1_row.get("auto")
        if auto_row and auto_row.get("as_of_date"):
            return (
                "n/a",
                f"n/a (D1 {reason}, as of {auto_row['as_of_date']})",
                "N/A",
                auto_row["as_of_date"],
            )
        return ("n/a", f"n/a (D1 {reason})", "N/A", snap_date)

    if asset_class in ("US_STOCK", "US_ETF"):
        val = f"Fwd PE {pe_fwd:.1f}" if pe_fwd else "n/a"
        pct = f"{fwd_pct:.0f}%" if _is_present_number(fwd_pct) else "n/a"
    elif asset_class == "US_BOND_ETF":
        val = f"Yield {sec_yld:.2f}%" if sec_yld else "n/a"
        pct = "n/a"
    else:
        val = f"PE-TTM {pe_ttm:.1f}" if pe_ttm else "n/a"
        pct = f"{ttm_pct:.0f}%" if _is_present_number(ttm_pct) else "n/a"
    return (val, pct, signal or "N/A", snap_date)
