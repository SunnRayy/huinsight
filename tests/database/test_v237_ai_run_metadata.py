"""V237 migration tests: AI run record metadata (P4) and memo-import provenance (P17)."""
from __future__ import annotations

from pathlib import Path

import pytest

import src.database.connector as connector
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

TABLES = ("ai_reports", "llm_usage", "strategy_proposal_batches", "strategy_proposal_items")
SQL = Path(connector.__file__).parent / "migrations" / "237_ai_run_metadata.sql"
IN = "(" + ", ".join("?" for _ in TABLES) + ")"

EXPECTED_NEW_COLUMNS = {
    "ai_reports": {
        "primary_model": "VARCHAR",
        "fallback_used": "BOOLEAN",
        "attempted_models_json": "VARCHAR",
        "context_sections_json": "VARCHAR",
        "duration_ms": "INTEGER",
    },
    "llm_usage": {
        "primary_model": "VARCHAR",
        "fallback_used": "BOOLEAN",
        "duration_ms": "INTEGER",
    },
    "strategy_proposal_batches": {
        "run_meta_json": "VARCHAR",
        "source_memo_ids_json": "VARCHAR",
        "undone_at": "TIMESTAMP",
    },
    "strategy_proposal_items": {
        "source_file": "VARCHAR",
        "undone_at": "TIMESTAMP",
    },
}


def _columns_info(conn, tables=TABLES):
    marks = "(" + ", ".join("?" for _ in tables) + ")"
    return conn.execute(
        "SELECT table_name, column_name, data_type, is_nullable "
        f"FROM information_schema.columns WHERE table_name IN {marks} "
        "ORDER BY table_name, column_name",
        list(tables),
    ).fetchall()


