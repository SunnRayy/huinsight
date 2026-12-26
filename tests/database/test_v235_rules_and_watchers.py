"""V235 migration tests: rules, deadlines, earmarks, theses, exemptions, valuation reviews."""
from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

import src.database.connector as connector
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

TABLES = ("asset_theses", "cash_earmarks", "deviation_exemptions", "obligations", "valuation_reviews")
SEQUENCES = (
    "seq_cash_earmarks_id", "seq_deviation_exemptions_id", "seq_obligations_id", "seq_valuation_reviews_id",
)
SQL = Path(connector.__file__).parent / "migrations" / "235_rules_and_watchers.sql"
IN = "(" + ", ".join("?" for _ in TABLES) + ")"


def _shape(conn):
    columns = conn.execute(
        "SELECT table_name, column_name, data_type, is_nullable, column_default FROM information_schema.columns "
        f"WHERE table_name IN {IN} ORDER BY table_name, ordinal_position", list(TABLES)
    ).fetchall()
    constraints = conn.execute(
        "SELECT table_name, constraint_type, constraint_text FROM duckdb_constraints() "
        f"WHERE table_name IN {IN} ORDER BY ALL", list(TABLES)
    ).fetchall()
    indexes = conn.execute(
        f"SELECT table_name, index_name, is_unique FROM duckdb_indexes() WHERE table_name IN {IN} ORDER BY ALL",
        list(TABLES),
    ).fetchall()
    return columns, constraints, indexes


