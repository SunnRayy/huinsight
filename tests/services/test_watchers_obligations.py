"""Unit tests for src/services/watchers/obligations.py (rules-and-watchers.md A2, R6)."""
from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.watchers import (
    WatcherConflictError,
    WatcherNotFoundError,
    WatcherValidationError,
    obligations as svc,
)

TODAY = date(2026, 6, 15)


@pytest.fixture
def db(tmp_path):
    with DatabaseConnector(str(tmp_path / "obligations.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        conn.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class) "
            "VALUES ('DEMO_EQ_A', 'Demo Equity A', 'US Equity')"
        )
        yield conn


def _base(**overrides):
    return {
        "title": "Renew standing order",
        "category": "standing_order",
        "due_date": "2026-06-20",
        "remind_days_before": 14,
        "asset_id": "DEMO_EQ_A",
        "notes": "Quarterly review note",
        **overrides,
    }


def test_crud_and_urgency_boundaries(db):
    overdue = svc.create_obligation(db, _base(title="Past due", due_date="2026-06-14"), today=TODAY)
    due_soon = svc.create_obligation(
        db, _base(title="Due in 5d", due_date="2026-06-20", remind_days_before=5), today=TODAY
    )
    upcoming = svc.create_obligation(
        db, _base(title="Later", due_date="2026-07-15", remind_days_before=14), today=TODAY
    )

    assert (overdue["urgency"], overdue["days_until_due"], overdue["asset_name"]) == ("overdue", -1, "Demo Equity A")
    assert (due_soon["urgency"], due_soon["days_until_due"]) == ("due_soon", 5)
    assert (upcoming["urgency"], upcoming["days_until_due"]) == ("upcoming", 30)

    listing = svc.list_obligations(db, status="active", today=TODAY)
    assert [o["id"] for o in listing["obligations"]] == [overdue["id"], due_soon["id"], upcoming["id"]]
    assert listing["summary"] == {"active": 3, "overdue": 1, "due_soon": 1, "snoozed": 0, "completed": 0}

    # PUT edits metadata only; preserves status and optional remind_days_before if omitted
    updated = svc.update_obligation(
        db, due_soon["id"], {"title": "Renamed", "category": "review_calendar", "due_date": "2026-06-25"}, today=TODAY
    )
    assert (updated["title"], updated["remind_days_before"], updated["notes"], updated["status"]) == (
        "Renamed", 5, None, "active"
    )
    assert svc.delete_obligation(db, upcoming["id"]) == {"id": upcoming["id"], "deleted": True}
    with pytest.raises(WatcherNotFoundError) as exc:
        svc.delete_obligation(db, upcoming["id"])
    assert exc.value.code == "obligation_not_found"


def test_snooze_caps_and_hard_deadline_rules(db):
    hard = svc.create_obligation(
        db, _base(title="Compliance exit", category="hard_deadline", due_date="2026-06-20"), today=TODAY
    )
    # Snoozing past due_date refused for hard_deadline / compliance_window
    with pytest.raises(WatcherValidationError) as exc:
        svc.transition_obligation(db, hard["id"], {"action": "snooze", "snoozed_until": "2026-06-21"}, today=TODAY)
    assert exc.value.code == "obligation_snooze_past_deadline"

    # Snoozing up to due_date is allowed
    res = svc.transition_obligation(db, hard["id"], {"action": "snooze", "snoozed_until": "2026-06-19"}, today=TODAY)
    assert (res["obligation"]["status"], res["obligation"]["urgency"], res["obligation"]["snooze_expired"]) == (
        "snoozed", "snoozed", False
    )

    # PUT shrinking due_date below active snoozed_until is refused
    with pytest.raises(WatcherValidationError) as exc:
        svc.update_obligation(
            db, hard["id"], _base(title="Compliance exit", category="hard_deadline", due_date="2026-06-18"), today=TODAY
        )
    assert exc.value.code == "obligation_snooze_past_deadline"

    # Due-today hard deadline cannot be snoozed past today
    due_today = svc.create_obligation(
        db, _base(title="Today window", category="compliance_window", due_date="2026-06-15"), today=TODAY
    )
    with pytest.raises(WatcherValidationError) as exc:
        svc.transition_obligation(db, due_today["id"], {"action": "snooze", "snoozed_until": "2026-06-16"}, today=TODAY)
    assert exc.value.code == "obligation_snooze_past_deadline"

    # Soft category allows snoozing up to +365d, refuses +366d or <= today
    soft = svc.create_obligation(db, _base(category="review_calendar", due_date="2026-06-20"), today=TODAY)
    with pytest.raises(WatcherValidationError) as exc:
        svc.transition_obligation(db, soft["id"], {"action": "snooze", "snoozed_until": "2027-06-16"}, today=TODAY)
    assert exc.value.code == "obligation_snooze_date_invalid"
    with pytest.raises(WatcherValidationError) as exc:
        svc.transition_obligation(db, soft["id"], {"action": "snooze", "snoozed_until": "2026-06-15"}, today=TODAY)
    assert exc.value.code == "obligation_snooze_date_invalid"


def test_snooze_expired_resurfaces_urgency_and_alerts(db):
    item = svc.create_obligation(db, _base(due_date="2026-06-20", remind_days_before=14), today=TODAY)
    svc.transition_obligation(db, item["id"], {"action": "snooze", "snoozed_until": "2026-06-18"}, today=TODAY)

    # On 2026-06-17: still snoozed, no alert
    assert svc.list_obligations(db, today=date(2026, 6, 17))["obligations"][0]["urgency"] == "snoozed"
    assert svc.obligation_alerts(db, today=date(2026, 6, 17)) == []

    # On 2026-06-18: snooze_expired -> due_soon -> alert resurfaces
    resurfaced = svc.list_obligations(db, today=date(2026, 6, 18))["obligations"][0]
    assert (resurfaced["snooze_expired"], resurfaced["urgency"]) == (True, "due_soon")
    alerts = svc.obligation_alerts(db, today=date(2026, 6, 18))
    assert len(alerts) == 1 and alerts[0]["data"]["kind"] == "obligation_due_soon"

    # On 2026-06-21: snooze_expired -> overdue -> high alert
    late = svc.list_obligations(db, today=date(2026, 6, 21))["obligations"][0]
    assert (late["snooze_expired"], late["urgency"]) == (True, "overdue")
    alerts_late = svc.obligation_alerts(db, today=date(2026, 6, 21))
    assert alerts_late[0]["priority"] == "high" and alerts_late[0]["data"]["kind"] == "obligation_overdue"


def test_anchor_day_recurrence_and_late_multi_cycle_advance(db):
    # Jan 31 -> Feb 28 -> Mar 31 without day drift
    jan = svc.create_obligation(
        db, _base(due_date="2026-01-31", recurrence_months=1), today=date(2026, 1, 20)
    )
    assert jan["recurrence_anchor_day"] == 31
    c1 = svc.transition_obligation(
        db, jan["id"], {"action": "complete", "advance_next": True}, today=date(2026, 1, 31)
    )
    feb = c1["next_obligation"]
    assert (feb["due_date"], feb["recurrence_anchor_day"], feb["parent_obligation_id"]) == (
        "2026-02-28", 31, jan["id"]
    )
    c2 = svc.transition_obligation(
        db, feb["id"], {"action": "complete", "advance_next": True}, today=date(2026, 2, 28)
    )
    mar = c2["next_obligation"]
    assert (mar["due_date"], mar["recurrence_anchor_day"]) == ("2026-03-31", 31)

    # Late completion on 2026-06-15 jumps directly past today -> 2026-06-30
    c3 = svc.transition_obligation(
        db, mar["id"], {"action": "complete", "advance_next": True}, today=TODAY
    )
    assert (c3["next_obligation"]["due_date"], c3["next_obligation"]["recurrence_anchor_day"]) == ("2026-06-30", 31)


def test_reopen_blocked_when_next_cycle_exists_and_allowed_after_child_cancel(db):
    first = svc.create_obligation(db, _base(due_date="2026-06-20", recurrence_months=3), today=TODAY)
    done = svc.transition_obligation(db, first["id"], {"action": "complete", "advance_next": True}, today=TODAY)
    child = done["next_obligation"]
    assert child is not None

    with pytest.raises(WatcherConflictError) as exc:
        svc.transition_obligation(db, first["id"], {"action": "reopen"}, today=TODAY)
    assert exc.value.code == "obligation_next_cycle_exists"

    # Cancel child -> reopen parent now allowed
    svc.transition_obligation(db, child["id"], {"action": "cancel"}, today=TODAY)
    reopened = svc.transition_obligation(db, first["id"], {"action": "reopen"}, today=TODAY)
    assert (reopened["obligation"]["status"], reopened["obligation"]["completed_at"]) == ("active", None)


def test_complete_advance_requires_recurrence_and_is_transactional(db):
    one_off = svc.create_obligation(db, _base(recurrence_months=None), today=TODAY)
    with pytest.raises(WatcherValidationError) as exc:
        svc.transition_obligation(db, one_off["id"], {"action": "complete", "advance_next": True}, today=TODAY)
    assert exc.value.code == "obligation_recurrence_required"

    recurring = svc.create_obligation(db, _base(recurrence_months=1), today=TODAY)
    real_execute = db.execute

    class _FailInsert:
        def execute(self, query, params=()):
            if "INSERT INTO obligations" in query:
                raise RuntimeError("simulated crash during child insert")
            return real_execute(query, params)

    proxy = MagicMock(wraps=db)
    proxy.execute.side_effect = _FailInsert().execute
    with pytest.raises(RuntimeError, match="simulated crash"):
        svc.transition_obligation(proxy, recurring["id"], {"action": "complete", "advance_next": True}, today=TODAY)

    # Transaction rolled back: parent is still active!
    still_active = svc.list_obligations(db, status="all", today=TODAY)["obligations"]
    row = next(o for o in still_active if o["id"] == recurring["id"])
    assert row["status"] == "active"


def test_urgent_hard_deadline_due_soon_elevates_alert_priority(db):
    svc.create_obligation(
        db, _base(category="hard_deadline", due_date="2026-06-18", remind_days_before=14), today=TODAY
    )
    alerts = svc.obligation_alerts(db, today=TODAY)
    assert alerts[0]["priority"] == "high" and alerts[0]["data"]["kind"] == "obligation_due_soon"


@pytest.mark.parametrize("bad_qty", [1e15, 1e19])
def test_oversized_target_quantity_rejected(db, bad_qty):
    with pytest.raises(WatcherValidationError) as exc:
        svc.create_obligation(db, _base(target_quantity=bad_qty), today=TODAY)
    assert exc.value.code == "obligation_quantity_invalid"
