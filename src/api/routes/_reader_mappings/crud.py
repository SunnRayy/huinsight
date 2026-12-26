"""List, create and patch endpoints."""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from src.api.dependencies import get_db
from src.api.routes._reader_mappings import facade
from src.api.routes._reader_mappings.schemas import (
    AggregateCheckOut,
    MappingCreateRequest,
    MappingListResponse,
    MappingOut,
    MappingPatchRequest,
)
from src.database.connector import DatabaseConnector

router = APIRouter()


# ---------------------------------------------------------------------------
# 1. GET list
# ---------------------------------------------------------------------------


@router.get("/{reader}/mappings", response_model=MappingListResponse)
async def list_mappings(
    reader: str,
    kind: Optional[str] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
):
    """List all reader_mappings rows (active + archived) for a reader, ordered
    by sort_order then id, plus unmapped-column/label detection against the
    currently uploaded file. Multi-kind readers (schwab) require kind=."""
    f = facade()
    kind = f._resolve_kind(reader, kind)
    try:
        # 'ignored' rows (ADR-023 A4.1, fs_column only) are column-ignore
        # markers, not real asset mappings — map_value='{}' would fail
        # MappingOut validation. They surface only via unmapped_columns
        # (category='ignored') below.
        rows = db.execute(
            f"{f._MAPPING_SELECT} WHERE reader_key = ? AND mapping_kind = ? AND status != 'ignored' "
            "ORDER BY sort_order NULLS LAST, id",
            [reader, kind],
        ).fetchall()
        mappings = [f._row_to_out(r) for r in rows]
        merged = f.load_reader_mappings(db, reader, kind)
        aggregate_checks: list[AggregateCheckOut] = []
        if kind == "ie_column":
            aggregate_checks = f._scan_ie_aggregate_checks(db, merged=merged)
        if kind in f._SHEET_COLUMN_KINDS:
            unmapped = f._scan_reader_unmapped_columns(db, reader, kind, merged=merged)
        elif kind == "id_field_map":
            unmapped = f._scan_id_field_map_unmapped(db, reader, merged=merged)
        else:  # WS-C vocab kinds
            unmapped = f._scan_vocab_unmapped(db, reader, kind, merged=merged)
        return MappingListResponse(
            reader=reader,
            mapping_kind=kind,
            mappings=mappings,
            defaults_only=len(rows) == 0,
            unmapped_columns=unmapped,
            aggregate_checks=aggregate_checks,
        )
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("list_mappings failed")
        return f.api_error_response(e, context="reader_mappings_list")


