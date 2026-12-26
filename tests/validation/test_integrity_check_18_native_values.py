"""Integrity check ``holdings_native_value_consistency`` (native-values.md A6, Section B test 10).

Temp DBs (``tmp_path``) with the full schema; synthetic rows; no network.
"""
from __future__ import annotations

import duckdb
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.validation.data_integrity_gate import BLOCKING_CHECKS, INTEGRITY_CHECKS, is_blocking
from src.validation.fx_checks import check_holdings_native_value_consistency as check

NAME = "holdings_native_value_consistency"


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "check18.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    yield conn
    conn.close()


def _row(db, asset_id, day, currency, source, mv, native, rate, fx_date=None, qty=10, shadow=False):
    db.execute(
        """INSERT INTO holdings (snapshot_date, asset_id, quantity, market_price_unit, market_value,
               currency, source_system, is_shadow, market_value_native, fx_rate, fx_date)
           VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?)""",
        [day, asset_id, qty, mv, currency, source, shadow, native, rate, fx_date],
    )


def _clean(db):
    _row(db, "CN_FUND_SYN", "2026-11-02", "CNY", "CN_Fund_Excel", 1500.00, 1500.00, 1)
    _row(db, "US_STK_SYN", "2026-11-17", "USD", "Schwab_CSV", 6600.00, 1000.00, 6.6, "2026-11-17")
    _row(db, "HK_ETF_SYN", "2026-11-17", "HKD", "Broker_IBKR", 900.00, 1000.00, 0.9, "2026-11-17")
    # superseded snapshot without native: history, not checked by condition 2
    _row(db, "US_STK_SYN", "2026-10-01", "USD", "Schwab_CSV", 7000.00, None, None)
    # legacy source without native: not checked by condition 2
    _row(db, "US_STK_SYN", "2026-11-17", "USD", "PIS", 7000.00, None, None)
    # zero position: native 0, no rate, by design (A2)
    _row(db, "US_STK_SOLD_SYN", "2026-11-17", "USD", "RSU_Excel", 0, 0, None, qty=0)


def test_registered_advisory_not_blocking():
    assert NAME in dict(INTEGRITY_CHECKS)
    assert NAME not in BLOCKING_CHECKS and is_blocking(NAME) is False


def test_empty_db_passes(db):
    result = check(db)
    assert result.passed and not result.skipped


def test_db_before_v212_is_skipped():
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE holdings (asset_id VARCHAR, currency VARCHAR, market_value DECIMAL(20,2))")
    result = check(conn)
    assert result.passed and result.skipped and result.actual_value == "no_native_columns"
    conn.close()


def test_clean_fixture_passes(db):
    _clean(db)
    result = check(db)
    assert result.passed, result.details
    assert "invariant 0" in result.actual_value


def test_invariant_breach_detected(db):
    _clean(db)
    _row(db, "US_STK_BAD_SYN", "2026-11-17", "USD", "Schwab_CSV", 6700.00, 1000.00, 6.6)
    result = check(db)
    assert not result.passed
    assert "invariant 1" in result.actual_value
    assert "(US_STK_BAD_SYN, Schwab_CSV, 2026-11-17)" in result.details


def test_invariant_tolerates_rounding(db):
    _row(db, "US_STK_ROUND_SYN", "2026-11-17", "USD", "Schwab_CSV", 6600.04, 1000.00, 6.6)
    assert check(db).passed


@pytest.mark.parametrize("native, rate", [(None, 6.6), (1000.00, None)])
def test_current_active_foreign_row_missing_native_or_rate_detected(db, native, rate):
    _clean(db)
    _row(db, "US_STK_NEW_SYN", "2026-11-17", "USD", "Broker_IBKR", 6600.00, native, rate)
    result = check(db)
    assert not result.passed
    assert "current_foreign_missing 1" in result.actual_value
    assert "Broker_IBKR 1" in result.details


def test_shadowed_current_row_not_required(db):
    _row(db, "US_STK_SH_SYN", "2026-11-17", "USD", "Schwab_CSV", 6600.00, None, None, shadow=True)
    assert check(db).passed


def test_cny_rate_other_than_one_detected(db):
    _clean(db)
    _row(db, "CN_FUND_BAD_SYN", "2026-11-02", "CNY", "CN_Fund_Excel", 1500.00, 1500.00, 7.0)
    result = check(db)
    assert not result.passed
    assert "cny_rate_not_1 1" in result.actual_value


def test_market_value_holding_native_is_information_only(db):
    """A2 case 4 (shadowed history whose market_value is USD) is listed, not failed."""
    _clean(db)
    _row(db, "US_STK_RAW_SYN", "2026-03-13", "USD", "Schwab_CSV", 1000.00, 1000.00, None, shadow=True)
    result = check(db)
    assert result.passed, result.details
    assert "Info: 1 USD/HKD rows hold the native amount" in result.details
