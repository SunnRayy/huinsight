"""V218 adds goals.target_currency, a goal's own currency (Program DCY WS-5d, ADR-030 D6,
docs/api-specs/goals-target-currency.md G1, G9 item 2). Temp DBs, synthetic rows.
"""
from __future__ import annotations

from pathlib import Path

import duckdb

from src.database import schema as schema_module
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.financial_analysis.goals import ensure_goals_table, get_goal


def _db(tmp_path) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "v218.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    assert conn._migration_failures == []
    return conn


def _recorded(conn) -> bool:
    return conn.execute("SELECT 1 FROM schema_version WHERE version = 218").fetchone() is not None


def _column(conn):
    return conn.execute(
        "SELECT data_type, column_default FROM information_schema.columns "
        "WHERE table_name = 'goals' AND column_name = 'target_currency'").fetchone()


def _make_pre_v218(conn) -> None:
    """The goals table as a pre-V218 binary left it: no currency column, no version row."""
    conn.execute("ALTER TABLE goals DROP COLUMN target_currency")
    conn.execute("DELETE FROM schema_version WHERE version = 218")
    assert _column(conn) is None


def test_fresh_db_records_v218_with_the_defaulted_column(tmp_path):
    conn = _db(tmp_path)
    assert _recorded(conn)
    data_type, default = _column(conn)
    assert data_type == "VARCHAR" and "CNY" in str(default)


def test_existing_goals_become_cny_goals(tmp_path):
    """G1: DuckDB fills the default into the rows that exist when the column is added."""
    conn = _db(tmp_path)
    _make_pre_v218(conn)
    for name, amount in (("Persona A", 1_000_000), ("Persona B", 250_000)):
        conn.execute("INSERT INTO goals (name, target_amount, target_date, goal_type) "
                     "VALUES (?, ?, '2040-01-01', 'retirement')", [name, amount])
    conn.run_migrations()
    assert _recorded(conn) and conn._migration_failures == []
    rows = conn.execute("SELECT target_amount, target_currency FROM goals ORDER BY id").fetchall()
    assert [(float(a), c) for a, c in rows] == [(1_000_000.0, "CNY"), (250_000.0, "CNY")]


def test_rerun_is_a_no_op(tmp_path):
    conn = _db(tmp_path)
    conn.execute("INSERT INTO goals (name, target_amount, target_date, target_currency) "
                 "VALUES ('Persona USD', 100000, '2040-01-01', 'USD')")
    conn.execute("DELETE FROM schema_version WHERE version = 218")
    conn.run_migrations()  # ADD COLUMN IF NOT EXISTS: the stored value stays
    assert _recorded(conn) and conn._migration_failures == []
    assert conn.execute("SELECT target_currency FROM goals").fetchall() == [("USD",)]


def test_null_reads_as_cny(tmp_path):
    """A row written without the column (an old binary between deploys) is a CNY goal."""
    conn = _db(tmp_path)
    conn.execute("INSERT INTO goals (name, target_amount, target_date, target_currency) "
                 "VALUES ('Persona old', 5000, '2040-01-01', NULL)")
    goal_id = conn.execute("SELECT MAX(id) FROM goals").fetchone()[0]
    assert get_goal(conn, goal_id).target_currency == "CNY"


def test_schema_sql_and_ensure_goals_table_create_the_column():
    text = (Path(schema_module.__file__).parent / "schema.sql").read_text()
    start = text.index("CREATE TABLE IF NOT EXISTS goals (")
    assert "target_currency VARCHAR DEFAULT 'CNY'" in text[start:text.index(");", start)]
    raw = duckdb.connect(":memory:")
    ensure_goals_table(raw)
    raw.execute("INSERT INTO goals (name, target_amount, target_date) VALUES ('Persona', 1, '2040-01-01')")
    assert raw.execute("SELECT target_currency FROM goals").fetchall() == [("CNY",)]
