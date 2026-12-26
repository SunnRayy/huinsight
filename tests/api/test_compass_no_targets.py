"""B59: a class with no target is not drift, and a profile with no target above 0% has no drift at all.

A new install (or an emptied / zeroed risk profile) used to read every class as 0% target, so the
Allocation page reported each holding class as a breach. Temp DB with the real schema and seeds,
synthetic holdings.
"""
from __future__ import annotations

import asyncio
from datetime import date

import pytest

from src.api.routes.compass import get_compass_summary
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.compass_allocation import build_compass_allocation

SNAP = date(2026, 3, 31)


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "compass.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    assert conn._migration_failures == []
    # 50 / 50 between a US equity fund and a cash deposit, both rebalanceable classes of the seed taxonomy.
    for aid, cls in (("US_STK_AAA", "US Equity"), ("CASH_Deposit_CNY", "Cash Deposit")):
        conn.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
                     "VALUES (?, ?, ?, TRUE)", [aid, aid, cls])
        conn.execute("INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, "
                     "account, source_system, is_shadow, market_value_native) "
                     "VALUES (?, ?, ?, 1, 50000, 'CNY', 'T', 'Test', FALSE, 50000)", [SNAP, aid, aid])
    return conn


def _set_targets(db, targets: dict) -> None:
    """Replace the active profile's targets with ``targets`` ({sub-class name: pct})."""
    active = db.execute("SELECT id FROM risk_profiles WHERE is_active = TRUE").fetchone()
    assert active, "the seed has an active profile"
    db.execute("DELETE FROM risk_profile_allocations WHERE profile_id = ?", [active[0]])
    for i, (name, pct) in enumerate(targets.items(), start=1):
        cls_id = db.execute("SELECT id FROM taxonomy_classes WHERE name = ?", [name]).fetchone()[0]
        alloc_id = db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM risk_profile_allocations").fetchone()[0]
        db.execute("INSERT INTO risk_profile_allocations (id, profile_id, class_id, target_pct) VALUES (?, ?, ?, ?)",
                   [alloc_id, active[0], cls_id, pct])


def _summary(db, include_non_rebalanceable: bool = False) -> dict:
    # A private loop, never set as current: asyncio.run() would leave no current loop behind and break
    # later tests in the same worker that call asyncio.get_event_loop() (the money-envelope golden).
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(get_compass_summary(
            include_non_rebalanceable=include_non_rebalanceable, db=db, ctx=None))
    finally:
        loop.close()


def _top_rows(db) -> list:
    return [r for r in build_compass_allocation(db) if r["is_top_level"]]


@pytest.mark.parametrize("targets", [{}, {"US Equity": 0.0, "Cash Deposit": 0.0}],
                         ids=["no targets", "all targets 0%"])
def test_no_targets_means_no_drift(db, targets):
    _set_targets(db, targets)
    s = _summary(db)
    assert s["has_targets"] is False
    assert s["drift_index"] is None
    assert s["drift_index_reason"] == "no_targets"
    assert s["classes_in_drift"] == 0
    assert s["total_net_worth"] == 100000.0
    rows = _top_rows(db)
    assert rows and all(r["status"] == "no_target" and r["has_target"] is False for r in rows)


def test_an_untargeted_class_is_not_drift(db):
    # Equity's sub-class has a 60% target; nobody set one for cash. Equity sits at 50% (drift -10,
    # tolerance 5): one class in drift, index 10 x 0.60 = 6.0. Cash's 50% must not count against a 0%
    # nobody chose (before B59: 2 classes, index 11.0).
    _set_targets(db, {"US Equity": 60.0})
    s = _summary(db)
    assert s["has_targets"] is True
    assert s["classes_in_drift"] == 1
    assert s["drift_index"] == pytest.approx(6.0)
    assert "drift_index_reason" not in s
    status = {r["class_name"]: r["status"] for r in _top_rows(db)}
    assert "no_target" in status.values() and "under" in status.values()


def test_an_explicit_zero_target_beside_real_ones_still_counts(db):
    # A deliberate 0% ("hold no cash") in a profile that has other targets is a target.
    _set_targets(db, {"US Equity": 100.0, "Cash Deposit": 0.0})
    s = _summary(db)
    assert s["has_targets"] is True
    assert s["classes_in_drift"] == 2


def test_only_non_rebalanceable_targets_mean_no_targets_in_the_default_scope(db):
    # The only positive target is on a non-rebalanceable class; the 0% beside it is in scope. Summary and
    # allocation agree: no targets (guide), not "over" against the 0%.
    _set_targets(db, {"Property": 30.0, "Cash Deposit": 0.0})
    s = _summary(db)
    assert s["has_targets"] is False and s["drift_index"] is None
    rows = _top_rows(db)
    assert rows and all(r["status"] == "no_target" for r in rows)


def test_the_discipline_score_is_not_a_perfect_score_without_targets(db):
    # The AI advisor's rebalance-discipline metric reads the same allocation rows: an all-0% profile is
    # no measurement (score None), not "0 classes drifted" (score 1.0).
    from src.services.ai_advisor.behavioral_metrics import BehavioralMetricsComputer

    _set_targets(db, {"US Equity": 0.0, "Cash Deposit": 0.0})
    result = BehavioralMetricsComputer(db_path=":memory:")._rebalance_discipline(90, conn=db)
    assert result.score is None
