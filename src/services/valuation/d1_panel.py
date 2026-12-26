"""Stored rows → the panel of valuation-d1-engine.md A2. Reads only; every figure comes from ``d1_engine``."""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from src.database.connector import DatabaseConnector
from src.services.valuation import d1_config as cfg
from src.services.valuation import d1_engine as engine
from src.services.valuation import d1_store as store
from src.services.valuation.d1_values import as_float, iso_day, iso_utc

HSI_OFFICIAL_SOURCE = cfg.HSI_OFFICIAL_DAILY_SOURCE


def official_values(reading: engine.OfficialReading, *, disputed: bool, fetched_at) -> Dict[str, Any]:
    """Snapshot values of Hang Seng source 1. A dispute outranks a gap: only a passed check ends it."""
    # see docs/architecture/data-sources.md Change Log
    unusable = "official_mismatch" if disputed else None
    if unusable is None and reading.missing_days > cfg.HSI_MAX_MISSING_DAYS:
        unusable = "series_gap"
    is_monthly = reading.frequency == "monthly"
    data_source = cfg.HSI_OFFICIAL_MONTHLY_SOURCE if is_monthly else HSI_OFFICIAL_SOURCE
    latest_source = cfg.HSI_OFFICIAL_MONTHLY_SOURCE if (is_monthly or reading.ends_on_month_end) else "eniu"
    return store.snapshot_values(
        reading.stats, data_source=data_source, fetched_at=fetched_at,
        latest_point_source=latest_source,
        gap_missing_days=reading.missing_days, unusable_reason=unusable)


def _recomputed(db: DatabaseConnector, reading: cfg.ReadingConfig, snapshot: Dict[str, Any],
                on: date) -> Optional[Dict[str, Any]]:
    """The same method on the stored history as of ``on``. Nothing is fetched or stored."""
    start, fetched_at = engine.window_start(on), snapshot.get("fetched_at")
    if reading.key == "hsi_official":
        official = engine.official_reading(store.load_points(db, cfg.HSI_ENIU, start, on),
                                           store.load_points(db, cfg.HSI_MONTH_END, start, on), on)
        if official is None:
            return None
        disputed = snapshot.get("unusable_reason") == "official_mismatch"
        return store.parse_snapshot(official_values(official, disputed=disputed, fetched_at=fetched_at))
    stats = engine.compute_reading(store.load_points(db, reading.key, start, on), on)
    if stats is None:
        return None
    source = "danjuan" if reading.key == cfg.HSI_DANJUAN else "csindex"
    return store.parse_snapshot(store.snapshot_values(
        stats, data_source=source, latest_point_source=source, fetched_at=fetched_at))


def _auto_value(reading: cfg.ReadingConfig, row: Dict[str, Any], on: date) -> Dict[str, Any]:
    missing = row["gap_missing_days"] or 0
    band = engine.gap_band(row["count_le"], row["sample_count"], missing)
    short = float(row["actual_years"]) < cfg.SHORT_HISTORY_YEARS
    age = (on - row["as_of_date"]).days
    max_age = cfg.auto_max_age_days(reading, row.get("latest_point_source"))
    return {
        "pe_ttm": as_float(row["pe_ttm"]), "percentile": as_float(row["percentile"]),
        "as_of_date": iso_day(row["as_of_date"]), "age_days": age,
        "max_age_days": max_age, "is_expired": age > max_age,
        "window_start": iso_day(row["window_start"]), "window_end": iso_day(row["window_end"]),
        "first_date": iso_day(row["first_date"]), "sample_count": row["sample_count"], "count_le": row["count_le"],
        "actual_years": as_float(row["actual_years"]), "is_short_history": short,
        "history_status": "short_history" if short else "full",
        "near_decision_lines": row["near_decision_lines"], "data_source": row["data_source"],
        "latest_point_source": row["latest_point_source"],
        "frequency": cfg.auto_frequency(reading, row.get("data_source")),
        "gap_missing_days": missing,
        "uncertainty_band": [as_float(band.low, 2), as_float(band.high, 2)] if band else None,
        "unusable_reason": row["unusable_reason"], "calendar": row["calendar"],
        "fetched_at": iso_utc(row["fetched_at"]),
    }


def _manual_value(reading: cfg.ReadingConfig, row: Dict[str, Any], on: date) -> Dict[str, Any]:
    percentile, age = float(row["percentile"]), (on - row["as_of_date"]).days
    return {
        "pe_ttm": as_float(row["pe_ttm"]), "percentile": percentile, "as_of_date": iso_day(row["as_of_date"]),
        "age_days": age, "is_expired": age > reading.max_age_days,
        "near_decision_lines": engine.near_lines_of_percentile(percentile),
        "source_label": row["source_label"], "notes": row["notes"], "updated_at": iso_utc(row["updated_at"]),
    }