@pytest.fixture
def fresh(tmp_path):
    with DatabaseConnector(str(tmp_path / "fresh_v237.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        yield conn


@pytest.fixture
def pre_v237(tmp_path):
    with DatabaseConnector(str(tmp_path / "pre_v237.duckdb")) as conn:
        conn.execute(
            "CREATE TABLE schema_version (version INTEGER PRIMARY KEY, label VARCHAR NOT NULL, "
            "applied_at TIMESTAMP DEFAULT now())"
        )
        conn._apply_sql_file(4, "008_ai_advisor_tables.sql", "V4 AI advisor tables")
        conn._apply_sql_file(236, "236_strategy_proposals.sql", "V236 strategy proposal draft tables")
        yield conn


def test_fresh_database_records_v237_and_has_all_nullable_columns(fresh):
    assert fresh._migration_failures == []
    row = fresh.execute("SELECT label FROM schema_version WHERE version = 237").fetchone()
    assert row is not None and row[0].startswith("V237")

    info = {(t, c): (dtype, nullable) for t, c, dtype, nullable in _columns_info(fresh)}
    for table, cols in EXPECTED_NEW_COLUMNS.items():
        for col, expected_type in cols.items():
            assert (table, col) in info, f"Missing {table}.{col}"
            dtype, nullable = info[(table, col)]
            assert dtype == expected_type, f"{table}.{col}: got {dtype}, expected {expected_type}"
            assert nullable == "YES", f"{table}.{col} must be nullable"


def test_upgraded_database_matches_fresh_columns_for_v236_tables_and_v237_additions(fresh, pre_v237):
    pre_v237._apply_sql_file(237, SQL.name, "V237 AI run metadata and memo import provenance")
    assert pre_v237._migration_failures == []

    # Proposal tables match fresh schema exactly
    proposal_tables = ("strategy_proposal_batches", "strategy_proposal_items")
    assert _columns_info(pre_v237, proposal_tables) == _columns_info(fresh, proposal_tables)

    # All 13 V237 columns present with exact same types & nullability on upgraded DB
    fresh_map = {(t, c): (dt, nul) for t, c, dt, nul in _columns_info(fresh)}
    upg_map = {(t, c): (dt, nul) for t, c, dt, nul in _columns_info(pre_v237)}
    for table, cols in EXPECTED_NEW_COLUMNS.items():
        for col in cols:
            assert upg_map[(table, col)] == fresh_map[(table, col)]


def test_rerun_is_idempotent_and_preserves_historical_rows(pre_v237):
    pre_v237.execute(
        "INSERT INTO ai_reports (report_type, title, content_json, model_used) "
        "VALUES ('brief', 'Legacy Brief', '{}', 'gemini/gemini-2.5-flash')"
    )
    pre_v237.execute(
        "INSERT INTO llm_usage (report_type, model_used, prompt_tokens, completion_tokens, total_tokens, success) "
        "VALUES ('brief', 'gemini/gemini-2.5-flash', 100, 50, 150, TRUE)"
    )
    bid = pre_v237.execute(
        "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, item_count) "
        "VALUES ('legacy-batch', 'mcp_agent', 'Advisor', 1) RETURNING id"
    ).fetchone()[0]
    pre_v237.execute(
        "INSERT INTO strategy_proposal_items "
        "(batch_id, item_index, entity_type, target_key, diff_action, payload_json) "
        "VALUES (?, 0, 'emergency_fund', 'singleton', 'create', '{\"mode\":\"unset\"}')",
        [bid],
    )

    pre_v237._apply_sql_file(237, SQL.name, "V237 AI run metadata and memo import provenance")
    pre_v237._apply_sql_file(9237, SQL.name, "V237 idempotent rerun")
    assert pre_v237._migration_failures == []

    # Legacy rows stay intact with NULL in every new column
    rep = pre_v237.execute(
        "SELECT title, primary_model, fallback_used, attempted_models_json, context_sections_json, duration_ms "
        "FROM ai_reports WHERE title = 'Legacy Brief'"
    ).fetchone()
    assert rep == ("Legacy Brief", None, None, None, None, None)

    usage = pre_v237.execute(
        "SELECT model_used, primary_model, fallback_used, duration_ms FROM llm_usage"
    ).fetchone()
    assert usage == ("gemini/gemini-2.5-flash", None, None, None)

    batch = pre_v237.execute(
        "SELECT batch_key, run_meta_json, source_memo_ids_json, undone_at FROM strategy_proposal_batches WHERE id = ?",
        [bid],
    ).fetchone()
    assert batch == ("legacy-batch", None, None, None)

    item = pre_v237.execute(
        "SELECT entity_type, source_file, undone_at FROM strategy_proposal_items WHERE batch_id = ?",
        [bid],
    ).fetchone()
    assert item == ("emergency_fund", None, None)


def test_schema_sql_mirrors_v236_verbatim_and_appends_only_proposal_v237_alters():
    schema = (SQL.parent.parent / "schema.sql").read_text(encoding="utf-8")
    v236_body = (SQL.parent / "236_strategy_proposals.sql").read_text(encoding="utf-8").split(
        "schema_version 236\n\n"
    )[1]
    assert v236_body in schema

    # All 5 additive V237 ALTER TABLE strategy_proposal_* statements follow the V236 block
    v236_end = schema.index(v236_body) + len(v236_body)
    tail = schema[v236_end:]
    for stmt in (
        "ALTER TABLE strategy_proposal_batches ADD COLUMN IF NOT EXISTS run_meta_json VARCHAR;",
        "ALTER TABLE strategy_proposal_batches ADD COLUMN IF NOT EXISTS source_memo_ids_json VARCHAR;",
        "ALTER TABLE strategy_proposal_batches ADD COLUMN IF NOT EXISTS undone_at TIMESTAMP;",
        "ALTER TABLE strategy_proposal_items ADD COLUMN IF NOT EXISTS source_file VARCHAR;",
        "ALTER TABLE strategy_proposal_items ADD COLUMN IF NOT EXISTS undone_at TIMESTAMP;",
    ):
        assert stmt in tail

    # ai_reports and llm_usage are created by V4 (008) after schema.sql — must NOT be raw-altered in schema.sql
    assert "ALTER TABLE ai_reports" not in schema
    assert "ALTER TABLE llm_usage" not in schema


def test_no_semicolons_in_comments():
    bad = [line for line in SQL.read_text(encoding="utf-8").splitlines() if ";" in line.partition("--")[2]]
    assert not bad
