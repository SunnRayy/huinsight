"""Tests for deviation exemptions, unified drift parity, alert checks #7a-#8, and pre-V235 fallback."""
from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import advisor_strategy
from src.services.alert_generator import generate_alerts
from src.services.watchers import (
    WatcherValidationError,
    earmarks,
    exemptions as ex_svc,
    obligations,
    theses,
)

TODAY = date(2026, 6, 15)


@pytest.fixture
def db(tmp_path):
    with DatabaseConnector(str(tmp_path / "exemptions_alerts.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        # Activate a deterministic risk profile: Equity 70%, Fixed Income 20%, Cash 10%
        conn.execute("UPDATE risk_profiles SET is_active = FALSE")
        pid = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM risk_profiles").fetchone()[0]
        conn.execute(
            "INSERT INTO risk_profiles (id, name, name_en, is_active, activated_by_user_at) "
            "VALUES (?, 'Demo Balanced', 'Demo Balanced', TRUE, TIMESTAMP '2026-01-01 00:00:00')", [pid]
        )
        cls_ids = {r[0]: int(r[1]) for r in conn.execute("SELECT name, id FROM taxonomy_classes").fetchall()}
        next_alloc = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM risk_profile_allocations").fetchone()[0]
        for offset, (cname, pct) in enumerate([("Equity", 70.0), ("Fixed Income", 20.0), ("Cash", 10.0)]):
            conn.execute(
                "INSERT INTO risk_profile_allocations (id, profile_id, class_id, target_pct) VALUES (?, ?, ?, ?)",
                [next_alloc + offset, pid, cls_ids[cname], pct],
            )
        # Actual: Equity 50% (-20pp under), Fixed Income 20% (0pp), Cash 30% (+20pp over)
        for aid, cls, mv in [
            ("DEMO_EQ_A", "US Equity", 50000.0),
            ("DEMO_BOND_A", "CN Bonds", 20000.0),
            ("DEMO_CASH_A", "Cash Checking", 30000.0),
        ]:
            conn.execute(
                "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
                "VALUES (?, ?, ?, TRUE)", [aid, aid, cls]
            )
            conn.execute(
                "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, "
                "currency, source_system, is_shadow) VALUES (?, ?, ?, 100, ?, 'CNY', 'Manual', FALSE)",
                [TODAY, aid, aid, mv],
            )
        yield conn


def _ex(**over):
    return {
        "asset_class": "Cash", "direction": "overweight", "max_exempt_drift_pp": 25.0,
        "reason_code": "earmarked_staging_pool", "reason_note": "Staged cash deployment pool",
        "expires_on": "2026-12-31", **over,
    }


def test_exemption_validation_top_level_only_and_guard_required(db):
    # Sub-class rejected
    with pytest.raises(WatcherValidationError) as exc:
        ex_svc.create_deviation_exemption(db, _ex(asset_class="US Equity"), today=TODAY)
    assert exc.value.code == "exemption_class_invalid"

    # Non-rebalanceable top-level class rejected
    non_rebal = db.execute(
        "SELECT name FROM taxonomy_classes WHERE parent_id IS NULL AND is_rebalanceable = FALSE LIMIT 1"
    ).fetchone()
    if non_rebal:
        with pytest.raises(WatcherValidationError) as exc:
            ex_svc.create_deviation_exemption(db, _ex(asset_class=non_rebal[0]), today=TODAY)
        assert exc.value.code == "exemption_class_invalid"

    # Both cap and expires_on missing -> exemption_guard_required
    with pytest.raises(WatcherValidationError) as exc:
        ex_svc.create_deviation_exemption(db, _ex(max_exempt_drift_pp=None, expires_on=None), today=TODAY)
    assert exc.value.code == "exemption_guard_required"


def test_signed_drift_matching_lowest_id_and_unified_parity(db):
    # Underweight exemption on Cash must NOT match Cash's +20pp overweight drift!
    ex_svc.create_deviation_exemption(db, _ex(asset_class="Cash", direction="underweight"), today=TODAY)
    by_design: list[dict] = []
    alerts = generate_alerts(db, by_design=by_design, today=TODAY)
    drift_classes = {a["data"]["asset_class"] for a in alerts if a["category"] == "drift"}
    assert drift_classes == {"Cash", "Equity"} and by_design == []

    # Add two matching overweight exemptions on Cash: lowest id wins deterministically
    first = ex_svc.create_deviation_exemption(
        db, _ex(asset_class="Cash", direction="overweight", reason_note="First"), today=TODAY
    )
    ex_svc.create_deviation_exemption(db, _ex(asset_class="Cash", direction="any", reason_note="Second"), today=TODAY)

    by_design2: list[dict] = []
    alerts2 = generate_alerts(db, by_design=by_design2, today=TODAY)
    drift_classes2 = {a["data"]["asset_class"] for a in alerts2 if a["category"] == "drift"}
    assert drift_classes2 == {"Equity"}
    assert len(by_design2) == 1 and by_design2[0]["exemption_id"] == first["id"]
    assert by_design2[0]["drift_pct"] == pytest.approx(20.0, abs=0.1)

    # Strategy Alignment agrees on class names, signed drift, and matched exemption
    align = advisor_strategy.allocation_vs_profile(db, today=TODAY)
    by_name = {c["class_name"]: c for c in align["classes"]}
    assert by_name["Cash"]["by_design_exemption"]["id"] == first["id"]
    assert by_name["Equity"]["by_design_exemption"] is None
    assert (align["drifting_count"], align["exempted_drifting_count"]) == (2, 1)


def test_expired_and_lapsed_earmark_exemptions_resume_drift_and_fire_7c(db):
    em = earmarks.create_cash_earmark(db, {
        "name": "Pool", "purpose": "Deploy", "category": "staging_pool",
        "allocation_mode": "fixed_amount", "amount": 20000, "currency": "CNY",
    })
    ex_svc.create_deviation_exemption(db, _ex(asset_class="Cash", earmark_id=em["id"]), today=TODAY)
    # Active earmark -> Cash drift suppressed
    bd: list[dict] = []
    drift_now = {
        a["data"]["asset_class"]
        for a in generate_alerts(db, by_design=bd, today=TODAY)
        if a["category"] == "drift"
    }
    assert "Cash" not in drift_now
    assert len(bd) == 1

    # Release earmark -> earmark_lapsed -> drift alarm resumes AND #7c exemption_expired fires!
    earmarks.update_cash_earmark(db, em["id"], {
        "name": "Pool", "purpose": "Deploy", "category": "staging_pool",
        "allocation_mode": "fixed_amount", "amount": 20000, "currency": "CNY", "status": "released",
    })
    bd2: list[dict] = []
    alerts = generate_alerts(db, by_design=bd2, today=TODAY)
    assert "Cash" in {a["data"]["asset_class"] for a in alerts if a["category"] == "drift"}
    assert bd2 == []
    ex_alerts = [a for a in alerts if a["category"] == "exemption"]
    assert len(ex_alerts) == 1 and ex_alerts[0]["data"]["kind"] == "exemption_expired"

    # Also test date expiry on Equity
    ex_svc.create_deviation_exemption(
        db, _ex(asset_class="Equity", direction="underweight", expires_on="2026-06-14"), today=TODAY
    )
    items = ex_svc.list_deviation_exemptions(db, today=TODAY)["exemptions"]
    assert any(i["asset_class"] == "Equity" and i["effective_state"] == "expired" for i in items)


def test_fail_open_when_exemption_table_errors(db):
    ex_svc.create_deviation_exemption(db, _ex(asset_class="Cash"), today=TODAY)
    real_exec = db.execute

    def broken(query, params=()):
        if "FROM deviation_exemptions" in query:
            raise RuntimeError("forced exemption failure")
        return real_exec(query, params)

    proxy = MagicMock(wraps=db)
    proxy.execute.side_effect = broken
    failed: list[str] = []
    alerts = generate_alerts(proxy, failed, today=TODAY)
    assert "exemption" in failed
    # Fail-open: drift alerts still emitted for Cash and Equity!
    assert {"Cash", "Equity"} <= {a["data"]["asset_class"] for a in alerts if a["category"] == "drift"}


def test_isolated_checks_7a_7b_7c_and_8(db):
    obligations.create_obligation(db, {
        "title": "Overdue item", "category": "hard_deadline", "due_date": "2026-06-10",
    }, today=TODAY)
    theses.upsert_asset_thesis(db, "DEMO_EQ_A", {
        "thesis_summary": "Hold for earnings", "invalidation_criteria": "Margin collapse",
        "next_review_date": "2026-06-15",
    }, today=TODAY)
    ex_svc.create_deviation_exemption(db, _ex(asset_class="Cash", expires_on="2026-06-01"), today=TODAY)
    db.execute(
        "INSERT INTO valuation_snapshots (snapshot_date, ticker, display_name, row_kind, asset_id, asset_class, "
        "pe_forward, pe_fwd_pct, pct_years, valuation_signal, signal_basis) "
        "VALUES (?, 'DEMO_EQ_A', 'Demo Eq A', 'holding', 'DEMO_EQ_A', 'US_STOCK', 35.0, 92.0, 10, 'HIGH', 'test')",
        [TODAY],
    )
    failed: list[str] = []
    alerts = generate_alerts(db, failed, today=TODAY)
    assert failed == []
    cats = {a["category"] for a in alerts}
    assert {"obligation", "thesis_review", "exemption", "valuation_review"} <= cats


def test_pre_v235_tables_absent_fallback(tmp_path):
    """Pre-existing callers guard V235 tables with table_exists() and stay healthy on pre-V235 DBs."""
    with DatabaseConnector(str(tmp_path / "pre_v235.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        # Simulate pre-V235 catalog by verifying information_schema query returns 0 for V235 tables
        real_exec = conn.execute

        def hide_v235(query, params=()):
            if "information_schema.tables" in query and params and params[0] in (
                "obligations", "cash_earmarks", "asset_theses", "deviation_exemptions", "valuation_reviews"
            ):
                m = MagicMock()
                m.fetchone.return_value = (0,)
                return m
            return real_exec(query, params)

        proxy = MagicMock(wraps=conn)
        proxy.execute.side_effect = hide_v235
        failed: list[str] = []
        generate_alerts(proxy, failed, today=TODAY)
        assert not (set(failed) & {"obligation", "thesis_review", "exemption", "valuation_review"})
        align = advisor_strategy.allocation_vs_profile(proxy, today=TODAY)
        assert "exempted_drifting_count" in align
