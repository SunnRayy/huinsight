"""Integrity check ``fx_rate_coverage`` (docs/api-specs/fx-rate.md A7, Section C test 8).

In-memory DuckDB (conftest ``fx_db``) plus a minimal holdings/transactions table;
synthetic rates; no network.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.validation.data_integrity_gate import BLOCKING_CHECKS, INTEGRITY_CHECKS, is_blocking
from src.validation.fx_checks import check_fx_rate_coverage

TODAY = date(2026, 11, 17)  # a Tuesday
US_HOLIDAYS = {date(2024, 12, 25), date(2025, 1, 1), date(2025, 9, 1), date(2025, 12, 25)}


@pytest.fixture
def db(fx_db):
    fx_db.execute("CREATE TABLE holdings (asset_id VARCHAR, currency VARCHAR)")
    fx_db.execute("CREATE TABLE transactions (asset_id VARCHAR, currency VARCHAR)")
    return fx_db


def _fred_like(db, pair, start=date(2019, 10, 25), end=TODAY - timedelta(days=1), skip=()):
    """Weekday rows, US holidays and ``skip`` dates left out (FRED publishing pattern)."""
    day, params = start, []
    while day <= end:
        if day.weekday() < 5 and day not in US_HOLIDAYS and day not in skip:
            params.append((day, pair, 7.0 if pair == "USDCNY" else 0.9, "FRED:DEXCHUS"))
        day += timedelta(days=1)
    db.executemany("INSERT INTO fx_daily VALUES (?, ?, ?, ?)", params)


def _with_usd_holding(db):
    db.execute("INSERT INTO holdings VALUES ('US_STK_TEST', 'USD')")


def test_registered_advisory_not_blocking():
    assert "fx_rate_coverage" in dict(INTEGRITY_CHECKS)
    assert "fx_rate_coverage" not in BLOCKING_CHECKS
    assert is_blocking("fx_rate_coverage") is False


def test_fred_like_weekend_and_holiday_spacing_passes(db):
    _with_usd_holding(db)
    _fred_like(db, "USDCNY")
    _fred_like(db, "HKDCNY")

    result = check_fx_rate_coverage(db, today=TODAY)

    assert result.name == "fx_rate_coverage"
    assert result.passed is True and result.skipped is False
    assert result.actual_value == "USDCNY 0 d uncovered, HKDCNY 0 d uncovered"


def test_seven_day_hole_fails_with_gap_in_details(db):
    _with_usd_holding(db)
    hole = {date(2024, 3, 4) + timedelta(days=i) for i in range(7)}  # Mon 4 .. Sun 10 Mar
    _fred_like(db, "USDCNY", skip=hole)
    _fred_like(db, "HKDCNY")

    result = check_fx_rate_coverage(db, today=TODAY)

    # Rows Fri 1 Mar and Mon 11 Mar: 2..6 Mar are covered by Friday, 7..10 Mar are not.
    assert result.passed is False
    assert result.actual_value == "USDCNY 4 d uncovered, HKDCNY 0 d uncovered"
    assert "USDCNY: 1 gap(s): 2024-03-07..2024-03-10 (4 d)" in result.details
    assert "HKDCNY" not in result.details


def test_missing_pair_and_stale_end_fail(db):
    db.execute("INSERT INTO transactions VALUES ('US_STK_TEST', 'USD')")  # a USD flow only
    _fred_like(db, "USDCNY", end=TODAY - timedelta(days=9))  # newest row Fri 6 Nov

    result = check_fx_rate_coverage(db, today=TODAY)

    assert result.passed is False
    # Fri 6 Nov covers up to Wed 11 Nov; 12..17 Nov have no rate within 5 days.
    assert "USDCNY: 1 gap(s): 2026-11-12..2026-11-17 (6 d)" in result.details
    assert "HKDCNY: 1 gap(s): 2019-11-01..2026-11-17" in result.details


def test_fred_publication_lag_before_todays_live_row_passes(db):
    """FRED ends a week back, a live row is today: the hole between them is not a gap."""
    _with_usd_holding(db)
    for pair in ("USDCNY", "HKDCNY"):
        _fred_like(db, pair, end=TODAY - timedelta(days=7))  # newest official Tue 10 Nov
        db.execute("INSERT INTO fx_daily VALUES (?, ?, ?, ?)", [TODAY, pair, 7.0, "live:yfinance"])

    result = check_fx_rate_coverage(db, today=TODAY)

    assert result.passed is True, result.details


def test_hole_older_than_refetch_window_still_fails(db):
    _with_usd_holding(db)
    hole = {TODAY - timedelta(days=i) for i in range(11, 20)}  # 29 Oct .. 6 Nov
    _fred_like(db, "USDCNY", skip=hole)
    _fred_like(db, "HKDCNY")

    result = check_fx_rate_coverage(db, today=TODAY)

    assert result.passed is False
    # Wed 28 Oct covers to 2 Nov; the next row is Mon 9 Nov. The gap starts before today - 10.
    assert "USDCNY: 1 gap(s): 2026-11-03..2026-11-08 (6 d)" in result.details


def test_lag_hole_without_todays_row_fails_as_stale(db):
    _with_usd_holding(db)
    for pair in ("USDCNY", "HKDCNY"):
        _fred_like(db, pair, end=TODAY - timedelta(days=7))  # newest Tue 10 Nov, no live row

    result = check_fx_rate_coverage(db, today=TODAY)

    assert result.passed is False
    assert "USDCNY: 1 gap(s): 2026-11-16..2026-11-17 (2 d)" in result.details


def test_details_list_at_most_five_gaps(db):
    _with_usd_holding(db)
    holes = set()
    for month in range(1, 8):  # seven separate week-long holes in 2023
        holes |= {date(2023, month, 2) + timedelta(days=i) for i in range(10)}
    _fred_like(db, "USDCNY", skip=holes)
    _fred_like(db, "HKDCNY")

    result = check_fx_rate_coverage(db, today=TODAY)

    assert result.passed is False
    assert "USDCNY: 7 gap(s)" in result.details and "(+2 more)" in result.details


def test_no_foreign_currency_data_is_skipped(db):
    db.execute("INSERT INTO holdings VALUES ('CN_FUND_TEST', 'CNY')")

    result = check_fx_rate_coverage(db, today=TODAY)

    assert result.skipped is True and result.passed is True


def test_empty_db_without_tables_is_skipped(fx_db):
    result = check_fx_rate_coverage(fx_db, today=TODAY)
    assert result.skipped is True
