"""Obligations & deadlines watcher domain service (docs/api-specs/rules-and-watchers.md A2, R6)."""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional

from src.database.connector import DatabaseConnector
from src.services.watchers._common import (
    MAX_DECIMAL_QTY, VALID_RULE_BUCKETS, ZERO, WatcherConflictError, WatcherNotFoundError,
    WatcherValidationError, app_today, as_date, check_bool, check_day, check_decimal, check_enum,
    check_int, check_notes, check_text, iso_day, iso_utc, load_asset_names, transaction, utc_now,
)

OBLIGATION_CATEGORIES = frozenset({
    "hard_deadline", "review_calendar", "standing_order", "compliance_window", "system_task",
})
HARD_CATEGORIES = frozenset({"hard_deadline", "compliance_window"})
OBLIGATION_ACTIONS = frozenset({"complete", "snooze", "cancel", "reopen"})
LIST_STATUS_FILTERS = frozenset({"active", "closed", "all"})
OBLIGATIONS_LINK = "/advisor/strategy?tab=watch-desk&section=obligations"

_MAX_SNOOZE_DAYS = 365
_URGENCY_ORDER = {"overdue": 0, "due_soon": 1, "upcoming": 2, "snoozed": 3, "closed": 4}
_COLS = (
    "id, title, category, due_date, remind_days_before, status, snoozed_until, "
    "recurrence_months, recurrence_anchor_day, parent_obligation_id, asset_id, "
    "group_key, rule_bucket, target_quantity, notes, completed_at, created_at, updated_at"
)


@dataclass(frozen=True)
class _Row:
    id: int
    title: str
    category: str
    due_date: date
    remind_days_before: int
    status: str
    snoozed_until: Optional[date]
    recurrence_months: Optional[int]
    recurrence_anchor_day: Optional[int]
    parent_obligation_id: Optional[int]
    asset_id: Optional[str]
    group_key: Optional[str]
    rule_bucket: Optional[str]
    target_quantity: Optional[Decimal]
    notes: Optional[str]
    completed_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


def _from_tuple(r: tuple) -> _Row:
    return _Row(
        int(r[0]), str(r[1]), str(r[2]), as_date(r[3]),  # type: ignore[arg-type]
        int(r[4]), str(r[5]), as_date(r[6]),
        int(r[7]) if r[7] is not None else None,
        int(r[8]) if r[8] is not None else None,
        int(r[9]) if r[9] is not None else None,
        str(r[10]) if r[10] is not None else None,
        str(r[11]) if r[11] is not None else None,
        str(r[12]) if r[12] is not None else None,
        Decimal(str(r[13])) if r[13] is not None else None,
        str(r[14]) if r[14] is not None else None,
        r[15], r[16], r[17],
    )


def _fetch_one(db: DatabaseConnector, obligation_id: int) -> _Row:
    row = db.execute(f"SELECT {_COLS} FROM obligations WHERE id = ?", [obligation_id]).fetchone()
    if row is None:
        raise WatcherNotFoundError("obligation_not_found")
    return _from_tuple(row)


def _compute_urgency(row: _Row, today: date) -> tuple[str, bool, int]:
    days_until_due = (row.due_date - today).days
    snooze_expired = row.status == "snoozed" and row.snoozed_until is not None and row.snoozed_until <= today
    if row.status in ("completed", "cancelled"):
        return "closed", False, days_until_due
    snooze_active = (
        row.status == "snoozed"
        and row.snoozed_until is not None
        and row.snoozed_until > today
        and not (row.category in HARD_CATEGORIES and row.due_date >= today and row.snoozed_until > row.due_date)
    )
    if snooze_active:
        return "snoozed", False, days_until_due
    if row.due_date < today:
        return "overdue", snooze_expired, days_until_due
    if 0 <= days_until_due <= row.remind_days_before:
        return "due_soon", snooze_expired, days_until_due
    return "upcoming", snooze_expired, days_until_due


