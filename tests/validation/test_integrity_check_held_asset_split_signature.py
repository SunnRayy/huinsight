"""Integrity check ``held_asset_split_signature`` (BACKLOG B51).

Temp DBs (``tmp_path``) with the full schema; synthetic rows; no network.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.validation.data_integrity_gate import BLOCKING_CHECKS, INTEGRITY_CHECKS, is_blocking
from src.validation.split_checks import NAME, check_held_asset_split_signature as check, split_ratio

TODAY = date(2026, 12, 17)


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "split.duckdb"))
    initialize_schema(conn)
    yield conn
    conn.close()


def _hold(conn, asset, qty=10, day="2026-12-15", shadow=False):
    conn.execute("INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, currency, source_system, "
                 "is_shadow) VALUES (?, ?, ?, 1000, 'USD', 'Synthetic', ?)", [day, asset, qty, shadow])


def _closes(conn, code, prices, start=TODAY - timedelta(days=30), step=1):
    for i, px in enumerate(prices):
        conn.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES (?, ?, ?, 'synthetic')",
                     [code, start + timedelta(days=i * step), px])


def test_registered_and_advisory():
    assert NAME in [name for name, _ in INTEGRITY_CHECKS]
    assert NAME not in BLOCKING_CHECKS
    assert is_blocking(NAME) is False


@pytest.mark.parametrize("prev, close, want", [
    (400.0, 100.0, "4:1"), (300.0, 100.5, "3:1"), (10.0, 100.0, "1:10"), (100.0, 50.0, "2:1"),
    (100.0, 60.0, None),      # a 40% fall: no whole-number ratio
    (100.0, 70.0, None),      # under the jump floor
    (100.0, 36.0, None),      # ×2.78 is not near a whole number
])
def test_split_ratio(prev, close, want):
    assert split_ratio(prev, close) == want


def test_a_held_split_is_named_with_its_date(db):
    _hold(db, "US_STK_SYNA")
    _closes(db, "SYNA", [400.0, 404.0, 101.0, 102.0])
    result = check(db, today=TODAY)
    assert result.passed is False and result.actual_value == 1
    assert "US_STK_SYNA" in result.details and "4:1 split" in result.details
    assert str(TODAY - timedelta(days=28)) in result.details
    assert "Top Movers until" in result.details and "attribution for 2026-11" in result.details


def test_a_reverse_split_in_a_cn_fund(db):
    _hold(db, "CN_FUND_900001")
    _closes(db, "900001", [1.02, 1.03, 10.3])
    result = check(db, today=TODAY)
    assert result.passed is False and "1:10" in result.details


def test_a_cn_fund_nav_reset_split(db):
    """CN fund share splits usually reset NAV to about 1.0 rather than a whole-number ratio."""
    _hold(db, "CN_FUND_900002")
    _closes(db, "900002", [2.71, 2.73, 1.0])
    result = check(db, today=TODAY)
    assert result.passed is False and "NAV-reset share split" in result.details


def test_a_us_fall_to_one_is_not_a_nav_reset(db):
    _hold(db, "US_STK_SYNC")
    _closes(db, "SYNC", [2.71, 2.73, 1.0])        # ×0.37: not a whole number, not a CN fund
    assert check(db, today=TODAY).passed is True


def test_ordinary_moves_pass(db):
    _hold(db, "US_STK_SYNA")
    _closes(db, "SYNA", [100.0, 92.0, 101.0, 140.0, 75.0])  # wild but not split-like
    result = check(db, today=TODAY)
    assert result.passed is True and result.actual_value == 0


def test_not_held_old_or_gapped_jumps_are_ignored(db):
    _hold(db, "US_STK_SOLD", qty=0)                        # sold: not judged
    _closes(db, "SOLD", [400.0, 100.0])
    _hold(db, "US_STK_OLD")
    _closes(db, "OLD", [400.0, 100.0], start=TODAY - timedelta(days=500))   # outside the window
    _hold(db, "US_STK_GAP")
    _closes(db, "GAP", [400.0, 100.0], step=30)            # a month between closes: not a day's jump
    _hold(db, "US_STK_SHADOW", shadow=True)
    _closes(db, "SHADOW", [400.0, 100.0])
    result = check(db, today=TODAY)
    assert result.passed is True


def test_skipped_without_held_assets_or_tables(db, tmp_path):
    assert check(db, today=TODAY).skipped is True
    bare = DatabaseConnector(str(tmp_path / "bare.duckdb"))
    try:
        assert check(bare, today=TODAY).skipped is True
    finally:
        bare.close()
