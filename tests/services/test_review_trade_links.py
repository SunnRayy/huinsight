"""Which trades an AI review discussed: ai_report_trades (V211, Program RVW WS-7, BACKLOG P7 #1).

Contract: docs/api-specs/advisor-decisions-reviews.md, "As built (2026-11-16)".
- generate_review records the trade_logs ids of the period's trade set in the same save as
  the ai_reports row, also when the owner edited the prompt text;
- DELETE /ai-advisor/review/{id} removes them with the review;
- GET /advisor/decisions lists, per decision, the reviews that recorded it, newest first.

Temp databases only, synthetic rows; the model call is stubbed (no LLM).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app as main_app
from src.api.routes import ai_advisor as ai_advisor_routes
from src.api.routes.advisor_pages import get_today
from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from src.database.schema import bootstrap_database
from src.services.ai_advisor.review_generator import ReviewGenerator

MIGRATION = Path("src/database/migrations/211_ai_report_trades.sql")


@pytest.fixture
def db_path(tmp_path) -> str:
    path = str(tmp_path / "review_links.duckdb")
    conn = DatabaseConnector(path)
    bootstrap_database(conn)
    conn.close()
    return path


def _trade(path: str, log_date: str, asset_id: str, *, decision: bool = True) -> int:
    """A decision (owner-typed reason) or, with decision=False, an imported fill."""
    conn = DatabaseConnector(path)
    try:
        if decision:
            row = conn.execute(
                "INSERT INTO trade_logs (log_date, asset_id, action, quantity, price, amount, "
                "suggestion_source, decision_reason) "
                "VALUES (?, ?, 'Buy', 1, 10, 10, 'manual', 'owner reason') RETURNING id",
                [log_date, asset_id],
            ).fetchone()
        else:
            tx = conn.execute(
                "INSERT INTO transactions (id, transaction_date, asset_id, transaction_type, quantity, "
                "price_unit, amount_gross, amount_net, currency, source_system, memo) "
                "VALUES ((SELECT COALESCE(MAX(id), 0) + 1 FROM transactions), ?, ?, 'Buy', 1, 10, 10, "
                "-10, 'USD', 'SYN', 'SYN BROKER DESC') RETURNING id",
                [log_date, asset_id],
            ).fetchone()
            row = conn.execute(
                "INSERT INTO trade_logs (log_date, asset_id, action, quantity, price, amount, "
                "suggestion_source, decision_reason, linked_transaction_id) "
                "VALUES (?, ?, 'Buy', 1, 10, 10, 'imported', 'SYN BROKER DESC', ?) RETURNING id",
                [log_date, asset_id, tx[0]],
            ).fetchone()
        return int(row[0])
    finally:
        conn.close()


def _llm_response() -> MagicMock:
    content = {"trade_summary": {"narrative": "Synthetic review."}}
    resp = MagicMock()
    resp.success = True
    resp.content_json = content
    resp.content = json.dumps(content)
    resp.model_used = "stub/model"
    resp.usage = {}
    resp.error = None
    return resp


def _generate(path: str, start: str, end: str, reviewed_context_text: str | None = None):
    """Run generate_review against the temp DB with the model and the portfolio context stubbed."""
    with patch("src.services.ai_advisor.review_generator.LLMClient") as llm, \
            patch("src.services.ai_advisor.review_generator.ContextBuilder") as cb:
        llm.return_value.complete.return_value = _llm_response()
        builder = MagicMock()
        builder.build_review_trade_summary.return_value = None
        builder.build_review_memo_context.return_value = None
        builder.build_technical_context.return_value = ""
        builder.build_valuation_context.return_value = ""
        cb.return_value = builder
        return ReviewGenerator().generate_review(
            questions_answers=[{"question": "Why?", "answer": "Because."}],
            period_start=start,
            period_end=end,
            context_config={"tiers": {"portfolio": {"enabled": False}}},
            db_path=path,
            reviewed_context_text=reviewed_context_text,
            language="en",
        )


def _links(path: str) -> list[tuple]:
    conn = connect_readonly_with_retry(path)
    try:
        return conn.execute(
            "SELECT report_id, trade_id FROM ai_report_trades ORDER BY report_id, trade_id"
        ).fetchall()
    finally:
        conn.close()


# ── Migration 211 ─────────────────────────────────────────────────────────────


def test_migration_211_is_recorded_once_and_rerun_is_a_no_op(db_path):
    conn = DatabaseConnector(db_path)
    try:
        conn.execute("INSERT INTO ai_report_trades VALUES (1, 2)")
        conn.run_migrations()  # a second bootstrap
        assert conn.execute("SELECT COUNT(*) FROM schema_version WHERE version = 211").fetchone()[0] == 1
        assert conn.execute("SELECT report_id, trade_id FROM ai_report_trades").fetchall() == [(1, 2)]
    finally:
        conn.close()


def test_migration_211_sql_is_additive_and_idempotent(tmp_path):
    """The file only creates the table; applying it twice changes nothing and keeps rows."""
    statements = [
        part.strip()
        for part in "\n".join(
            ln for ln in MIGRATION.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith("--")
        ).split(";")
        if part.strip()
    ]
    assert statements and all(s.upper().startswith("CREATE TABLE IF NOT EXISTS") for s in statements)
    conn = DatabaseConnector(str(tmp_path / "bare.duckdb"))
    try:
        for stmt in statements:
            conn.execute(stmt)
        conn.execute("INSERT INTO ai_report_trades VALUES (5, 6)")
        for stmt in statements:
            conn.execute(stmt)
        assert conn.execute("SELECT * FROM ai_report_trades").fetchall() == [(5, 6)]
        with pytest.raises(Exception):
            conn.execute("INSERT INTO ai_report_trades VALUES (5, 6)")  # (report, trade) is the key
    finally:
        conn.close()


# ── Recorded at generation ────────────────────────────────────────────────────


def test_generated_review_records_the_period_trade_ids(db_path):
    first = _trade(db_path, "2026-03-02", "SYN_A")
    fill = _trade(db_path, "2026-03-10", "SYN_B", decision=False)
    last = _trade(db_path, "2026-03-31", "SYN_C")
    _trade(db_path, "2026-04-01", "SYN_D")  # after the period

    result = _generate(db_path, "2026-03-01", "2026-03-31")

    assert result.id is not None
    # Every trade in the period's set (what the prompt listed), decision or not.
    assert _links(db_path) == [(result.id, first), (result.id, fill), (result.id, last)]


def test_edited_prompt_still_records_the_selected_trade_set(db_path):
    """The owner's edit may cut trades from the prompt; the ids recorded are the ones
    selected for the period (the spec says so)."""
    traded = _trade(db_path, "2026-03-05", "SYN_A")

    result = _generate(db_path, "2026-03-01", "2026-03-31", reviewed_context_text="edited prompt")

    assert result.prompt_text == "edited prompt"
    assert _links(db_path) == [(result.id, traded)]


def test_review_of_a_period_without_trades_records_none(db_path):
    _trade(db_path, "2026-05-05", "SYN_A")
    result = _generate(db_path, "2026-03-01", "2026-03-31")
    assert result.id is not None
    assert _links(db_path) == []


def test_deleting_the_review_removes_its_links(db_path, monkeypatch):
    traded = _trade(db_path, "2026-03-05", "SYN_A")
    keep = _generate(db_path, "2026-03-01", "2026-03-31")
    gone = _generate(db_path, "2026-03-01", "2026-03-31")
    assert _links(db_path) == [(keep.id, traded), (gone.id, traded)]

    monkeypatch.setattr(ai_advisor_routes, "_DB_PATH", Path(db_path))
    monkeypatch.setattr(ai_advisor_routes, "mark_dirty", lambda: None)
    app = FastAPI()
    app.include_router(ai_advisor_routes.router)
    assert TestClient(app).delete(f"/ai-advisor/review/{gone.id}").status_code == 204

    assert _links(db_path) == [(keep.id, traded)]


# ── GET /advisor/decisions ────────────────────────────────────────────────────


def test_decisions_log_lists_reviews_newest_first(db_path):
    in_both = _trade(db_path, "2026-03-05", "SYN_A")
    in_newer = _trade(db_path, "2026-04-05", "SYN_B")
    in_none = _trade(db_path, "2026-06-01", "SYN_C")
    _trade(db_path, "2026-03-06", "SYN_D", decision=False)  # recorded, but not a decision

    older = _generate(db_path, "2026-03-01", "2026-03-31")
    newer = _generate(db_path, "2026-03-01", "2026-04-30")
    assert newer.id > older.id

    db = connect_readonly_with_retry(db_path)
    main_app.dependency_overrides[get_db] = lambda: db
    main_app.dependency_overrides[get_today] = lambda: date(2026, 7, 1)
    try:
        body = TestClient(main_app).get("/advisor/decisions").json()
    finally:
        main_app.dependency_overrides.pop(get_db, None)
        main_app.dependency_overrides.pop(get_today, None)
        db.close()

    by_id = {row["id"]: row["links"]["review_ids"] for row in body["decisions"]}
    assert by_id == {in_both: [newer.id, older.id], in_newer: [newer.id], in_none: []}


def test_a_review_is_saved_even_when_its_trade_links_cannot_be_recorded(tmp_path, caplog):
    """The review costs an LLM call; a failure writing its links must not lose it."""
    import duckdb

    from src.services.ai_advisor.review_generator import _save_to_db

    path = str(tmp_path / "no_link_table.duckdb")
    con = duckdb.connect(path)
    con.execute("CREATE SEQUENCE seq_r START 1")
    con.execute(
        """CREATE TABLE ai_reports (
               id INTEGER PRIMARY KEY DEFAULT nextval('seq_r'), report_type VARCHAR, title VARCHAR,
               context_config_json VARCHAR, content_json VARCHAR, content_markdown VARCHAR,
               model_used VARCHAR, period_start DATE, period_end DATE, prompt_text VARCHAR,
               raw_response_text VARCHAR, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
    )
    con.close()  # deliberately no ai_report_trades table: the link insert will fail

    record = {
        "report_type": "review", "title": "Synthetic review", "context_config_json": "{}",
        "content_json": "{}", "content_markdown": "body", "model_used": "test/model",
        "period_start": "2026-01-01", "period_end": "2026-01-31",
        "prompt_text": "p", "raw_response_text": "r",
    }
    with caplog.at_level("WARNING"):
        report_id = _save_to_db(record, path, trade_ids=[1, 2])

    assert report_id is not None
    con = duckdb.connect(path, read_only=True)
    try:
        assert con.execute("SELECT title FROM ai_reports WHERE id = ?", [report_id]).fetchone() == ("Synthetic review",)
    finally:
        con.close()
    assert any("trade links could not be recorded" in r.getMessage() for r in caplog.records)
