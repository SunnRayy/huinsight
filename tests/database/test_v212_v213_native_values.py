"""V212 adds the holdings native-value columns; V213 backfills them (native-values.md A1, A2).

Spec Section B tests 1 and 2. Temp DBs (``tmp_path``), synthetic rows, no network.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.database import schema as schema_module
from src.database.connector import DatabaseConnector
from src.database.schema import _split_sql_statements, initialize_schema

NATIVE_COLUMNS = ("market_value_native", "fx_rate", "fx_date")

# (asset_id, currency, quantity, market_price_unit, market_value, source_system)
# -> expected (market_value_native, fx_rate) after V213; fx_date is NULL on every row.
CASES = {
    "CNY_FUND_SYN":        (("CNY", 100, 1.5, 150.00, "CN_Fund_Excel"), (150.00, 1.0)),
    "CNY_NO_VALUE_SYN":    (("CNY", 1, None, None, "Insurance_Excel"), (None, 1.0)),
    "US_STK_ZERO_SYN":     (("USD", 0, 50, 0, "RSU_Excel"), (0.0, None)),
    "US_STK_BAND_SYN":     (("USD", 10, 100, 7000.00, "Schwab_CSV"), (1000.00, 7.0)),
    "HK_ETF_BAND_SYN":     (("HKD", 100, 10, 900.00, "Broker_IBKR"), (1000.00, 0.9)),
    "US_STK_RAWUSD_SYN":   (("USD", 10, 100, 1000.00, "Schwab_CSV"), (1000.00, None)),
    "US_STK_NOPRICE_SYN":  (("USD", 10, None, 7000.00, "PIS"), (None, None)),
    "US_STK_OUTBAND_SYN":  (("USD", 10, 100, 3000.00, "Schwab_CSV"), (None, None)),
}


def _db(tmp_path, name="native.duckdb") -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / name))
    initialize_schema(conn)
    conn.run_migrations()
    assert conn._migration_failures == []
    return conn


def _columns(conn) -> set:
    return {r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'holdings'").fetchall()}


def _pre_v212_db(tmp_path, name="pre_v212.duckdb") -> DatabaseConnector:
    """A DB from before WS-2: schema.sql without the V212 columns, no migration run yet."""
    text = (Path(schema_module.__file__).parent / "schema.sql").read_text()
    start = text.index("CREATE TABLE IF NOT EXISTS holdings (")
    end = text.index(");", start)
    block = re.sub(r"\n[^\n]*(?:V212|market_value_native|fx_rate|fx_date)[^\n]*", "", text[start:end])
    conn = DatabaseConnector(str(tmp_path / name))
    for statement in _split_sql_statements(text[:start] + block + text[end:]):
        if statement:
            conn.execute(statement)
    assert not _columns(conn) & set(NATIVE_COLUMNS)
    return conn


def _insert_cases(conn) -> None:
    for asset_id, ((currency, qty, price, value, source), _) in CASES.items():
        conn.execute(
            """INSERT INTO holdings (snapshot_date, asset_id, quantity, market_price_unit,
                   market_value, currency, source_system, is_shadow)
               VALUES ('2026-11-02', ?, ?, ?, ?, ?, ?, FALSE)""",
            [asset_id, qty, price, value, currency, source],
        )


def _state(conn) -> dict:
    rows = conn.execute(
        """SELECT asset_id, CAST(market_value AS VARCHAR), market_value_native, fx_rate, fx_date
           FROM holdings ORDER BY asset_id""").fetchall()
    return {r[0]: r[1:] for r in rows}


def _recorded(conn, version: int) -> bool:
    return conn.execute("SELECT 1 FROM schema_version WHERE version = ?", [version]).fetchone() is not None


def test_fresh_db_has_the_columns_and_both_versions(tmp_path):
    conn = _db(tmp_path)
    assert set(NATIVE_COLUMNS) <= _columns(conn)
    assert _recorded(conn, 212) and _recorded(conn, 213)
    conn.close()


def test_v212_then_v213_fill_each_case_without_touching_market_value(tmp_path):
    conn = _pre_v212_db(tmp_path)
    _insert_cases(conn)
    before = {r[0]: r[1] for r in conn.execute(
        "SELECT asset_id, CAST(market_value AS VARCHAR) FROM holdings").fetchall()}

    conn.run_migrations()  # every version, V212 and V213 included, on the old table

    assert conn._migration_failures == []
    assert set(NATIVE_COLUMNS) <= _columns(conn)
    assert _recorded(conn, 212) and _recorded(conn, 213)
    state = _state(conn)
    for asset_id, (_, (native, rate)) in CASES.items():
        mv, got_native, got_rate, got_date = state[asset_id]
        assert mv == before[asset_id], asset_id  # market_value byte-identical
        assert got_date is None, asset_id
        assert (None if got_native is None else float(got_native)) == native, asset_id
        if rate is None:
            assert got_rate is None, asset_id
        else:
            assert float(got_rate) == pytest.approx(rate, abs=1e-10), asset_id

    # Running both again changes nothing: recorded versions are skipped, and a forced
    # re-run of V213 only reads rows whose native is still NULL.
    conn.run_migrations()
    assert _state(conn) == state
    conn.execute("DELETE FROM schema_version WHERE version = 213")
    conn.run_migrations()
    assert _state(conn) == state and _recorded(conn, 213)
    conn.close()


def test_v213_keeps_a_native_value_already_written(tmp_path):
    conn = _db(tmp_path)
    conn.execute(
        """INSERT INTO holdings (snapshot_date, asset_id, quantity, market_price_unit, market_value,
               currency, source_system, market_value_native, fx_rate, fx_date)
           VALUES ('2026-11-17', 'US_STK_WRITTEN_SYN', 10, 100, 6600.00, 'USD', 'Schwab_CSV',
                   1000.00, 6.6, '2026-11-17')""")
    conn.execute("DELETE FROM schema_version WHERE version = 213")
    conn.run_migrations()
    native, rate, day = conn.execute(
        "SELECT market_value_native, fx_rate, CAST(fx_date AS VARCHAR) FROM holdings").fetchone()
    assert (float(native), float(rate), day) == (1000.0, 6.6, "2026-11-17")
    conn.close()


def test_v213_unrecorded_when_a_cny_row_is_left_unfilled(tmp_path, monkeypatch):
    """The DECIMAL no-op lesson: a backfill that did nothing must not burn its version."""
    conn = _pre_v212_db(tmp_path)
    _insert_cases(conn)
    real_run = DatabaseConnector._run_migration

    def no_op_v213(self, label, stmt):
        return True if label.startswith("V213") else real_run(self, label, stmt)

    monkeypatch.setattr(DatabaseConnector, "_run_migration", no_op_v213)
    conn.run_migrations()
    assert _recorded(conn, 212) and not _recorded(conn, 213)

    monkeypatch.setattr(DatabaseConnector, "_run_migration", real_run)
    conn.run_migrations()  # the next start retries and records it
    assert _recorded(conn, 213)
    conn.close()


def test_v213_unrecorded_when_a_row_breaks_the_invariant(tmp_path):
    conn = _db(tmp_path)
    conn.execute(
        """INSERT INTO holdings (snapshot_date, asset_id, quantity, market_price_unit, market_value,
               currency, source_system, market_value_native, fx_rate)
           VALUES ('2026-11-17', 'US_STK_BROKEN_SYN', 10, 100, 7000.00, 'USD', 'Schwab_CSV',
                   1000.00, 6.6)""")
    conn.execute("DELETE FROM schema_version WHERE version = 213")
    conn.run_migrations()
    assert not _recorded(conn, 213)
    assert conn._migration_failures == []  # logged, never blocks the server start
    conn.close()
