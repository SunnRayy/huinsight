"""DuckDB compaction via EXPORT DATABASE → IMPORT DATABASE cycle.

DuckDB 1.4.x does not reclaim dead MVCC block space via CHECKPOINT or VACUUM.
The only reclamation path is a full EXPORT → fresh-file IMPORT.

The fresh file uses 16 KiB blocks (ADR-031): with 256 KiB blocks each small table and index costs at least
one whole block, which was most of the file. The block size is stored in the file header, so every later
plain ``duckdb.connect(path)`` keeps it. Only compaction sets it: a new or demo database at 16 KiB can be
under the 1 MB startup guard (src/api/dependencies.py).

See docs/decisions/2026-05-05-duckdb-size-management.md (Option F) for the
rationale and manual procedure this function automates.

Usage:
    python main.py --compact-db
"""
from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

import duckdb

from src.database.backup import create_backup
from src.database.connector import DEFAULT_DB_PATH, resolve_db_path

logger = logging.getLogger(__name__)

COMPACT_BLOCK_SIZE = 16384  # 16 KiB, the smallest DuckDB allows (its default is 262144)
MIN_COMPACTED_BYTES = 16 * 1024  # a DuckDB file with no tables is 12 KiB of headers

# Everything besides the rows that has to survive the round trip, compared as sorted lists.
_CATALOG_QUERIES = {
    "columns": """SELECT schema_name, table_name, column_index, column_name, data_type, is_nullable, column_default
                  FROM duckdb_columns() WHERE NOT internal ORDER BY ALL""",
    "constraints": """SELECT schema_name, table_name, constraint_type, constraint_text
                      FROM duckdb_constraints() ORDER BY ALL""",
    "indexes": """SELECT schema_name, table_name, index_name, is_unique, sql FROM duckdb_indexes() ORDER BY ALL""",
    # start_value is the next value to be handed out, also after nextval()
    "sequences": """SELECT schema_name, sequence_name, start_value, min_value, max_value, increment_by, cycle
                    FROM duckdb_sequences() WHERE NOT temporary ORDER BY ALL""",
    "views": "SELECT schema_name, view_name, sql FROM duckdb_views() WHERE NOT internal ORDER BY ALL",
}


def compact_database(
    db_path: str = DEFAULT_DB_PATH,
    *,
    block_size: int = COMPACT_BLOCK_SIZE,
    skip_local_backup: bool = False,
    memory_limit: str | None = None,
    threads: int | None = None,
) -> dict:
    """Compact the DuckDB database via EXPORT DATABASE → IMPORT into fresh file → atomic swap.

    Steps:
    1. Resolve path (honours UIS_DB_PATH env override).
    2. Record before_bytes.
    3. Take a safety backup (reason='pre-compact'), unless skip_local_backup (the caller has its own).
    4. EXPORT to a sibling temp directory using Parquet + ZSTD.
    5. IMPORT into a fresh .compact.duckdb file with ``block_size`` blocks.
    6. Prove both files hold the same data (verify_equivalent): every table, every row.
    7. Atomic os.replace swap (original untouched until this point).
    8. Record after_bytes.
    9. Clean up export directory.

    Returns:
        dict with keys: before_bytes, after_bytes, rows_verified, tables_verified, block_size,
        backup_path (None when skipped).

    Raises:
        RuntimeError: on any export, import or verification failure — original file is untouched.
    """
    resolved_path = resolve_db_path(db_path)
    if resolved_path == ":memory:":
        raise ValueError("compact_database does not support in-memory databases")

    resolved = Path(resolved_path)
    if not resolved.exists():
        raise FileNotFoundError(f"Database file not found: {resolved}")

    before_bytes = os.path.getsize(str(resolved))
    limits: dict = {}
    if memory_limit is not None:
        limits["memory_limit"] = memory_limit
    if threads is not None:
        limits["threads"] = threads

    # Probe lock BEFORE taking expensive backup — avoids writing a 600+MB backup
    # only to discover the API server holds the write lock.
    try:
        probe = duckdb.connect(str(resolved), read_only=True, config=limits)
        probe.close()
    except Exception as e:
        raise RuntimeError(
            f"Cannot open DB for compaction (is the API server running?): {e}"
        ) from e

    # Safety backup after lock probe succeeds
    backup_path = None
    if not skip_local_backup:
        backup_path = create_backup(db_path=str(resolved), reason="pre-compact")
        logger.info("Pre-compact backup created: %s", backup_path)

    # Sibling export/compact paths — PID-qualified to avoid collisions with
    # concurrent compaction runs.
    pid = os.getpid()
    tmp_export = resolved.parent / f"uis_db_compact_export_{pid}"
    compact_path = resolved.with_suffix(f".compact_{pid}.duckdb")

    try:
        # --- Step 1: Export from read-only connection ---
        shutil.rmtree(tmp_export, ignore_errors=True)
        src_conn = duckdb.connect(str(resolved), read_only=True, config=limits)
        try:
            src_conn.execute(
                f"EXPORT DATABASE '{tmp_export}' (FORMAT PARQUET, COMPRESSION ZSTD)"
            )
        finally:
            src_conn.close()

        # --- Step 2: Import into a fresh file ---
        if compact_path.exists():
            compact_path.unlink()

        dst_conn = duckdb.connect(str(compact_path), config={**limits, "default_block_size": block_size})
        try:
            dst_conn.execute(f"IMPORT DATABASE '{tmp_export}'")
        finally:
            dst_conn.close()

        # --- Step 3: Equivalence proof ---
        compact_bytes = os.path.getsize(str(compact_path))
        if compact_bytes < MIN_COMPACTED_BYTES:
            raise RuntimeError(f"compacted file is only {compact_bytes} bytes")
        tables_verified = verify_equivalent(str(resolved), str(compact_path), config=limits)

        # --- Step 4: Atomic swap ---
        os.replace(str(compact_path), str(resolved))
    except Exception as exc:
        raise RuntimeError(f"Compaction aborted, original untouched: {exc}") from exc
    finally:
        shutil.rmtree(tmp_export, ignore_errors=True)
        for leftover in (compact_path, Path(f"{compact_path}.wal")):  # still there only on the failure path
            leftover.unlink(missing_ok=True)

    # Remove any stale WAL that would replay against the wrong page layout
    wal_path = Path(str(resolved) + ".wal")
    if wal_path.exists():
        logger.warning("Removing stale WAL file after compaction: %s", wal_path)
        wal_path.unlink()

    after_bytes = os.path.getsize(str(resolved))
    logger.info(
        "Compaction complete: %dMB → %dMB (saved %.1fMB)",
        before_bytes // 1_000_000,
        after_bytes // 1_000_000,
        (before_bytes - after_bytes) / 1_000_000,
    )

    return {
        "before_bytes": before_bytes,
        "after_bytes": after_bytes,
        "rows_verified": True,
        "tables_verified": tables_verified,
        "block_size": block_size,
        "backup_path": str(backup_path) if backup_path else None,
    }


