"""Tests for src/services/alert_generator.py — Round 5 finding #8.

Drift alerts were computed only against `review_allocation_alignment(db)
["target_scope_alignment"]` — rows in `target_allocations WHERE
source='Strategic_Profile'`, which exist only in the owner's hand-curated
database. Every other install has no such rows but does have an active risk
profile (`risk_profile_allocations`, seeded by migration V193) — so drift
alerts read a hard zero on every non-owner install, no matter how far the
portfolio had actually drifted. `generate_alerts()` must fall back to the
risk-profile scope (`uis_scope_alignment`) when the strategic scope is empty,
and `drift_basis()` must say plainly when *neither* scope has any targets at
all, so a caller can tell "checked, nothing drifted" from "not measurable".

Program RVW D2 (2026-11-15): drift is measured against the active risk profile
only. Strategic_Profile rows in `target_allocations` no longer take precedence;
they are not read for drift at all.
"""
from pathlib import Path

import duckdb
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database
from src.services.alert_generator import drift_basis, generate_alerts


def _seed_concentrated_us_equity_holding(db) -> None:
    """A single holding, entirely in one sub-class, guarantees >5pp drift
    against any of the seeded risk-profile targets (none target 100%)."""
    db.execute(
        """
        INSERT INTO asset_registry (canonical_id, display_name, asset_class)
        VALUES ('US_STK_AAPL', 'Apple', 'US Equity')
        """
    )
    db.execute(
        """
        INSERT INTO holdings (snapshot_date, asset_id, market_value, source_system, is_shadow)
        VALUES ('2026-09-20', 'US_STK_AAPL', 100000, 'Schwab_CSV', FALSE)
        """
    )


@pytest.fixture
def fresh_db(tmp_path):
    """A brand-new install taken through the real bootstrap path: V193 seeds
    the active ('Balanced') risk profile, but no owner-curated
    Strategic_Profile target_allocations row exists anywhere."""
    db = DatabaseConnector(str(tmp_path / "fresh.duckdb"))
    bootstrap_database(db)
    yield db
    db.close()


def test_drift_basis_is_risk_profile_on_a_fresh_install(fresh_db):
    assert drift_basis(fresh_db) == "risk_profile"


def test_generate_alerts_falls_back_to_risk_profile_targets_on_fresh_install(fresh_db):
    _seed_concentrated_us_equity_holding(fresh_db)

    alerts = generate_alerts(fresh_db)
    drift_alerts = [a for a in alerts if a["category"] == "drift"]

    assert drift_alerts, "expected at least one drift alert against the active risk profile"
    for alert in drift_alerts:
        assert alert["data"]["basis"] == "risk_profile"
        assert "vs risk profile: Balanced (default)" in alert["title"], alert["title"]
        assert "strategic" not in alert["title"], alert["title"]


def test_strategic_targets_are_ignored_for_drift(fresh_db):
    """D2: even with Strategic_Profile rows present, drift is measured against
    the active risk profile and every alert says so. (Before D2 these rows took
    precedence and the alerts read 'vs strategic targets'.)"""
    _seed_concentrated_us_equity_holding(fresh_db)
    fresh_db.execute(
        """
        INSERT INTO target_allocations (asset_class, target_pct, tolerance_pct, taxonomy_type, source, effective_date)
        VALUES
          ('US Equity', 30, 5, 'Asset Class', 'Strategic_Profile', '2026-09-01'),
          ('CN Equity', 30, 5, 'Asset Class', 'Strategic_Profile', '2026-09-01'),
          ('固定收益', 30, 5, 'Asset Class', 'Strategic_Profile', '2026-09-01'),
          ('现金', 10, 5, 'Asset Class', 'Strategic_Profile', '2026-09-01')
        """
    )

    assert drift_basis(fresh_db) == "risk_profile"

    drift_alerts = [a for a in generate_alerts(fresh_db) if a["category"] == "drift"]

    assert drift_alerts
    for alert in drift_alerts:
        assert alert["data"]["basis"] == "risk_profile"
        assert alert["data"]["yardstick"]["kind"] == "risk_profile"
        assert "strategic" not in alert["title"], alert["title"]


def _insert_trades(db, n, **cols):
    from datetime import date, timedelta
    names = ["log_date", "asset_id", "action", *cols]
    for i in range(n):
        values = [date.today() - timedelta(days=1 + i % 20), "US_STK_SYN", "Buy", *cols.values()]
        db.execute(
            f"INSERT INTO trade_logs ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
            values,
        )


