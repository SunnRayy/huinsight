"""A8: who started each sync, for Sync History and the agent status (one rule, one helper).

A sync writes its audit row (server-local naive time) first and its metrics row (naive UTC) last;
the run's trigger is the first sync/agent metrics row in [its audit row, the next sync's audit row).
"""
from __future__ import annotations

from datetime import datetime, timezone

import duckdb
import pytest

from src.services.sync_metrics_log import started_by_for_runs


def _utc(local: datetime) -> datetime:
    return local.astimezone(timezone.utc).replace(tzinfo=None)


@pytest.fixture
def db():
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE sync_audit_reports (id VARCHAR, created_at TIMESTAMP, report_type VARCHAR)")
    conn.execute("CREATE TABLE sync_metrics_log (id INTEGER, recorded_at TIMESTAMP, trigger VARCHAR, metrics JSON)")
    yield conn
    conn.close()


def _run(db, rid, local, trigger=None, *, metrics_delay_s=40, report_type="sync"):
    db.execute("INSERT INTO sync_audit_reports VALUES (?, ?, ?)", [rid, local, report_type])
    if trigger:
        recorded = _utc(local.replace(second=metrics_delay_s))
        db.execute("INSERT INTO sync_metrics_log VALUES (?, ?, ?, '{}')", [rid, recorded, trigger])


def test_owner_agent_and_a_run_without_metrics(db):
    a, b, c = datetime(2026, 12, 1, 9, 0), datetime(2026, 12, 2, 9, 0), datetime(2026, 12, 3, 9, 0)
    _run(db, 1, a, "sync")
    _run(db, 2, b)            # failed before recording metrics
    _run(db, 3, c, "agent")
    assert started_by_for_runs(db, [(3, c), (2, b), (1, a)]) == ["agent", "unknown", "owner"]


def test_a_missing_row_never_borrows_the_next_runs_trigger(db):
    a, b = datetime(2026, 12, 1, 9, 0), datetime(2026, 12, 1, 10, 0)
    _run(db, 1, a)            # no metrics row of its own
    _run(db, 2, b, "agent")
    assert started_by_for_runs(db, [(1, a)]) == ["unknown"]


def test_owner_actions_and_other_reports_are_not_syncs(db):
    a = datetime(2026, 12, 1, 9, 0)
    _run(db, 1, a)
    db.execute("INSERT INTO sync_metrics_log VALUES (9, ?, 'owner_edit', '{}')", [_utc(a.replace(second=30))])
    _run(db, 2, datetime(2026, 12, 1, 9, 5), "sync", report_type="manual")
    assert started_by_for_runs(db, [(1, a)]) == ["owner"]  # the manual report is not a sync boundary


def test_empty_and_none(db):
    assert started_by_for_runs(db, []) == []
    assert started_by_for_runs(db, [(1, None)]) == ["unknown"]


def test_the_audit_id_in_the_metrics_row_wins_over_time(db):
    """A row naming its run is matched exactly, even when the clocks disagree (a +08 reader of
    UTC-written audit rows): here the metrics row sits hours before its audit row."""
    a, b = datetime(2026, 12, 17, 9, 0), datetime(2026, 12, 17, 10, 0)
    db.execute("INSERT INTO sync_audit_reports VALUES ('run-a', ?, 'sync'), ('run-b', ?, 'sync')", [a, b])
    db.execute("""INSERT INTO sync_metrics_log VALUES
                  (1, ?, 'agent', '{"sync_audit_id": "run-a"}'),
                  (2, ?, 'sync', '{"sync_audit_id": "run-b"}')""",
               [datetime(2026, 12, 17, 1, 0), datetime(2026, 12, 17, 2, 0)])
    assert started_by_for_runs(db, [("run-b", b), ("run-a", a)]) == ["owner", "agent"]
