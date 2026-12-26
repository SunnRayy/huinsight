"""Read-only shared live-row field merge for all 7 V236 proposal entity types.

Shared across all three staging channels (``memo_markdown``, ``mcp_agent``, ``json_import``):
- An omitted key in an incoming partial payload preserves the live row's existing value.
- An explicit ``null`` clears that nullable field and emits ``clears_live_value:<field>``.
- Switching ``cash_earmark.allocation_mode`` clears incompatible old-mode fields before validation.

ZERO SQL write statements live in this module.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.mcp._proposal_entities import ENTITY_TYPES, _anchor_dict, _denom_dict, _group_dict
from src.mcp._proposal_watchers import (
    _earmark_dict,
    _exemption_dict,
    _obligation_dict,
    _thesis_dict,
)
from src.services import ratio_store
from src.services.valuation import d1_store
from src.services.valuation.fetchers.book_value import normalize_ticker
from src.services.watchers import earmarks, exemptions, obligations, theses

_EARMARK_INCOMPATIBLE_BY_MODE: Dict[str, Tuple[str, ...]] = {
    "fixed_amount": ("asset_id", "shares"),
    "linked_asset_amount": ("shares",),
    "linked_asset_shares": ("amount", "currency"),
}

_EF_INCOMPATIBLE_BY_MODE: Dict[str, Tuple[str, ...]] = {
    "unset": ("fixed_amount", "fixed_currency", "linked_asset_ids"),
    "fixed_amount": ("linked_asset_ids",),
    "linked_assets": ("fixed_amount", "fixed_currency"),
}


def clean_earmark_mode_fields(
    payload: Dict[str, Any],
    *,
    prev_mode: Optional[str],
    incoming_keys: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Clear incompatible old-mode fields when switching ``cash_earmark.allocation_mode``."""
    out = dict(payload)
    raw_mode = out.get("allocation_mode")
    new_mode = raw_mode.strip() if isinstance(raw_mode, str) else None
    if not new_mode or prev_mode is None or new_mode == prev_mode:
        return out
    incompatible = _EARMARK_INCOMPATIBLE_BY_MODE.get(new_mode, ())
    explicit = set(incoming_keys) if incoming_keys is not None else None
    for field_name in incompatible:
        if explicit is None or field_name not in explicit:
            out[field_name] = None
    return out


