"""Ignore-column and unignore endpoints (ADR-023 A4.1), fs_column only."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.api.dependencies import get_db
from src.api.routes._reader_mappings import facade
from src.api.routes._reader_mappings.schemas import IgnoreColumnRequest, UnignoreResponse, UnmappedColumnOut
from src.database.connector import DatabaseConnector

router = APIRouter()


def _require_fs_column(reader: str) -> str:
    """ignore-column/unignore are fs_column-only (an 'unmapped Excel column'
    concept that doesn't apply to id_field_map's label scanning or the WS-C
    vocab kinds)."""
    f = facade()
    kinds = f._reader_kinds(reader)
    if "fs_column" not in kinds:
        raise HTTPException(
            status_code=404,
            detail=(
                f"ignore-column/unignore is only supported for fs_column readers, "
                f"not '{reader}' ({sorted(kinds)})."
            ),
        )
    return "fs_column"


@router.post("/{reader}/mappings/ignore-column", response_model=UnmappedColumnOut, status_code=201)
async def ignore_column(reader: str, body: IgnoreColumnRequest, db: DatabaseConnector = Depends(get_db)):
    """Mark a currently-unmapped column as 'ignored' — an owner decision that
    this column is never melted into holdings (structural non-asset column
    the automatic native/computed/liability rules didn't catch, e.g. a stray
    label or a reader-covered informational duplicate). Upserts a
    reader_mappings row with status='ignored', map_value='{}' (reuses the
    same archived-row reactivation pattern as create_mapping — the table's
    UNIQUE(reader_key, mapping_kind, map_key) constraint applies regardless
    of status)."""
    f = facade()
    expected_kind = f._require_fs_column(reader)
    map_key = body.map_key.strip()
    if not map_key:
        raise HTTPException(status_code=422, detail="map_key must not be empty")

    writable = None
    try:
        writable = f._open_writable(db)
        merged = f.load_reader_mappings(writable, reader, expected_kind)
        if map_key in merged:
            raise HTTPException(
                status_code=422,
                detail=f"map_key '{map_key}' already has an active mapping for reader '{reader}' — archive it first.",
            )

        existing_row = writable.execute(
            "SELECT id, sort_order FROM reader_mappings "
            "WHERE reader_key = ? AND mapping_kind = ? AND map_key = ?",
            [reader, expected_kind, map_key],
        ).fetchone()

        if existing_row is not None:
            mapping_id, existing_sort_order = existing_row
            old_value_json = writable.execute(
                "SELECT map_value FROM reader_mappings WHERE id = ?", [mapping_id]
            ).fetchone()[0]
            writable.execute(
                "UPDATE reader_mappings SET status = 'ignored', map_value = '{}', "
                "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                [mapping_id],
            )
            f._write_audit(writable, mapping_id, "ignore", old_value_json, "{}")
        else:
            next_sort = writable.execute(
                "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM reader_mappings "
                "WHERE reader_key = ? AND mapping_kind = ?",
                [reader, expected_kind],
            ).fetchone()[0]
            writable.execute(
                "INSERT INTO reader_mappings (reader_key, mapping_kind, map_key, map_value, status, sort_order) "
                "VALUES (?, ?, ?, '{}', 'ignored', ?)",
                [reader, expected_kind, map_key, next_sort],
            )
            mapping_id = writable.execute(
                "SELECT id FROM reader_mappings WHERE reader_key = ? AND mapping_kind = ? AND map_key = ?",
                [reader, expected_kind, map_key],
            ).fetchone()[0]
            f._write_audit(writable, mapping_id, "ignore", None, "{}")
        f.mark_dirty()
        return UnmappedColumnOut(column=map_key, ignored_native=False, category="ignored", mapping_id=mapping_id)
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("ignore_column failed")
        return f.api_error_response(e, context="reader_mappings_ignore_column")
    finally:
        if writable and writable is not db:
            writable.close()


@router.post("/{reader}/mappings/{mapping_id}/unignore", response_model=UnignoreResponse)
async def unignore_column(reader: str, mapping_id: int, db: DatabaseConnector = Depends(get_db)):
    """Delete an 'ignored' row outright — the owner changed their mind and
    this column should go back to being scanned normally (it will reappear in
    unmapped_columns, likely as 'candidate', on the next scan).

    Deliberately NOT folded into POST .../restore: restore flips status back
    to 'active', but an ignored row's map_value is '{}' (no asset_id/
    asset_name/currency) — reactivating it as 'active' would produce an
    invalid mapping. A plain delete is the clean un-ignore (see
    docs/api-specs/reader-mappings.md 'ignore-column'/'unignore' section)."""
    f = facade()
    expected_kind = f._require_fs_column(reader)
    writable = None
    try:
        writable = f._open_writable(db)
        row = f._fetch_mapping_row(writable, reader, (expected_kind,), mapping_id)
        map_key, status = row[3], row[5]
        if status != "ignored":
            raise HTTPException(
                status_code=422,
                detail=f"mapping {mapping_id} is not an ignored column (status='{status}').",
            )
        writable.execute("DELETE FROM reader_mappings WHERE id = ?", [mapping_id])
        f._write_audit(writable, mapping_id, "unignore", "{}", None)
        f.mark_dirty()
        return UnignoreResponse(unignored=mapping_id, map_key=map_key)
    except HTTPException:
        raise
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        f.logger.exception("unignore_column failed")
        return f.api_error_response(e, context="reader_mappings_unignore")
    finally:
        if writable and writable is not db:
            writable.close()
