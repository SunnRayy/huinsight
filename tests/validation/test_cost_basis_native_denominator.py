"""``cost_basis_ratio_under_10x`` compares native with native (dual-currency-integrity.md I4)."""
from __future__ import annotations

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.validation.data_integrity_gate import BLOCKING_CHECKS, _check_cost_basis_ratio as check


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "cost.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    yield conn
    conn.close()


def _row(db, asset, currency, mv, native, rate, cost_unit, qty=10):
    db.execute(
        """INSERT INTO holdings (snapshot_date, asset_id, quantity, market_price_unit, market_value, currency,
               source_system, is_shadow, market_value_native, fx_rate, cost_price_unit)
           VALUES ('2026-11-17', ?, ?, 1, ?, ?, 'Schwab_CSV', FALSE, ?, ?, ?)""",
        [asset, qty, mv, currency, native, rate, cost_unit])


def test_still_blocking():
    assert "cost_basis_ratio_under_10x" in BLOCKING_CHECKS


def test_usd_row_with_native_cost_12x_fails_now_and_passed_before(db):
    # native value 1000 USD (7000 CNY at 7.0); native cost 12000 USD = 12x native, only 1.7x the CNY value
    _row(db, "US_BAD", "USD", 7000.0, 1000.0, 7.0, cost_unit=1200.0)
    old_ratio = 1200.0 * 10 / 7000.0
    assert old_ratio < 10
    result = check(db)
    assert not result.passed and "US_BAD" in result.details and "(USD)" in result.details


def test_usd_row_within_10x_native_passes(db):
    _row(db, "US_OK", "USD", 7000.0, 1000.0, 7.0, cost_unit=90.0)
    assert check(db).passed


def test_cny_row_unchanged(db):
    _row(db, "CN_BAD", "CNY", 1000.0, 1000.0, 1, cost_unit=1100.0)
    _row(db, "CN_OK", "CNY", 1000.0, 1000.0, 1, cost_unit=900.0)
    result = check(db)
    assert not result.passed and "CN_BAD" in result.details and "CN_OK" not in result.details


def test_usd_row_without_native_uses_value_over_rate(db):
    _row(db, "US_NONATIVE", "USD", 7000.0, None, 7.0, cost_unit=1200.0)
    assert not check(db).passed
    _row(db, "US_NONATIVE2", "USD", 7000.0, None, 7.0, cost_unit=90.0)
    assert "US_NONATIVE2" not in check(db).details
