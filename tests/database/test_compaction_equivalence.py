"""16 KiB compaction (ADR-031): every table and row is compared, and any doubt leaves the original as it was."""
from __future__ import annotations

import hashlib
from pathlib import Path

import duckdb
import pytest

from src.database import compaction
from src.database.compaction import COMPACT_BLOCK_SIZE, compact_database, verify_equivalent


def _build(path: Path, *, extra_sql: tuple[str, ...] = ()) -> Path:
    """A small DB with the awkward parts: every type family, NULLs, duplicates, keys, indexes, a sequence."""
    conn = duckdb.connect(str(path))
    for sql in (
        "CREATE TYPE mood AS ENUM ('calm', 'nervous')",
        "CREATE SEQUENCE row_seq START 5",
        "CREATE TABLE schema_version (version INTEGER PRIMARY KEY, note VARCHAR DEFAULT 'none')",
        "INSERT INTO schema_version SELECT i, 'v' || i FROM range(1, 100) t(i)",
        "CREATE TABLE holdings (id INTEGER PRIMARY KEY, asset_id VARCHAR NOT NULL, market_value DOUBLE, "
        "is_shadow BOOLEAN DEFAULT FALSE)",
        "INSERT INTO holdings SELECT i, 'A' || i, i * 0.1, i % 3 = 0 FROM range(3000) t(i)",
        "CREATE INDEX idx_shadow ON holdings(is_shadow)",
        "CREATE TABLE lots (id INTEGER DEFAULT nextval('row_seq'), holding_id INTEGER REFERENCES holdings(id), "
        "qty DECIMAL(18, 8) CHECK (qty >= 0))",
        "INSERT INTO lots (holding_id, qty) VALUES (1, 1.5), (2, 0.00000001)",
        'CREATE TABLE "odd ""name" ("select" VARCHAR, "a b" JSON, d DATE, ts TIMESTAMP, tz TIMESTAMPTZ, m mood, '
        "l INTEGER[], s STRUCT(x INTEGER, y VARCHAR), b BLOB, u UUID)",
        """INSERT INTO "odd ""name" VALUES
           ('数据', '{"k": [1, null]}', '2026-12-25', '2026-12-25 01:02:03.123456', '2026-12-25 01:02:03+08',
            'nervous', [1, NULL, 3], {'x': 1, 'y': NULL}, '\\x00\\xFF', '00000000-0000-0000-0000-000000000001'),
           (NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL),
           (NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL)""",
        "CREATE TABLE long_text AS SELECT i, repeat(md5(i::VARCHAR), 9000) AS body FROM range(3) t(i)",  # 288 KB
        "CREATE TABLE empty_table (id INTEGER)",
        "CREATE VIEW active AS SELECT * FROM holdings WHERE NOT is_shadow",
        *extra_sql,
    ):
        conn.execute(sql)
    conn.close()
    return path


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _leftovers(path: Path) -> list[str]:
    return sorted(p.name for p in path.parent.iterdir() if p.name != path.name)


def test_16k_compaction_is_smaller_and_equivalent_in_every_table(tmp_path):
    db = _build(tmp_path / "db.duckdb", extra_sql=tuple(
        f"CREATE TABLE small_{i} AS SELECT {i} AS id, 'x' AS v" for i in range(20)))
    original = tmp_path / "original.duckdb"
    original.write_bytes(db.read_bytes())

    result = compact_database(str(db), skip_local_backup=True, memory_limit="512MB", threads=1)

    assert result["block_size"] == COMPACT_BLOCK_SIZE == 16384
    assert result["after_bytes"] < result["before_bytes"] / 4
    assert result["tables_verified"] == 26 and result["rows_verified"] is True
    assert result["backup_path"] is None and _leftovers(db) == ["original.duckdb"]
    assert verify_equivalent(str(original), str(db)) == 26

    conn = duckdb.connect(str(db))  # no config: the block size is in the file
    assert conn.execute("SELECT block_size FROM pragma_database_size()").fetchone()[0] == 16384
    assert conn.execute("SELECT nextval('row_seq')").fetchone()[0] == 7  # 5 and 6 were used
    assert conn.execute("SELECT min(length(body)) FROM long_text").fetchone()[0] == 288000
    with pytest.raises(duckdb.ConstraintException):
        conn.execute("INSERT INTO holdings VALUES (1, 'dup', 0, FALSE)")
    conn.close()


def test_block_size_can_be_set_back(tmp_path):
    db = _build(tmp_path / "db.duckdb")
    compact_database(str(db), skip_local_backup=True)
    compact_database(str(db), skip_local_backup=True, block_size=262144)
    conn = duckdb.connect(str(db), read_only=True)
    assert conn.execute("SELECT block_size FROM pragma_database_size()").fetchone()[0] == 262144
    conn.close()


