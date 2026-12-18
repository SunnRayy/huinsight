"""V208: test-fixture insights are archived, then removed; everything else is untouched.

A fresh database records V208 at bootstrap with nothing to remove, so each test clears
the version row, seeds rows, and runs the migrations again — the same path production
takes on its first start with this version.
"""
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database

FIXTURE_TITLES = ("及时止损是关键", "应更早设置止盈位", "单票仓位不超过15%")


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "v208.duckdb"))
    bootstrap_database(conn)
    assert conn.execute("SELECT 1 FROM schema_version WHERE version = 208").fetchone()
    yield conn
    conn.close()


def _insight(conn, title, *, body=None, status="raw", created="2026-03-19 18:09:27"):
    return conn.execute(
        """INSERT INTO ai_insights (source_report_id, category, title, body, status, recurrence_count, created_at)
           VALUES (7, 'process', ?, ?, ?, 1, CAST(? AS TIMESTAMP)) RETURNING id""",
        [title, body if body is not None else title, status, created],
    ).fetchone()[0]


def _link(conn, insight_id, trade_id):
    conn.execute(
        "INSERT INTO insight_trade_links (insight_id, trade_id, link_type) VALUES (?, ?, 'auto_source')",
        [insight_id, trade_id],
    )


def _rerun_v208(conn):
    # The archive tables already exist (empty) from the fixture's bootstrap: the migration
    # must still archive and remove, which is also what makes it safe to run twice.
    conn.execute("DELETE FROM schema_version WHERE version = 208")
    conn.run_migrations()
    assert not conn._migration_failures
    assert conn.execute("SELECT 1 FROM schema_version WHERE version = 208").fetchone()


def _ids(conn, table="ai_insights"):
    return {r[0] for r in conn.execute(f"SELECT id FROM {table}").fetchall()}


def test_fixture_rows_are_archived_then_removed_and_real_rows_stay(db):
    fixture = [_insight(db, t) for t in FIXTURE_TITLES]
    fixture.append(_insight(db, FIXTURE_TITLES[0], status="deprecated"))
    real = _insight(db, "Synthetic real lesson", body="A body the owner wrote.")
    _link(db, fixture[0], 101)
    _link(db, fixture[1], 102)
    _link(db, real, 103)

    _rerun_v208(db)

    assert _ids(db) == {real}
    assert _ids(db, "ai_insights_removed_v208") == set(fixture)
    assert db.execute("SELECT insight_id, trade_id FROM insight_trade_links").fetchall() == [(real, 103)]
    archived_links = db.execute(
        "SELECT insight_id, trade_id FROM insight_trade_links_removed_v208 ORDER BY trade_id"
    ).fetchall()
    assert archived_links == [(fixture[0], 101), (fixture[1], 102)]
    # No link is left pointing at a missing insight (integrity check insight_trade_links_no_orphans).
    assert db.execute(
        "SELECT COUNT(*) FROM insight_trade_links l LEFT JOIN ai_insights i ON i.id = l.insight_id WHERE i.id IS NULL"
    ).fetchone()[0] == 0


def test_same_title_created_after_the_cutoff_is_the_owners_and_stays(db):
    old = _insight(db, FIXTURE_TITLES[2])
    later = _insight(db, FIXTURE_TITLES[2], body="Written by the owner.", created="2026-11-16 09:00:00")

    _rerun_v208(db)

    assert _ids(db) == {later}
    assert _ids(db, "ai_insights_removed_v208") == {old}


def test_archive_restores_the_rows_exactly(db):
    before = _insight(db, FIXTURE_TITLES[0])
    _link(db, before, 201)
    snapshot = db.execute("SELECT * FROM ai_insights WHERE id = ?", [before]).fetchone()

    _rerun_v208(db)
    assert _ids(db) == set()

    # The reversal documented in the migration file.
    db.execute("INSERT INTO ai_insights BY NAME SELECT * EXCLUDE (removed_at) FROM ai_insights_removed_v208")
    db.execute(
        "INSERT INTO insight_trade_links BY NAME SELECT * EXCLUDE (removed_at) FROM insight_trade_links_removed_v208"
    )
    assert db.execute("SELECT * FROM ai_insights WHERE id = ?", [before]).fetchone() == snapshot
    assert db.execute("SELECT insight_id, trade_id FROM insight_trade_links").fetchall() == [(before, 201)]


def test_database_without_fixture_rows_is_left_alone(db):
    real = _insight(db, "Another synthetic lesson", body="Body.")
    _link(db, real, 301)

    _rerun_v208(db)

    assert _ids(db) == {real}
    assert _ids(db, "ai_insights_removed_v208") == set()
    assert db.execute("SELECT COUNT(*) FROM insight_trade_links").fetchone()[0] == 1


def test_running_the_migrations_again_changes_nothing(db):
    _insight(db, FIXTURE_TITLES[1])
    _rerun_v208(db)
    archived = db.execute("SELECT COUNT(*) FROM ai_insights_removed_v208").fetchone()[0]

    _rerun_v208(db)  # the whole migration a second time, not just the version gate

    assert db.execute("SELECT COUNT(*) FROM ai_insights_removed_v208").fetchone()[0] == archived == 1
    assert _ids(db) == set()