def _serialize(row: _Row, today: date, names: Mapping[str, str]) -> Dict[str, Any]:
    urgency, snooze_expired, days_until_due = _compute_urgency(row, today)
    return {
        "id": row.id, "title": row.title, "category": row.category,
        "due_date": iso_day(row.due_date), "days_until_due": days_until_due,
        "remind_days_before": row.remind_days_before, "status": row.status,
        "urgency": urgency, "snoozed_until": iso_day(row.snoozed_until),
        "snooze_expired": snooze_expired, "recurrence_months": row.recurrence_months,
        "recurrence_anchor_day": row.recurrence_anchor_day,
        "parent_obligation_id": row.parent_obligation_id, "asset_id": row.asset_id,
        "asset_name": names.get(row.asset_id) if row.asset_id else None,
        "group_key": row.group_key, "rule_bucket": row.rule_bucket,
        "target_quantity": float(row.target_quantity) if row.target_quantity is not None else None,
        "notes": row.notes, "completed_at": iso_utc(row.completed_at),
        "created_at": iso_utc(row.created_at), "updated_at": iso_utc(row.updated_at),
    }


def validate_obligation_payload(raw: Mapping[str, Any], *, default_remind: int = 14) -> Dict[str, Any]:
    """Validate and normalize an obligation payload without writing."""
    return {
        "title": check_text(raw.get("title"), "obligation_title_invalid", min_len=1, max_len=120),
        "category": check_enum(raw.get("category"), OBLIGATION_CATEGORIES, "obligation_category_invalid"),
        "due_date": check_day(raw.get("due_date"), "obligation_due_date_invalid"),
        "remind_days_before": check_int(
            raw.get("remind_days_before"), "obligation_remind_days_invalid", low=0, high=365, default=default_remind
        ),
        "recurrence_months": check_int(
            raw.get("recurrence_months"), "obligation_recurrence_invalid", low=1, high=60, optional=True
        ),
        "asset_id": check_text(raw.get("asset_id"), "notes_too_long", min_len=1, max_len=80, optional=True),
        "group_key": check_text(raw.get("group_key"), "notes_too_long", min_len=1, max_len=60, optional=True),
        "rule_bucket": check_enum(raw.get("rule_bucket"), VALID_RULE_BUCKETS, "rule_bucket_invalid", optional=True),
        "target_quantity": check_decimal(
            raw.get("target_quantity"), "obligation_quantity_invalid",
            low=ZERO, high=MAX_DECIMAL_QTY, optional=True,
        ),
        "notes": check_notes(raw.get("notes")),
    }


_validate_write = validate_obligation_payload


def _add_months(base: date, months: int, anchor_day: int) -> date:
    total = (base.year * 12 + (base.month - 1)) + months
    year, month_zero = divmod(total, 12)
    month = month_zero + 1
    return date(year, month, min(anchor_day, calendar.monthrange(year, month)[1]))


def _advance_due_date(due_date: date, recurrence_months: int, anchor_day: int, today: date) -> date:
    step = 1
    while True:
        candidate = _add_months(due_date, recurrence_months * step, anchor_day)
        if candidate > today:
            return candidate
        step += 1


# ── Public Service API ───────────────────────────────────────────────────────

def list_obligations(
    db: DatabaseConnector, *, status: str = "active", category: Optional[str] = None, today: Optional[date] = None
) -> Dict[str, Any]:
    on = today or app_today()
    if status not in LIST_STATUS_FILTERS:
        raise WatcherValidationError("obligation_category_invalid")
    cat = check_enum(category, OBLIGATION_CATEGORIES, "obligation_category_invalid") if category else None
    where, params = ("WHERE category = ?", [cat]) if cat is not None else ("", [])
    rows = [_from_tuple(r) for r in db.execute(f"SELECT {_COLS} FROM obligations {where}", params).fetchall()]
    all_items = [_serialize(r, on, load_asset_names(db)) for r in rows]

    summary = {
        "active": sum(1 for i in all_items if i["status"] in ("active", "snoozed")),
        "overdue": sum(1 for i in all_items if i["urgency"] == "overdue"),
        "due_soon": sum(1 for i in all_items if i["urgency"] == "due_soon"),
        "snoozed": sum(1 for i in all_items if i["urgency"] == "snoozed"),
        "completed": sum(1 for i in all_items if i["status"] == "completed"),
    }
    if status == "active":
        filtered = [i for i in all_items if i["status"] in ("active", "snoozed")]
    elif status == "closed":
        filtered = [i for i in all_items if i["status"] in ("completed", "cancelled")]
    else:
        filtered = all_items
    filtered.sort(key=lambda i: (_URGENCY_ORDER[i["urgency"]], i["due_date"], i["id"]))
    return {"as_of": on.isoformat(), "summary": summary, "obligations": filtered}