def _not_in_use(auto: Optional[Dict[str, Any]], manual: Optional[Dict[str, Any]], unusable: Optional[str]) -> str:
    if manual is not None:
        return "manual_expired"            # nothing is in use, so a manual value that exists has expired
    if unusable:
        return unusable
    return "auto_expired" if auto is not None else "no_value"


def _recheck_reasons(reading: cfg.ReadingConfig, in_use: Optional[str], chosen: Optional[Dict[str, Any]],
                     usable: Dict[str, Optional[Dict[str, Any]]]) -> List[str]:
    reasons = []
    auto, manual = usable["auto"], usable["manual"]
    if chosen and chosen["near_decision_lines"]:
        reasons.append("near_line")
    if in_use == "auto" and auto and auto["gap_missing_days"]:
        if engine.gap_band(auto["count_le"], auto["sample_count"], auto["gap_missing_days"]).crosses_line:
            reasons.append("gap_band")
    if reading.pick_rule == "latest" and auto and manual:
        if engine.splits_lines(auto["percentile"], manual["percentile"]):
            reasons.append("auto_manual_split")
    return reasons


def build_row(db: DatabaseConnector, reading: cfg.ReadingConfig, snapshot: Optional[Dict[str, Any]], on: date,
              *, recompute: bool = False) -> Dict[str, Any]:
    """One ``D1CsiRow`` or ``D1HsiSource``."""
    snapshot = snapshot or {}
    if recompute:
        values = _recomputed(db, reading, snapshot, on)
    else:
        values = snapshot if snapshot.get("as_of_date") else None
    override = store.latest_override(db, reading.key, on)
    auto = _auto_value(reading, values, on) if values else None
    manual = _manual_value(reading, override, on) if override else None
    unusable = auto["unusable_reason"] if auto else snapshot.get("unusable_reason")
    usable = {"auto": auto if auto and not auto["is_expired"] and not unusable else None,
              "manual": manual if manual and not manual["is_expired"] else None}
    in_use = engine.pick_value(reading.pick_rule, *(
        date.fromisoformat(value["as_of_date"]) if value else None for value in (usable["auto"], usable["manual"])))
    chosen = usable[in_use] if in_use else None
    reasons = _recheck_reasons(reading, in_use, chosen, usable)
    row = {
        "series_key": reading.key, "code": reading.code, "name": reading.name, "name_cn": reading.name_cn,
        "in_use": in_use, "is_manual": in_use == "manual",
        "not_in_use_reason": None if in_use else _not_in_use(auto, manual, unusable),
        "needs_recheck": bool(reasons), "recheck_reasons": reasons,
        "auto": auto, "manual": manual, "max_age_days": reading.max_age_days,
        "last_attempt": {"status": snapshot.get("status") or "never", "error_code": snapshot.get("error_code"),
                         "attempted_at": iso_utc(snapshot.get("attempted_at"))},
    }
    percentile = chosen["percentile"] if chosen else None
    if reading in cfg.HSI_READINGS:
        row["at_or_above_veto_line"] = None if percentile is None else cfg.HSI_VETO.hit(percentile)
        return row
    short = auto["is_short_history"] if auto else engine.starts_short(reading.pe_history_start, on)
    row["veto_gate"] = engine.csi_veto_gate(percentile)
    row["dca_reason"] = "no_usable_value" if percentile is None else "short_history" if short else None
    row["dca_multiplier"] = engine.dca_multiplier(percentile) if row["dca_reason"] is None else None
    return row


def build_panel(db: DatabaseConnector, on: date, *, recompute: bool) -> Dict[str, Any]:
    snapshots = store.load_snapshots(db)
    csi = [build_row(db, r, snapshots.get(r.key), on, recompute=recompute) for r in cfg.CSI_READINGS]
    sources = [build_row(db, r, snapshots.get(r.key), on, recompute=recompute) for r in cfg.HSI_READINGS]
    gates = engine.hsi_gates(*(s[s["in_use"]]["percentile"] if s["in_use"] else None for s in sources))
    return {
        "evaluated_for": iso_day(on),
        "method": engine.method_metadata(),
        "csi": csi,
        "hsi": {"sources": sources, "veto_gate": gates.veto_gate,
                "uses_manual": any(s["is_manual"] for s in sources), "dca_pause": gates.dca_pause},
    }