def _positive_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _non_empty_str(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def lookup_live_fields(
    db: Any,
    entity_type: str,
    payload: Mapping[str, Any],
    target_id: Optional[int],
) -> Optional[Dict[str, Any]]:
    if entity_type == "emergency_fund":
        stored = ratio_store.load_denominator(db)
        return None if stored.updated_at is None else _denom_dict(stored.settings)

    if entity_type == "ratio_group":
        key = _non_empty_str(payload.get("group_key"))
        if not key:
            return None
        stored = ratio_store.load_group(db, key)
        return None if stored is None else _group_dict(stored.group)

    if entity_type == "valuation_anchor":
        raw_ticker = _non_empty_str(payload.get("ticker"))
        raw_metric = _non_empty_str(payload.get("metric"))
        if not raw_ticker or not raw_metric:
            return None
        symbol = normalize_ticker(raw_ticker)
        rows = d1_store.load_anchors(db, symbol, raw_metric)
        return None if not rows else _anchor_dict(symbol, raw_metric, rows[0])

    if entity_type == "obligation":
        existing = None
        if target_id is not None:
            row = db.execute(f"SELECT {obligations._COLS} FROM obligations WHERE id = ?", [target_id]).fetchone()
            if row is not None:
                existing = obligations._from_tuple(row)
        else:
            title = _non_empty_str(payload.get("title"))
            category = _non_empty_str(payload.get("category"))
            if title and category:
                rows = [
                    obligations._from_tuple(r)
                    for r in db.execute(
                        f"SELECT {obligations._COLS} FROM obligations WHERE status IN ('active', 'snoozed')"
                    ).fetchall()
                ]
                same_tc = [
                    r for r in rows
                    if r.title.strip().lower() == title.lower() and r.category == category
                ]
                raw_due = payload.get("due_date")
                due_iso = raw_due.isoformat() if isinstance(raw_due, date) else (
                    raw_due.strip()[:10] if isinstance(raw_due, str) and raw_due.strip() else None
                )
                exact = [r for r in same_tc if due_iso and r.due_date.isoformat() == due_iso]
                matches = exact if exact else same_tc
                if len(matches) == 1:
                    existing = matches[0]
        if existing is None:
            return None
        return _obligation_dict({
            "title": existing.title, "category": existing.category, "due_date": existing.due_date,
            "remind_days_before": existing.remind_days_before, "recurrence_months": existing.recurrence_months,
            "asset_id": existing.asset_id, "group_key": existing.group_key, "rule_bucket": existing.rule_bucket,
            "target_quantity": existing.target_quantity, "notes": existing.notes,
        })

    if entity_type == "cash_earmark":
        existing = None
        if target_id is not None:
            row = db.execute(f"SELECT {earmarks._COLS} FROM cash_earmarks WHERE id = ?", [target_id]).fetchone()
            if row is not None:
                existing = earmarks._from_tuple(row)
        else:
            name = _non_empty_str(payload.get("name"))
            if name:
                matches = [
                    earmarks._from_tuple(r)
                    for r in db.execute(
                        f"SELECT {earmarks._COLS} FROM cash_earmarks "
                        "WHERE status = 'active' AND LOWER(TRIM(name)) = LOWER(TRIM(?))",
                        [name],
                    ).fetchall()
                ]
                if len(matches) == 1:
                    existing = matches[0]
        if existing is None:
            return None
        return _earmark_dict({
            "name": existing.name, "purpose": existing.purpose, "category": existing.category,
            "allocation_mode": existing.allocation_mode, "asset_id": existing.asset_id,
            "account_label": existing.account_label, "amount": existing.amount, "currency": existing.currency,
            "shares": existing.shares, "status": existing.status, "deadline_date": existing.deadline_date,
            "obligation_id": existing.obligation_id, "notes": existing.notes,
        })

    if entity_type == "asset_thesis":
        aid = _non_empty_str(payload.get("asset_id"))
        if not aid:
            return None
        existing = theses._fetch_optional(db, aid)
        if existing is None:
            return None
        return _thesis_dict({
            "asset_id": existing.asset_id, "thesis_summary": existing.thesis_summary,
            "invalidation_criteria": existing.invalidation_criteria, "exit_plan": existing.exit_plan,
            "rule_bucket": existing.rule_bucket, "next_review_date": existing.next_review_date,
            "review_cadence_days": existing.review_cadence_days, "anchor_ticker": existing.anchor_ticker,
            "source_memo_id": existing.source_memo_id, "status": existing.status,
        })

    if entity_type == "deviation_exemption":
        existing = None
        if target_id is not None:
            row = db.execute(
                f"SELECT {exemptions._COLS} FROM deviation_exemptions WHERE id = ?", [target_id]
            ).fetchone()
            if row is not None:
                existing = exemptions._from_tuple(row)
        else:
            asset_class = _non_empty_str(payload.get("asset_class"))
            direction = _non_empty_str(payload.get("direction"))
            reason_code = _non_empty_str(payload.get("reason_code"))
            if asset_class and direction and reason_code:
                matches = [
                    exemptions._from_tuple(r)
                    for r in db.execute(
                        f"SELECT {exemptions._COLS} FROM deviation_exemptions "
                        "WHERE is_active = TRUE AND LOWER(asset_class) = LOWER(?) "
                        "AND direction = ? AND reason_code = ?",
                        [asset_class, direction, reason_code],
                    ).fetchall()
                ]
                if len(matches) == 1:
                    existing = matches[0]
        if existing is None:
            return None
        return _exemption_dict({
            "asset_class": existing.asset_class, "direction": existing.direction,
            "max_exempt_drift_pp": existing.max_exempt_drift_pp, "reason_code": existing.reason_code,
            "reason_note": existing.reason_note, "expires_on": existing.expires_on,
            "earmark_id": existing.earmark_id, "obligation_id": existing.obligation_id,
            "is_active": existing.is_active,
        })

    return None


def merge_live_fields(
    entity_type: str, live: Mapping[str, Any], incoming: Mapping[str, Any]
) -> Tuple[Dict[str, Any], List[str]]:
    """``incoming`` over ``live``; a mode switch clears the old mode's fields. Return (payload, warnings)."""
    merged: Dict[str, Any] = {**live, **incoming}
    auto_cleared: set[str] = set()

    downgrading_ef = False
    if entity_type == "cash_earmark":
        live_mode = live.get("allocation_mode")
        merged = clean_earmark_mode_fields(
            merged, prev_mode=live_mode if isinstance(live_mode, str) else None,
            incoming_keys=list(incoming.keys()),
        )
        new_mode = merged.get("allocation_mode")
        if isinstance(new_mode, str) and new_mode != live_mode:
            auto_cleared.update(_EARMARK_INCOMPATIBLE_BY_MODE.get(new_mode, ()))
    elif entity_type == "emergency_fund":
        live_mode = live.get("mode")
        new_mode = merged.get("mode")
        downgrading_ef = isinstance(live_mode, str) and live_mode != "unset" and new_mode == "unset"
        if isinstance(new_mode, str) and new_mode != live_mode:
            for field_name in _EF_INCOMPATIBLE_BY_MODE.get(new_mode, ()):
                if not downgrading_ef:
                    auto_cleared.add(field_name)
                if field_name not in incoming:
                    merged[field_name] = [] if field_name == "linked_asset_ids" else None

    warnings: List[str] = []
    if downgrading_ef:
        warnings.append("downgrades_emergency_fund_to_unset")
        for field_name in _EF_INCOMPATIBLE_BY_MODE["unset"]:
            live_val = live.get(field_name)
            after_val = merged.get(field_name)
            if (after_val is None and live_val is not None) or (
                field_name == "linked_asset_ids"
                and after_val == []
                and isinstance(live_val, list)
                and len(live_val) > 0
            ):
                warnings.append(f"clears_live_value:{field_name}")
    for key, val in incoming.items():
        if val is None and key in live and live[key] is not None and key not in auto_cleared:
            code = f"clears_live_value:{key}"
            if code not in warnings:
                warnings.append(code)

    return merged, warnings


def overlay_one_item(db: Any, raw_item: Any) -> Tuple[Any, List[str]]:
    """Apply live-row field merge to one proposal item; return (item, warnings)."""
    if not isinstance(raw_item, Mapping):
        return raw_item, []
    entity_type = raw_item.get("entity_type")
    incoming = raw_item.get("payload")
    if not isinstance(entity_type, str) or entity_type not in ENTITY_TYPES or not isinstance(incoming, Mapping):
        return raw_item, []

    live = lookup_live_fields(db, entity_type, incoming, _positive_int(raw_item.get("target_id")))
    if live is None:
        return raw_item, []
    merged, warnings = merge_live_fields(entity_type, live, incoming)
    overlaid = dict(raw_item)
    overlaid["payload"] = merged
    return overlaid, warnings


def apply_live_row_overlay(db: Any, raw_items: Sequence[Any]) -> Tuple[List[Any], List[List[str]]]:
    """Apply live-row field merge across a batch of proposal items."""
    out_items: List[Any] = []
    out_warnings: List[List[str]] = []
    for raw in raw_items:
        item, warns = overlay_one_item(db, raw)
        out_items.append(item)
        out_warnings.append(warns)
    return out_items, out_warnings
