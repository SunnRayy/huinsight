"""V209 (src/database/migrations/209_loss_review_loop.sql) is additive and idempotent
(docs/api-specs/loss-review-loop.md Section C 9).

Existing value_trap_reviews rows keep every value; the new columns arrive NULL; running the
migration a second time changes nothing and records no failure.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database

MIGRATION = (Path(__file__).resolve().parents[2]
             / "src" / "database" / "migrations" / "209_loss_review_loop.sql")

# value_trap_reviews as it was before V209 (schema.sql / migration 011).
PRE_V209_REVIEWS = """
CREATE SEQUENCE IF NOT EXISTS seq_value_trap_reviews_id START 1;
CREATE TABLE IF NOT EXISTS value_trap_reviews (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_value_trap_reviews_id'),
    asset_id VARCHAR(50) NOT NULL,
    asset_name VARCHAR(200),
    status VARCHAR(20) NOT NULL DEFAULT 'open',
    trigger_threshold_pct DECIMAL(10,4) NOT NULL,
    unrealized_return_pct DECIMAL(10,4),
    memo_id VARCHAR(50),
    opened_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    refreshed_at TIMESTAMP,
    thesis_restated TEXT,
    falsification_check TEXT,
    would_buy_today TEXT,
    ruling VARCHAR(30),
    adversarial_ack BOOLEAN DEFAULT FALSE,
    next_review_date DATE,
    last_reviewed_at TIMESTAMP,
    last_ruling VARCHAR(30),
    next_trigger_threshold_pct DECIMAL(10,4)
)
"""

_OLD_COLUMNS = (
    "id, asset_id, asset_name, status, trigger_threshold_pct, unrealized_return_pct, memo_id, "
    "opened_at, refreshed_at, thesis_restated, falsification_check, would_buy_today, ruling, "
    "adversarial_ack, next_review_date, last_reviewed_at, last_ruling, next_trigger_threshold_pct"
)


def _v209_statements() -> list[str]:
    """Split the file exactly as connector.run_migrations does for V209."""
    body = "\n".join(line for line in MIGRATION.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("--"))
    return [part.strip() for part in body.split(";") if part.strip()]


def _seed_reviews(conn) -> None:
    conn.execute(
        """
        INSERT INTO value_trap_reviews
            (asset_id, asset_name, status, trigger_threshold_pct, unrealized_return_pct,
             opened_at, thesis_restated, falsification_check, would_buy_today, ruling,
             adversarial_ack, next_review_date, last_reviewed_at, last_ruling,
             next_trigger_threshold_pct)
        VALUES
            ('CN_FUND_110020', 'Fund 110020', 'ruled', -25, -31.2345, '2026-07-01 09:00:00',
             'thesis', 'falsification', 'no', 'hold_with_thesis', FALSE, '2026-09-01',
             '2026-07-02 10:00:00', 'hold_with_thesis', -35),
            ('CN_FUND_900001', 'Fund 900001', 'open', -25, -27.5, '2026-11-01 08:00:00',
             NULL, NULL, NULL, NULL, FALSE, NULL, NULL, NULL, NULL)
        """
    )


def _old_values(conn) -> list[tuple]:
    return conn.execute(f"SELECT {_OLD_COLUMNS} FROM value_trap_reviews ORDER BY id").fetchall()


def _columns(conn, table: str) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ?", [table]
    ).fetchall()}


def test_v209_is_additive_on_a_pre_v209_table_with_rows(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "pre_v209.duckdb"))
    try:
        for stmt in PRE_V209_REVIEWS.split(";"):
            if stmt.strip():
                conn.execute(stmt)
        _seed_reviews(conn)
        before = _old_values(conn)

        for _ in range(2):  # second pass = idempotency
            assert all(conn._run_migration("V209 test", s) for s in _v209_statements())
            assert _old_values(conn) == before
            assert conn.execute(
                "SELECT COUNT(*) FROM value_trap_reviews "
                "WHERE resolved_at IS NOT NULL OR resolved_return_pct IS NOT NULL"
            ).fetchone()[0] == 0
        assert {"resolved_at", "resolved_return_pct"} <= _columns(conn, "value_trap_reviews")
        assert _columns(conn, "value_trap_scans") == {
            "id", "started_at", "finished_at", "trigger", "evaluated", "opened",
            "refreshed", "resolved", "deferred_stale", "error",
        }
        assert conn.execute("SELECT COUNT(*) FROM value_trap_scans").fetchone()[0] == 0
    finally:
        conn.close()


@pytest.fixture
def boot(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "v209.duckdb"))
    bootstrap_database(conn)
    yield conn
    conn.close()


def test_fresh_bootstrap_records_v209(boot):
    assert boot.execute("SELECT 1 FROM schema_version WHERE version = 209").fetchone()
    assert {"resolved_at", "resolved_return_pct"} <= _columns(boot, "value_trap_reviews")


def test_rerunning_v209_on_a_populated_db_changes_nothing(boot):
    _seed_reviews(boot)
    boot.execute(
        "UPDATE value_trap_reviews SET status = 'resolved_sold', resolved_at = ?, "
        "resolved_return_pct = -12.5 WHERE asset_id = 'CN_FUND_900001'",
        [datetime(2026, 11, 10, 7, 0)],
    )
    boot.execute(
        "INSERT INTO value_trap_scans (started_at, finished_at, trigger, evaluated) "
        "VALUES ('2026-11-10 07:00:00', '2026-11-10 07:00:05', 'sync', 4)"
    )
    reviews_before = boot.execute("SELECT * FROM value_trap_reviews ORDER BY id").fetchall()
    scans_before = boot.execute("SELECT * FROM value_trap_scans ORDER BY id").fetchall()

    boot.execute("DELETE FROM schema_version WHERE version = 209")
    boot.run_migrations()

    assert not boot._migration_failures
    assert boot.execute("SELECT 1 FROM schema_version WHERE version = 209").fetchone()
    assert boot.execute("SELECT * FROM value_trap_reviews ORDER BY id").fetchall() == reviews_before
    assert boot.execute("SELECT * FROM value_trap_scans ORDER BY id").fetchall() == scans_before