@pytest.fixture
def fresh(tmp_path):
    with DatabaseConnector(str(tmp_path / "fresh_v235.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        yield conn


@pytest.fixture
def upgraded(tmp_path):
    with DatabaseConnector(str(tmp_path / "old_v235.duckdb")) as conn:
        conn.execute(
            "CREATE TABLE schema_version (version INTEGER PRIMARY KEY, label VARCHAR NOT NULL, "
            "applied_at TIMESTAMP DEFAULT now())"
        )
        conn.execute("CREATE TABLE holdings AS SELECT 'DEMO_EQ_A' AS asset_id, 50000.0::DOUBLE AS market_value")
        yield conn


def _apply(conn, version=235):
    conn._apply_sql_file(version, SQL.name, "V235 rules and watchers tables")


def test_fresh_database_has_every_table_sequence_and_zero_seeds(fresh):
    assert fresh._migration_failures == []
    assert fresh.execute("SELECT label FROM schema_version WHERE version = 235").fetchone()[0].startswith("V235")
    assert {c[0] for c in _shape(fresh)[0]} == set(TABLES)
    found_seqs = {r[0] for r in fresh.execute("SELECT sequence_name FROM duckdb_sequences()").fetchall()}
    assert set(SEQUENCES) <= found_seqs
    for table in TABLES:
        assert fresh.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_upgraded_database_matches_fresh(fresh, upgraded):
    _apply(upgraded)
    assert upgraded._migration_failures == []
    assert _shape(upgraded) == _shape(fresh)
    assert upgraded.execute("SELECT * FROM holdings").fetchall() == [("DEMO_EQ_A", 50000.0)]


def test_rerun_is_idempotent_and_preserves_rows(upgraded):
    _apply(upgraded)
    upgraded.execute(
        "INSERT INTO obligations (title, category, due_date) "
        "VALUES ('Quarterly review', 'review_calendar', DATE '2026-12-31')"
    )
    upgraded.execute(
        "INSERT INTO cash_earmarks (name, purpose, allocation_mode, amount, currency) "
        "VALUES ('Staging', 'Planned buy', 'fixed_amount', 50000, 'CNY')"
    )
    before = [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES]
    _apply(upgraded)
    _apply(upgraded, version=9235)
    assert upgraded._migration_failures == []
    assert [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES] == before


@pytest.mark.parametrize("sql", [
    "INSERT INTO obligations (title, category, due_date) VALUES ('A', 'bad_cat', DATE '2026-12-31')",
    "INSERT INTO obligations (title, category, due_date, remind_days_before) "
    "VALUES ('A', 'system_task', DATE '2026-12-31', 400)",
    "INSERT INTO obligations (title, category, due_date, status) "
    "VALUES ('A', 'system_task', DATE '2026-12-31', 'snoozed')",
    "INSERT INTO obligations (title, category, due_date, recurrence_months) "
    "VALUES ('A', 'system_task', DATE '2026-12-31', 0)",
    "INSERT INTO obligations (title, category, due_date, rule_bucket) "
    "VALUES ('A', 'system_task', DATE '2026-12-31', 'invalid')",
    "INSERT INTO obligations (title, category, due_date, target_quantity) "
    "VALUES ('A', 'system_task', DATE '2026-12-31', -1)",
])
def test_obligations_check_constraints(fresh, sql):
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        fresh.execute(sql)


@pytest.mark.parametrize("sql", [
    # fixed_amount forbids asset_id and shares
    "INSERT INTO cash_earmarks (name, purpose, allocation_mode, asset_id, amount, currency) "
    "VALUES ('E', 'P', 'fixed_amount', 'DEMO_CASH_A', 10000, 'CNY')",
    "INSERT INTO cash_earmarks (name, purpose, allocation_mode, amount, currency, shares) "
    "VALUES ('E', 'P', 'fixed_amount', 10000, 'CNY', 10)",
    # linked_asset_amount requires asset_id + amount + currency, forbids shares
    "INSERT INTO cash_earmarks (name, purpose, allocation_mode, amount, currency) "
    "VALUES ('E', 'P', 'linked_asset_amount', 10000, 'CNY')",
    # linked_asset_shares requires asset_id + shares, forbids amount/currency
    "INSERT INTO cash_earmarks (name, purpose, allocation_mode, asset_id, amount, currency, shares) "
    "VALUES ('E', 'P', 'linked_asset_shares', 'DEMO_CASH_A', 10000, 'CNY', 100)",
    "INSERT INTO cash_earmarks (name, purpose, allocation_mode, asset_id, shares) "
    "VALUES ('E', 'P', 'linked_asset_shares', 'DEMO_CASH_A', 0)",
    "INSERT INTO cash_earmarks (name, purpose, allocation_mode, amount, currency) "
    "VALUES ('E', 'P', 'fixed_amount', 10000, 'EUR')",
])
def test_cash_earmarks_three_way_check_constraints(fresh, sql):
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        fresh.execute(sql)


@pytest.mark.parametrize("sql", [
    "INSERT INTO asset_theses (asset_id, thesis_summary, invalidation_criteria, review_cadence_days) "
    "VALUES ('DEMO_EQ_A', 'S', 'I', 3)",
    "INSERT INTO asset_theses (asset_id, thesis_summary, invalidation_criteria, status) "
    "VALUES ('DEMO_EQ_A', 'S', 'I', 'deleted')",
    "INSERT INTO deviation_exemptions (asset_class, direction, reason_code, reason_note) "
    "VALUES ('Cash', 'overweight', 'other', 'No cap and no expiry')",
    "INSERT INTO deviation_exemptions (asset_class, direction, max_exempt_drift_pp, reason_code, reason_note) "
    "VALUES ('Cash', 'overweight', 0, 'other', 'Zero cap')",
    "INSERT INTO valuation_reviews (asset_id, trigger_source, status) "
    "VALUES ('DEMO_EQ_A', 'valuation_high', 'ruled')",
    "INSERT INTO valuation_reviews (asset_id, trigger_source, status, recheck_percentile_step) "
    "VALUES ('DEMO_EQ_A', 'valuation_high', 'open', 0.5)",
])
def test_theses_exemptions_and_valuation_reviews_checks(fresh, sql):
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        fresh.execute(sql)


def test_valuation_reviews_one_open_per_asset_unique_index(fresh):
    fresh.execute(
        "INSERT INTO valuation_reviews (asset_id, trigger_source, status, ruling, rationale) "
        "VALUES ('DEMO_EQ_A', 'valuation_high', 'ruled', 'hold_overvalued', 'First ruling rationale')"
    )
    fresh.execute(
        "INSERT INTO valuation_reviews (asset_id, trigger_source, status, ruling, rationale) "
        "VALUES ('DEMO_EQ_A', 'valuation_high', 'ruled', 'pause_buying', 'Second ruling rationale')"
    )
    fresh.execute(
        "INSERT INTO valuation_reviews (asset_id, trigger_source, status) "
        "VALUES ('DEMO_EQ_A', 'valuation_high', 'open')"
    )
    fresh.execute(
        "INSERT INTO valuation_reviews (asset_id, trigger_source, status) "
        "VALUES ('DEMO_EQ_B', 'valuation_high', 'open')"
    )
    with pytest.raises(duckdb.ConstraintException, match="[Dd]uplicate"):
        fresh.execute(
            "INSERT INTO valuation_reviews (asset_id, trigger_source, status) "
            "VALUES ('DEMO_EQ_A', 'anchor_invalidated', 'open')"
        )


def test_schema_sql_mirrors_migration_verbatim():
    schema = (SQL.parent.parent / "schema.sql").read_text(encoding="utf-8")
    body = SQL.read_text(encoding="utf-8").split("schema_version 235.\n\n")[1]
    assert body in schema


def test_no_semicolons_in_comments():
    bad = [line for line in SQL.read_text(encoding="utf-8").splitlines() if ";" in line.partition("--")[2]]
    assert not bad
