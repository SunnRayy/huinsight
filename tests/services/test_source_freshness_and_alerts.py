"""Tests for A4 per-source freshness, P10 G1 data alerts, P10 F2 risk metadata & B68 fixes."""
from __future__ import annotations

import json
from datetime import date, datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.alert_generator import data_freshness_alerts, generate_alerts
from src.services.source_freshness import (
    DEFAULT_THRESHOLD_DAYS,
    get_sources_freshness,
    save_source_freshness,
)


@pytest.fixture
def fresh_db(tmp_path):
    db_path = tmp_path / "freshness.duckdb"
    conn = DatabaseConnector(str(db_path))
    initialize_schema(conn)
    conn.run_migrations()
    yield conn, db_path
    conn.close()


def test_source_freshness_state_matrix_and_upload_based_readers(fresh_db):
    db, _ = fresh_db
    today = date(2026, 12, 23)

    # Seed RSU with a sync-stamped holdings date of TODAY (must be IGNORED!) and an old txn + recent upload
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, source_system, is_shadow) "
        "VALUES (?, 'RSU_A', 10, 5000, 'RSU_Excel', FALSE)",
        [today],
    )
    db.execute(
        "INSERT INTO transactions (transaction_date, asset_id, transaction_type, quantity, price_unit, amount_net, source_system) "
        "VALUES (?, 'RSU_A', 'vest', 10, 100, 1000, 'RSU_Excel')",
        [date(2026, 8, 1)],
    )
    # Seed Schwab with aging date (age = 40 -> >= int(46*0.8)=36, <= 46 -> aging)
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, source_system, is_shadow) "
        "VALUES (?, 'US_STK_VOO', 10, 50000, 'Schwab_CSV', FALSE)",
        [date(2026, 11, 13)],
    )
    # Seed CN Fund fresh (age = 10)
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, source_system, is_shadow) "
        "VALUES (?, 'CN_FUND_000001', 100, 1000, 'CN_Fund_Excel', FALSE)",
        [date(2026, 12, 13)],
    )
    # Seed Financial Summary month 2026-11-01 -> data_through 2026-11-30 (age = 23 -> fresh)
    db.execute(
        "INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload, source_system) "
        "VALUES ('2026-11', ?, ?, 'Financial_Summary_Excel')",
        [date(2026, 11, 1), json.dumps({"合计总资产": 100000})],
    )
    # Seed Gold disabled, Insurance exempt
    settings = {
        "source_registry": {
            "schwab": {"enabled": True},
            "ibkr": {"enabled": True},
            "cn_fund": {"enabled": True},
            "financial_summary": {"enabled": True},
            "rsu": {"enabled": True},
            "gold": {"enabled": False},
            "insurance": {"enabled": True},
        }
    }
    save_source_freshness(db, "insurance", threshold_days=None, exempt=True, settings=settings, today=today)

    res = get_sources_freshness(db, settings, today=today)
    assert res["rsu"].data_through == "2026-08-01"  # sync-stamped holdings date ignored!
    assert res["rsu"].stale_status == "stale" and res["rsu"].file_stale is True
    assert res["schwab"].stale_status == "aging" and res["schwab"].file_stale is False
    assert res["cn_fund"].stale_status == "fresh" and res["cn_fund"].file_stale is False
    assert res["financial_summary"].data_through == "2026-11-30" and res["financial_summary"].stale_status == "fresh"
    assert res["ibkr"].stale_status == "unknown" and res["ibkr"].file_stale is False
    assert res["gold"].stale_status == "disabled" and res["gold"].file_stale is False
    assert res["insurance"].stale_status == "exempt" and res["insurance"].default_threshold_days == 365
    assert DEFAULT_THRESHOLD_DAYS["schwab"] == 46

    # Now record a valid intake_batch upload for RSU -> data_through advances to upload date -> fresh!
    from src.services.source_storage import ensure_upload_history_table
    ensure_upload_history_table(db)
    db.execute(
        "INSERT INTO source_upload_history (reader, filename, file_size_bytes, uploaded_at, is_valid, warnings, origin) "
        "VALUES ('rsu', 'rsu.xlsx', 100, ?, TRUE, '[]', 'intake_batch')",
        [datetime(2026, 12, 20, 10, 0)],
    )
    res2 = get_sources_freshness(db, settings, today=today)
    assert res2["rsu"].data_through == "2026-12-20" and res2["rsu"].stale_status == "fresh"


def test_freshness_api_validation_and_put_sources_keeps_pills(tmp_path, monkeypatch):
    db_path = tmp_path / "api_fresh.duckdb"
    conn = DatabaseConnector(str(db_path))
    initialize_schema(conn)
    conn.run_migrations()
    conn.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, source_system, is_shadow) "
        "VALUES (?, 'US_STK_VOO', 10, 50000, 'Schwab_CSV', FALSE)",
        [date.today()],
    )
    conn.close()

    settings = {"source_registry": {"schwab": {"enabled": True, "file_patterns": {"positions": "Individual-Positions-*.csv"}}}}
    monkeypatch.setattr("src.services.settings_manager.load_settings", lambda: settings)
    monkeypatch.setattr("src.services.settings_manager.save_source_registry", lambda updates: None)

    def _override_get_db():
        c = DatabaseConnector(str(db_path), read_only=True)
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)
        # Strict validation: reject booleans-as-ints, strings, out-of-range, unknown reader
        assert client.put("/settings/sources/nope/freshness", json={"threshold_days": 30, "exempt": False}).status_code == 404
        for bad in (
            {"threshold_days": True, "exempt": False},
            {"threshold_days": "30", "exempt": False},
            {"threshold_days": 0, "exempt": False},
            {"threshold_days": 3651, "exempt": False},
            {"threshold_days": 30, "exempt": "yes"},
        ):
            assert client.put("/settings/sources/schwab/freshness", json=bad).status_code == 422

        ok = client.put("/settings/sources/schwab/freshness", json={"threshold_days": 60, "exempt": False})
        assert ok.status_code == 200
        assert ok.json()["threshold_days"] == 60 and ok.json()["custom_threshold_days"] == 60

        # PUT /settings/sources must preserve freshness (NOT flip to "unknown")
        put_res = client.put("/settings/sources", json={"sources": [{"key": "schwab", "enabled": True}]})
        assert put_res.status_code == 200
        schwab_out = next(s for s in put_res.json()["sources"] if s["key"] == "schwab")
        assert schwab_out["stale_status"] == "fresh" and schwab_out["threshold_days"] == 60
    finally:
        app.dependency_overrides.clear()


