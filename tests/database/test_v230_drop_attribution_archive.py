"""V230 drops the V214 attribution archive once the one-time recompute it guarded has run
(BACKLOG P9, fx-effect.md A7). Temp DBs, synthetic rows.
"""
from __future__ import annotations

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

ARCHIVE = "attribution_monthly_archive_v1"
FLAG = "dcy_attribution_recomputed_v1"


def _db(tmp_path) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "v230.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    assert conn._migration_failures == []
    return conn


def _recorded(conn, version: int) -> bool:
    return conn.execute("SELECT 1 FROM schema_version WHERE version = ?", [version]).fetchone() is not None


def _has_archive(conn) -> bool:
    return conn.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?",
                        [ARCHIVE]).fetchone()[0] == 1


def _set_flag(conn) -> None:
    conn.execute("INSERT INTO sync_state (key, value) VALUES (?, '1')", [FLAG])


def test_before_the_recompute_the_archive_stays_and_v230_waits(tmp_path):
    conn = _db(tmp_path)
    assert _recorded(conn, 214)
    assert _has_archive(conn)
    assert not _recorded(conn, 230)


def test_after_the_recompute_the_next_start_drops_it(tmp_path):
    conn = _db(tmp_path)
    conn.execute(f"INSERT INTO {ARCHIVE} (month, asset_id, mv_start, mv_end) VALUES ('2026-05-01', 'SYN_A', 0, 0)")
    live = conn.execute("SELECT COUNT(*) FROM attribution_monthly").fetchone()[0]
    _set_flag(conn)
    conn.run_migrations()
    assert conn._migration_failures == []
    assert _recorded(conn, 230)
    assert not _has_archive(conn)
    assert _recorded(conn, 214)  # the recompute gate reads 214 only; it stays
    assert conn.execute("SELECT COUNT(*) FROM attribution_monthly").fetchone()[0] == live


def test_a_rerun_changes_nothing(tmp_path):
    conn = _db(tmp_path)
    _set_flag(conn)
    conn.run_migrations()
    conn.run_migrations()
    assert conn._migration_failures == []
    assert conn.execute("SELECT COUNT(*) FROM schema_version WHERE version = 230").fetchone()[0] == 1
    assert not _has_archive(conn)
