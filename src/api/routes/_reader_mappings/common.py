"""Kind resolution, row access, reference counts and the audit write shared by every endpoint."""

from __future__ import annotations

import json
from typing import Optional

from fastapi import HTTPException

from src.api.routes._reader_mappings import facade
from src.api.routes._reader_mappings.schemas import MappingOut
from src.database.connector import DatabaseConnector


def _open_writable(db: DatabaseConnector) -> DatabaseConnector:
    """Return a writable DB connection, closing the read-only one if needed."""
    f = facade()
    if getattr(db, "read_only", False):
        db_path = db.db_path
        db.close()
        return f.DatabaseConnector(db_path, read_only=False)
    return db


def _reader_kinds(reader: str) -> "tuple[str, ...]":
    """Return the managed mapping_kinds for a reader, else raise 404."""
    f = facade()
    if reader not in f._MANAGED_READERS:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Reader '{reader}' is not yet mapping-managed. "
                f"Currently supported: {sorted(f._MANAGED_READERS)}."
            ),
        )
    return f._MANAGED_READERS[reader]


def _resolve_kind(reader: str, kind: Optional[str]) -> str:
    """Resolve the effective mapping_kind for a (reader, requested-kind) pair.

    - unmanaged reader -> 404 (via _reader_kinds)
    - kind omitted: single-kind readers default to their one kind; multi-kind
      readers use _READER_DEFAULT_KIND if they declare one (financial_summary
      -> fs_column, a backward-compat guarantee for callers written before
      ie_column existed), else -> 422 and the caller must disambiguate
    - kind supplied but not one of the reader's kinds -> 422
    """
    f = facade()
    kinds = f._reader_kinds(reader)
    if kind is None or kind == "":
        if len(kinds) == 1:
            return kinds[0]
        default_kind = f._READER_DEFAULT_KIND.get(reader)
        if default_kind is not None:
            return default_kind
        raise HTTPException(
            status_code=422,
            detail=(
                f"reader '{reader}' manages multiple mapping kinds — pass kind= "
                f"(one of {sorted(kinds)})"
            ),
        )
    if kind not in kinds:
        raise HTTPException(
            status_code=422,
            detail=f"kind must be one of {sorted(kinds)} for reader '{reader}', got '{kind}'",
        )
    return kind


def _row_to_out(row: tuple) -> MappingOut:
    """row = (id, reader_key, mapping_kind, map_key, map_value, status, sort_order, updated_at)."""
    return MappingOut(
        id=row[0],
        reader_key=row[1],
        mapping_kind=row[2],
        map_key=row[3],
        map_value=json.loads(row[4]),
        status=row[5],
        sort_order=row[6],
        updated_at=str(row[7]) if row[7] is not None else None,
    )


def _fetch_mapping_row(db: DatabaseConnector, reader: str, kinds: "tuple[str, ...]", mapping_id: int) -> tuple:
    """Fetch a mapping row by id, constrained to the reader and its managed
    kinds (multi-kind readers pass all their kinds — the row's own
    mapping_kind, row[2], tells the caller which one it is)."""
    f = facade()
    placeholders = ", ".join("?" for _ in kinds)
    row = db.execute(
        f"{f._MAPPING_SELECT} WHERE id = ? AND reader_key = ? AND mapping_kind IN ({placeholders})",
        [mapping_id, reader, *kinds],
    ).fetchone()
    if not row:
        raise LookupError(f"mapping {mapping_id} not found for reader '{reader}'")
    return row


def _reject_if_ignored(row: tuple) -> None:
    """Guard for the generic patch/archive/restore/delete endpoints: an
    'ignored' row (map_value='{}', no asset_id/asset_name/currency) isn't a
    real asset mapping — building a MappingOut from it would raise a Pydantic
    validation error. Ignored rows are managed only via ignore-column/unignore
    (fs_column only — id_field_map never creates 'ignored' rows).
    """
    status = row[5]
    if status == "ignored":
        raise HTTPException(
            status_code=409,
            detail="This is a column-ignore marker, not an asset mapping — use POST .../unignore instead.",
        )


def _asset_row_counts(db: DatabaseConnector, asset_id: str) -> "tuple[int, int]":
    holdings_count = db.execute(
        "SELECT COUNT(*) FROM holdings WHERE asset_id = ?", [asset_id]
    ).fetchone()[0]
    tx_count = db.execute(
        "SELECT COUNT(*) FROM transactions WHERE asset_id = ?", [asset_id]
    ).fetchone()[0]
    return holdings_count, tx_count


def _write_audit(
    db: DatabaseConnector, mapping_id: int, action: str, old_value: Optional[str], new_value: Optional[str]
) -> None:
    db.execute(
        "INSERT INTO reader_mapping_audit (mapping_id, action, old_value, new_value) VALUES (?, ?, ?, ?)",
        [mapping_id, action, old_value, new_value],
    )
