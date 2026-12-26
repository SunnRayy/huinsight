"""Record, change and delete gold and RSU trades while the web ledger is the source (light-web-ledger.md §3.1).

Every check runs before the first write: once a link has been cut and committed, a refusal would leave it cut. The
position is therefore replayed with the new entry in it, on paper, before anything is stored.
"""
from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal
from typing import Any, Callable, Dict, List, Mapping, Optional

from src.services.light_ledger import projection
from src.services.light_ledger.authority import GOLD, SOURCES, cutover_date
from src.services.light_ledger.errors import conflict, invalid, not_found
from src.services.light_ledger.inputs import optional_decimal, optional_text, parse_decimal, past_or_today
from src.services.light_ledger.ledger import WEB_KEY, LedgerRow, first_shortfall, held, ledger, signed_units, unit_cost
from src.services.light_ledger.manual_flows_pnl import table_exists

GOLD_ASSET = "ALTS_Paper_Gold"
_RSU_ASSET = re.compile(r"^RSU_[A-Z0-9.-]+$")
_ASSET_ID_MAX = 50                                      # ``transactions.asset_id``
ACCOUNT_MAX = 100
_SHOWN = (*projection.ENTRY_COLUMNS, "created_at", "updated_at")
_AMOUNTS = ("quantity", "unit_price", "gross_amount", "commission_fee", "tax_withheld_shares", "bank_receipt")

SyncRunning = Callable[[], bool]


def refuse_during_sync(is_sync_running_fn: SyncRunning) -> None:
    """Asked again inside the write lock: a sync may have started since the request came in."""
    if is_sync_running_fn():
        raise conflict("ERR_SYNC_IN_PROGRESS", "A sync is running. Try again when it has finished.")


# ── reading ──────────────────────────────────────────────────────────────────

def _shown(row) -> Dict[str, Any]:
    out = dict(zip(_SHOWN, row))
    out.update({k: None if out[k] is None else float(out[k]) for k in _AMOUNTS})
    out.update(transaction_date=out["transaction_date"].isoformat(), created_at=str(out["created_at"]),
               updated_at=str(out["updated_at"]))
    return out


