"""V233: source freshness settings and intake batch runs (BACKLOG P13 and A4, month-end-intake.md §1). Temp DBs only."""
from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

import src.database.connector as connector
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

TABLES = ("intake_batch_runs", "source_freshness_settings")
SQL = Path(connector.__file__).parent / "migrations" / "233_month_end_intake.sql"
RUN = ("INSERT INTO intake_batch_runs (batch_id, target_month, file_count, files_json, pass_count, info_count, "
       "warn_count, fail_count, checks_json) VALUES ('b1', '2026-11', 1, '[]', 3, 1, 0, 0, '[]')")


def _shape(conn):
    columns = conn.execute(
        "SELECT table_name, column_name, data_type, is_nullable, column_default FROM information_schema.columns "
        "WHERE table_name IN (?, ?) ORDER BY table_name, ordinal_position", list(TABLES)).fetchall()
    constraints = conn.execute(
        "SELECT table_name, constraint_type, constraint_text FROM duckdb_constraints() "
        "WHERE table_name IN (?, ?) ORDER BY ALL", list(TABLES)).fetchall()
    return columns, constraints


@pytest.fixture
def fresh(tmp_path):
    with DatabaseConnector(str(tmp_path / "fresh.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        yield conn


@pytest.fixture
def upgraded(tmp_path):
    """A database from before V233: one holding, and neither of the new tables."""
    with DatabaseConnector(str(tmp_path / "old.duckdb")) as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, label VARCHAR NOT NULL, "
                     "applied_at TIMESTAMP DEFAULT now())")
        conn.execute("CREATE TABLE holdings AS SELECT 'DEMO_ALT_A' AS asset_id, 9500.0::DOUBLE AS market_value")
        yield conn


def _apply(conn, version=233):
    conn._apply_sql_file(version, SQL.name, "V233 month-end intake tables")


def test_fresh_database_has_both_tables_and_nothing_seeded(fresh):
    assert fresh._migration_failures == []
    assert fresh.execute("SELECT label FROM schema_version WHERE version = 233").fetchone()[0].startswith("V233")
    assert {c[0] for c in _shape(fresh)[0]} == set(TABLES)
    for table in TABLES:
        assert fresh.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_upgraded_database_matches_a_fresh_one(fresh, upgraded):
    _apply(upgraded)
    assert upgraded._migration_failures == []
    assert _shape(upgraded) == _shape(fresh)
    assert upgraded.execute("SELECT * FROM holdings").fetchall() == [("DEMO_ALT_A", 9500.0)]


@pytest.mark.parametrize("days", [None, 1, 46, 3650])
def test_threshold_accepts_the_allowed_range(fresh, days):
    fresh.execute("INSERT INTO source_freshness_settings (reader_key, threshold_days) VALUES ('gold', ?)", [days])
    row = fresh.execute("SELECT threshold_days, exempt, updated_at IS NOT NULL FROM source_freshness_settings").fetchone()
    assert row == (days, False, True)


@pytest.mark.parametrize("days", [0, -1, 3651])
def test_threshold_out_of_range_is_refused(fresh, days):
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        fresh.execute("INSERT INTO source_freshness_settings (reader_key, threshold_days) VALUES ('gold', ?)", [days])


def test_a_batch_run_gets_its_defaults(fresh):
    fresh.execute(RUN)
    row = fresh.execute("SELECT warnings_acknowledged, sync_started_at, committed_at IS NOT NULL "
                        "FROM intake_batch_runs").fetchone()
    assert row == (False, None, True)


def test_a_rerun_keeps_the_rows(upgraded):
    _apply(upgraded)
    upgraded.execute(RUN)
    upgraded.execute("INSERT INTO source_freshness_settings (reader_key, exempt) VALUES ('gold', TRUE)")
    before = [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES]
    _apply(upgraded)                    # recorded: skipped
    _apply(upgraded, version=9233)      # not recorded: every statement runs again on the filled tables
    assert upgraded._migration_failures == []
    assert [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES] == before


def test_schema_sql_mirrors_the_migration_word_for_word():
    schema = (SQL.parent.parent / "schema.sql").read_text(encoding="utf-8")
    body = SQL.read_text(encoding="utf-8").split("No row is written here.\n\n")[1]
    assert body in schema


def test_no_comment_of_the_migration_holds_a_semicolon():
    """``_apply_sql_file`` splits on it, also inside a trailing comment."""
    assert not [line for line in SQL.read_text(encoding="utf-8").splitlines() if ";" in line.partition("--")[2]]
