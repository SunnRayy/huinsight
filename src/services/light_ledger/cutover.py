"""Hand the gold or RSU ledger from its workbook to the web, and back (light-web-ledger.md §3.2).

One writer at a time (AGENTS.md Rule 18). The ledger rows up to the cut-over date stay as the workbook left them;
web entries come after it. Every check runs before the first write.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from src.services.light_ledger import projection
from src.services.light_ledger.authority import SOURCES, LedgerSource
from src.services.light_ledger.clock import app_today
from src.services.light_ledger.errors import conflict, invalid, not_found
from src.services.light_ledger.inputs import optional_text, parse_date
from src.services.light_ledger.ledger import WEB_KEY, held, ledger
from src.services.light_ledger.manual_flows_pnl import table_exists
from src.services.light_ledger.web_ledger import SyncRunning, audit, refuse_during_sync


# ── status ───────────────────────────────────────────────────────────────────

def _holding_quantities(db, source: str) -> Dict[str, float]:
    """Units per asset on its newest active row."""
    return {a: float(q or 0) for a, q in db.execute(
        "SELECT asset_id, quantity FROM holdings WHERE source_system = ? AND is_shadow = FALSE "
        "QUALIFY ROW_NUMBER() OVER (PARTITION BY asset_id ORDER BY snapshot_date DESC, id DESC) = 1",
        [source]).fetchall()}


def _db_clock_offset(db) -> timedelta:
    """Offset between local ``datetime.now()`` (``uploaded_at``) and DuckDB ``CURRENT_TIMESTAMP``
    (``sync_timestamp``). Zero when both share a timezone; equals the TZ gap when one is UTC and the other local."""
    db_now = db.execute("SELECT CAST(CURRENT_TIMESTAMP AS TIMESTAMP)").fetchone()[0]
    if not isinstance(db_now, datetime):
        return timedelta(0)
    gap_minutes = round((datetime.now() - db_now.replace(tzinfo=None)).total_seconds() / 900) * 15
    return timedelta(minutes=gap_minutes) if abs(gap_minutes) >= 15 else timedelta(0)


def _upload_newer_than_sync(db, uploaded: Any, synced: Any) -> bool:
    if synced is None:
        return True
    up = datetime.fromisoformat(uploaded) if isinstance(uploaded, str) else uploaded
    sy = datetime.fromisoformat(synced) if isinstance(synced, str) else synced
    if up.tzinfo is not None or sy.tzinfo is not None:
        return up.astimezone(timezone.utc) > sy.astimezone(timezone.utc)
    return (up - _db_clock_offset(db)) > sy


def _unsynced_upload(db, spec: LedgerSource) -> Optional[str]:
    """When a valid workbook came in after the reader's last sync: that upload's time, else None."""
    if not table_exists(db, "source_upload_history"):
        return None
    uploaded = db.execute("SELECT MAX(uploaded_at) FROM source_upload_history WHERE reader = ? "
                          "AND COALESCE(is_valid, TRUE)", [spec.reader_key]).fetchone()[0]
    if uploaded is None:
        return None
    synced = db.execute("SELECT MAX(sync_timestamp) FROM sync_audit_logs WHERE source_system = ? "
                        "AND conflict_type = 'reader_insert'", [spec.source_system]).fetchone()[0]
    return str(uploaded) if _upload_newer_than_sync(db, uploaded, synced) else None


def _parity(db, spec: LedgerSource) -> List[Dict[str, Any]]:
    """Ledger units against holdings units, per asset with either."""
    books = {a: held(rows) for a, rows in ledger(db, spec.source_system).items()}
    holds = _holding_quantities(db, spec.source_system)
    out = []
    for asset_id in sorted(set(books) | set(holds)):
        in_ledger, in_holdings = books.get(asset_id, 0.0), holds.get(asset_id, 0.0)
        gap = round(in_ledger - in_holdings, 8)
        out.append({"asset_id": asset_id, "ledger_qty": in_ledger, "current_holding_qty": in_holdings,
                    "difference": gap, "qty_mismatch": abs(gap) >= float(spec.quantity_tolerance)})
    return out


def source_status(db, source: str) -> Dict[str, Any]:
    spec = SOURCES[source]
    row = None
    if table_exists(db, "ledger_source_authority"):
        row = db.execute("SELECT mode, cutover_date, cutover_at, note FROM ledger_source_authority "
                         "WHERE source_system = ?", [source]).fetchone()
    mode, day, at, note = row or ("excel", None, None, None)
    history = db.execute(
        "SELECT COUNT(*), MAX(transaction_date) FROM transactions WHERE source_system = ? "
        "AND NOT COALESCE(STARTS_WITH(source_event_key, ?), FALSE)", [source, WEB_KEY]).fetchone()
    assets = _parity(db, spec)
    web = mode == "web"
    return {
        "source_system": source, "mode": mode,
        "cutover_date": day.isoformat() if web and day else None, "cutover_at": str(at) if web and at else None,
        "note": note, "historical_tx_count": history[0],
        "web_entry_count": len(projection.active_entries(db, source)) if row else 0,
        "latest_historical_tx_date": history[1].isoformat() if history[1] else None,
        "ledger_qty": round(sum(a["ledger_qty"] for a in assets), 8),
        "current_holding_qty": round(sum(a["current_holding_qty"] for a in assets), 8),
        "qty_mismatch": any(a["qty_mismatch"] for a in assets),
        "unsynced_upload_exists": _unsynced_upload(db, spec) is not None,
        "current_holding_asset_ids": [a["asset_id"] for a in assets if a["current_holding_qty"]],
        "assets": assets,
    }


def authority_status(db) -> Dict[str, Any]:
    return {"today": app_today().isoformat(), "sources": [source_status(db, s) for s in SOURCES]}


# ── transitions ──────────────────────────────────────────────────────────────

def _known(source: str) -> str:
    if source not in SOURCES:
        raise not_found("ERR_SOURCE_NOT_FOUND", f"source_system must be one of {', '.join(SOURCES)}.",
                        source_system=source)
    return source


def _set_mode(db, source: str, mode: str, day: Optional[date], note: Optional[str]) -> None:
    db.execute(
        """INSERT INTO ledger_source_authority (source_system, mode, cutover_date, cutover_at, note, updated_at)
           VALUES (?, ?, ?, CASE WHEN ? = 'web' THEN CURRENT_TIMESTAMP END, ?, CURRENT_TIMESTAMP)
           ON CONFLICT (source_system) DO UPDATE SET mode = EXCLUDED.mode, cutover_date = EXCLUDED.cutover_date,
               cutover_at = EXCLUDED.cutover_at, note = EXCLUDED.note, updated_at = EXCLUDED.updated_at""",
        [source, mode, day, mode, note])


def cut_over(db, source_system: str, body: Mapping[str, Any], is_sync_running_fn: SyncRunning) -> Dict[str, Any]:
    refuse_during_sync(is_sync_running_fn)
    source = _known(source_system)
    before = source_status(db, source)
    if before["mode"] == "web":
        raise conflict("ERR_ALREADY_IN_WEB_MODE", "This ledger is already kept on the web.",
                       cutover_date=before["cutover_date"])
    day, today = parse_date(body.get("cutover_date"), "cutover_date"), app_today()
    latest = before["latest_historical_tx_date"]
    if day > today or (latest and day < date.fromisoformat(latest)):
        raise invalid("ERR_INVALID_CUTOVER_DATE", "The cut-over date must lie between the last recorded trade and "
                      "today.", field="cutover_date", latest_historical_tx_date=latest, today=today.isoformat())
    note = optional_text(body.get("note"), "note")
    if before["unsynced_upload_exists"]:
        raise conflict("ERR_UNSYNCED_UPLOAD_EXISTS", "A newer workbook was uploaded and not synced yet. Run a sync "
                       "first.", uploaded_at=_unsynced_upload(db, SOURCES[source]))
    if before["qty_mismatch"] and body.get("acknowledge_mismatch") is not True:
        raise invalid("ERR_CUTOVER_QTY_MISMATCH", "The ledger and the holdings disagree on how much is held.",
                      ledger_qty=before["ledger_qty"], current_holding_qty=before["current_holding_qty"],
                      assets=[a for a in before["assets"] if a["qty_mismatch"]])

    def record() -> None:
        _set_mode(db, source, "web", day, note)
        audit(db, source, "cutover_to_web", old={"mode": "excel"},
              new={"mode": "web", "cutover_date": day, "note": note,
                   "acknowledged_mismatch": before["qty_mismatch"]})

    projection.apply(db, source, [], record=record)
    return source_status(db, source)


def revert(db, source_system: str, body: Mapping[str, Any], is_sync_running_fn: SyncRunning) -> Dict[str, Any]:
    """Back to the workbook. Web entries are archived and their ledger rows removed; what the workbook had stays."""
    refuse_during_sync(is_sync_running_fn)
    source = _known(source_system)
    before = source_status(db, source)
    if before["mode"] != "web":
        raise conflict("ERR_SOURCE_NOT_IN_WEB_MODE", "This ledger is already kept in the workbook.",
                       source_system=source)
    entries = before["web_entry_count"]
    if entries and body.get("confirm_drop_web_projection") is not True:
        raise conflict("ERR_WEB_ENTRIES_EXIST", "Entries recorded on the web would leave the ledger.",
                       web_entry_count=entries)
    note = optional_text(body.get("note"), "note")
    changes = [projection.Change(projection.REMOVE, row, row["id"])
               for row in projection.projected_rows(db, source).values()]

    def record() -> None:
        db.execute("UPDATE web_ledger_entries SET archived_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP "
                   "WHERE source_system = ? AND archived_at IS NULL", [source])
        _set_mode(db, source, "excel", None, note)
        audit(db, source, "revert_to_excel",
              old={"mode": "web", "cutover_date": before["cutover_date"]},
              new={"mode": "excel", "archived_entry_count": entries, "note": note})

    projection.apply(db, source, changes, record=record)
    return {**source_status(db, source), "archived_entry_count": entries}