def list_entries(db, source_system: Optional[str] = None, asset_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Entries in force, newest first. Amounts are in the entry's own ``currency``."""
    if not table_exists(db, "web_ledger_entries"):
        return []
    where, params = ["archived_at IS NULL"], []
    for column, value in (("source_system", source_system), ("asset_id", asset_id)):
        if value:
            where.append(f"{column} = ?")
            params.append(value)
    return [_shown(r) for r in db.execute(
        f"SELECT {', '.join(_SHOWN)} FROM web_ledger_entries WHERE {' AND '.join(where)} "
        "ORDER BY transaction_date DESC, id DESC", params).fetchall()]


def _stored(db, entry_id: int) -> Dict[str, Any]:
    row = db.execute(f"SELECT {', '.join(projection.ENTRY_COLUMNS)} FROM web_ledger_entries "
                     "WHERE id = ? AND archived_at IS NULL", [entry_id]).fetchone()
    if row is None:
        raise not_found("ERR_ENTRY_NOT_FOUND", "This entry does not exist.", entry_id=entry_id)
    return dict(zip(projection.ENTRY_COLUMNS, row))


def _public(db, entry_id: int) -> Dict[str, Any]:
    return _shown(db.execute(f"SELECT {', '.join(_SHOWN)} FROM web_ledger_entries WHERE id = ?",
                             [entry_id]).fetchone())


# ── checks ───────────────────────────────────────────────────────────────────

def _source(value: Any) -> str:
    source = str(value or "").strip()
    if source not in SOURCES:
        raise invalid("ERR_INVALID_SOURCE", f"source_system must be one of {', '.join(SOURCES)}.",
                      field="source_system")
    return source


def _require_web_mode(db, source: str) -> date:
    day = cutover_date(db, source)
    if day is None:
        raise conflict("ERR_SOURCE_NOT_IN_WEB_MODE", "This ledger is still kept in the workbook. Switch it to web "
                       "entry first.", source_system=source)
    return day


def _asset(source: str, value: Any) -> str:
    asset_id = str(value or "").strip()
    if source == GOLD:
        good = asset_id == GOLD_ASSET
    else:
        good = bool(_RSU_ASSET.match(asset_id)) and not asset_id.startswith("RSU_RSU_") \
            and len(asset_id) <= _ASSET_ID_MAX
    if not good:
        raise invalid("ERR_INVALID_ASSET", f"asset_id must be {GOLD_ASSET if source == GOLD else 'RSU_ and a ticker'}.",
                      field="asset_id")
    return asset_id


def _check_amounts(source: str, new: Mapping[str, Any]) -> None:
    kind, qty, price = new["transaction_type"], new["quantity"], new["unit_price"]
    gross, fee, withheld = new["gross_amount"], new["commission_fee"], new["tax_withheld_shares"]
    if kind == "interest":
        for field in ("unit_price", "gross_amount", "commission_fee"):
            if new[field] != 0:
                raise invalid("ERR_INVALID_AMOUNT", f"{field} must be 0 for interest paid in gold.", field=field)
    else:
        for field in ("unit_price", "gross_amount"):
            if new[field] <= 0:
                raise invalid("ERR_INVALID_AMOUNT", f"{field} must be above zero.", field=field)
        expected = qty * price
        if abs(gross - expected) > max(Decimal("0.05"), gross * Decimal("0.01")):
            raise invalid("ERR_AMOUNT_PRICE_MISMATCH", "gross_amount does not match quantity times unit_price.",
                          field="gross_amount", gross_amount=float(gross),
                          expected_amount=float(expected.quantize(Decimal("0.01"))))
    if kind == "sell" and fee > gross:
        raise invalid("ERR_INVALID_AMOUNT", "commission_fee is higher than the sale amount.", field="commission_fee")
    if withheld is not None and kind != "vest":
        raise invalid("ERR_INVALID_AMOUNT", "tax_withheld_shares belongs to a vest only.", field="tax_withheld_shares")
    if withheld is not None and withheld > qty:
        raise invalid("ERR_INVALID_AMOUNT", "tax_withheld_shares is more than the shares that vested.",
                      field="tax_withheld_shares")
    if source == GOLD and new["bank_receipt"] is not None:
        raise invalid("ERR_INVALID_AMOUNT", "bank_receipt belongs to RSU entries only.", field="bank_receipt")


def _clean(source: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    spec = SOURCES[source]
    kind = str(body.get("transaction_type") or "").strip().lower()
    if kind not in spec.types:
        raise invalid("ERR_INVALID_TRANSACTION_TYPE", f"transaction_type must be one of {', '.join(spec.types)}.",
                      field="transaction_type")
    currency = str(body.get("currency") or spec.currency).strip().upper()
    if currency != spec.currency:
        raise invalid("ERR_INVALID_CURRENCY", f"This ledger is kept in {spec.currency}.", field="currency")
    zero = Decimal(0) if kind == "interest" else None
    new = {"transaction_date": past_or_today(body.get("transaction_date"), "transaction_date"),
           "transaction_type": kind,
           "quantity": parse_decimal(body.get("quantity"), "quantity", 8, positive=True),
           "unit_price": parse_decimal(body.get("unit_price"), "unit_price", 8, default=zero),
           "gross_amount": parse_decimal(body.get("gross_amount"), "gross_amount", 2, default=zero),
           "commission_fee": parse_decimal(body.get("commission_fee"), "commission_fee", 4, default=Decimal(0)),
           "currency": currency,
           "account": optional_text(body.get("account"), "account", ACCOUNT_MAX),
           "tax_withheld_shares": optional_decimal(body.get("tax_withheld_shares"), "tax_withheld_shares", 8),
           "bank_receipt": optional_decimal(body.get("bank_receipt"), "bank_receipt", 2),
           "memo": optional_text(body.get("memo"), "memo")}
    _check_amounts(source, new)
    return new


def _after_cutover(day: date, cutover: date) -> None:
    if day <= cutover:
        raise invalid("ERR_BEFORE_CUTOVER_DATE", "An entry must be after the day web entry took over.",
                      field="transaction_date", cutover_date=cutover.isoformat())


def _check_position(db, source: str, asset_id: str, new: Optional[Mapping[str, Any]],
                    replaces: Optional[int] = None) -> None:
    """Replay the asset's ledger as it will be: never below zero on any day, and with a cost for what is left."""
    key = f"{WEB_KEY}{replaces}" if replaces is not None else None
    rows = [r for r in ledger(db, source, asset_id).get(asset_id, []) if key is None or r.key != key]
    if new is not None:
        row = projection.ledger_row({**new, "source_system": source, "asset_id": asset_id})
        rows.append(LedgerRow(new["transaction_date"], new["transaction_type"],
                              signed_units(source, new["transaction_type"], float(row["quantity"])),
                              float(row["price_unit"]), float(row["amount_net"]), new["currency"]))
    short = first_shortfall(rows)
    if short is not None:
        row, balance = short
        raise invalid("ERR_INSUFFICIENT_QUANTITY", "More units leave this position than it holds.",
                      field="quantity", on_date=row.day.isoformat(), balance=balance)
    if held(rows) > 0 and unit_cost(source, asset_id, rows) is None:
        raise invalid("ERR_FIFO_COST_UNRESOLVABLE", "No cost can be worked out for what is left of this position.",
                      asset_id=asset_id)


# ── writing ──────────────────────────────────────────────────────────────────

def _json(entry: Optional[Mapping[str, Any]]) -> Optional[str]:
    return None if entry is None else json.dumps({
        k: float(v) if isinstance(v, Decimal) else v.isoformat() if isinstance(v, date) else v
        for k, v in entry.items()}, ensure_ascii=False)


def audit(db, source: str, action: str, *, entry_id: Optional[int] = None, old: Optional[Mapping] = None,
          new: Optional[Mapping] = None) -> None:
    db.execute("INSERT INTO web_ledger_audit (entry_id, source_system, action, old_value, new_value) "
               "VALUES (?, ?, ?, ?, ?)", [entry_id, source, action, _json(old), _json(new)])


def create_entry(db, body: Mapping[str, Any], is_sync_running_fn: SyncRunning) -> Dict[str, Any]:
    refuse_during_sync(is_sync_running_fn)
    source = _source(body.get("source_system"))
    cutover, asset_id = _require_web_mode(db, source), _asset(source, body.get("asset_id"))
    new = _clean(source, body)
    _after_cutover(new["transaction_date"], cutover)
    _check_position(db, source, asset_id, new)
    entry_id = db.execute("SELECT nextval('seq_web_ledger_entries_id')").fetchone()[0]
    entry = {"id": entry_id, "source_system": source, "asset_id": asset_id, **new}

    def record() -> None:
        db.execute(f"INSERT INTO web_ledger_entries ({', '.join(entry)}) VALUES ({', '.join('?' for _ in entry)})",
                   list(entry.values()))
        audit(db, source, "create", entry_id=entry_id, new=entry)

    projection.apply(db, source, [projection.Change(projection.INSERT, entry)], record=record)
    return {"entry": _public(db, entry_id), "position": position(db, source, asset_id)}


def update_entry(db, entry_id: int, body: Mapping[str, Any], is_sync_running_fn: SyncRunning) -> Dict[str, Any]:
    refuse_during_sync(is_sync_running_fn)
    old = _stored(db, entry_id)
    source, asset_id = old["source_system"], old["asset_id"]
    for field in ("source_system", "asset_id"):
        if body.get(field) not in (None, old[field]):
            raise invalid("ERR_IMMUTABLE_FIELD", f"{field} cannot be changed. Delete the entry and record a new one.",
                          field=field)
    cutover, new = _require_web_mode(db, source), _clean(source, body)
    _after_cutover(new["transaction_date"], cutover)
    _check_position(db, source, asset_id, new, replaces=entry_id)
    entry = {**old, **new}

    def record() -> None:
        db.execute(f"UPDATE web_ledger_entries SET {', '.join(f'{c} = ?' for c in new)}, "
                   "updated_at = CURRENT_TIMESTAMP WHERE id = ?", [*new.values(), entry_id])
        audit(db, source, "update", entry_id=entry_id, old=old, new=entry)

    tx_id = projection.tx_id_of(db, source, entry_id)
    change = projection.Change(projection.INSERT, entry) if tx_id is None else \
        projection.Change(projection.UPDATE, entry, tx_id, old["transaction_date"])
    projection.apply(db, source, [change], record=record)
    return {"entry": _public(db, entry_id), "position": position(db, source, asset_id)}


def delete_entry(db, entry_id: int, is_sync_running_fn: SyncRunning) -> Dict[str, Any]:
    refuse_during_sync(is_sync_running_fn)
    old = _stored(db, entry_id)
    source, asset_id = old["source_system"], old["asset_id"]
    _require_web_mode(db, source)
    _check_position(db, source, asset_id, None, replaces=entry_id)

    def record() -> None:
        db.execute("DELETE FROM web_ledger_entries WHERE id = ?", [entry_id])
        audit(db, source, "delete", entry_id=entry_id, old=old)

    tx_id = projection.tx_id_of(db, source, entry_id)
    changes = [] if tx_id is None else [projection.Change(projection.REMOVE, old, tx_id)]
    projection.apply(db, source, changes, record=record)
    return {"id": entry_id, "source_system": source, "asset_id": asset_id, "deleted": True,
            "position": position(db, source, asset_id)}


def position(db, source: str, asset_id: str) -> Dict[str, Any]:
    """What is held after the write, for the form's confirmation."""
    rows = ledger(db, source, asset_id).get(asset_id, [])
    return {"asset_id": asset_id, "quantity": held(rows),
            "unit_cost": unit_cost(source, asset_id, rows), "currency": SOURCES[source].currency}
