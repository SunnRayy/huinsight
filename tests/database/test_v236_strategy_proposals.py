"""V236 migration tests: draft-only strategy proposal batches and items."""
from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

import src.database.connector as connector
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

TABLES = ("strategy_proposal_batches", "strategy_proposal_items")
SEQUENCES = ("seq_strategy_proposal_batches_id", "seq_strategy_proposal_items_id")
SQL = Path(connector.__file__).parent / "migrations" / "236_strategy_proposals.sql"
IN = "(" + ", ".join("?" for _ in TABLES) + ")"


def _shape(conn):
    columns = conn.execute(
        "SELECT table_name, column_name, data_type, is_nullable, column_default FROM information_schema.columns "
        f"WHERE table_name IN {IN} ORDER BY table_name, ordinal_position",
        list(TABLES),
    ).fetchall()
    constraints = conn.execute(
        "SELECT table_name, constraint_type, constraint_text FROM duckdb_constraints() "
        f"WHERE table_name IN {IN} ORDER BY ALL",
        list(TABLES),
    ).fetchall()
    indexes = conn.execute(
        f"SELECT table_name, index_name, is_unique FROM duckdb_indexes() WHERE table_name IN {IN} ORDER BY ALL",
        list(TABLES),
    ).fetchall()
    return columns, constraints, indexes


