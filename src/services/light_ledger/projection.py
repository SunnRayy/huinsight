"""Web entries as rows of ``transactions``, and the holdings that follow (light-web-ledger.md §3.3).

Each active entry owns one ledger row, ``source_event_key = web:<entry id>``, under the source's own name and signs
(AGENTS.md Rules 13 and 26). Only rows that changed are touched, so a row's id and its decision-log links stay.

DuckDB 1.4.3 refuses to set an indexed column (``transaction_date``, ``asset_id``) of a row a decision log points
at, or to remove that row, even in the transaction that cuts the link. So:

- a new entry, or a change on the same day: one transaction, indexed columns left out of the update;
- a new date, a removal: links are cut and committed first, the row changes in a second transaction.

Every refusal happens before ``apply`` is called. When the second transaction fails, the links are put back.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from src.services.light_ledger import derived_holdings, trade_log_links as logs
from src.services.light_ledger.authority import GOLD, SOURCES, web_cutovers
from src.services.light_ledger.clock import app_today
from src.services.light_ledger.ledger import WEB_KEY

logger = logging.getLogger(__name__)

INSERT, UPDATE, REMOVE = "insert", "update", "remove"
_NON_TRADE_TYPES = frozenset({"interest", "vest"})
ENTRY_COLUMNS = ("id", "source_system", "asset_id", "transaction_date", "transaction_type", "quantity", "unit_price",
                 "gross_amount", "commission_fee", "currency", "account", "tax_withheld_shares", "bank_receipt", "memo")
#: Ledger columns an entry sets, apart from the two indexed ones.
_ROW_COLUMNS = ("transaction_type", "quantity", "price_unit", "amount_gross", "amount_net", "commission_fee",
                "currency", "account", "memo", "tax_withheld_shares", "bank_receipt")


@dataclass(frozen=True)
class Change:
    """One ledger row to write. ``entry`` holds the new values (the old ones for a removal)."""
    kind: str
    entry: Mapping[str, Any]
    tx_id: Optional[int] = None
    old_day: Optional[date] = None

    @property
    def cuts_links(self) -> bool:
        return self.kind == REMOVE or (self.kind == UPDATE and (
            self.old_day != self.entry["transaction_date"] or self.entry["transaction_type"] in _NON_TRADE_TYPES))

    @property
    def first_day(self) -> date:
        day = self.entry["transaction_date"]
        return min(day, self.old_day) if self.old_day else day


def ledger_row(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """The entry as its workbook reader would have stored it. Gold: magnitudes. RSU: a sale is negative. The fee
    is always taken off what the owner gets, as ``_normalize_transactions_df`` does."""
    from src.sync.phases._common import _default_account

    source, kind = entry["source_system"], entry["transaction_type"]
    sign = -1 if source != GOLD and kind == "sell" else 1
    gross, fee = sign * Decimal(entry["gross_amount"]), Decimal(entry["commission_fee"] or 0)
    net = (gross + fee if gross < 0 else gross - fee).quantize(Decimal("0.01"))
    return {"transaction_type": kind, "quantity": sign * Decimal(entry["quantity"]),
            "price_unit": entry["unit_price"], "amount_gross": gross, "amount_net": net, "commission_fee": fee,
            "currency": entry["currency"], "account": entry["account"] or _default_account(source),
            "memo": entry["memo"], "tax_withheld_shares": entry["tax_withheld_shares"],
            "bank_receipt": entry["bank_receipt"]}


def active_entries(db, source: str) -> Dict[str, Dict[str, Any]]:
    """``{source_event_key: entry}`` of the entries in force."""
    return {f"{WEB_KEY}{r[0]}": dict(zip(ENTRY_COLUMNS, r)) for r in db.execute(
        f"SELECT {', '.join(ENTRY_COLUMNS)} FROM web_ledger_entries WHERE source_system = ? AND archived_at IS NULL "
        "ORDER BY id", [source]).fetchall()}


def projected_rows(db, source: str) -> Dict[str, Dict[str, Any]]:
    """``{source_event_key: ledger row}`` of the rows web entries own."""
    columns = ("id", "transaction_date", "asset_id", *_ROW_COLUMNS)
    return {r[0]: dict(zip(columns, r[1:])) for r in db.execute(
        f"SELECT source_event_key, {', '.join(columns)} FROM transactions "
        "WHERE source_system = ? AND STARTS_WITH(source_event_key, ?) ORDER BY id", [source, WEB_KEY]).fetchall()}


def tx_id_of(db, source: str, entry_id: int) -> Optional[int]:
    row = db.execute("SELECT id FROM transactions WHERE source_system = ? AND source_event_key = ?",
                     [source, f"{WEB_KEY}{entry_id}"]).fetchone()
    return row[0] if row else None


# ── writing ──────────────────────────────────────────────────────────────────

def apply(db, source: str, changes: Sequence[Change], *, record: Optional[Callable[[], None]] = None,
          rates=None) -> None:
    """Write ``changes`` and everything that follows from them. ``record`` writes the owner's own rows (entry,
    audit, mode) in the same transaction as the ledger rows."""
    cut = [c.tx_id for c in changes if c.cuts_links and c.tx_id is not None]
    linked = logs.linked_logs(db, cut)
    unlinked = logs.holds_links(db, cut)
    if unlinked:
        _transaction(db, lambda: logs.unlink(db, cut))
    try:
        _transaction(db, lambda: _write(db, source, changes, linked, record, rates))
    except Exception:
        if unlinked:
            _transaction(db, lambda: logs.relink(db, linked))
        raise
    _classify_new_assets(db, sorted({c.entry["asset_id"] for c in changes if c.kind == INSERT}))


def _transaction(db, work: Callable[[], Any]) -> None:
    db.execute("BEGIN TRANSACTION")
    try:
        work()
        db.execute("COMMIT")
    except Exception:
        try:
            db.execute("ROLLBACK")
        except Exception:                               # DuckDB has already ended a failed transaction
            logger.debug("light ledger: nothing left to roll back")
        raise


def _write(db, source: str, changes: Sequence[Change], linked: List[logs.LinkedLog],
           record: Optional[Callable[[], None]], rates) -> None:
    if record:
        record()
    for change in changes:
        own = [log for log in linked if log.tx_id == change.tx_id]
        if change.kind == INSERT:
            _insert(db, change.entry)
        elif change.kind == REMOVE:
            db.execute("DELETE FROM transactions WHERE id = ?", [change.tx_id])
            logs.after_removal(db, own)
        else:
            _update(db, change)
            if change.entry["transaction_type"] in _NON_TRADE_TYPES:  # no trade any more: nothing to review
                logs.after_removal(db, own)
                continue
            if change.cuts_links:
                logs.relink(db, own)
            for log in own or logs.linked_logs(db, [change.tx_id]):
                logs.follow_row(db, log, change.entry["transaction_date"])
    for asset_id in sorted({c.entry["asset_id"] for c in changes if c.kind == INSERT}):
        _register(db, source, asset_id)
    if changes:
        _derive(db, source, changes, rates)


def _insert(db, entry: Mapping[str, Any]) -> None:
    row = {"transaction_date": entry["transaction_date"], "asset_id": entry["asset_id"],
           "asset_name": entry["asset_id"], **ledger_row(entry), "source_system": entry["source_system"],
           "source_event_key": f"{WEB_KEY}{entry['id']}"}
    db.execute(f"INSERT INTO transactions ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
               list(row.values()))


def _update(db, change: Change) -> None:
    row = ledger_row(change.entry)
    if change.old_day != change.entry["transaction_date"]:
        row["transaction_date"] = change.entry["transaction_date"]
    db.execute(f"UPDATE transactions SET {', '.join(f'{c} = ?' for c in row)} WHERE id = ?",
               [*row.values(), change.tx_id])


def _register(db, source: str, asset_id: str) -> None:
    """A ticker seen for the first time, as the sync registers one (``_auto_register_new_assets``)."""
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, base_currency, is_active, is_pending) "
               "VALUES (?, ?, ?, TRUE, TRUE) ON CONFLICT (canonical_id) DO NOTHING",
               [asset_id, asset_id, SOURCES[source].currency])
    db.execute("INSERT INTO asset_source_mappings (canonical_id, source_system, source_id, mapping_type) "
               "VALUES (?, ?, ?, 'auto') ON CONFLICT (source_system, source_id) DO NOTHING",
               [asset_id, source, asset_id])


def _classify_new_assets(db, asset_ids: Sequence[str]) -> None:
    """The entry is stored; a class that cannot be found now is found by the next sync."""
    try:
        if asset_ids and db.execute(
                "SELECT 1 FROM asset_registry WHERE is_pending = TRUE AND asset_class IS NULL "
                f"AND canonical_id IN ({', '.join('?' for _ in asset_ids)}) LIMIT 1", list(asset_ids)).fetchone():
            from src.classification.auto_tagger import AutoTagger

            AutoTagger(db).classify_registry(db)
    except Exception as exc:
        logger.warning("light ledger: new asset not classified yet: %s", exc)


def _derive(db, source: str, changes: Sequence[Change], rates) -> None:
    """Holdings, back-dated days, shadow flags and the attribution hint, in that order."""
    from src.sync.phases import rsu_restate

    today, first = app_today(), min(c.first_day for c in changes)
    touched = sorted({c.entry["asset_id"] for c in changes})
    restate = rsu_restate.restate_gold_holdings if source == GOLD else rsu_restate.restate_rsu_holdings
    assets = derived_holdings.derive_holdings(db, source, today, changed=touched, rates=rates)
    for asset_id in touched:
        restate(db, commit=False, min_date=first, changed=asset_id)
        derived_holdings.price_reopened_rows(db, source, asset_id, first)
    derived_holdings.settle_shadows(db, source, today, assets)
    rsu_restate._request_attribution_recompute(db, first.replace(day=1), by=derived_holdings.OWN_PRICE)


# ── the sync's side ──────────────────────────────────────────────────────────

def pending_changes(db, source: str) -> List[Change]:
    """What the ledger lacks or has wrong, compared with the entries in force. Empty when they agree."""
    entries, rows = active_entries(db, source), projected_rows(db, source)
    changes = [Change(REMOVE, row, row["id"]) for key, row in rows.items() if key not in entries]
    for key, entry in entries.items():
        row = rows.get(key)
        if row is None:
            changes.append(Change(INSERT, entry))
        elif (row["transaction_date"] != entry["transaction_date"]
              or any(row[c] != v for c, v in ledger_row(entry).items())):
            changes.append(Change(UPDATE, entry, row["id"], row["transaction_date"]))
    return changes


def project_source_to_pipeline(db, source: str, *, rates=None) -> int:
    """Bring the ledger in line with the web entries; returns how many rows changed. With no difference nothing is
    written, so the source's newest holdings date stays the day of the owner's last entry (§3.3 item 4)."""
    if source not in web_cutovers(db):
        return 0
    changes = pending_changes(db, source)
    if changes:
        apply(db, source, changes, rates=rates)
    return len(changes)