def create_obligation(
    db: DatabaseConnector, raw: Mapping[str, Any], *, today: Optional[date] = None
) -> Dict[str, Any]:
    on = today or app_today()
    d = _validate_write(raw, default_remind=14)
    now = utc_now()
    new_id = int(db.execute(
        "INSERT INTO obligations (title, category, due_date, remind_days_before, status, snoozed_until, "
        "recurrence_months, recurrence_anchor_day, parent_obligation_id, asset_id, group_key, rule_bucket, "
        "target_quantity, notes, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 'active', NULL, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
        [d["title"], d["category"], d["due_date"], d["remind_days_before"], d["recurrence_months"],
         d["due_date"].day, d["asset_id"], d["group_key"], d["rule_bucket"], d["target_quantity"],
         d["notes"], now, now],
    ).fetchone()[0])
    return _serialize(_fetch_one(db, new_id), on, load_asset_names(db))


def update_obligation(
    db: DatabaseConnector, obligation_id: int, raw: Mapping[str, Any], *, today: Optional[date] = None
) -> Dict[str, Any]:
    on = today or app_today()
    existing = _fetch_one(db, obligation_id)
    d = _validate_write(raw, default_remind=existing.remind_days_before)
    if (
        existing.status == "snoozed"
        and d["category"] in HARD_CATEGORIES
        and d["due_date"] >= on
        and existing.snoozed_until is not None
        and existing.snoozed_until > d["due_date"]
    ):
        raise WatcherValidationError("obligation_snooze_past_deadline")
    anchor_day = (
        d["due_date"].day
        if d["due_date"] != existing.due_date
        else (existing.recurrence_anchor_day or d["due_date"].day)
    )
    db.execute(
        "UPDATE obligations SET title=?, category=?, due_date=?, remind_days_before=?, recurrence_months=?, "
        "recurrence_anchor_day=?, asset_id=?, group_key=?, rule_bucket=?, target_quantity=?, notes=?, updated_at=? "
        "WHERE id = ?",
        [d["title"], d["category"], d["due_date"], d["remind_days_before"], d["recurrence_months"], anchor_day,
         d["asset_id"], d["group_key"], d["rule_bucket"], d["target_quantity"], d["notes"], utc_now(), obligation_id],
    )
    return _serialize(_fetch_one(db, obligation_id), on, load_asset_names(db))


