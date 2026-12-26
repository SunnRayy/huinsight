"""V232: the emergency fund denominator and the ratio groups (BACKLOG P12, ratio-management.md F2). Temp DBs only."""
from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

TABLES = ("portfolio_denominator_settings", "ratio_groups")
KEYS = {"portfolio_denominator_settings": ["id"], "ratio_groups": ["group_key"]}
SETTINGS = "INSERT INTO portfolio_denominator_settings (id, mode, updated_at) VALUES (?, 'unset', now()::TIMESTAMP)"
GROUP = ("INSERT INTO ratio_groups (group_key, name, match_asset_ids_json, match_classes_json, target_pct, "
         "buy_below_pct, sell_above_pct, created_at, updated_at) "
         "VALUES ('metal_basket', 'Metal Basket', '[]', '[\"Gold\"]', 7, 6, 8, now()::TIMESTAMP, now()::TIMESTAMP)")


def _shape(conn):
    marks = ", ".join("?" * len(TABLES))
    columns = conn.execute(
        "SELECT table_name, column_name, data_type, is_nullable, column_default FROM information_schema.columns "
        f"WHERE table_name IN ({marks}) ORDER BY table_name, ordinal_position", list(TABLES)).fetchall()
    constraints = conn.execute(
        "SELECT table_name, constraint_type, constraint_text FROM duckdb_constraints() "
        f"WHERE table_name IN ({marks}) ORDER BY ALL", list(TABLES)).fetchall()
    return columns, constraints


@pytest.fixture
def fresh(tmp_path):
    with DatabaseConnector(str(tmp_path / "fresh.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        yield conn


@pytest.fixture
def upgraded(tmp_path):
    """A database from before V232: a holding, and none of the new tables."""
    with DatabaseConnector(str(tmp_path / "old.duckdb")) as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, label VARCHAR NOT NULL, "
                     "applied_at TIMESTAMP DEFAULT now())")
        conn.execute("CREATE TABLE holdings AS SELECT 'DEMO_ALT_A' AS asset_id, 9500.0::DOUBLE AS market_value")
        yield conn


def _apply(conn, version=232):
    conn._apply_sql_file(version, "232_ratio_management.sql", "V232 ratio management tables")


def test_fresh_database_has_the_tables_and_nothing_seeded(fresh):
    assert fresh._migration_failures == []
    assert fresh.execute("SELECT label FROM schema_version WHERE version = 232").fetchone()[0].startswith("V232")
    columns, constraints = _shape(fresh)
    assert {c[0] for c in columns} == set(TABLES)
    keys = dict(fresh.execute("SELECT table_name, constraint_column_names FROM duckdb_constraints() "
                              "WHERE constraint_type = 'PRIMARY KEY' AND table_name IN (?, ?)", list(TABLES)).fetchall())
    assert keys == KEYS
    assert [c[0] for c in constraints if c[1] == "CHECK"] == ["portfolio_denominator_settings"]
    for table in TABLES:
        assert fresh.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_upgraded_database_matches_a_fresh_one(fresh, upgraded):
    _apply(upgraded)
    assert upgraded._migration_failures == []
    assert _shape(upgraded) == _shape(fresh)
    assert upgraded.execute("SELECT * FROM holdings").fetchall() == [("DEMO_ALT_A", 9500.0)]


def test_only_one_settings_row_can_exist(fresh):
    fresh.execute(SETTINGS, [1])
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        fresh.execute(SETTINGS, [2])
    with pytest.raises(duckdb.ConstraintException):
        fresh.execute(SETTINGS, [1])
    assert fresh.execute("SELECT id FROM portfolio_denominator_settings").fetchall() == [(1,)]


def test_a_rerun_keeps_the_owners_rows(upgraded):
    _apply(upgraded)
    upgraded.execute(SETTINGS, [1])
    upgraded.execute(GROUP)
    before = [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES]
    _apply(upgraded)                    # recorded: skipped
    _apply(upgraded, version=9232)      # not recorded: every statement runs again on the filled tables
    assert upgraded._migration_failures == []
    assert [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES] == before
    assert upgraded.execute("SELECT COUNT(*) FROM schema_version WHERE version = 232").fetchone()[0] == 1


def test_migrations_run_twice_on_a_fresh_database(fresh):
    shape = _shape(fresh)
    fresh.run_migrations()
    assert fresh._migration_failures == []
    assert _shape(fresh) == shape


def test_no_comment_of_the_migration_holds_a_semicolon():
    """``_apply_sql_file`` splits on it, also inside a trailing comment."""
    import src.database.connector as connector

    text = (Path(connector.__file__).parent / "migrations" / "232_ratio_management.sql").read_text(encoding="utf-8")
    assert not [line for line in text.splitlines() if ";" in line.partition("--")[2]]