@pytest.fixture
def fresh(tmp_path):
    with DatabaseConnector(str(tmp_path / "fresh_v236.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        yield conn


@pytest.fixture
def upgraded(tmp_path):
    with DatabaseConnector(str(tmp_path / "old_v236.duckdb")) as conn:
        conn.execute(
            "CREATE TABLE schema_version (version INTEGER PRIMARY KEY, label VARCHAR NOT NULL, "
            "applied_at TIMESTAMP DEFAULT now())"
        )
        conn.execute("CREATE TABLE holdings AS SELECT 'DEMO_EQ_A' AS asset_id, 50000.0::DOUBLE AS market_value")
        yield conn


def _apply(conn, version=236):
    conn._apply_sql_file(version, SQL.name, "V236 strategy proposal draft tables")


def test_fresh_database_has_tables_sequences_single_secondary_index_and_zero_seeds(fresh):
    assert fresh._migration_failures == []
    assert fresh.execute("SELECT label FROM schema_version WHERE version = 236").fetchone()[0].startswith("V236")
    cols, _constraints, indexes = _shape(fresh)
    assert {c[0] for c in cols} == set(TABLES)
    found_seqs = {r[0] for r in fresh.execute("SELECT sequence_name FROM duckdb_sequences()").fetchall()}
    assert set(SEQUENCES) <= found_seqs
    assert indexes == [("strategy_proposal_batches", "idx_strategy_proposal_batches_status", False)]
    for table in TABLES:
        assert fresh.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_upgraded_database_matches_fresh(fresh, upgraded):
    upgraded._apply_sql_file(4, "008_ai_advisor_tables.sql", "V4 AI advisor tables")
    _apply(upgraded)
    upgraded._apply_sql_file(237, "237_ai_run_metadata.sql", "V237 AI run metadata and memo import provenance")
    assert upgraded._migration_failures == []
    assert _shape(upgraded) == _shape(fresh)
    assert upgraded.execute("SELECT * FROM holdings").fetchall() == [("DEMO_EQ_A", 50000.0)]


def test_rerun_is_idempotent_and_preserves_rows(upgraded):
    _apply(upgraded)
    bid = upgraded.execute(
        "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, item_count) "
        "VALUES ('batch-1', 'mcp_agent', 'Advisor Session', 1) RETURNING id"
    ).fetchone()[0]
    upgraded.execute(
        "INSERT INTO strategy_proposal_items "
        "(batch_id, item_index, entity_type, target_key, diff_action, payload_json) "
        "VALUES (?, 0, 'emergency_fund', 'singleton', 'create', '{\"mode\":\"unset\"}')",
        [bid],
    )
    before = [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES]
    _apply(upgraded)
    _apply(upgraded, version=9236)
    assert upgraded._migration_failures == []
    assert [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES] == before


@pytest.mark.parametrize("sql", [
    "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label) "
    "VALUES ('b1', 'unknown_source', 'S')",
    "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, status) "
    "VALUES ('b2', 'mcp_agent', 'S', 'invalid_status')",
    "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, item_count) "
    "VALUES ('b3', 'mcp_agent', 'S', -1)",
    "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, item_count) "
    "VALUES ('b4', 'mcp_agent', 'S', 51)",
])
def test_batches_check_constraints(fresh, sql):
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        fresh.execute(sql)


@pytest.mark.parametrize("status", ["pending_review", "partially_applied", "applied", "discarded", "undone"])
def test_batches_accept_all_valid_statuses_including_undone(fresh, status):
    bid = fresh.execute(
        "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, status, item_count) "
        "VALUES (?, 'mcp_agent', 'Session', ?, 0) RETURNING id",
        [f"batch-{status}", status],
    ).fetchone()[0]
    assert bid >= 1


@pytest.mark.parametrize("status", ["pending_review", "applied", "skipped", "discarded", "failed", "undone"])
def test_items_accept_all_valid_statuses_including_undone(fresh, status):
    bid = fresh.execute(
        "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, item_count) "
        "VALUES (?, 'mcp_agent', 'Session', 1) RETURNING id",
        [f"item-batch-{status}"],
    ).fetchone()[0]
    fresh.execute(
        "INSERT INTO strategy_proposal_items "
        "(batch_id, item_index, entity_type, diff_action, payload_json, status) "
        "VALUES (?, 0, 'emergency_fund', 'create', '{}', ?)",
        [bid, status],
    )


@pytest.mark.parametrize("sql", [
    "INSERT INTO strategy_proposal_items (batch_id, item_index, entity_type, diff_action, payload_json) "
    "VALUES (1, -1, 'emergency_fund', 'create', '{}')",
    "INSERT INTO strategy_proposal_items (batch_id, item_index, entity_type, diff_action, payload_json) "
    "VALUES (1, 0, 'unknown_entity', 'create', '{}')",
    "INSERT INTO strategy_proposal_items (batch_id, item_index, entity_type, diff_action, payload_json) "
    "VALUES (1, 0, 'emergency_fund', 'delete', '{}')",
    "INSERT INTO strategy_proposal_items (batch_id, item_index, entity_type, diff_action, payload_json, status) "
    "VALUES (1, 0, 'emergency_fund', 'create', '{}', 'unknown_status')",
])
def test_items_check_constraints(fresh, sql):
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        fresh.execute(sql)


def test_unique_batch_key_and_batch_item_index(fresh):
    bid = fresh.execute(
        "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, item_count) "
        "VALUES ('dup-key', 'mcp_agent', 'Session', 1) RETURNING id"
    ).fetchone()[0]
    with pytest.raises(duckdb.ConstraintException):
        fresh.execute(
            "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label) "
            "VALUES ('dup-key', 'memo_markdown', 'Other')"
        )
    fresh.execute(
        "INSERT INTO strategy_proposal_items (batch_id, item_index, entity_type, diff_action, payload_json) "
        "VALUES (?, 0, 'emergency_fund', 'create', '{}')",
        [bid],
    )
    with pytest.raises(duckdb.ConstraintException):
        fresh.execute(
            "INSERT INTO strategy_proposal_items (batch_id, item_index, entity_type, diff_action, payload_json) "
            "VALUES (?, 0, 'ratio_group', 'create', '{}')",
            [bid],
        )


def test_schema_sql_mirrors_migration_verbatim():
    schema = (SQL.parent.parent / "schema.sql").read_text(encoding="utf-8")
    body = SQL.read_text(encoding="utf-8").split("schema_version 236\n\n")[1]
    assert body in schema


def test_no_semicolons_in_comments():
    bad = [line for line in SQL.read_text(encoding="utf-8").splitlines() if ";" in line.partition("--")[2]]
    assert not bad