def transition_obligation(
    db: DatabaseConnector, obligation_id: int, raw: Mapping[str, Any], *, today: Optional[date] = None
) -> Dict[str, Any]:
    on = today or app_today()
    ex = _fetch_one(db, obligation_id)
    action = raw.get("action")
    if not isinstance(action, str) or action.strip() not in OBLIGATION_ACTIONS:
        raise WatcherConflictError("obligation_invalid_transition")
    action = action.strip()
    new_notes = check_notes(raw["notes"]) if "notes" in raw and raw["notes"] is not None else (
        None if "notes" in raw else ex.notes
    )
    now, next_id = utc_now(), None

    if action == "complete":
        if ex.status not in ("active", "snoozed"):
            raise WatcherConflictError("obligation_invalid_transition")
        advance = check_bool(raw.get("advance_next"), "obligation_recurrence_required", default=False)
        if advance and ex.recurrence_months is None:
            raise WatcherValidationError("obligation_recurrence_required")
        with transaction(db):
            db.execute(
                "UPDATE obligations SET status='completed', completed_at=?, snoozed_until=NULL, notes=?, updated_at=? "
                "WHERE id = ?", [now, new_notes, now, obligation_id],
            )
            if advance and ex.recurrence_months is not None:
                anchor_day = ex.recurrence_anchor_day or ex.due_date.day
                next_due = _advance_due_date(ex.due_date, ex.recurrence_months, anchor_day, on)
                next_id = int(db.execute(
                    "INSERT INTO obligations (title, category, due_date, remind_days_before, status, snoozed_until, "
                    "recurrence_months, recurrence_anchor_day, parent_obligation_id, asset_id, group_key, "
                    "rule_bucket, target_quantity, notes, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, 'active', NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
                    [ex.title, ex.category, next_due, ex.remind_days_before, ex.recurrence_months, anchor_day, ex.id,
                     ex.asset_id, ex.group_key, ex.rule_bucket, ex.target_quantity, new_notes, now, now],
                ).fetchone()[0])
    elif action == "snooze":
        if ex.status not in ("active", "snoozed"):
            raise WatcherConflictError("obligation_invalid_transition")
        until = check_day(raw.get("snoozed_until"), "obligation_snooze_date_invalid")
        assert until is not None
        if until <= on or until > on + timedelta(days=_MAX_SNOOZE_DAYS):
            raise WatcherValidationError("obligation_snooze_date_invalid")
        if ex.category in HARD_CATEGORIES and ex.due_date >= on and until > ex.due_date:
            raise WatcherValidationError("obligation_snooze_past_deadline")
        db.execute(
            "UPDATE obligations SET status='snoozed', snoozed_until=?, notes=?, updated_at=? WHERE id = ?",
            [until, new_notes, now, obligation_id],
        )
    elif action == "cancel":
        if ex.status not in ("active", "snoozed"):
            raise WatcherConflictError("obligation_invalid_transition")
        db.execute(
            "UPDATE obligations SET status='cancelled', snoozed_until=NULL, notes=?, updated_at=? WHERE id = ?",
            [new_notes, now, obligation_id],
        )
    else:  # reopen
        if ex.status not in ("completed", "cancelled", "snoozed"):
            raise WatcherConflictError("obligation_invalid_transition")
        child = db.execute(
            "SELECT COUNT(*) FROM obligations WHERE parent_obligation_id = ? AND status != 'cancelled'",
            [obligation_id],
        ).fetchone()
        if child and int(child[0]) > 0:
            raise WatcherConflictError("obligation_next_cycle_exists")
        db.execute(
            "UPDATE obligations SET status='active', snoozed_until=NULL, completed_at=NULL, notes=?, updated_at=? "
            "WHERE id = ?", [new_notes, now, obligation_id],
        )

    names = load_asset_names(db)
    return {
        "obligation": _serialize(_fetch_one(db, obligation_id), on, names),
        "next_obligation": _serialize(_fetch_one(db, next_id), on, names) if next_id is not None else None,
    }


def delete_obligation(db: DatabaseConnector, obligation_id: int) -> Dict[str, Any]:
    _fetch_one(db, obligation_id)
    db.execute("DELETE FROM obligations WHERE id = ?", [obligation_id])
    return {"id": obligation_id, "deleted": True}


def obligation_alerts(db: DatabaseConnector, *, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Check #7a: overdue and due-soon obligation alerts for ActionCenter."""
    on = today or app_today()
    items = list_obligations(db, status="active", today=on)["obligations"]
    overdue = [i for i in items if i["urgency"] == "overdue"]
    due_soon = [i for i in items if i["urgency"] == "due_soon"]
    out: List[Dict[str, Any]] = []
    if overdue:
        n = len(overdue)
        out.append({
            "category": "obligation", "priority": "high",
            "title": f"{n} obligation{'s' if n != 1 else ''} overdue",
            "message": "Overdue deadlines or standing-order renewals need action on the Watch Desk.",
            "data": {"kind": "obligation_overdue", "count": n, "link": OBLIGATIONS_LINK},
        })
    if due_soon:
        urgent = any(i["category"] in HARD_CATEGORIES and i["days_until_due"] <= 3 for i in due_soon)
        n = len(due_soon)
        out.append({
            "category": "obligation", "priority": "high" if urgent else "medium",
            "title": f"{n} obligation{'s' if n != 1 else ''} due soon",
            "message": "Upcoming deadlines or scheduled reviews are within their reminder window.",
            "data": {"kind": "obligation_due_soon", "count": n, "link": OBLIGATIONS_LINK},
        })
    return out
