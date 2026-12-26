"""V234: dated flows and the web-managed Gold and RSU ledger (light-web-ledger.md §1). Temp DBs only."""
from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

import src.database.connector as connector
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

TABLES = ("ledger_source_authority", "manual_asset_flow_audit", "manual_asset_flows", "web_ledger_audit",
          "web_ledger_entries")
SEQUENCES = ("seq_manual_asset_flow_audit_id", "seq_manual_asset_flows_id", "seq_web_ledger_audit_id",
             "seq_web_ledger_entries_id")
SQL = Path(connector.__file__).parent / "migrations" / "234_light_web_ledger.sql"
IN = "(" + ", ".join("?" for _ in TABLES) + ")"


def _shape(conn):
    columns = conn.execute(
        "SELECT table_name, column_name, data_type, is_nullable, column_default FROM information_schema.columns "
        f"WHERE table_name IN {IN} ORDER BY table_name, ordinal_position", list(TABLES)).fetchall()
    constraints = conn.execute(
        "SELECT table_name, constraint_type, constraint_text FROM duckdb_constraints() "
        f"WHERE table_name IN {IN} ORDER BY ALL", list(TABLES)).fetchall()
    indexes = conn.execute(
        f"SELECT table_name, index_name, is_unique FROM duckdb_indexes() WHERE table_name IN {IN} ORDER BY ALL",
        list(TABLES)).fetchall()
    return columns, constraints, indexes


@pytest.fixture
def fresh(tmp_path):
    with DatabaseConnector(str(tmp_path / "fresh.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        yield conn


@pytest.fixture
def upgraded(tmp_path):
    """A database from before V234: one holding, and none of the new tables."""
    with DatabaseConnector(str(tmp_path / "old.duckdb")) as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, label VARCHAR NOT NULL, "
                     "applied_at TIMESTAMP DEFAULT now())")
        conn.execute("CREATE TABLE holdings AS SELECT 'DEMO_ALT_A' AS asset_id, 9500.0::DOUBLE AS market_value")
        yield conn


def _apply(conn, version=234):
    conn._apply_sql_file(version, SQL.name, "V234 light web ledger tables")


def _flow(conn, asset_id="DEMO_BANK_A", direction="in", amount=100, currency="CNY"):
    conn.execute("INSERT INTO manual_asset_flows (asset_id, flow_date, direction, amount, currency) "
                 "VALUES (?, DATE '2026-01-05', ?, ?, ?)", [asset_id, direction, amount, currency])


def _entry(conn, source="Gold_Excel", kind="buy", currency="CNY", **over):
    values = {"asset_id": "ALTS_Paper_Gold", "quantity": 10, "unit_price": 5, "gross_amount": 50, **over}
    conn.execute(
        "INSERT INTO web_ledger_entries (source_system, asset_id, transaction_date, transaction_type, quantity, "
        "unit_price, gross_amount, currency, tax_withheld_shares) VALUES (?, ?, DATE '2026-01-05', ?, ?, ?, ?, ?, ?)",
        [source, values["asset_id"], kind, values["quantity"], values["unit_price"], values["gross_amount"],
         currency, values.get("tax_withheld_shares")])


def test_fresh_database_has_every_table_and_sequence_and_nothing_seeded(fresh):
    assert fresh._migration_failures == []
    assert fresh.execute("SELECT label FROM schema_version WHERE version = 234").fetchone()[0].startswith("V234")
    assert {c[0] for c in _shape(fresh)[0]} == set(TABLES)
    found = {r[0] for r in fresh.execute("SELECT sequence_name FROM duckdb_sequences()").fetchall()}
    assert set(SEQUENCES) <= found
    for table in TABLES:
        assert fresh.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_upgraded_database_matches_a_fresh_one(fresh, upgraded):
    _apply(upgraded)
    assert upgraded._migration_failures == []
    assert _shape(upgraded) == _shape(fresh)
    assert upgraded.execute("SELECT * FROM holdings").fetchall() == [("DEMO_ALT_A", 9500.0)]


def test_a_rerun_keeps_the_rows(upgraded):
    _apply(upgraded)
    _flow(upgraded, direction="opening")
    _entry(upgraded)
    before = [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES]
    _apply(upgraded)                    # recorded: skipped
    _apply(upgraded, version=9234)      # not recorded: every statement runs again on the filled tables
    assert upgraded._migration_failures == []
    assert [upgraded.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES] == before


def test_one_opening_per_asset_and_any_number_of_other_flows(fresh):
    for _ in range(2):
        _flow(fresh, direction="in")
        _flow(fresh, direction="out")
    _flow(fresh, direction="opening")
    _flow(fresh, "DEMO_BANK_B", direction="opening")
    with pytest.raises(duckdb.ConstraintException, match="[Dd]uplicate"):
        _flow(fresh, direction="opening")
    assert fresh.execute("SELECT COUNT(*) FROM manual_asset_flows WHERE direction = 'opening'").fetchone()[0] == 2


@pytest.mark.parametrize("bad", [{"direction": "transfer"}, {"amount": 0}, {"amount": -1}, {"currency": "EUR"}])
def test_flow_checks(fresh, bad):
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        _flow(fresh, **bad)


@pytest.mark.parametrize("bad", [
    {"source": "Schwab_CSV"}, {"kind": "vest"}, {"currency": "USD"}, {"source": "RSU_Excel", "kind": "sell"},
    {"source": "RSU_Excel", "kind": "buy", "currency": "USD"}, {"quantity": 0}, {"unit_price": -1},
    {"gross_amount": -1}, {"tax_withheld_shares": -1}])
def test_entry_checks(fresh, bad):
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        _entry(fresh, **bad)


def test_web_mode_needs_a_cutover_date(fresh):
    fresh.execute("INSERT INTO ledger_source_authority (source_system) VALUES ('Gold_Excel')")
    assert fresh.execute("SELECT mode, cutover_date FROM ledger_source_authority").fetchone() == ("excel", None)
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        fresh.execute("INSERT INTO ledger_source_authority (source_system, mode) VALUES ('RSU_Excel', 'web')")


def test_entry_precision_matches_transactions(fresh):
    types = {(t, c): d for t, c, d in fresh.execute(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_name IN ('web_ledger_entries', 'transactions')").fetchall()}
    for entry, tx in (("quantity", "quantity"), ("unit_price", "price_unit"), ("gross_amount", "amount_gross"),
                      ("commission_fee", "commission_fee"), ("tax_withheld_shares", "tax_withheld_shares"),
                      ("bank_receipt", "bank_receipt")):
        assert types["web_ledger_entries", entry] == types["transactions", tx], entry


def test_schema_sql_mirrors_the_migration_word_for_word():
    schema = (SQL.parent.parent / "schema.sql").read_text(encoding="utf-8")
    body = SQL.read_text(encoding="utf-8").split("because they are owner-entered.\n\n")[1]
    assert body in schema


def test_no_comment_of_the_migration_holds_a_semicolon():
    """``_apply_sql_file`` splits on it, also inside a trailing comment."""
    assert not [line for line in SQL.read_text(encoding="utf-8").splitlines() if ";" in line.partition("--")[2]]