@router.post("/{reader}/mappings", response_model=MappingOut, status_code=201)
async def create_mapping(reader: str, body: MappingCreateRequest, db: DatabaseConnector = Depends(get_db)):
    f = facade()
    expected_kind = f._resolve_kind(reader, body.kind)
    map_key = body.map_key.strip()
    if not map_key:
        raise HTTPException(status_code=422, detail="map_key must not be empty")

    writable = None
    try:
        writable = f._open_writable(db)
        if expected_kind == "fs_column":
            map_value_json = f._prepare_fs_column_create(writable, reader, expected_kind, map_key, body.value)
        elif expected_kind == "ie_column":
            map_value_json = f._prepare_ie_column_create(writable, reader, expected_kind, map_key, body.value)
        elif expected_kind == "id_field_map":
            map_value_json = f._prepare_id_field_map_create(writable, reader, expected_kind, map_key, body.value)
        else:  # WS-C vocab kinds
            map_key, map_value_json = f._prepare_vocab_create(writable, reader, expected_kind, map_key, body.value)

        # The table's natural UNIQUE key is (reader_key, mapping_kind, map_key)
        # REGARDLESS of status — every code-default map_key already has a DB
        # row from the V75/V77 seed. So "create a mapping for a map_key whose
        # only row is archived" (the plan's archive+create account-closure
        # flow) cannot be a plain INSERT — it would violate the UNIQUE
        # constraint. Reactivate the archived row in place instead (still
        # fully audited).
        existing_row = writable.execute(
            "SELECT id, status, sort_order FROM reader_mappings "
            "WHERE reader_key = ? AND mapping_kind = ? AND map_key = ?",
            [reader, expected_kind, map_key],
        ).fetchone()

        if existing_row is not None:
            # The kind-specific prepare_*_create above already ruled out
            # status == 'active' (map_key in merged), so any row found here
            # must be archived — reactivate it.
            new_id, _old_status, existing_sort_order = existing_row
            old_value_json = writable.execute(
                "SELECT map_value FROM reader_mappings WHERE id = ?", [new_id]
            ).fetchone()[0]
            sort_order = existing_sort_order if existing_sort_order is not None else 0
            writable.execute(
                "UPDATE reader_mappings SET status = 'active', map_value = ?, "
                "sort_order = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                [map_value_json, sort_order, new_id],
            )
            f._write_audit(writable, new_id, "create", old_value_json, map_value_json)
        else:
            next_sort = writable.execute(
                "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM reader_mappings "
                "WHERE reader_key = ? AND mapping_kind = ?",
                [reader, expected_kind],
            ).fetchone()[0]
            writable.execute(
                "INSERT INTO reader_mappings (reader_key, mapping_kind, map_key, map_value, status, sort_order) "
                "VALUES (?, ?, ?, ?, 'active', ?)",
                [reader, expected_kind, map_key, map_value_json, next_sort],
            )
            new_id = writable.execute(
                "SELECT id FROM reader_mappings WHERE reader_key = ? AND mapping_kind = ? AND map_key = ?",
                [reader, expected_kind, map_key],
            ).fetchone()[0]
            f._write_audit(writable, new_id, "create", None, map_value_json)
        f.mark_dirty()
        row = f._fetch_mapping_row(writable, reader, (expected_kind,), new_id)
        return f._row_to_out(row)
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("create_mapping failed")
        return f.api_error_response(e, context="reader_mappings_create")
    finally:
        if writable and writable is not db:
            writable.close()


@router.patch("/{reader}/mappings/{mapping_id}", response_model=MappingOut)
async def patch_mapping(
    reader: str, mapping_id: int, body: MappingPatchRequest, db: DatabaseConnector = Depends(get_db)
):
    f = facade()
    kinds = f._reader_kinds(reader)
    writable = None
    try:
        writable = f._open_writable(db)
        row = f._fetch_mapping_row(writable, reader, kinds, mapping_id)
        f._reject_if_ignored(row)
        row_kind = row[2]
        old_value_json = row[4]
        old_value = json.loads(old_value_json)
        new_value = dict(old_value)
        value = body.value or {}

        if row_kind == "fs_column":
            new_value = f._apply_fs_column_patch(writable, reader, row, old_value, new_value, value)
        elif row_kind == "ie_column":
            new_value = f._apply_ie_column_patch(writable, reader, row, old_value, value)
        elif row_kind == "id_field_map":
            new_value = f._apply_id_field_map_patch(writable, reader, row, old_value, new_value, value)
        else:  # WS-C vocab kinds
            new_value = f._apply_vocab_patch(writable, row_kind, row, old_value, new_value, value)

        if body.sort_order is not None:
            writable.execute(
                "UPDATE reader_mappings SET sort_order = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                [body.sort_order, mapping_id],
            )

        new_value_json = json.dumps(new_value, ensure_ascii=False)
        writable.execute(
            "UPDATE reader_mappings SET map_value = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            [new_value_json, mapping_id],
        )
        f._write_audit(writable, mapping_id, "update", old_value_json, new_value_json)
        f.mark_dirty()
        updated_row = f._fetch_mapping_row(writable, reader, kinds, mapping_id)
        return f._row_to_out(updated_row)
    except HTTPException:
        raise
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        f.logger.exception("patch_mapping failed")
        return f.api_error_response(e, context="reader_mappings_patch")
    finally:
        if writable and writable is not db:
            writable.close()
