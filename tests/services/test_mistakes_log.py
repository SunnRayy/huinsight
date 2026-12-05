"""Mistakes log service and migration V210 (docs/api-specs/mistakes-log.md Sections A, B, D 1-4, 6).

In-memory / temp DuckDB built from schema.sql; synthetic persona values only (persona fund
110020 / 9000xx, invented amounts).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database
from src.services.ai_advisor.review_generator import _render_north_star_markdown
from src.services.north_star import (
    MistakeConflictError,
    create_unforced_error,
    list_unforced_errors,
    north_star_panel,
    restore_unforced_error,
    soft_delete_unforced_error,
    update_unforced_error,
    update_unforced_error_cost,
)
from tests.services._loss_review_helpers import FUND_A, insert_review, make_db

MIGRATION = (Path(__file__).resolve().parents[2]
             / "src" / "database" / "migrations" / "210_mistakes_log.sql")


@pytest.fixture
def db():
    conn = make_db()
    yield conn
    conn.close()


def _ai_reports(db) -> None:
    """ai_reports comes from migration 008, not schema.sql: the columns this module reads."""
    db.execute("CREATE TABLE IF NOT EXISTS ai_reports (id INTEGER PRIMARY KEY, "
               "report_type VARCHAR NOT NULL, title VARCHAR, content_json VARCHAR NOT NULL)")


def _entry(db, **kw):
    args = {"error_date": "2026-10-12", "description": "Sold a core fund on a routine signal"}
    args.update(kw)
    return create_unforced_error(db, **args)


# ── Create / edit every field ───────────────────────────────────────────────


def test_create_stores_every_field_and_blank_optionals_become_null(db):
    full = _entry(db, est_cost_cny=1200.0, root_cause="  Skipped the valuation check ",
                  linked_rule="Never sell a LOW-valuation core holding")
    assert (full["error_date"], full["est_cost_cny"], full["root_cause"], full["linked_rule"]) == (
        "2026-10-12", 1200.0, "Skipped the valuation check", "Never sell a LOW-valuation core holding")
    assert full["source_type"] is None and full["deleted_at"] is None
    bare = _entry(db, error_date="2026-09-01", description="Chased a rally", root_cause="  ",
                  linked_rule="")
    assert bare["est_cost_cny"] is None  # unknown stays null, never 0
    assert bare["root_cause"] is None and bare["linked_rule"] is None
    assert [e["id"] for e in list_unforced_errors(db)] == [full["id"], bare["id"]]


@pytest.mark.parametrize("kw", [
    {"description": "   "},
    {"error_date": "12/10/2026"},
    {"est_cost_cny": -5.0},
    {"est_cost_cny": float("inf")},
    {"linked_rule": "x" * 201},
    {"source_type": "chat"},
    {"source_type": "loss_review"},
])
def test_create_rejects_invalid_values(db, kw):
    with pytest.raises(ValueError):
        _entry(db, **kw)


def test_update_edits_every_field_and_leaves_absent_ones(db):
    e = _entry(db, root_cause="Impulse", linked_rule="Rule A")
    out = update_unforced_error(db, e["id"], {
        "error_date": "2026-10-13", "description": "Sold on a routine signal (edited)",
        "root_cause": "No written exit plan", "linked_rule": "Rule B", "est_cost_cny": 800.0,
    })
    assert (out["error_date"], out["description"], out["root_cause"], out["linked_rule"],
            out["est_cost_cny"]) == ("2026-10-13", "Sold on a routine signal (edited)",
                                     "No written exit plan", "Rule B", 800.0)
    again = update_unforced_error(db, e["id"], {"root_cause": None})
    assert again["root_cause"] is None and again["linked_rule"] == "Rule B"
    with pytest.raises(ValueError):
        update_unforced_error(db, e["id"], {"description": None})
    with pytest.raises(ValueError):
        update_unforced_error(db, e["id"], {"source_type": "ai_review"})


# ── Cost history ────────────────────────────────────────────────────────────


def test_cost_history_appends_on_change_only(db):
    e = _entry(db)
    first = update_unforced_error_cost(db, e["id"], 1500.0)
    assert [(h["old"], h["new"]) for h in first["cost_edit_history"]] == [(None, 1500.0)]
    # The full edit form sends every field: an unchanged cost appends nothing.
    same = update_unforced_error(db, e["id"], {"est_cost_cny": 1500.0, "root_cause": "Haste"})
    assert len(same["cost_edit_history"]) == 1
    cleared = update_unforced_error(db, e["id"], {"est_cost_cny": None})
    assert [(h["old"], h["new"]) for h in cleared["cost_edit_history"]] == [
        (None, 1500.0), (1500.0, None)]
    assert cleared["est_cost_cny"] is None
    assert all(h["ts"] for h in cleared["cost_edit_history"])


# ── Soft delete ─────────────────────────────────────────────────────────────


def test_soft_delete_hides_from_list_panel_and_review_count_and_restores(db):
    keep = _entry(db, description="Kept entry")
    gone = _entry(db, description="Deleted entry")
    deleted = soft_delete_unforced_error(db, gone["id"])
    assert deleted["deleted_at"] is not None
    assert soft_delete_unforced_error(db, gone["id"])["deleted_at"] == deleted["deleted_at"]
    assert [e["id"] for e in list_unforced_errors(db)] == [keep["id"]]
    # Nothing was removed.
    assert db.execute("SELECT COUNT(*) FROM unforced_errors").fetchone()[0] == 2

    panel = north_star_panel(db)
    assert [e["id"] for e in panel["unforced_errors"]] == [keep["id"]]
    assert "Unforced errors logged: 1" in _render_north_star_markdown(panel)

    with pytest.raises(LookupError):
        update_unforced_error(db, gone["id"], {"description": "edit a deleted row"})

    restored = restore_unforced_error(db, gone["id"])
    assert restored["deleted_at"] is None
    assert {e["id"] for e in list_unforced_errors(db)} == {keep["id"], gone["id"]}
    with pytest.raises(LookupError):
        soft_delete_unforced_error(db, 99999)
    with pytest.raises(LookupError):
        restore_unforced_error(db, 99999)


def test_review_count_ignores_a_deleted_entry_in_a_prebuilt_panel():
    panel = {"contributions": {}, "time_in_market": {"insufficient_data": True},
             "glide_path": {"insufficient_data": True},
             "unforced_errors": [{"id": 1, "deleted_at": None},
                                 {"id": 2, "deleted_at": "2026-11-16 09:00:00"}]}
    assert "Unforced errors logged: 1" in _render_north_star_markdown(panel)


# ── Origin ──────────────────────────────────────────────────────────────────


def test_origin_is_recorded_and_a_second_live_entry_is_refused(db):
    _ai_reports(db)
    review_id = insert_review(db, FUND_A, ruling="hold_with_thesis", return_pct=-31.0)
    open_id = insert_review(db, "CN_FUND_900001")
    e = _entry(db, source_type="loss_review", source_id=review_id, source_key="ignored")
    assert (e["source_type"], e["source_id"], e["source_key"]) == (
        "loss_review", review_id, str(review_id))
    with pytest.raises(MistakeConflictError):
        _entry(db, source_type="loss_review", source_id=review_id)
    with pytest.raises(ValueError):  # an open review has no ruling to log
        _entry(db, source_type="loss_review", source_id=open_id)
    with pytest.raises(ValueError):
        _entry(db, source_type="ai_review", source_id=4242, source_key="k")

    # Deleting frees the source; restoring the old one would then duplicate it.
    soft_delete_unforced_error(db, e["id"])
    second = _entry(db, source_type="loss_review", source_id=review_id)
    with pytest.raises(MistakeConflictError):
        restore_unforced_error(db, e["id"])
    assert second["source_id"] == review_id


def test_ai_review_origin_requires_an_existing_review_and_a_key(db):
    _ai_reports(db)
    report_id = 31
    db.execute("INSERT INTO ai_reports VALUES (31, 'review', 'Persona review', '{}'), "
               "(32, 'brief', 'Persona brief', '{}')")
    with pytest.raises(ValueError):  # a brief is not a review
        _entry(db, source_type="ai_review", source_id=32, source_key="32:0")
    with pytest.raises(ValueError):
        _entry(db, source_type="ai_review", source_id=report_id)
    e = _entry(db, source_type="ai_review", source_id=report_id, source_key=f"{report_id}:0")
    assert (e["source_type"], e["source_id"], e["source_key"]) == (
        "ai_review", report_id, f"{report_id}:0")


# ── Migration V210 ──────────────────────────────────────────────────────────

PRE_V210 = """
CREATE SEQUENCE IF NOT EXISTS seq_unforced_errors_id START 1;
CREATE TABLE IF NOT EXISTS unforced_errors (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_unforced_errors_id'),
    error_date DATE NOT NULL,
    description TEXT NOT NULL,
    est_cost_cny DECIMAL(20,2),
    root_cause TEXT,
    linked_rule VARCHAR(200),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    cost_edit_history TEXT
)
"""
_OLD_COLS = ("id, error_date, description, est_cost_cny, root_cause, linked_rule, created_at, "
             "cost_edit_history")


def _v210_statements() -> list[str]:
    """Split exactly as connector.run_migrations does for V210."""
    body = "\n".join(line for line in MIGRATION.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("--"))
    return [part.strip() for part in body.split(";") if part.strip()]


def _seed_old_rows(conn) -> None:
    conn.execute(
        "INSERT INTO unforced_errors (error_date, description, est_cost_cny, root_cause, "
        "linked_rule, created_at, cost_edit_history) VALUES "
        "('2026-07-02', 'Bought before the memo was written', 300, 'Haste', 'Memo first', "
        "'2026-07-02 08:00:00', '[{\"ts\": \"2026-07-03T00:00:00\", \"old\": null, \"new\": 300.0}]'), "
        "('2026-06-15', 'Quota zero-fill missed', NULL, NULL, NULL, '2026-06-15 08:00:00', NULL)"
    )


def test_v210_is_additive_and_idempotent_on_a_table_with_rows(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "pre_v210.duckdb"))
    try:
        for stmt in PRE_V210.split(";"):
            if stmt.strip():
                conn.execute(stmt)
        _seed_old_rows(conn)
        before = conn.execute(f"SELECT {_OLD_COLS} FROM unforced_errors ORDER BY id").fetchall()
        for _ in range(2):  # second pass = idempotency
            assert all(conn._run_migration("V210 test", s) for s in _v210_statements())
            assert conn.execute(
                f"SELECT {_OLD_COLS} FROM unforced_errors ORDER BY id").fetchall() == before
            assert conn.execute(
                "SELECT COUNT(*) FROM unforced_errors WHERE deleted_at IS NOT NULL OR "
                "source_type IS NOT NULL OR source_id IS NOT NULL OR source_key IS NOT NULL"
            ).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM unforced_error_dismissals").fetchone()[0] == 0
        assert len(list_unforced_errors(conn)) == 2
    finally:
        conn.close()


def test_fresh_bootstrap_records_v210_and_a_rerun_changes_nothing(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "v210.duckdb"))
    try:
        bootstrap_database(conn)
        assert conn.execute("SELECT 1 FROM schema_version WHERE version = 210").fetchone()
        _seed_old_rows(conn)
        conn.execute("UPDATE unforced_errors SET deleted_at = ? WHERE est_cost_cny IS NULL",
                     [datetime(2026, 11, 16, 9, 0)])
        conn.execute("INSERT INTO unforced_error_dismissals (source_type, source_key) "
                     "VALUES ('loss_review', '7')")
        rows_before = conn.execute("SELECT * FROM unforced_errors ORDER BY id").fetchall()
        dismissals_before = conn.execute("SELECT * FROM unforced_error_dismissals").fetchall()

        conn.execute("DELETE FROM schema_version WHERE version = 210")
        conn.run_migrations()

        assert not conn._migration_failures
        assert conn.execute("SELECT 1 FROM schema_version WHERE version = 210").fetchone()
        assert conn.execute("SELECT * FROM unforced_errors ORDER BY id").fetchall() == rows_before
        assert conn.execute("SELECT * FROM unforced_error_dismissals").fetchall() == dismissals_before
    finally:
        conn.close()
