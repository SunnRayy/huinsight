"""Tests for P10 F2 Risk Correlation metadata: measured_pairs, stale_threshold_days, stale_class_readers."""
from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema


def test_risk_correlation_measured_pairs_and_stale_class_readers(tmp_path):
    db_path = tmp_path / "corr_f2.duckdb"
    conn = DatabaseConnector(str(db_path))
    initialize_schema(conn)
    conn.run_migrations()

    # Register 3 classes:
    # - Equity: fresh (weekly up to 2026-12-18), varying series
    # - Fixed Income: fresh (weekly up to 2026-12-18), FLAT series (value = 10000 every week -> corr NaN -> value: null)
    # - Alternatives: stale (last observed 2026-10-01, > 30d behind 2026-12-18), active row Consolidated with underlying Broker_IBKR
    for aid, cls in (
        ("US_STK_VOO", "US Equity"),
        ("US_BND_BND", "US Bond"),
        ("US_STK_ALT", "Commodities"),
    ):
        conn.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) VALUES (?, ?, ?, TRUE)",
            [aid, aid, cls],
        )

    start = date(2026, 8, 7)
    for w in range(20):
        day = start + timedelta(days=7 * w)
        eq_val = 10000.0 * (1.0 + 0.02 * ((-1) ** w) + 0.005 * w)
        conn.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, source_system, is_shadow) "
            "VALUES (?, 'US_STK_VOO', 10, ?, 'Schwab_CSV', FALSE)",
            [day, eq_val],
        )
        # Flat series: sufficient overlap (>= 8) but zero variance -> Pearson correlation is NaN -> value: null!
        conn.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, source_system, is_shadow) "
            "VALUES (?, 'US_BND_BND', 10, 10000.0, 'Schwab_CSV', FALSE)",
            [day],
        )
        if w < 8:
            alt_val = 5000.0 * (1.0 + 0.03 * ((w % 3) - 1))
            # Underlying reader row (shadowed) + Consolidated active row
            conn.execute(
                "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, source_system, is_shadow) "
                "VALUES (?, 'US_STK_ALT', 5, ?, 'Broker_IBKR', TRUE)",
                [day, alt_val],
            )
            conn.execute(
                "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, source_system, is_shadow) "
                "VALUES (?, 'US_STK_ALT', 5, ?, 'Consolidated', FALSE)",
                [day, alt_val],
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
        resp = client.get("/risk/correlation", params={"include_non_rebalanceable": "true"})
        assert resp.status_code == 200, resp.text
        body = resp.json()

        assert body["stale_threshold_days"] == 30
        assert body["total_pairs"] == 3

        # Verify measured_pairs equals exact count of non-null off-diagonal pairs (NOT total - insufficient!)
        by_asset = {row["asset"]: row["correlations"] for row in body["matrix"]}
        assets = body["assets"]
        expected_measured = sum(
            1
            for i, a in enumerate(assets)
            for b in assets[i + 1 :]
            if by_asset[a][b]["value"] is not None
        )
        assert body["measured_pairs"] == expected_measured
        # Flat Fixed Income pairs have >=8 overlap (not counted in insufficient_pairs) yet value is null!
        assert body["measured_pairs"] < body["total_pairs"] - body["insufficient_pairs"]

        # Stale class resolves Consolidated -> underlying Broker_IBKR -> reader_key="ibkr"
        stale_map = body["stale_class_readers"]
        assert "Commodities" in stale_map
        assert stale_map["Commodities"]["reader_key"] == "ibkr"
        assert stale_map["Commodities"]["age_days"] > 30
    finally:
        app.dependency_overrides.clear()
