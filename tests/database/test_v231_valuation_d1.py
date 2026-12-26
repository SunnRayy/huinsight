"""V231: the four tables of the D1 valuation engine (BACKLOG P11, valuation-d1-engine.md F6). Temp DBs only."""
from __future__ import annotations

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

TABLES = ("valuation_anchors", "valuation_d1_history", "valuation_d1_manual_overrides", "valuation_d1_snapshots")
KEYS = {
    "valuation_anchors": ["ticker", "metric"],
    "valuation_d1_history": ["series_key", "observed_date"],
    "valuation_d1_manual_overrides": ["source_key", "as_of_date"],
    "valuation_d1_snapshots": ["series_key"],
}


def _shape(conn):
    marks = ", ".join("?" * len(TABLES))
    columns = conn.execute(
        "SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns "
        f"WHERE table_name IN ({marks}) ORDER BY table_name, ordinal_position", list(TABLES)).fetchall()
    keys = dict(conn.execute(
        "SELECT table_name, constraint_column_names FROM duckdb_constraints() "
        f"WHERE constraint_type = 'PRIMARY KEY' AND table_name IN ({marks})", list(TABLES)).fetchall())
    return columns, keys


@pytest.fixture
def fresh(tmp_path):
    with DatabaseConnector(str(tmp_path / "fresh.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        yield conn


@pytest.fixture
def upgraded(tmp_path):
    """A database from before V231: the old valuation tables with a row each, none of the new ones."""
    with DatabaseConnector(str(tmp_path / "old.duckdb")) as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, label VARCHAR NOT NULL, "
                     "applied_at TIMESTAMP DEFAULT now())")
        conn.execute("CREATE TABLE valuation_history AS SELECT 'SYN' AS ticker, 'pe_ttm' AS metric, "
                     "DATE '2026-01-05' AS observed_date, 11.5::DOUBLE AS value, 'syn' AS source")
        conn.execute("CREATE TABLE valuation_snapshots AS SELECT 1 AS id, 'SYN' AS ticker, 11.5::DOUBLE AS pe_ttm")
        yield conn


def _apply(conn):
    conn._apply_sql_file(231, "231_valuation_d1.sql", "V231 valuation D1 tables")


def test_fresh_database_has_the_tables_and_the_version(fresh):
    assert fresh._migration_failures == []
    assert fresh.execute("SELECT label FROM schema_version WHERE version = 231").fetchone()[0].startswith("V231")
    columns, keys = _shape(fresh)
    assert {c[0] for c in columns} == set(TABLES)
    assert keys == KEYS
    for table in TABLES:
        assert fresh.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0   # nothing is seeded


def test_upgraded_database_matches_a_fresh_one(fresh, upgraded):
    _apply(upgraded)
    assert upgraded._migration_failures == []
    assert _shape(upgraded) == _shape(fresh)


def test_existing_valuation_rows_are_unchanged_and_a_rerun_keeps_new_rows(upgraded):
    before = [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in ("valuation_history", "valuation_snapshots")]
    _apply(upgraded)
    upgraded.execute("INSERT INTO valuation_d1_history VALUES ('csi_000300', '2026-01-05', 11.50, now()::TIMESTAMP)")
    _apply(upgraded)
    assert [upgraded.execute(f"SELECT * FROM {t}").fetchall()
            for t in ("valuation_history", "valuation_snapshots")] == before
    assert upgraded.execute("SELECT COUNT(*) FROM valuation_d1_history").fetchone()[0] == 1
    assert upgraded.execute("SELECT COUNT(*) FROM schema_version WHERE version = 231").fetchone()[0] == 1


def test_migrations_run_twice_on_a_fresh_database(fresh):
    shape = _shape(fresh)
    fresh.run_migrations()
    assert fresh._migration_failures == []
    assert _shape(fresh) == shape