def _trading_alerts(db):
    return [a for a in generate_alerts(db) if a["category"] == "trading"]


def test_trading_frequency_ignores_imported_fills(fresh_db):
    """D3: imported broker/ledger fills (and auto-verdicted DCA rows) are not
    decisions, so twelve of them in 30 days raise no frequency alert."""
    _insert_trades(fresh_db, 12, suggestion_source="imported", decision_reason="importer memo")
    _insert_trades(fresh_db, 3, verification_result="auto: price-based verdict at +30d", verdict="neutral")

    assert _trading_alerts(fresh_db) == []


def test_trading_frequency_counts_decisions(fresh_db):
    _insert_trades(fresh_db, 9, suggestion_source="manual", decision_reason="owner reason")
    _insert_trades(fresh_db, 5, suggestion_source="imported", decision_reason="importer memo")

    alerts = _trading_alerts(fresh_db)
    assert len(alerts) == 1
    assert alerts[0]["data"]["count_30d"] == 9


def test_drift_alert_names_the_seeded_default_profile(fresh_db):
    """Round 7 #1: the fresh-install profile is V193's default, which the user
    never chose — every drift alert must say which profile and that it is the
    default, from the stored flag rather than the profile's name."""
    _seed_concentrated_us_equity_holding(fresh_db)
    active_id, active_name = fresh_db.execute(
        "SELECT id, name FROM risk_profiles WHERE is_active = TRUE"
    ).fetchone()

    drift_alerts = [a for a in generate_alerts(fresh_db) if a["category"] == "drift"]

    assert drift_alerts
    for alert in drift_alerts:
        assert alert["data"]["yardstick"] == {
            "kind": "risk_profile",
            "profile_id": active_id,
            "profile_name": active_name,
            "is_default": True,
        }
        for key in ("asset_class", "asset_class_cn", "drift_pct", "actual_pct", "target_pct"):
            assert key in alert["data"], key


def test_default_marker_clears_once_the_user_activates_a_profile(fresh_db):
    """Activating a profile through the manager (the API's only path) records
    the choice — even re-activating the same seeded profile, and even with the
    same name, the marker goes."""
    from src.classification.risk_profile_manager import RiskProfileManager

    _seed_concentrated_us_equity_holding(fresh_db)
    active_id = fresh_db.execute("SELECT id FROM risk_profiles WHERE is_active = TRUE").fetchone()[0]

    RiskProfileManager(fresh_db).activate_profile(active_id)

    drift_alerts = [a for a in generate_alerts(fresh_db) if a["category"] == "drift"]
    assert drift_alerts
    for alert in drift_alerts:
        assert alert["data"]["yardstick"]["is_default"] is False
        assert "(default)" not in alert["title"], alert["title"]


def test_drift_basis_is_none_when_neither_scope_has_targets():
    """No risk profile, no strategic targets — a fresh schema before V193 has
    ever run (or one where both were cleared). Drift is not measurable."""
    conn = duckdb.connect(":memory:")
    schema_sql = Path("src/database/schema.sql").read_text(encoding="utf-8")
    conn.execute(schema_sql)

    assert drift_basis(conn) is None


def test_generate_alerts_reports_no_drift_alerts_when_no_targets_exist():
    """The honest-zero case: with nothing to compare against, generate_alerts
    must not fabricate a drift alert, but it also must not be the sole signal
    a caller sees — that is what drift_basis() is for (see /decisions/stats)."""
    conn = duckdb.connect(":memory:")
    schema_sql = Path("src/database/schema.sql").read_text(encoding="utf-8")
    conn.execute(schema_sql)
    conn.execute(
        """
        INSERT INTO asset_registry (canonical_id, display_name, asset_class)
        VALUES ('US_STK_AAPL', 'Apple', 'US Equity')
        """
    )
    conn.execute(
        """
        INSERT INTO holdings (snapshot_date, asset_id, market_value, source_system, is_shadow)
        VALUES ('2026-09-20', 'US_STK_AAPL', 100000, 'Schwab_CSV', FALSE)
        """
    )

    alerts = generate_alerts(conn)
    assert not [a for a in alerts if a["category"] == "drift"]
