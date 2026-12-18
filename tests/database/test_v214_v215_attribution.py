"""V214 archives Monthly Attribution before the currency split; V215 adds fx_effect
(Program DCY WS-3c, docs/api-specs/fx-effect.md A7, C7). Temp DBs, synthetic rows.
"""
from __future__ import annotations

from pathlib import Path

from src.database import schema as schema_module
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

ARCHIVE = "attribution_monthly_archive_v1"


def _db(tmp_path, name="attr.duckdb") -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / name))
    initialize_schema(conn)
    conn.run_migrations()
    assert conn._migration_failures == []
    return conn


def _recorded(conn, version: int) -> bool:
    return conn.execute("SELECT 1 FROM schema_version WHERE version = ?", [version]).fetchone() is not None


def _columns(conn, table: str) -> set:
    return {r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ?", [table]).fetchall()}


def _rows(conn, table: str) -> list:
    return conn.execute(f"SELECT month, asset_id, CAST(price_effect AS VARCHAR), CAST(residual AS VARCHAR) "
                        f"FROM {table} ORDER BY month, asset_id").fetchall()


def _pre_dcy(conn) -> None:
    """Turn a current DB back into one from before WS-3c, holding three computed rows."""
    conn.execute(f"ALTER TABLE {ARCHIVE} RENAME TO fresh_db_empty_archive")  # out of the way
    conn.execute("DELETE FROM schema_version WHERE version IN (214, 215)")
    conn.execute("ALTER TABLE attribution_monthly DROP COLUMN fx_effect")
    for month, asset, price, residual in (("2026-05-01", "SYN_A", 120.5, 0.0),
                                          ("2026-06-01", "SYN_A", -40.25, 12.0),
                                          ("2026-06-01", "SYN_B", 7.0, 600.0)):
        conn.execute("INSERT INTO attribution_monthly (month, asset_id, mv_start, mv_end, price_effect, "
                     "residual) VALUES (?, ?, 0, 0, ?, ?)", [month, asset, price, residual])


def test_fresh_db_has_both_versions_and_the_column(tmp_path):
    conn = _db(tmp_path)
    assert _recorded(conn, 214) and _recorded(conn, 215)
    assert "fx_effect" in _columns(conn, "attribution_monthly")
    assert conn.execute(f"SELECT COUNT(*) FROM {ARCHIVE}").fetchone()[0] == 0


def test_v214_copies_every_row_before_v215_adds_the_column(tmp_path):
    conn = _db(tmp_path)
    _pre_dcy(conn)
    before = _rows(conn, "attribution_monthly")
    conn.run_migrations()
    assert _recorded(conn, 214) and _recorded(conn, 215)
    assert _rows(conn, ARCHIVE) == before
    assert "fx_effect" not in _columns(conn, ARCHIVE)  # the archive is the pre-split shape
    assert conn.execute("SELECT COUNT(fx_effect) FROM attribution_monthly").fetchone()[0] == 0
    assert _rows(conn, "attribution_monthly") == before  # V215 rewrites nothing


def test_archive_is_created_once_and_never_overwritten(tmp_path):
    conn = _db(tmp_path)
    _pre_dcy(conn)
    conn.run_migrations()
    archived = _rows(conn, ARCHIVE)
    conn.execute("UPDATE attribution_monthly SET residual = residual + 1")
    conn.execute("DELETE FROM schema_version WHERE version = 214")
    conn.run_migrations()  # V214 runs again: IF NOT EXISTS keeps the first copy
    assert _rows(conn, ARCHIVE) == archived
    assert _rows(conn, "attribution_monthly") != archived


def test_partial_existing_archive_does_not_burn_v214(tmp_path):
    conn = _db(tmp_path)
    _pre_dcy(conn)
    conn.execute(f"CREATE TABLE {ARCHIVE} AS SELECT * FROM attribution_monthly WHERE month = '2026-05-01'")
    conn.run_migrations()
    assert not _recorded(conn, 214)
    assert _recorded(conn, 215)  # additive, independent
    assert conn.execute(f"SELECT COUNT(*) FROM {ARCHIVE}").fetchone()[0] == 1


def test_schema_sql_mirrors_the_column_but_not_the_archive():
    text = (Path(schema_module.__file__).parent / "schema.sql").read_text()
    start = text.index("CREATE TABLE IF NOT EXISTS attribution_monthly (")
    assert "fx_effect DECIMAL(20,2)" in text[start:text.index(");", start)]
    assert f"CREATE TABLE IF NOT EXISTS {ARCHIVE}" not in text
