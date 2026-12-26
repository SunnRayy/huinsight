"""Tests for B59 canonical active target loader and all 8 migrated callers."""
from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

import duckdb
import pytest

from src.api.routes.compass import get_compass_summary
from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database
from src.financial_analysis.attribution import calculate_portfolio_attribution
from src.services.ai_advisor.behavioral_metrics import BehavioralMetricsComputer
from src.services.ai_advisor.context_builder import ContextBuilder
from src.services.allocation_targets import load_active_profile_targets
from src.services.compass_allocation import build_compass_allocation
from src.services.context_facts import build_context_allocation
from src.services.strategy_reviewer import review_allocation_alignment
from src.validation.allocation_validator import validate_allocations

SNAP = date(2026, 11, 20)


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "b59.duckdb"))
    bootstrap_database(conn)
    conn.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 7.0, 'test')", [SNAP])
    assets = [
        ("DEMO_EQ_A", "US Equity", True, 80000.0, 100.0, 800.0, 80.0),
        ("DEMO_CASH_A", "Cash Deposit", True, 20000.0, 1.0, 20000.0, 1.0),
        ("Property_DEMO", "Property", False, 100000.0, 100000.0, 1.0, 100000.0),
        ("INS_DEMO", "Insurance Products", False, 100000.0, 100000.0, 1.0, 100000.0),
    ]
    for aid, cls, reb, mv, price, qty, cost in assets:
        conn.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
            "VALUES (?, ?, ?, ?)",
            [aid, aid, cls, reb],
        )
        conn.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
            "market_price_unit, market_value, currency, account, source_system, is_shadow, "
            "market_value_native, fx_rate) VALUES (?, ?, ?, ?, ?, ?, ?, 'CNY', 'T', 'Manual', FALSE, ?, 1.0)",
            [SNAP, aid, aid, qty, cost, price, mv, mv],
        )
    yield conn
    conn.close()