def verify_equivalent(original_path: str, compact_path: str, *, config: dict | None = None) -> int:
    """Raise RuntimeError unless both files hold the same schema and the same rows in every table.

    Returns the number of tables compared. Any query error propagates: a table that cannot be read is
    a failed proof, never a zero. Messages name tables, not values.
    """
    original = duckdb.connect(original_path, read_only=True, config=config or {})
    try:
        compacted = duckdb.connect(compact_path, read_only=True, config=config or {})
        try:
            tables = _base_tables(original)
            if tables != _base_tables(compacted):
                raise RuntimeError("table sets differ")
            for part, query in _CATALOG_QUERIES.items():
                if original.execute(query).fetchall() != compacted.execute(query).fetchall():
                    raise RuntimeError(f"{part} differ")
            for table in tables:
                before, after = _table_signature(original, table), _table_signature(compacted, table)
                if before[0] != after[0]:
                    raise RuntimeError(f"Row-count mismatch: {table[1]}: {before[0]} vs {after[0]}")
                if before != after:
                    raise RuntimeError(f"Row-hash mismatch: {table[1]} ({before[0]} rows)")
            for name, query in _headline_queries(original).items():
                if original.execute(query).fetchall() != compacted.execute(query).fetchall():
                    raise RuntimeError(f"{name} differs")
            return len(tables)
        finally:
            compacted.close()
    finally:
        original.close()


def _base_tables(conn) -> list[tuple[str, str]]:
    return conn.execute(
        "SELECT table_schema, table_name FROM information_schema.tables "
        "WHERE table_type = 'BASE TABLE' ORDER BY ALL"
    ).fetchall()


def _quoted(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _table_signature(conn, table: tuple[str, str]) -> tuple:
    """(row count, XOR of row hashes, sum of row hashes): the same for the same rows in any order.

    The sum is there because XOR alone cancels out pairs of identical rows.
    """
    columns = conn.execute(
        "SELECT column_name FROM duckdb_columns() WHERE schema_name = ? AND table_name = ? ORDER BY column_index",
        list(table),
    ).fetchall()
    row_hash = f"hash({', '.join(_quoted(name) for (name,) in columns)})"
    return conn.execute(
        f"SELECT COUNT(*), BIT_XOR(h), SUM(h) FROM "
        f"(SELECT {row_hash} AS h FROM {_quoted(table[0])}.{_quoted(table[1])})"
    ).fetchone()


def _headline_queries(conn) -> dict[str, str]:
    """Two figures checked on their own as well: the migration ledger and the value of active holdings."""
    columns = set(conn.execute(
        "SELECT table_name, column_name FROM duckdb_columns() WHERE schema_name = 'main'").fetchall())
    queries = {}
    if ("schema_version", "version") in columns:
        queries["schema_version"] = "SELECT COUNT(*), MAX(version) FROM main.schema_version"
    if {("holdings", "is_shadow"), ("holdings", "market_value")} <= columns:
        # DECIMAL, because a floating-point sum depends on the row order
        queries["active holdings value"] = (
            "SELECT COUNT(*), SUM(TRY_CAST(market_value AS DECIMAL(38, 6))) FROM main.holdings "
            "WHERE is_shadow = FALSE")
    return queries