def test_data_freshness_alerts_deduplication_and_isolation(fresh_db):
    db, _ = fresh_db
    today = date(2026, 12, 23)
    # Seed stale Schwab and stale Gold
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, source_system, is_shadow) "
        "VALUES (?, 'US_STK_VOO', 10, 50000, 'Schwab_CSV', FALSE)",
        [date(2026, 9, 1)],
    )
    db.execute(
        "INSERT INTO transactions (transaction_date, asset_id, transaction_type, quantity, price_unit, amount_net, source_system) "
        "VALUES (?, 'GOLD_PAPER', 'buy', 10, 500, 5000, 'Gold_Excel')",
        [date(2026, 9, 1)],
    )

    fake_cov_overdue = {
        "month_end": {
            "months": [{
                "month": "2026-11", "state": "waiting", "overdue": True, "done": 1, "total": 2,
                "inputs": [
                    {"code": "fs_row", "done": True, "action": "upload_reader:financial_summary"},
                    {"code": "source", "done": False, "action": "upload_reader:schwab"},
                ],
            }]
        }
    }
    settings = {"source_registry": {"schwab": {"enabled": True}, "gold": {"enabled": True}}}
    with patch("src.financial_analysis.flow_coverage.coverage_status", return_value=fake_cov_overdue), \
         patch("src.services.settings_manager.load_settings", return_value=settings):
        alerts = data_freshness_alerts(db, today=today)

    kinds = {a["data"]["kind"]: a for a in alerts}
    assert "month_end_overdue" in kinds
    assert kinds["month_end_overdue"]["data"]["link"] == "/data-sources#month-end"
    assert "sources_stale" in kinds
    # schwab is deduplicated out of sources_stale because month_end_overdue already flags it!
    assert kinds["sources_stale"]["data"]["readers"] == ["gold"]
    assert kinds["sources_stale"]["data"]["link"] == "/data-sources#sources-table"

    # Normal <=15d grace period (overdue=False) emits NO month_end_overdue alert
    fake_cov_grace = {
        "month_end": {"months": [{"month": "2026-11", "state": "waiting", "overdue": False, "done": 1, "total": 2, "inputs": []}]}
    }
    with patch("src.financial_analysis.flow_coverage.coverage_status", return_value=fake_cov_grace), \
         patch("src.services.settings_manager.load_settings", return_value=settings):
        alerts_grace = data_freshness_alerts(db, today=today)
    assert not any(a["data"]["kind"] == "month_end_overdue" for a in alerts_grace)

    # Failure in Check #6 appends "data" to failed without breaking other alerts
    failed: list[str] = []
    with patch("src.services.alert_generator.data_freshness_alerts", side_effect=RuntimeError("boom")):
        generate_alerts(db, failed=failed)
    assert "data" in failed


def test_b68_and_risk_matrix_contracts(tmp_path, monkeypatch):
    db_path = tmp_path / "b68.duckdb"
    conn = DatabaseConnector(str(db_path))
    initialize_schema(conn)
    conn.run_migrations()
    conn.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) VALUES ('US_STK_VOO', 'VOO', 'US Equity', TRUE)")
    conn.execute("INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, source_system, is_shadow) VALUES (?, 'US_STK_VOO', 10, 50000, 'Schwab_CSV', FALSE)", [date(2026, 12, 20)])
    conn.execute(
        "INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload, source_system) "
        "VALUES ('bad', ?, ?, 'Financial_Summary_Excel')",
        [date(2026, 11, 1), json.dumps({"合计总资产": "not_a_number"})],
    )
    conn.close()

    def _override_get_db():
        c = DatabaseConnector(str(db_path), read_only=True)
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)

        # B68 #5: /dashboard/kpi returns snapshot_date
        kpi = client.get("/dashboard/kpi")
        assert kpi.status_code == 200
        assert kpi.json()["snapshot_date"] == "2026-12-20"

        # B68 #3: corrupt balance_sheet_monthly row -> /performance/history returns 500
        perf = client.get("/performance/history")
        assert perf.status_code == 500

        # B68 #1: DB error inside calculate_portfolio_metrics -> /risk/metrics returns 500 (not silent 200 fallback)
        with patch("src.financial_analysis.metrics.get_portfolio_value_series", side_effect=RuntimeError("db down")):
            rm = client.get("/risk/metrics")
        assert rm.status_code == 500

        # B68 #2: /market-data/refresh/schedule returns 200 default on clean settings, 500 on corrupt YAML
        with patch("src.services.settings_manager.load_settings", return_value={}):
            r_ok = client.get("/market-data/refresh/schedule")
            assert r_ok.status_code == 200 and r_ok.json()["enabled"] is False
        with patch("src.services.settings_manager.load_settings", side_effect=ValueError("corrupt yaml")):
            r_bad = client.get("/market-data/refresh/schedule")
            assert r_bad.status_code == 500
    finally:
        app.dependency_overrides.clear()