def test_default_connections_keep_the_duckdb_default_block_size(tmp_path):
    """Only compaction chooses 16 KiB; a new DB does not (dependencies.py refuses files under 1 MB)."""
    from src.database.connector import DatabaseConnector
    db = DatabaseConnector(str(tmp_path / "new.duckdb"))
    assert db.execute("SELECT block_size FROM pragma_database_size()").fetchone()[0] == 262144
    db.close()


@pytest.mark.parametrize("change, message", [
    ("UPDATE holdings SET market_value = market_value + 0.01 WHERE id = 7", "Row-hash mismatch: holdings"),
    ("INSERT INTO schema_version VALUES (100, 'x')", "Row-count mismatch: schema_version: 99 vs 100"),
    ('UPDATE "odd ""name" SET "select" = \'\' WHERE m IS NULL', "Row-hash mismatch"),
    ("INSERT INTO empty_table VALUES (1)", "Row-count mismatch: empty_table: 0 vs 1"),
    ("CREATE TABLE added (id INTEGER)", "table sets differ"),
    ("ALTER TABLE long_text RENAME body TO text", "columns differ"),
    ("DROP INDEX idx_shadow", "indexes differ"),
    ("DROP VIEW active", "columns differ"),  # a view's columns are in the catalog too
    ("CREATE OR REPLACE VIEW active AS SELECT * FROM holdings WHERE is_shadow", "views differ"),
    ("SELECT nextval('row_seq')", "sequences differ"),
])
def test_any_difference_aborts_and_leaves_the_original_untouched(tmp_path, monkeypatch, change, message):
    db = _build(tmp_path / "db.duckdb")
    before = _digest(db)
    real = compaction.verify_equivalent

    def verify_after_damage(original_path, compact_path, **kwargs):
        conn = duckdb.connect(compact_path)
        conn.execute(change).fetchall()  # nextval() only runs when the result is read
        conn.close()
        return real(original_path, compact_path, **kwargs)

    monkeypatch.setattr(compaction, "verify_equivalent", verify_after_damage)
    with pytest.raises(RuntimeError, match=message) as caught:
        compact_database(str(db), skip_local_backup=True)

    assert "original untouched" in str(caught.value)
    assert _digest(db) == before and _leftovers(db) == []


def test_a_pair_of_equal_rows_changed_together_is_noticed(tmp_path):
    """XOR alone would miss it: equal hashes cancel out before and after."""
    paths = []
    for name, value in (("a", 1), ("b", 2)):
        path = tmp_path / f"{name}.duckdb"
        conn = duckdb.connect(str(path))
        conn.execute("CREATE TABLE t (v INTEGER)")
        conn.execute("INSERT INTO t VALUES (?), (?)", [value, value])
        conn.close()
        paths.append(str(path))
    with pytest.raises(RuntimeError, match="Row-hash mismatch: t"):
        verify_equivalent(*paths)


def test_a_lossy_export_is_refused(tmp_path):
    """Parquet intervals hold milliseconds, so the microsecond is lost; the old row counts let that pass."""
    db = _build(tmp_path / "db.duckdb", extra_sql=(
        "CREATE TABLE waits (v INTERVAL)", "INSERT INTO waits VALUES (INTERVAL 1 MICROSECOND)"))
    before = _digest(db)
    with pytest.raises(RuntimeError, match="Row-hash mismatch: waits"):
        compact_database(str(db), skip_local_backup=True)
    assert _digest(db) == before and _leftovers(db) == []


def test_a_verification_error_is_a_failure_not_a_zero(tmp_path, monkeypatch):
    db = _build(tmp_path / "db.duckdb")
    before = _digest(db)

    def broken(*args):
        raise duckdb.IOException("cannot read table")

    monkeypatch.setattr(compaction, "_table_signature", broken)
    with pytest.raises(RuntimeError, match="original untouched"):
        compact_database(str(db), skip_local_backup=True)
    assert _digest(db) == before and _leftovers(db) == []


def test_messages_never_carry_values(tmp_path):
    a, b = _build(tmp_path / "a.duckdb"), _build(tmp_path / "b.duckdb", extra_sql=(
        "UPDATE holdings SET market_value = 987654.321 WHERE id = 1",))
    with pytest.raises(RuntimeError) as caught:
        verify_equivalent(str(a), str(b))
    assert "987654" not in str(caught.value)


def test_full_application_schema_survives_the_round_trip(tmp_path):
    """All real tables, keys, indexes and sequences, as the migrations create them."""
    from src.database.connector import DatabaseConnector
    from src.database.schema import bootstrap_database
    path = tmp_path / "full.duckdb"
    db = DatabaseConnector(str(path))
    bootstrap_database(db)
    db.execute("INSERT INTO sync_state (key, value) VALUES ('k', 'v')")
    db.close()
    original = tmp_path / "original.duckdb"
    original.write_bytes(path.read_bytes())

    result = compact_database(str(path), skip_local_backup=True)

    assert result["tables_verified"] > 100
    assert verify_equivalent(str(original), str(path)) == result["tables_verified"]
    db = DatabaseConnector(str(path))
    bootstrap_database(db)  # a normal start on the compacted file
    db.close()
