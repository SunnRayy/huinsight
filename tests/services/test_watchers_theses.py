"""Unit tests for src/services/watchers/theses.py (rules-and-watchers.md A4)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.valuation import anchors as anchors_svc
from src.services.watchers import WatcherNotFoundError, theses as svc

TODAY = date(2026, 6, 15)


@pytest.fixture
def db(tmp_path):
    with DatabaseConnector(str(tmp_path / "theses.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        # Held: 2 rebalanceable non-cash (DEMO_EQ_A, RSU_AMZN), 1 cash-like, 1 non-rebalanceable Property
        rows = [
            ("DEMO_EQ_A", "Demo Equity A", "US Equity", True, 100.0, 100000.0),
            ("RSU_AMZN", "Demo RSU", "US Equity", True, 50.0, 50000.0),
            ("DEMO_CASH_A", "Demo Cash", "Cash Checking", True, 50000.0, 50000.0),
            ("Property_DEMO", "Demo Home", "Property", False, 1.0, 500000.0),
        ]
        for aid, name, cls, rebal, qty, mv in rows:
            conn.execute(
                "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
                "VALUES (?, ?, ?, ?)", [aid, name, cls, rebal]
            )
            conn.execute(
                "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, "
                "currency, source_system, is_shadow) VALUES (?, ?, ?, ?, ?, 'CNY', 'Manual', FALSE)",
                [TODAY, aid, name, qty, mv],
            )
        yield conn


def _thesis(**over):
    return {
        "thesis_summary": "Compound earnings at reasonable valuation",
        "invalidation_criteria": "Operating margin drops below target floor",
        "exit_plan": "Trim in two tranches if invalidated",
        "rule_bucket": "value",
        "next_review_date": "2026-06-15",
        "review_cadence_days": 90,
        "anchor_ticker": "BRK/B",
        **over,
    }


def test_upsert_coverage_effective_bucket_and_review_cadence(db):
    created = svc.upsert_asset_thesis(db, "DEMO_EQ_A", _thesis(), today=TODAY)
    assert created["anchor_ticker"] == "BRK-B"
    assert created["review_due"] is True
    assert created["effective_bucket"] == "value"

    # Descriptive rule_bucket='value' never overrides canonical config bucket for RSU_AMZN ('compliance')
    rsu = svc.upsert_asset_thesis(
        db, "RSU_AMZN", _thesis(rule_bucket="value", next_review_date="2026-08-01"), today=TODAY
    )
    assert rsu["rule_bucket"] == "value"
    assert rsu["effective_bucket"] == "compliance"

    listing = svc.list_asset_theses(db, status="active", today=TODAY)
    # Coverage counts ONLY held rebalanceable non-cash (DEMO_EQ_A + RSU_AMZN = 2; excludes Cash & Property!)
    assert listing["summary"]["held_rebalanceable_non_cash_total"] == 2
    assert listing["summary"]["held_with_thesis"] == 2
    assert listing["summary"]["review_due_count"] == 1

    # Mark reviewed uses review_cadence_days (90d) when next_review_date omitted
    reviewed = svc.mark_thesis_reviewed(db, "DEMO_EQ_A", {}, today=TODAY)
    assert reviewed["last_reviewed_at"] is not None
    assert reviewed["next_review_date"] == (TODAY + timedelta(days=90)).isoformat()
    assert reviewed["review_due"] is False

    # Replace preserves last_reviewed_at and status when status omitted
    svc.upsert_asset_thesis(db, "DEMO_EQ_A", _thesis(status="archived"), today=TODAY)
    replaced = svc.upsert_asset_thesis(db, "DEMO_EQ_A", _thesis(thesis_summary="Updated thesis"), today=TODAY)
    assert replaced["status"] == "archived" and replaced["last_reviewed_at"] == reviewed["last_reviewed_at"]

    assert svc.delete_asset_thesis(db, "DEMO_EQ_A") == {"asset_id": "DEMO_EQ_A", "deleted": True}
    with pytest.raises(WatcherNotFoundError) as exc:
        svc.mark_thesis_reviewed(db, "DEMO_EQ_A", {}, today=TODAY)
    assert exc.value.code == "thesis_not_found"


def test_read_only_1a_anchor_join_and_staleness_flags(db):
    anchors_svc.upsert_anchor(
        db, "BRK-B", "pb_ratio",
        {"invalidation_threshold": 1.6, "recovery_threshold": 1.2, "manual_denominator": 200.0,
         "denominator_as_of": (TODAY - timedelta(days=10)).isoformat()},
        today=TODAY,
    )
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES ('BRK-B', ?, 340.0, 'test')", [TODAY])
    item = svc.upsert_asset_thesis(db, "DEMO_EQ_A", _thesis(anchor_ticker="BRK/B"), today=TODAY)
    la = item["linked_anchor"]
    assert la is not None
    assert (la["ticker"], la["metric"], la["status"]) == ("BRK-B", "pb_ratio", "invalidated")
    assert la["current_value"] == pytest.approx(1.7, abs=0.01)
    assert la["invalidation_distance_pct"] is not None and la["invalidation_distance_pct"] < 0
    assert (la["price_is_stale"], la["denominator_is_stale"]) == (False, False)

    listing = svc.list_asset_theses(db, today=TODAY)
    assert listing["summary"]["anchor_invalidated_count"] == 1


def test_recent_decision_count_and_alerts(db):
    # 2 decisions within 365d, 1 older decision (>365d), 1 imported fill (not a decision)
    db.execute(
        "INSERT INTO trade_logs (log_date, asset_id, action, suggestion_source, decision_reason) VALUES "
        "(?, 'DEMO_EQ_A', 'Buy', 'manual', 'Entry'), "
        "(?, 'DEMO_EQ_A', 'Buy', 'manual', 'Add'), "
        "(?, 'DEMO_EQ_A', 'Buy', 'manual', 'Too old'), "
        "(?, 'DEMO_EQ_A', 'Buy', 'imported', 'Broker sync fill')",
        [
            TODAY - timedelta(days=10), TODAY - timedelta(days=100),
            TODAY - timedelta(days=400), TODAY - timedelta(days=5),
        ],
    )
    item = svc.upsert_asset_thesis(db, "DEMO_EQ_A", _thesis(next_review_date="2026-06-10"), today=TODAY)
    assert item["recent_decision_count"] == 2
    alerts = svc.thesis_review_alerts(db, today=TODAY)
    assert len(alerts) == 1 and alerts[0]["data"]["kind"] == "thesis_review_due" and alerts[0]["data"]["count"] == 1


def test_cadence_only_upsert_derives_next_review_date(db):
    """#4: review_cadence_days without next_review_date derives today + cadence so review eventually comes due."""
    saved = svc.upsert_asset_thesis(
        db, "DEMO_EQ_A", _thesis(next_review_date=None, review_cadence_days=30), today=TODAY
    )
    due_day = TODAY + timedelta(days=30)
    assert saved["next_review_date"] == due_day.isoformat() and saved["review_due"] is False
    listed = svc.list_asset_theses(db, today=due_day)
    assert listed["theses"][0]["review_due"] is True and listed["summary"]["review_due_count"] == 1
