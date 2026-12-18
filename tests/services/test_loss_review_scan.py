"""Loss-review loop — scan behaviour (docs/api-specs/loss-review-loop.md Section C 1-5).

C1 sync P9 runs the scan as a non-critical step; a scan exception is recorded and the sync
   still succeeds.  C2 one value_trap_scans row per scan, never more than 200 rows.
C3 auto-resolve (sold / recovered / stale untouched).  C4 trim & liquidate re-arm.
C5 hold re-arm.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

import src.sync.orchestrator as orch
from src.services.loss_review_loop import SCAN_RETENTION, TRIGGER_MANUAL, run_scan
from src.services.value_trap import scan_value_traps
from src.sync.phases._common import SyncResult
from src.sync.phases.manifest import PIPELINE_MANIFEST
from tests.services._loss_review_helpers import (
    CFG, FUND_A, FUND_B, FUND_C, FUND_D, days_ago, insert_holding, insert_review, make_db,
    patch_fx, reviews, set_return,
)


@pytest.fixture
def db(monkeypatch):
    patch_fx(monkeypatch)
    conn = make_db()
    yield conn
    conn.close()


def _scan_rows(conn):
    return conn.execute(
        "SELECT trigger, evaluated, opened, refreshed, resolved, deferred_stale, error "
        "FROM value_trap_scans ORDER BY id"
    ).fetchall()


# ── C1: P9 step ─────────────────────────────────────────────────────────────


def _quiet_p9_neighbours():
    """Patch P9 sub-steps (a0)-(e) to no-ops so only (f) touches the temp DB."""
    computer = patch("src.services.ai_advisor.behavioral_metrics.BehavioralMetricsComputer")
    return [
        patch("src.market_data.service.MarketDataService.refresh_prices_for_asset_ids", return_value=0),
        patch("src.market_data.service.MarketDataService.backfill_trade_window_prices", return_value=0),
        patch("src.services.ai_advisor.insight_manager.bridge_ai_insights_to_decision_hub", return_value=0),
        patch.object(orch, "score_all_trades", return_value=0),
        patch("src.services.decision_links.recompute_auto_links", return_value=0),
        patch("src.services.verification_service.compute_verification_report", return_value={}),
        computer,
    ]


def _run_p9(conn, *extra):
    result = SyncResult(success=True)
    patches = _quiet_p9_neighbours() + list(extra)
    for p in patches:
        p.start()
    try:
        orch._run_phase9_insights_continuity(conn, {}, result)
    finally:
        for p in reversed(patches):
            p.stop()
    return result


def _step(result, name="P9.f_loss_review_scan"):
    steps = [s for s in result.steps if s.name == name]
    assert len(steps) == 1, [s.name for s in result.steps]
    return steps[0]


def test_p9_runs_the_scan_as_a_non_critical_step_and_records_a_sync_scan(db):
    insert_holding(db, FUND_A, -30.0)
    result = _run_p9(db)

    step = _step(result)
    assert step.status == "ok" and step.critical is False
    names = [s.name for s in result.steps]
    assert names.index("P9.f_loss_review_scan") > names.index("P9.a0_price_continuity")
    assert names[-1] == "P9.f_loss_review_scan"  # appended: no existing step moved
    assert _scan_rows(db) == [("sync", 1, 1, 0, 0, 0, None)]
    assert reviews(db, FUND_A) == [("open", -25.0)]


def test_p9_scan_exception_is_recorded_and_never_fails_the_sync(db):
    def boom(conn, cfg=None, *, summary=None):
        summary.update({"evaluated": 2, "opened": 1})
        raise RuntimeError("scan blew up part-way")

    result = _run_p9(db, patch("src.services.value_trap.scan_value_traps", side_effect=boom))

    step = _step(result)
    assert step.status == "failed" and step.critical is False
    assert result.success is True
    assert result.degraded is True
    assert _scan_rows(db) == [("sync", 2, 1, 0, 0, 0, "RuntimeError")]


def test_full_sync_succeeds_when_the_scan_raises(db, monkeypatch):
    """run_full_sync_v3 with P0-P8 stubbed: the failing scan leaves success=True."""
    for spec in PIPELINE_MANIFEST:
        if spec.phase_id != "P9":
            monkeypatch.setattr(orch, spec.runner, lambda *a, **k: None)
    monkeypatch.setattr(orch, "_capture_sync_summary", lambda connector: {})
    patches = _quiet_p9_neighbours() + [
        patch("src.services.value_trap.scan_value_traps", side_effect=RuntimeError("boom")),
    ]
    for p in patches:
        p.start()
    try:
        result = orch.run_full_sync_v3(db, {}, dry_run=True)
    finally:
        for p in reversed(patches):
            p.stop()
    assert result.success is True
    assert _step(result).status == "failed"
    assert _scan_rows(db)[-1][6] == "RuntimeError"


# ── C2: scan rows and retention ─────────────────────────────────────────────


def test_each_scan_writes_one_row_and_the_table_keeps_200(db):
    insert_holding(db, FUND_A, -30.0)
    summary = run_scan(db, TRIGGER_MANUAL, CFG)
    assert summary["scan_id"] is not None
    assert _scan_rows(db) == [("manual", 1, 1, 0, 0, 0, None)]

    base = datetime.now() - timedelta(days=30)
    for i in range(SCAN_RETENTION + 5):
        db.execute(
            "INSERT INTO value_trap_scans (started_at, finished_at, trigger) VALUES (?, ?, 'sync')",
            [base + timedelta(minutes=i), base + timedelta(minutes=i)],
        )
    newest = run_scan(db, TRIGGER_MANUAL, CFG)["scan_id"]
    count, max_id = db.execute("SELECT COUNT(*), MAX(id) FROM value_trap_scans").fetchone()
    assert count == SCAN_RETENTION
    assert max_id == newest
    assert db.execute(
        "SELECT refreshed FROM value_trap_scans WHERE id = ?", [newest]
    ).fetchone()[0] == 1


# ── C3: reviews close themselves ────────────────────────────────────────────


def test_open_review_resolves_sold_recovered_and_stale_is_untouched(db):
    insert_holding(db, FUND_A, -30.0)
    insert_holding(db, FUND_B, -30.0)
    insert_holding(db, FUND_C, -30.0)
    insert_holding(db, FUND_D, -5.0)   # still held: keeps the sold guard satisfied
    scan_value_traps(db, CFG)
    assert [reviews(db, f)[0][0] for f in (FUND_A, FUND_B, FUND_C)] == ["open"] * 3

    db.execute("UPDATE holdings SET quantity = 0, market_value = 0 WHERE asset_id = ?", [FUND_A])
    set_return(db, FUND_B, -10.0)
    db.execute("UPDATE holdings SET snapshot_date = ? WHERE asset_id = ?", [days_ago(20), FUND_C])
    set_return(db, FUND_C, -5.0)  # recovered, but the price is stale

    summary = scan_value_traps(db, CFG)
    assert summary["resolved"] == 2
    rows = {
        r[0]: r[1:]
        for r in db.execute(
            "SELECT asset_id, status, resolved_at IS NOT NULL, resolved_return_pct "
            "FROM value_trap_reviews"
        ).fetchall()
    }
    assert rows[FUND_A][:2] == ("resolved_sold", True)
    assert float(rows[FUND_A][2]) == pytest.approx(-30.0)   # last return seen while held
    assert rows[FUND_B][:2] == ("resolved_recovered", True)
    assert float(rows[FUND_B][2]) == pytest.approx(-10.0)
    assert rows[FUND_C] == ("open", False, None)              # stale → left alone


def test_sold_guard_never_resolves_on_an_empty_holdings_read(db):
    insert_review(db, FUND_A)
    assert scan_value_traps(db, CFG)["resolved"] == 0
    assert reviews(db, FUND_A) == [("open", -25.0)]


def test_resolved_review_reopens_fresh_at_the_first_rung(db):
    insert_holding(db, FUND_A, -10.0)
    insert_review(db, FUND_A, status="resolved_recovered", threshold=-35.0)
    set_return(db, FUND_A, -26.0)
    assert scan_value_traps(db, CFG)["opened"] == 1
    assert reviews(db, FUND_A)[-1] == ("open", -25.0)


# ── C4: trim / liquidate re-arm (D5) ────────────────────────────────────────


@pytest.mark.parametrize("ruling", ["trim", "liquidate"])
def test_trim_or_liquidate_does_not_reopen_until_date_or_deeper_rung(db, ruling):
    insert_holding(db, FUND_A, -30.0)
    insert_review(db, FUND_A, ruling=ruling, ruled_at=datetime.now() - timedelta(days=2),
                  next_review_date=days_ago(-10))
    assert scan_value_traps(db, CFG)["opened"] == 0       # used to re-open at once
    assert reviews(db, FUND_A) == [("ruled", -25.0)]

    set_return(db, FUND_A, -36.0)                          # deeper rung: -25 - 10
    assert scan_value_traps(db, CFG)["opened"] == 1
    assert reviews(db, FUND_A)[-1] == ("open", -35.0)


@pytest.mark.parametrize("ruling", ["trim", "liquidate"])
def test_trim_or_liquidate_reopens_after_review_date_while_below_threshold(db, ruling):
    insert_holding(db, FUND_A, -28.0)
    insert_review(db, FUND_A, ruling=ruling, next_review_date=days_ago(1))
    assert scan_value_traps(db, CFG)["opened"] == 1
    assert reviews(db, FUND_A)[-1] == ("open", -25.0)


def test_trim_review_date_passed_but_recovered_does_not_reopen(db):
    insert_holding(db, FUND_A, -20.0)
    insert_review(db, FUND_A, ruling="trim", next_review_date=days_ago(1))
    assert scan_value_traps(db, CFG)["opened"] == 0


def test_ruling_without_date_uses_recheck_days(db):
    insert_holding(db, FUND_A, -28.0)
    insert_review(db, FUND_A, ruling="trim", ruled_at=datetime.now() - timedelta(days=59))
    assert scan_value_traps(db, CFG)["opened"] == 0
    db.execute("UPDATE value_trap_reviews SET last_reviewed_at = ?",
               [datetime.now() - timedelta(days=61)])
    assert scan_value_traps(db, CFG)["opened"] == 1


# ── C5: hold re-arm ─────────────────────────────────────────────────────────


def test_hold_reopens_at_next_rung_unchanged(db):
    insert_holding(db, FUND_A, -30.0)
    insert_review(db, FUND_A, ruling="hold_with_thesis", next_trigger=-35.0,
                  next_review_date=days_ago(-30))
    assert scan_value_traps(db, CFG)["hits"] == 0
    set_return(db, FUND_A, -36.0)
    summary = scan_value_traps(db, CFG)
    assert (summary["hits"], summary["opened"], summary["refreshed"]) == (1, 1, 0)
    assert reviews(db, FUND_A) == [("ruled", -25.0), ("open", -35.0)]


def test_hold_reopens_when_review_date_passes(db):
    insert_holding(db, FUND_A, -30.0)
    insert_review(db, FUND_A, ruling="hold_with_thesis", next_trigger=-35.0,
                  next_review_date=days_ago(2))
    assert scan_value_traps(db, CFG)["opened"] == 1
    assert reviews(db, FUND_A)[-1] == ("open", -25.0)
