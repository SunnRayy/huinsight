"""Record, change and delete the dated flows of a bank asset (light-web-ledger.md §2.1). Writes only
``manual_asset_flows`` and its audit, never ``transactions`` or ``holdings``.

Every check runs before the first write, so a refused request stores nothing. The database allows one opening per
asset on its own as well (V234).
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Callable, Dict, List, Mapping, Optional

from src.services.light_ledger.errors import conflict, invalid, not_found
from src.services.light_ledger.inputs import optional_text, parse_decimal, past_or_today
from src.services.light_ledger.manual_flows_impact import before_after_impact
from src.services.light_ledger.manual_flows_pnl import Flow, bridge_opening

DIRECTIONS = ("opening", "in", "out")
CURRENCIES = ("CNY", "USD", "HKD")
_COLUMNS = "id, asset_id, flow_date, direction, amount, currency, memo, created_at, updated_at"


def flow_rows(db, asset_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """The stored rows as the API shows them, by asset and date."""
    where, params = ("WHERE asset_id = ? ", [asset_id]) if asset_id else ("", [])
    return [_shown(r) for r in db.execute(
        f"SELECT {_COLUMNS} FROM manual_asset_flows {where}ORDER BY asset_id, flow_date, id", params).fetchall()]


def _shown(row) -> Dict[str, Any]:
    return {"id": row[0], "asset_id": row[1], "flow_date": row[2].isoformat(), "direction": row[3],
            "amount": float(row[4]), "currency": row[5], "memo": row[6],
            "created_at": str(row[7]), "updated_at": str(row[8])}


def _one(db, flow_id: int) -> Dict[str, Any]:
    row = db.execute(f"SELECT {_COLUMNS} FROM manual_asset_flows WHERE id = ?", [flow_id]).fetchone()
    if row is None:
        raise not_found("ERR_FLOW_NOT_FOUND", "This cash flow does not exist.", flow_id=flow_id)
    return _shown(row)


# ── checks ───────────────────────────────────────────────────────────────────

def require_known_asset(db, asset_id: Any) -> str:
    key = str(asset_id or "").strip()
    known = key and db.execute(
        "SELECT 1 FROM asset_registry WHERE canonical_id = ? UNION ALL SELECT 1 FROM holdings WHERE asset_id = ? "
        "LIMIT 1", [key, key]).fetchone()
    if not known:
        raise not_found("ERR_ASSET_NOT_FOUND", "This asset does not exist.", asset_id=key or None)
    return key


def is_eligible(db, asset_id: str) -> bool:
    """Bank products only: no reader ledger feeds them, and they are no cash, insurance or property."""
    from src.services.pnl.manual import is_manually_loggable, superseded_override_ids

    has_ledger = asset_id in superseded_override_ids(db, [asset_id])
    return is_manually_loggable(asset_id, has_reader_transactions=has_ledger)


def _clean(body: Mapping[str, Any]) -> Dict[str, Any]:
    direction = str(body.get("direction") or "").strip().lower()
    if direction not in DIRECTIONS:
        raise invalid("ERR_INVALID_DIRECTION", "direction must be opening, in or out.", field="direction")
    currency = str(body.get("currency") or "CNY").strip().upper()
    if currency not in CURRENCIES:
        raise invalid("ERR_INVALID_CURRENCY", f"currency must be one of {', '.join(CURRENCIES)}.", field="currency")
    return {"flow_date": past_or_today(body.get("flow_date"), "flow_date"), "direction": direction,
            "amount": parse_decimal(body.get("amount"), "amount", 2, positive=True), "currency": currency,
            "memo": optional_text(body.get("memo"), "memo")}


def _bridge(db, asset_id: str) -> Optional[Flow]:
    from src.services.pnl.manual import load_manual_overrides

    return bridge_opening(load_manual_overrides(db).get(asset_id))


def _check_dates(db, asset_id: str, others: List[Dict[str, Any]], new: Mapping[str, Any]) -> None:
    """The asset's rows with ``new`` among them: one opening, and every flow after it."""
    opening = next((r for r in others if r["direction"] == "opening"), None)
    if new["direction"] == "opening":
        if opening is not None:
            raise conflict("ERR_OPENING_ALREADY_EXISTS", "This asset already has an opening balance.",
                           opening_flow_id=opening["id"], opening_date=opening["flow_date"])
        early = [r["flow_date"] for r in others if date.fromisoformat(r["flow_date"]) <= new["flow_date"]]
        if early:
            raise invalid("ERR_FLOW_BEFORE_OPENING", "A recorded cash flow is on or before this opening date.",
                          opening_date=new["flow_date"].isoformat(), earliest_flow_date=min(early))
        return
    if opening is not None:
        opened: Optional[date] = date.fromisoformat(opening["flow_date"])
    else:
        bridge = _bridge(db, asset_id)
        opened = bridge.day if bridge else None
    if opened is None:
        raise invalid("ERR_OPENING_REQUIRED", "Record the opening balance of this asset first.", asset_id=asset_id)
    if new["flow_date"] <= opened:
        raise invalid("ERR_FLOW_BEFORE_OPENING", "A cash flow must be after the opening date.",
                      opening_date=opened.isoformat())


