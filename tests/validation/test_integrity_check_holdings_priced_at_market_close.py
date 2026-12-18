"""Integrity check ``holdings_priced_at_market_close`` (BACKLOG C13).

Temp DBs (``tmp_path``) with the full schema; synthetic rows; no network. C13 is done when the check
fails on US stocks ×7 and on CN funds ×7, which ``twr_in_range`` lets through.
"""
from __future__ import annotations

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.validation.data_integrity_gate import BLOCKING_CHECKS, INTEGRITY_CHECKS, is_blocking
from src.validation.unit_value_checks import NAME, check_holdings_priced_at_market_close as check

DAY = "2026-11-30"
RATE = 7.0


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "unit.duckdb"))
    initialize_schema(conn)
    conn.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', ?, 'synthetic')", [DAY, RATE])
    yield conn
    conn.close()


def _hold(conn, asset, qty, value, *, currency="CNY", day=DAY, price_day=DAY, shadow=False, source="Synthetic"):
    conn.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, currency, source_system, is_shadow, "
        "price_updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [day, asset, qty, value, currency, source, shadow, price_day])


def _close(conn, code, close, day=DAY):
    conn.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES (?, ?, ?, 'synthetic')",
                 [code, day, close])


def _portfolio(conn, us_factor=1.0, cn_factor=1.0):
    """Two US stocks, one RSU, two CN funds and gold, each at its close (× a unit-error factor)."""
    _close(conn, "SYNA", 100.0)
    _hold(conn, "US_STK_SYNA", 10, 10 * 100 * RATE * us_factor, currency="USD")
    _close(conn, "SYNB", 50.0)
    _hold(conn, "US_STK_SYNB", 4, 4 * 50 * RATE * us_factor, currency="USD")
    _close(conn, "SYNR", 200.0)
    _hold(conn, "RSU_SYNR", 3, 3 * 200 * RATE, currency="USD")
    _close(conn, "900001", 1.5)
    _hold(conn, "CN_FUND_900001", 1000, 1500 * cn_factor)
    _close(conn, "900002", 2.0)
    _hold(conn, "CN_FUND_900002", 500, 1000 * cn_factor)
    _close(conn, "Gold", 600.0)
    _hold(conn, "ALTS_Paper_Gold", 10, 6000)


def test_registered_and_advisory():
    assert NAME in [name for name, _ in INTEGRITY_CHECKS]
    assert NAME not in BLOCKING_CHECKS
    assert is_blocking(NAME) is False


def test_a_consistent_portfolio_passes(db):
    _portfolio(db)
    r = check(db)
    assert r.passed and not r.skipped and r.actual_value == 0, r.details


@pytest.mark.parametrize("us, cn, flagged", [(7.0, 1.0, {"US_STK_SYNA", "US_STK_SYNB"}),
                                              (1.0, 7.0, {"CN_FUND_900001", "CN_FUND_900002"}),
                                              (1 / 7.0, 1.0, {"US_STK_SYNA", "US_STK_SYNB"})])
def test_a_unit_error_in_stocks_or_cn_funds_fails(db, us, cn, flagged):
    _portfolio(db, us_factor=us, cn_factor=cn)
    r = check(db)
    assert not r.passed and r.actual_value == len(flagged)
    assert all(a in r.details for a in flagged)


def test_usd_stored_as_cny_fails(db):
    """Raw USD in market_value (no ×rate): the classic currency-mixing shape."""
    _close(db, "SYNA", 100.0)
    _hold(db, "US_STK_SYNA", 10, 10 * 100, currency="USD")
    assert not check(db).passed


def test_a_fund_quote_weeks_old_is_judged_at_that_close(db):
    """A fund whose newest quote is three weeks before its price date is stored at that close."""
    _close(db, "900003", 1.2, day="2026-11-08")
    _hold(db, "CN_FUND_900003", 100, 120)
    r = check(db)
    assert r.passed and r.actual_value == 0


def test_a_close_older_than_the_window_is_not_judged(db):
    _close(db, "900004", 1.2, day="2026-09-01")
    _hold(db, "CN_FUND_900004", 100, 840)  # would be ×7
    r = check(db)
    assert r.passed and r.skipped and "without a close" in r.details


def test_no_stored_rate_is_not_judged(db):
    db.execute("DELETE FROM fx_daily WHERE pair = 'USDCNY'")
    _close(db, "SYNA", 100.0)
    _hold(db, "US_STK_SYNA", 10, 10 * 100 * RATE * 7, currency="USD")
    r = check(db)
    assert r.passed and r.skipped and "without a stored rate" in r.details


def test_cash_and_insurance_are_not_judged(db):
    _close(db, "USD", 1.0)
    _hold(db, "CASH_USD", 1, 999999, currency="USD")
    _hold(db, "INS_SYN", 1, 12345)
    r = check(db)
    assert r.passed and r.skipped


def test_only_the_newest_non_shadow_row_is_judged(db):
    _close(db, "SYNA", 100.0, day="2026-10-30")
    _close(db, "SYNA", 100.0)
    _hold(db, "US_STK_SYNA", 10, 10 * 100 * RATE * 7, currency="USD", day="2026-10-30", price_day="2026-10-30",
          shadow=True)
    _hold(db, "US_STK_SYNA", 10, 10 * 100 * RATE, currency="USD")
    assert check(db).passed


def test_a_x7_close_inside_market_daily_fails_on_continuity(db):
    """A row priced from a wrong close agrees with it; the jump against the previous close does not."""
    _close(db, "SYNA", 100.0, day="2026-11-27")
    _close(db, "SYNA", 700.0)
    _hold(db, "US_STK_SYNA", 10, 10 * 700 * RATE, currency="USD")
    r = check(db)
    assert not r.passed and "previous close" in r.details
