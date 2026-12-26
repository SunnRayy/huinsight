"""Read-only canonical validation & live-DB diff for the 4 watcher proposal entity types.

ZERO SQL write statements live in this module: it only reads live watcher tables to compute
``create`` / ``update`` / ``duplicate_skip`` / ``conflict`` diffs and ``existing_snapshot``.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional, Tuple

from src.services.watchers import earmarks, exemptions, obligations, theses
from src.services.watchers._common import QTY_TOL, ZERO, load_active_holding_quantities

DiffTuple = Tuple[str, str, Optional[Dict[str, Any]], Dict[str, Any], List[str]]


def _obligation_dict(d: Mapping[str, Any]) -> Dict[str, Any]:
    due = d["due_date"]
    qty = d.get("target_quantity")
    return {
        "title": d["title"],
        "category": d["category"],
        "due_date": due.isoformat() if isinstance(due, date) else str(due)[:10],
        "remind_days_before": int(d["remind_days_before"]),
        "recurrence_months": d.get("recurrence_months"),
        "asset_id": d.get("asset_id"),
        "group_key": d.get("group_key"),
        "rule_bucket": d.get("rule_bucket"),
        "target_quantity": float(Decimal(str(qty))) + 0.0 if qty is not None else None,
        "notes": d.get("notes"),
    }


def _earmark_dict(d: Mapping[str, Any]) -> Dict[str, Any]:
    dl = d.get("deadline_date")
    amt, sh = d.get("amount"), d.get("shares")
    return {
        "name": d["name"],
        "purpose": d["purpose"],
        "category": d["category"],
        "allocation_mode": d["allocation_mode"],
        "asset_id": d.get("asset_id"),
        "account_label": d.get("account_label"),
        "amount": float(Decimal(str(amt))) + 0.0 if amt is not None else None,
        "currency": d.get("currency"),
        "shares": float(Decimal(str(sh))) + 0.0 if sh is not None else None,
        "status": d["status"],
        "deadline_date": dl.isoformat() if isinstance(dl, date) else (str(dl)[:10] if dl else None),
        "obligation_id": d.get("obligation_id"),
        "notes": d.get("notes"),
    }


def _thesis_dict(d: Mapping[str, Any]) -> Dict[str, Any]:
    nxt = d.get("next_review_date")
    return {
        "asset_id": d["asset_id"],
        "thesis_summary": d["thesis_summary"],
        "invalidation_criteria": d["invalidation_criteria"],
        "exit_plan": d.get("exit_plan"),
        "rule_bucket": d.get("rule_bucket"),
        "next_review_date": nxt.isoformat() if isinstance(nxt, date) else (str(nxt)[:10] if nxt else None),
        "review_cadence_days": d.get("review_cadence_days"),
        "anchor_ticker": d.get("anchor_ticker"),
        "source_memo_id": d.get("source_memo_id"),
        "status": d["status"],
    }


def _exemption_dict(d: Mapping[str, Any]) -> Dict[str, Any]:
    exp = d.get("expires_on")
    cap = d.get("max_exempt_drift_pp")
    return {
        "asset_class": d["asset_class"],
        "direction": d["direction"],
        "max_exempt_drift_pp": float(Decimal(str(cap))) + 0.0 if cap is not None else None,
        "reason_code": d["reason_code"],
        "reason_note": d["reason_note"],
        "expires_on": exp.isoformat() if isinstance(exp, date) else (str(exp)[:10] if exp else None),
        "earmark_id": d.get("earmark_id"),
        "obligation_id": d.get("obligation_id"),
        "is_active": bool(d["is_active"]),
    }


def eval_obligation(db: Any, payload: Mapping[str, Any], target_id: Optional[int], today: date) -> DiffTuple:
    existing = None
    if target_id is not None:
        row = db.execute(f"SELECT {obligations._COLS} FROM obligations WHERE id = ?", [target_id]).fetchone()
        if row is None:
            clean = obligations.validate_obligation_payload(payload, default_remind=14)
            norm = _obligation_dict(clean)
            return f"id:{target_id}", "conflict", None, norm, ["target_not_found"]
        existing = obligations._from_tuple(row)
        target_key = f"id:{existing.id}"
    else:
        probe = obligations.validate_obligation_payload(payload, default_remind=14)
        rows = [
            obligations._from_tuple(r)
            for r in db.execute(
                f"SELECT {obligations._COLS} FROM obligations WHERE status IN ('active', 'snoozed')"
            ).fetchall()
        ]
        exact = [
            r for r in rows
            if r.title.strip().lower() == probe["title"].lower()
            and r.category == probe["category"]
            and r.due_date == probe["due_date"]
        ]
        matches = exact if exact else [
            r for r in rows
            if r.title.strip().lower() == probe["title"].lower() and r.category == probe["category"]
        ]
        if len(matches) > 1:
            norm = _obligation_dict(probe)
            return f"natural:{probe['title'].lower()}|{probe['category']}", "conflict", None, norm, ["ambiguous_match"]
        if len(matches) == 1:
            existing = matches[0]
            target_key = f"id:{existing.id}"
        else:
            target_key = f"natural:{probe['title'].lower()}|{probe['category']}|{probe['due_date'].isoformat()}"

    default_remind = existing.remind_days_before if existing is not None else 14
    clean = obligations.validate_obligation_payload(payload, default_remind=default_remind)
    if (
        existing is not None
        and existing.status == "snoozed"
        and clean["category"] in obligations.HARD_CATEGORIES
        and clean["due_date"] >= today
        and existing.snoozed_until is not None
        and existing.snoozed_until > clean["due_date"]
    ):
        raise obligations.WatcherValidationError("obligation_snooze_past_deadline")

    norm = _obligation_dict(clean)
    if existing is None:
        return target_key, "create", None, norm, []
    snap = _obligation_dict({
        "title": existing.title, "category": existing.category, "due_date": existing.due_date,
        "remind_days_before": existing.remind_days_before, "recurrence_months": existing.recurrence_months,
        "asset_id": existing.asset_id, "group_key": existing.group_key, "rule_bucket": existing.rule_bucket,
        "target_quantity": existing.target_quantity, "notes": existing.notes,
    })
    action = "duplicate_skip" if norm == snap else "update"
    return target_key, action, {**snap, "id": existing.id, "status": existing.status}, norm, []


def eval_cash_earmark(db: Any, payload: Mapping[str, Any], target_id: Optional[int]) -> DiffTuple:
    existing = None
    if target_id is not None:
        row = db.execute(f"SELECT {earmarks._COLS} FROM cash_earmarks WHERE id = ?", [target_id]).fetchone()
        if row is None:
            clean = earmarks.validate_earmark_payload(payload, default_status="active")
            norm = _earmark_dict(clean)
            return f"id:{target_id}", "conflict", None, norm, ["target_not_found"]
        existing = earmarks._from_tuple(row)
        target_key = f"id:{existing.id}"
    else:
        probe = earmarks.validate_earmark_payload(payload, default_status="active")
        matches = [
            earmarks._from_tuple(r)
            for r in db.execute(
                f"SELECT {earmarks._COLS} FROM cash_earmarks WHERE status = 'active' AND LOWER(TRIM(name)) = LOWER(TRIM(?))",
                [probe["name"]],
            ).fetchall()
        ]
        if len(matches) > 1:
            norm = _earmark_dict(probe)
            return f"natural:{probe['name'].lower()}", "conflict", None, norm, ["ambiguous_match"]
        if len(matches) == 1:
            existing = matches[0]
            target_key = f"id:{existing.id}"
        else:
            target_key = f"natural:{probe['name'].lower()}"

    clean = earmarks.validate_earmark_payload(payload, default_status=existing.status if existing else "active")
    norm = _earmark_dict(clean)
    snap_out = None
    if existing is not None:
        snap = _earmark_dict({
            "name": existing.name, "purpose": existing.purpose, "category": existing.category,
            "allocation_mode": existing.allocation_mode, "asset_id": existing.asset_id,
            "account_label": existing.account_label, "amount": existing.amount, "currency": existing.currency,
            "shares": existing.shares, "status": existing.status, "deadline_date": existing.deadline_date,
            "obligation_id": existing.obligation_id, "notes": existing.notes,
        })
        snap_out = {**snap, "id": existing.id}

    if (
        clean["allocation_mode"] in ("linked_asset_amount", "linked_asset_shares")
        and clean["status"] == "active"
        and clean["asset_id"]
    ):
        qty_map = load_active_holding_quantities(db)
        held_qty = qty_map.get(clean["asset_id"], (ZERO, None, None))[0]
        if held_qty <= QTY_TOL:
            return target_key, "conflict", snap_out, norm, ["earmark_asset_not_held"]

    if existing is None:
        return target_key, "create", None, norm, []
    action = "duplicate_skip" if norm == snap else "update"
    return target_key, action, snap_out, norm, []


def eval_asset_thesis(db: Any, payload: Mapping[str, Any], today: date) -> DiffTuple:
    raw_id = payload.get("asset_id")
    existing = theses._fetch_optional(db, raw_id.strip()) if isinstance(raw_id, str) and raw_id.strip() else None
    clean = theses.validate_thesis_payload(
        raw_id, payload, default_status=existing.status if existing is not None else "active", today=today
    )
    norm = _thesis_dict(clean)
    raw_next = payload.get("next_review_date")
    explicit_next = raw_next is not None and (not isinstance(raw_next, str) or bool(raw_next.strip()))
    auto_derived_next = (not explicit_next) and (clean["review_cadence_days"] is not None)
    cmp_norm = {k: v for k, v in norm.items() if not (auto_derived_next and k == "next_review_date")}
    if existing is None:
        return clean["asset_id"], "create", None, norm, []
    snap = _thesis_dict({
        "asset_id": existing.asset_id, "thesis_summary": existing.thesis_summary,
        "invalidation_criteria": existing.invalidation_criteria, "exit_plan": existing.exit_plan,
        "rule_bucket": existing.rule_bucket, "next_review_date": existing.next_review_date,
        "review_cadence_days": existing.review_cadence_days, "anchor_ticker": existing.anchor_ticker,
        "source_memo_id": existing.source_memo_id, "status": existing.status,
    })
    cmp_snap = {k: v for k, v in snap.items() if not (auto_derived_next and k == "next_review_date")}
    action = "duplicate_skip" if cmp_norm == cmp_snap else "update"
    return clean["asset_id"], action, snap, norm, []


def eval_deviation_exemption(db: Any, payload: Mapping[str, Any], target_id: Optional[int]) -> DiffTuple:
    existing = None
    if target_id is not None:
        row = db.execute(f"SELECT {exemptions._COLS} FROM deviation_exemptions WHERE id = ?", [target_id]).fetchone()
        if row is None:
            clean = exemptions.validate_exemption_payload(db, payload, default_active=True)
            norm = _exemption_dict(clean)
            return f"id:{target_id}", "conflict", None, norm, ["target_not_found"]
        existing = exemptions._from_tuple(row)
        target_key = f"id:{existing.id}"
    else:
        probe = exemptions.validate_exemption_payload(db, payload, default_active=True)
        matches = [
            exemptions._from_tuple(r)
            for r in db.execute(
                f"SELECT {exemptions._COLS} FROM deviation_exemptions "
                "WHERE is_active = TRUE AND LOWER(asset_class) = LOWER(?) AND direction = ? AND reason_code = ?",
                [probe["asset_class"], probe["direction"], probe["reason_code"]],
            ).fetchall()
        ]
        if len(matches) > 1:
            norm = _exemption_dict(probe)
            key = f"natural:{probe['asset_class'].lower()}|{probe['direction']}|{probe['reason_code']}"
            return key, "conflict", None, norm, ["ambiguous_match"]
        if len(matches) == 1:
            existing = matches[0]
            target_key = f"id:{existing.id}"
        else:
            target_key = f"natural:{probe['asset_class'].lower()}|{probe['direction']}|{probe['reason_code']}"

    clean = exemptions.validate_exemption_payload(db, payload, default_active=existing.is_active if existing else True)
    norm = _exemption_dict(clean)
    if existing is None:
        return target_key, "create", None, norm, []
    snap = _exemption_dict({
        "asset_class": existing.asset_class, "direction": existing.direction,
        "max_exempt_drift_pp": existing.max_exempt_drift_pp, "reason_code": existing.reason_code,
        "reason_note": existing.reason_note, "expires_on": existing.expires_on,
        "earmark_id": existing.earmark_id, "obligation_id": existing.obligation_id,
        "is_active": existing.is_active,
    })
    action = "duplicate_skip" if norm == snap else "update"
    return target_key, action, {**snap, "id": existing.id}, norm, []