def _require_baseline_without(db, asset_id: str, others: List[Dict[str, Any]]) -> None:
    """The opening may go only when no flow is left, or when a cost logged under "Log P&L" takes its place."""
    if others and _bridge(db, asset_id) is None:
        raise conflict("ERR_OPENING_REQUIRED_FOR_FLOWS",
                       "Delete the other cash flows of this asset before its opening balance.",
                       remaining_flow_count=len(others))


# ── writes ───────────────────────────────────────────────────────────────────

def _audit(db, flow_id: int, asset_id: str, action: str, old: Optional[dict], new: Optional[dict]) -> None:
    db.execute("INSERT INTO manual_asset_flow_audit (flow_id, asset_id, action, old_value, new_value) "
               "VALUES (?, ?, ?, ?, ?)",
               [flow_id, asset_id, action, *(None if v is None else json.dumps(v, ensure_ascii=False)
                                             for v in (old, new))])


def _attribution_from(db, *days: str) -> None:
    """Months already stored are recomputed at the next sync, from the earliest one this write touches."""
    from src.sync.phases.rsu_restate import _request_attribution_recompute

    _request_attribution_recompute(db, date.fromisoformat(min(days)).replace(day=1), by="manual_flows")


def in_transaction(db, work: Callable[[], Any]) -> Any:
    db.execute("BEGIN TRANSACTION")
    try:
        result = work()
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    return result


def create_flow(db, body: Mapping[str, Any]) -> Dict[str, Any]:
    asset_id = require_known_asset(db, body.get("asset_id"))
    if not is_eligible(db, asset_id):
        raise invalid("ERR_ASSET_NOT_ELIGIBLE", "Cash flows can be recorded for bank products only.",
                      asset_id=asset_id)
    new, others = _clean(body), flow_rows(db, asset_id)
    _check_dates(db, asset_id, others, new)
    starts = new["direction"] == "opening" or not others          # dated flows begin to count for this asset

    def work() -> Dict[str, Any]:
        flow_id = db.execute(
            "INSERT INTO manual_asset_flows (asset_id, flow_date, direction, amount, currency, memo) "
            "VALUES (?, ?, ?, ?, ?, ?) RETURNING id", [asset_id, *new.values()]).fetchone()[0]
        stored = _one(db, flow_id)
        _audit(db, flow_id, asset_id, "create", None, stored)
        _attribution_from(db, stored["flow_date"])
        return stored

    stored = in_transaction(db, work)
    return {"flow": stored, "before_after_impact": before_after_impact(db, asset_id) if starts else None}


def update_flow(db, flow_id: int, body: Mapping[str, Any]) -> Dict[str, Any]:
    old = _one(db, flow_id)
    asset_id = old["asset_id"]
    if body.get("asset_id") not in (None, asset_id):
        raise invalid("ERR_IMMUTABLE_FIELD", "The asset of a cash flow cannot be changed.", field="asset_id")
    new = _clean(body)
    others = [r for r in flow_rows(db, asset_id) if r["id"] != flow_id]
    if old["direction"] == "opening" and new["direction"] != "opening":
        _require_baseline_without(db, asset_id, others)
    _check_dates(db, asset_id, others, new)

    def work() -> Dict[str, Any]:
        db.execute("UPDATE manual_asset_flows SET flow_date = ?, direction = ?, amount = ?, currency = ?, memo = ?, "
                   "updated_at = CURRENT_TIMESTAMP WHERE id = ?", [*new.values(), flow_id])
        stored = _one(db, flow_id)
        if stored["direction"] == "opening":
            db.execute(
                "DELETE FROM cash_flow_tags WHERE source_table = 'manual_asset_flows' AND source_row_key = ?",
                [str(flow_id)],
            )
        elif stored["flow_date"] != old["flow_date"]:
            db.execute(
                "UPDATE cash_flow_tags SET flow_date = ? "
                "WHERE source_table = 'manual_asset_flows' AND source_row_key = ?",
                [stored["flow_date"], str(flow_id)],
            )
        _audit(db, flow_id, asset_id, "update", old, stored)
        _attribution_from(db, old["flow_date"], stored["flow_date"])
        return stored

    return {"flow": in_transaction(db, work), "before_after_impact": None}


def delete_flow(db, flow_id: int) -> Dict[str, Any]:
    old = _one(db, flow_id)
    asset_id = old["asset_id"]
    if old["direction"] == "opening":
        _require_baseline_without(db, asset_id, [r for r in flow_rows(db, asset_id) if r["id"] != flow_id])

    def work() -> None:
        db.execute("DELETE FROM manual_asset_flows WHERE id = ?", [flow_id])
        db.execute(
            "DELETE FROM cash_flow_tags WHERE source_table = 'manual_asset_flows' AND source_row_key = ?",
            [str(flow_id)],
        )
        _audit(db, flow_id, asset_id, "delete", old, None)
        _attribution_from(db, old["flow_date"])

    in_transaction(db, work)
    return {"id": flow_id, "asset_id": asset_id, "deleted": True}
