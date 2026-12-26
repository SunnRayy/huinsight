"""Public functions of the D1 valuation engine, for the API, the month-end cockpit and the MCP server.

Each returns a dict of plain JSON types (docs/api-specs/valuation-d1-engine.md, Section A). A function that
takes ``db`` borrows it for the call. ``refresh_d1`` takes a path: it must not hold a connection while it
waits for the network. Anchors have their own functions in ``anchors.py``.
"""
from __future__ import annotations

import dataclasses
from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Union

from src.database.connector import DatabaseConnector, connect_readonly_with_retry, connect_writable_with_retry
from src.services.valuation import d1_config as cfg
from src.services.valuation import d1_guard, d1_panel
from src.services.valuation import d1_store as store
from src.services.valuation.d1_errors import D1ValidationError
from src.services.valuation.d1_refresh import D1Fetchers, fetch_d1, plan_refresh, store_d1, unit_rows
from src.services.valuation.d1_values import check_day, check_notes, check_number, iso_utc, shanghai_today


def get_d1_panel(db: DatabaseConnector, *, end_date: Union[date, str, None] = None,
                 today: Optional[date] = None) -> Dict[str, Any]:
    """The panel: the latest stored readings, or the same method recomputed as of ``end_date``."""
    on = today or shanghai_today()
    if end_date is None:
        return d1_panel.build_panel(db, on, recompute=False)
    day = check_day(end_date, "end_date_out_of_range")
    if not 0 <= (on - day).days <= cfg.END_DATE_MAX_DAYS:
        raise D1ValidationError("end_date_out_of_range")
    return d1_panel.build_panel(db, day, recompute=True)


def _check_targets(targets: Optional[Sequence[str]]) -> List[str]:
    if targets is None:
        return list(cfg.TARGETS)
    if not isinstance(targets, (list, tuple)) or not targets or any(t not in cfg.TARGETS for t in targets):
        raise D1ValidationError("refresh_target_invalid")
    return [t for t in cfg.TARGETS if t in targets]


def _overall(results: Sequence[Dict[str, Any]]) -> str:
    attempted = [r for r in results if r["outcome"] in ("refreshed", "failed")]
    if not attempted:
        return "skipped"
    if all(r["outcome"] == "failed" for r in attempted):
        return "failed"
    return "partial" if any(r["error_code"] for r in attempted) else "ok"


def refresh_d1(db_path: str, *, force_refresh: bool = False, targets: Optional[Sequence[str]] = None,
               allow_shrink: bool = False, today: Optional[date] = None,
               fetchers: Optional[D1Fetchers] = None) -> Dict[str, Any]:
    """Fetch, recompute and store. ``status`` is ``"failed"`` when every attempted key failed; the failures
    are stored by then, so the caller must still mark the database dirty.

    Raises ``D1RefreshInProgress``, ``D1RateLimited`` and ``D1ValidationError`` before anything is written.
    Blocks for up to about four minutes: call it from a worker thread.
    """
    wanted, on, started = _check_targets(targets), today or shanghai_today(), store.utc_now()
    with d1_guard.single_flight():
        with connect_readonly_with_retry(db_path) as db:
            plan = plan_refresh(db, force_refresh=force_refresh, targets=wanted, today=on, allow_shrink=allow_shrink)
            snapshots = store.load_snapshots(db)
        results: List[Dict[str, Any]] = list(plan.skipped)
        if plan.units:
            ready = d1_guard.admit(plan.units, forced=force_refresh, today=on)
            for unit in plan.units:
                if unit not in ready:
                    results += unit_rows(unit, "skipped_recent", snapshots)
            plan = dataclasses.replace(plan, units=tuple(ready))
            try:
                outcome = fetch_d1(plan, fetchers or D1Fetchers())     # no connection is open here
            finally:
                d1_guard.record(ready)
            with connect_writable_with_retry(db_path, wait_seconds=cfg.WRITE_WAIT_SECONDS) as db:
                results = store_d1(db, plan, outcome) + results
    return {"status": _overall(results), "forced": bool(force_refresh), "started_at": iso_utc(started),
            "finished_at": iso_utc(store.utc_now()), "results": results}


def _check_source(source_key: str) -> cfg.ReadingConfig:
    if source_key not in cfg.READINGS:
        raise D1ValidationError("unknown_source")
    return cfg.READINGS[source_key]


def set_manual_override(db: DatabaseConnector, source_key: str, *, pe_ttm: Any, percentile: Any, as_of_date: Any,
                        source_label: Any, notes: Any = None, today: Optional[date] = None) -> Dict[str, Any]:
    """Store the value typed for one data date, and return the row it belongs to."""
    reading, on = _check_source(source_key), today or shanghai_today()
    pe = round(check_number(pe_ttm, "override_value_invalid", above=0, high=cfg.MAX_PE), 2)
    share = round(check_number(percentile, "override_value_invalid", low=0, high=100), 2)
    if pe <= 0:                                                       # typed below 0.005
        raise D1ValidationError("override_value_invalid")
    day = check_day(as_of_date, "override_date_out_of_range")
    if not 0 <= (on - day).days <= reading.max_age_days:
        raise D1ValidationError("override_date_out_of_range")
    label = str(source_label or "").strip()
    if not 1 <= len(label) <= cfg.MAX_LABEL_CHARS:
        raise D1ValidationError("override_label_invalid")
    store.write_override(db, source_key, day, {"pe_ttm": pe, "percentile": share, "source_label": label,
                                               "notes": check_notes(notes)}, store.utc_now())
    return d1_panel.build_row(db, reading, store.load_snapshots(db).get(source_key), on)


def clear_manual_override(db: DatabaseConnector, source_key: str, *, scope: str = "latest") -> Dict[str, Any]:
    """Remove the latest manual value, or every one of the source with ``scope="all"``."""
    _check_source(source_key)
    if scope not in ("latest", "all"):
        raise D1ValidationError("clear_scope_invalid")
    removed, remaining = store.clear_overrides(db, source_key, latest_only=scope == "latest")
    return {"source_key": source_key, "cleared": removed > 0, "removed": removed, "remaining": remaining}
