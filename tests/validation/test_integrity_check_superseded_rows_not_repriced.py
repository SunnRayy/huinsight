"""Integrity check ``superseded_rows_not_repriced`` (BACKLOG B42, migration V225).

Temp DBs (``tmp_path``) with the full schema; synthetic rows; no network.
"""
from __future__ import annotations

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.validation.data_integrity_gate import (
    BLOCKING_CHECKS,
    INTEGRITY_CHECKS,
    _check_superseded_rows_not_repriced as check,
    is_blocking,
)

NAME = "superseded_rows_not_repriced"


def _row(conn, day, asset, source, price_day, *, currency="USD", price=20, rate=7.0, shadow=True):
    native = 10 * price
    conn.execute(
        """INSERT INTO holdings (snapshot_date, asset_id, quantity, market_price_unit, market_value, currency,
               source_system, is_shadow, price_updated_at, market_value_native, fx_rate, fx_date)
           VALUES (?, ?, 10, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [day, asset, price, round(native * rate, 2), currency, source, shadow, price_day, native, rate,
         price_day if currency != "CNY" else None])


def _damaged(conn):
    """A superseded USD row priced after its next snapshot, its newest row, and a close for the old day."""
    _row(conn, "2026-03-02", "US_STK_SYNQ", "Schwab_CSV", "2026-06-01")
    _row(conn, "2026-05-04", "US_STK_SYNQ", "Schwab_CSV", "2026-06-01", shadow=False)
    conn.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES "
                 "('SYNQ', '2026-03-02', 18, 'synthetic'), ('SYNQ', '2026-06-01', 20, 'synthetic')")
    conn.execute("INSERT INTO fx_daily VALUES ('2026-03-02', 'USDCNY', 7.0, 'synthetic')")


def _no_close(conn):
    """A damaged row with no close within 7 days of its snapshot."""
    _row(conn, "2026-03-02", "US_STK_SYNZ", "Broker_IBKR", "2026-06-01")
    _row(conn, "2026-05-04", "US_STK_SYNZ", "Broker_IBKR", "2026-06-01", shadow=False)


@pytest.fixture
def migrated(tmp_path):
    """Schema plus every migration on an empty DB: the V225 archive exists and is empty."""
    conn = DatabaseConnector(str(tmp_path / "migrated.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    yield conn
    conn.close()


def _migrated_with(tmp_path, *seeders):
    """Rows first, then every migration (V225 repairs what it can)."""
    conn = DatabaseConnector(str(tmp_path / "seeded.duckdb"))
    initialize_schema(conn)
    for seed in seeders:
        seed(conn)
    conn.run_migrations()
    assert conn._migration_failures == []
    return conn


def test_registered_advisory_not_blocking():
    assert NAME in dict(INTEGRITY_CHECKS)
    assert NAME not in BLOCKING_CHECKS and is_blocking(NAME) is False


def test_empty_db_passes(migrated):
    result = check(migrated)
    assert result.passed and not result.skipped and result.actual_value == 0


def test_damaged_row_fails(migrated):
    _damaged(migrated)
    result = check(migrated)
    assert not result.passed and result.actual_value == 1
    assert "Schwab_CSV 1" in result.details and "US_STK_SYNQ" in result.details


def test_healthy_superseded_and_legacy_rows_pass(migrated):
    _row(migrated, "2026-03-02", "US_STK_SYNH", "Schwab_CSV", "2026-03-02")      # own-day price
    _row(migrated, "2026-05-04", "US_STK_SYNH", "Schwab_CSV", "2026-06-01", shadow=False)  # newest: any date
    _row(migrated, "2026-03-02", "US_STK_SYNQ", "PIS", "2026-06-01")             # legacy: out of scope
    _row(migrated, "2026-05-04", "US_STK_SYNQ", "PIS", "2026-06-01")
    _row(migrated, "2026-03-02", "US_STK_SYNQ", "AIA", "2026-06-01")
    _row(migrated, "2026-05-04", "US_STK_SYNQ", "AIA", "2026-06-01")
    assert check(migrated).passed


def test_passes_after_migration(tmp_path):
    conn = _migrated_with(tmp_path, _damaged)
    assert conn.execute("SELECT status FROM migration_v225_repriced_holdings").fetchall() == [("repriced",)]
    assert check(conn).passed


def test_not_repriced_row_in_archive_is_exempt(tmp_path):
    conn = _migrated_with(tmp_path, _no_close)
    assert conn.execute("SELECT status, reason FROM migration_v225_repriced_holdings").fetchall() == [
        ("not_repriced", "no_close")]
    assert check(conn).passed


def test_without_archive_table_checks_everything(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "plain.duckdb"))
    initialize_schema(conn)  # no migrations: no V225 archive
    assert conn.execute("SELECT COUNT(*) FROM information_schema.tables "
                        "WHERE table_name = 'migration_v225_repriced_holdings'").fetchone()[0] == 0
    assert check(conn).passed
    _no_close(conn)
    result = check(conn)
    assert not result.passed and result.actual_value == 1


def test_holdings_without_price_date_is_skipped():
    import duckdb
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE holdings (asset_id VARCHAR, source_system VARCHAR, snapshot_date DATE)")
    result = check(conn)
    assert result.passed and result.skipped