def _set_profile_targets(db: DatabaseConnector, targets: dict[str, float]) -> int:
    pid = int(db.execute("SELECT id FROM risk_profiles WHERE is_active = TRUE ORDER BY id LIMIT 1").fetchone()[0])
    db.execute("DELETE FROM risk_profile_allocations WHERE profile_id = ?", [pid])
    next_id = int(db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM risk_profile_allocations").fetchone()[0])
    for name, pct in targets.items():
        cid = int(db.execute("SELECT id FROM taxonomy_classes WHERE name = ?", [name]).fetchone()[0])
        db.execute(
            "INSERT INTO risk_profile_allocations (id, profile_id, class_id, target_pct) VALUES (?, ?, ?, ?)",
            [next_id, pid, cid, pct],
        )
        next_id += 1
    return pid


def _run_summary(db: DatabaseConnector, include_non_rebalanceable: bool = False) -> dict:
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(
            get_compass_summary(include_non_rebalanceable=include_non_rebalanceable, db=db, ctx=None)
        )
    finally:
        loop.close()


def _builder(db: DatabaseConnector, language: str = "en") -> ContextBuilder:
    cb = ContextBuilder.__new__(ContextBuilder)
    cb._db = db
    cb._aia = {}
    cb._language = language
    return cb


def test_all_zero_profile_is_unset_across_all_8_callers(db):
    _set_profile_targets(db, {"US Equity": 0.0, "Cash Deposit": 0.0})
    db.execute(
        "INSERT INTO current_allocations (asset_class, current_pct, is_rebalanceable, snapshot_date) "
        "VALUES ('US Equity', 80.0, TRUE, ?), ('Cash Deposit', 20.0, TRUE, ?)",
        [SNAP, SNAP],
    )

    loaded = load_active_profile_targets(db, include_non_rebalanceable=False)
    assert loaded.has_targets is False
    assert loaded.sub_targets == {} and loaded.top_targets == {}
    assert loaded.rescale_factor() == 1.0

    # 1. Compass allocation
    alloc_rows = [r for r in build_compass_allocation(db) if r["is_top_level"]]
    assert alloc_rows and all(r["has_target"] is False and r["status"] == "no_target" for r in alloc_rows)
    # 2. Compass summary
    summary = _run_summary(db)
    assert summary["has_targets"] is False and summary["drift_index"] is None
    # 3. Context facts
    ctx_alloc = build_context_allocation(db)
    assert all(r["target_pct"] is None and r["drift_pct"] is None for r in ctx_alloc["top"])
    # 4. Context builder investor profile
    profile_md = _builder(db, "en")._build_investor_profile_section("summary")
    assert "Target Allocation:" not in profile_md
    # 5. Strategy reviewer
    rev = review_allocation_alignment(db)
    assert rev["uis_scope_alignment"] == {}
    assert rev["uis_scope_alignment_status"] == "no_targets"
    # 6. Attribution equal-weight fallback
    attr = calculate_portfolio_attribution(db, include_asset_ids=["DEMO_EQ_A", "DEMO_CASH_A"])
    assert attr is not None
    assert all(c["benchmark_weight"] == pytest.approx(0.5) for c in attr["classes"])
    # 7. Allocation validator
    assert validate_allocations(db) == []
    # 8. Behavioral metrics
    metric = BehavioralMetricsComputer(db_path=":memory:")._rebalance_discipline(90, conn=db)
    assert metric.score is None


def test_non_rebalanceable_only_profile_is_unset_in_default_scope(db):
    _set_profile_targets(db, {"Property": 30.0, "Cash Deposit": 0.0})
    default_t = load_active_profile_targets(db, include_non_rebalanceable=False)
    full_t = load_active_profile_targets(db, include_non_rebalanceable=True)
    assert default_t.has_targets is False and default_t.top_targets == {}
    assert full_t.has_targets is True and full_t.top_targets["Real Estate"] == pytest.approx(30.0)

    assert _run_summary(db, include_non_rebalanceable=False)["has_targets"] is False
    assert review_allocation_alignment(db)["uis_scope_alignment_status"] == "no_targets"
    assert validate_allocations(db) == []
    assert BehavioralMetricsComputer(db_path=":memory:")._rebalance_discipline(90, conn=db).score is None


def test_deliberate_zero_beside_positive_targets_is_preserved(db):
    _set_profile_targets(db, {"US Equity": 100.0, "Cash Deposit": 0.0})
    loaded = load_active_profile_targets(db, include_non_rebalanceable=False)
    assert loaded.has_targets is True
    assert loaded.sub_targets == {"US Equity": 100.0, "Cash Deposit": 0.0}
    # Parent Cash has no own target and its children sum to 0%, so top_targets omits Cash (Compass HEAD parity).
    assert loaded.top_targets == {"Equity": 100.0}

    # Explicit Compass parity check: top-level Cash is no_target (has_target=False, drift=0),
    # while sub-class Cash Deposit keeps its deliberate 0% target.
    alloc = build_compass_allocation(db)
    cash_top = next(r for r in alloc if r["class_name"] == "Cash" and r["is_top_level"])
    cash_sub = next(r for r in alloc if r["class_name"] == "Cash Deposit" and not r["is_top_level"])
    assert cash_top["has_target"] is False and cash_top["status"] == "no_target" and cash_top["drift_pct"] == 0.0
    assert cash_sub["has_target"] is True and cash_sub["target_pct"] == 0.0

    # Summary, strategy_reviewer, and context_facts honor deliberate 0% parents via top_targets_with_zero_parents()
    assert loaded.top_targets_with_zero_parents() == {"Equity": 100.0, "Cash": 0.0}
    rev = review_allocation_alignment(db)
    assert rev["uis_scope_alignment_status"] == "drifting"
    assert rev["uis_scope_alignment"]["Equity"]["actual_pct"] == pytest.approx(80.0)
    assert rev["uis_scope_alignment"]["Equity"]["target_pct"] == pytest.approx(100.0)
    assert rev["uis_scope_alignment"]["Cash"]["actual_pct"] == pytest.approx(20.0)
    assert rev["uis_scope_alignment"]["Cash"]["target_pct"] == pytest.approx(0.0)
    ctx_cash = next(r for r in build_context_allocation(db)["top"] if r["asset_class"] == "Cash")
    assert ctx_cash["target_pct"] == pytest.approx(0.0) and ctx_cash["drift_pct"] == pytest.approx(20.0)


def test_excluded_target_rescaling_parity_and_99_pct_preservation(db):
    # 80/10/10: Equity 80%, Property 10%, Insurance 10% -> Equity rescales to 100% in filtered callers
    _set_profile_targets(db, {"US Equity": 80.0, "Property": 10.0, "Insurance Products": 10.0})
    loaded = load_active_profile_targets(db, include_non_rebalanceable=False)
    assert loaded.included_target_total == pytest.approx(80.0)
    assert loaded.excluded_target_total == pytest.approx(20.0)
    assert loaded.rescale_factor() == pytest.approx(1.25)

    # Compass allocation (filtered): Equity target rescales to 100%
    eq_row = next(r for r in build_compass_allocation(db, include_non_rebalanceable=False) if r["class_name"] == "Equity")
    assert eq_row["target_pct"] == pytest.approx(100.0)
    # Strategy reviewer: Equity target rescales to 100%, no false drift when Equity is 100% of UIS scope
    rev = review_allocation_alignment(db)
    assert rev["uis_scope_alignment"]["Equity"]["target_pct"] == pytest.approx(100.0)
    assert rev["uis_scope_alignment"]["Equity"]["status"] == "aligned"
    # Filtered attribution: benchmark weight rescales to 1.0
    attr = calculate_portfolio_attribution(db, include_asset_ids=["DEMO_EQ_A"])
    assert attr is not None
    eq_attr = next(c for c in attr["classes"] if c["class"] == "Equity")
    assert eq_attr["benchmark_weight"] == pytest.approx(1.0)
    # Context facts stays UNSCALED (80%)
    ctx_eq = next(r for r in build_context_allocation(db)["top"] if r["asset_class"] == "Equity")
    assert ctx_eq["target_pct"] == pytest.approx(80.0)
    # Context builder investor profile includes non-rebalanceable (sums to 100%)
    prof_en = _builder(db, "en")._build_investor_profile_section("summary")
    assert "Equity 80%" in prof_en and "Real Estate 10%" in prof_en and "Insurance 10%" in prof_en

    # 99%-sum profile (no excluded targets): rescale_factor must stay 1.0 (byte-identical)
    _set_profile_targets(db, {"US Equity": 50.0, "US Bonds": 49.0})
    t99 = load_active_profile_targets(db, include_non_rebalanceable=False)
    assert t99.excluded_target_total == 0.0 and t99.rescale_factor() == 1.0
    eq99 = next(r for r in build_compass_allocation(db) if r["class_name"] == "Equity")
    fi99 = next(r for r in build_compass_allocation(db) if r["class_name"] == "Fixed Income")
    assert eq99["target_pct"] == pytest.approx(50.0)
    assert fi99["target_pct"] == pytest.approx(49.0)


def test_strategy_reviewer_sums_colliding_normalized_scope_labels(db):
    # Make 'Gold' a top-level class alongside 'Commodity'; both normalize to 'Commodity' in strategy_reviewer.
    db.execute("UPDATE taxonomy_classes SET parent_id = NULL, level = 0 WHERE name = 'Gold'")
    pid = int(db.execute("SELECT id FROM risk_profiles WHERE is_active = TRUE ORDER BY id LIMIT 1").fetchone()[0])
    db.execute("DELETE FROM risk_profile_allocations WHERE profile_id = ?", [pid])
    comm_id = int(db.execute("SELECT id FROM taxonomy_classes WHERE name = 'Commodity' AND parent_id IS NULL").fetchone()[0])
    gold_id = int(db.execute("SELECT id FROM taxonomy_classes WHERE name = 'Gold' AND parent_id IS NULL").fetchone()[0])
    eq_id = int(db.execute("SELECT id FROM taxonomy_classes WHERE name = 'US Equity'").fetchone()[0])
    db.execute(
        "INSERT INTO risk_profile_allocations (id, profile_id, class_id, target_pct) VALUES "
        "(901, ?, ?, 80.0), (902, ?, ?, 12.0), (903, ?, ?, 8.0)",
        [pid, eq_id, pid, comm_id, pid, gold_id],
    )
    rev = review_allocation_alignment(db)
    assert rev["uis_scope_alignment"]["Commodity"]["target_pct"] == pytest.approx(20.0)


def test_validate_allocations_handles_decimal_current_pct_and_sub_targets_only(db):
    _set_profile_targets(db, {"US Equity": 60.0, "Cash Deposit": 40.0})
    # current_allocations.current_pct is DECIMAL(5,2) in schema -> returns Decimal
    db.execute(
        "INSERT INTO current_allocations (asset_class, asset_subclass, current_pct, is_rebalanceable, snapshot_date) "
        "VALUES ('US Equity', NULL, ?, TRUE, ?), ('Equity', NULL, ?, TRUE, ?), ('Property', NULL, ?, FALSE, ?)",
        [Decimal("75.50"), SNAP, Decimal("75.50"), SNAP, Decimal("50.00"), SNAP],
    )
    drifts = validate_allocations(db, threshold_pct=5.0)
    assert len(drifts) == 1
    assert drifts[0].asset_class == "US Equity"
    assert drifts[0].current_pct == pytest.approx(75.5)
    assert drifts[0].drift_pct == pytest.approx(15.5)
    assert drifts[0].recommendation == "reduce"


def test_minimal_schema_without_optional_columns():
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE taxonomy_classes (id INTEGER, name VARCHAR, parent_id INTEGER)")
    conn.execute("CREATE TABLE risk_profiles (id INTEGER, is_active BOOLEAN)")
    conn.execute("CREATE TABLE risk_profile_allocations (profile_id INTEGER, class_id INTEGER, target_pct DOUBLE)")
    conn.execute("INSERT INTO taxonomy_classes VALUES (1, 'Equity', NULL), (2, 'US Equity', 1)")
    conn.execute("INSERT INTO risk_profiles VALUES (1, TRUE)")
    conn.execute("INSERT INTO risk_profile_allocations VALUES (1, 2, 100.0)")

    loaded = load_active_profile_targets(conn, include_non_rebalanceable=False)
    assert loaded.has_targets is True
    assert loaded.profile_id == 1 and loaded.profile_name is None
    assert loaded.sub_targets == {"US Equity": 100.0}
    assert loaded.top_targets == {"Equity": 100.0}
    assert loaded.name_cn == {} and loaded.name_en == {}
    conn.close()


def test_multiple_active_profiles_deterministically_selects_lowest_id(db):
    db.execute("UPDATE risk_profiles SET is_active = FALSE")
    db.execute(
        "INSERT INTO risk_profiles (id, name, name_en, is_active) VALUES "
        "(90, 'Alpha', 'Alpha', TRUE), (91, 'Beta', 'Beta', TRUE)"
    )
    eq_id = int(db.execute("SELECT id FROM taxonomy_classes WHERE name = 'US Equity'").fetchone()[0])
    bond_id = int(db.execute("SELECT id FROM taxonomy_classes WHERE name = 'US Bonds'").fetchone()[0])
    db.execute(
        "INSERT INTO risk_profile_allocations (id, profile_id, class_id, target_pct) VALUES "
        "(910, 90, ?, 70.0), (911, 90, ?, 30.0), (912, 91, ?, 20.0), (913, 91, ?, 80.0)",
        [eq_id, bond_id, eq_id, bond_id],
    )
    loaded = load_active_profile_targets(db, include_non_rebalanceable=False)
    assert loaded.profile_id == 90
    assert loaded.profile_name == "Alpha"
    assert loaded.top_targets == {"Equity": 70.0, "Fixed Income": 30.0}

    # If lowest-id active profile has NO targets, never mix its name with a higher-id profile's targets
    db.execute("DELETE FROM risk_profile_allocations WHERE profile_id = 90")
    empty_first = load_active_profile_targets(db, include_non_rebalanceable=False)
    assert empty_first.profile_id == 90
    assert empty_first.profile_name == "Alpha"
    assert empty_first.has_targets is False
    assert empty_first.top_targets == {} and empty_first.sub_targets == {}
