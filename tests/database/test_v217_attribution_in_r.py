"""V217 adds attribution_monthly_in_r, Monthly Attribution in a non-CNY reporting currency
(Program DCY WS-5d, docs/api-specs/attribution.md AM.1). Temp DBs, synthetic rows.
"""
from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from src.database import schema as schema_module
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

TABLE = "attribution_monthly_in_r"
COLUMNS = ["id", "reporting_currency", "month", "asset_id", "mv_start", "mv_end", "price_effect",
           "fx_effect", "trade_effect", "transfer_effect", "income_effect", "residual", "dq_flag",
           "fx_basis", "unknown_reason", "usd_cny_start", "usd_cny_end", "computed_at"]


def _db(tmp_path) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "v217.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    assert conn._migration_failures == []
    return conn


def _recorded(conn) -> bool:
    return conn.execute("SELECT 1 FROM schema_version WHERE version = 217").fetchone() is not None


def _columns(conn, table):
    return [r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position",
        [table]).fetchall()]


def _insert(conn, currency="USD", month="2026-06-01", asset="SYN_A"):
    conn.execute(f"INSERT INTO {TABLE} (reporting_currency, month, asset_id, mv_start, mv_end) "
                 "VALUES (?, ?, ?, 1.0, 2.0)", [currency, month, asset])


def test_fresh_db_records_v217_with_the_spec_columns(tmp_path):
    conn = _db(tmp_path)
    assert _recorded(conn)
    assert _columns(conn, TABLE) == COLUMNS
    assert conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0] == 0


def test_v217_is_additive_and_reruns_as_a_no_op(tmp_path):
    conn = _db(tmp_path)
    cny_before = _columns(conn, "attribution_monthly")
    conn.execute("INSERT INTO attribution_monthly (month, asset_id, mv_start, mv_end) "
                 "VALUES ('2026-06-01', 'SYN_A', 1, 2)")
    _insert(conn)
    conn.execute("DELETE FROM schema_version WHERE version = 217")
    conn.run_migrations()  # IF NOT EXISTS: the existing table and its row stay
    assert _recorded(conn) and conn._migration_failures == []
    assert conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0] == 1
    assert _columns(conn, "attribution_monthly") == cny_before
    assert conn.execute("SELECT COUNT(*) FROM attribution_monthly").fetchone()[0] == 1


def test_unique_per_currency_month_asset(tmp_path):
    conn = _db(tmp_path)
    _insert(conn)
    _insert(conn, month="2026-07-01")
    _insert(conn, currency="EUR")  # the key admits a later currency; the loader accepts USD only
    with pytest.raises(duckdb.ConstraintException):
        _insert(conn)


def test_schema_sql_mirrors_the_table():
    text = (Path(schema_module.__file__).parent / "schema.sql").read_text()
    start = text.index(f"CREATE TABLE IF NOT EXISTS {TABLE} (")
    body = text[start:text.index(");", start)]
    for column in COLUMNS[1:]:
        assert column in body
    assert "UNIQUE (reporting_currency, month, asset_id)" in body


def test_migration_header_states_retention_and_reversal():
    sql = (Path(schema_module.__file__).parent / "migrations" / "217_attribution_monthly_in_r.sql").read_text()
    assert "Retention" in sql and "Reversal" in sql
