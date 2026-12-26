"""Source upload-history and unified upload/fetch event feed endpoints."""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from src.api.routes._errors import api_error_response
from src.api.routes._settings import facade
from src.api.routes._settings.schemas import (
    SourceEvent,
    SourceEventsResponse,
    UploadHistoryEntry,
    UploadHistoryResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _parse_warnings(val) -> list[str]:
    if val is None:
        return []
    if isinstance(val, list):
        return val
    try:
        import json as _json  # noqa: PLC0415

        return _json.loads(val)
    except Exception:
        return []


def _read_upload_history(reader: Optional[str], limit: int) -> list:
    """Read source_upload_history rows, newest first, on a READ-ONLY connection.

    Rows are (id, reader, filename, file_size_bytes, uploaded_at, is_valid,
    warnings, previous_filename, origin). Returns [] when the table does not
    exist yet; a pre-C5 table without ``origin`` reads as 'upload'. Only the
    writers (upload/fetch) create or migrate the table.
    """
    f = facade()
    with f.connect_read_connection(f._history_db_path()) as conn:
        cols = {
            r[0] for r in conn.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'source_upload_history'"
            ).fetchall()
        }
        if not cols:
            return []
        origin_sql = "origin" if "origin" in cols else "'upload' AS origin"
        where_sql = "WHERE reader = ? " if reader else ""
        params = [reader, limit] if reader else [limit]
        return conn.execute(
            "SELECT id, reader, filename, file_size_bytes, uploaded_at, is_valid, warnings, "
            f"previous_filename, {origin_sql} FROM source_upload_history "
            f"{where_sql}ORDER BY uploaded_at DESC LIMIT ?",
            params,
        ).fetchall()


def _row_to_history_entry(row) -> UploadHistoryEntry:
    return UploadHistoryEntry(
        id=row[0], reader=row[1], filename=row[2],
        file_size_bytes=row[3],
        uploaded_at=row[4].isoformat() if hasattr(row[4], "isoformat") else str(row[4]),
        is_valid=row[5],
        warnings=_parse_warnings(row[6]),
        previous_filename=row[7],
    )


def _row_to_source_event(row) -> SourceEvent:
    """Convert a DB row (id, reader, filename, file_size_bytes, uploaded_at,
    is_valid, warnings, previous_filename, origin) to SourceEvent."""
    occurred_raw = row[4]
    occurred_at = occurred_raw.isoformat() if hasattr(occurred_raw, "isoformat") else str(occurred_raw)
    origin = row[8] if len(row) > 8 and row[8] else "upload"
    return SourceEvent(
        id=row[0],
        reader=row[1],
        origin=origin,
        filename=row[2],
        file_size_bytes=row[3],
        occurred_at=occurred_at,
        is_valid=row[5],
        warnings=_parse_warnings(row[6]),
        previous_filename=row[7],
    )


def _history_unavailable(exc: Exception):
    """A failed history read is an error, never "no updates yet"; a busy database asks for a retry."""
    f = facade()
    logger.warning("Failed to read the source history: %s", exc)
    busy = f.is_transient_conflict(exc)
    response = api_error_response(exc, context="source_history", status_code=503 if busy else 0)
    if busy:
        response.headers["Retry-After"] = "1"
    return response


@router.get("/sources/upload-history/{reader}")
async def get_reader_upload_history(reader: str, limit: int = Query(default=20, ge=1, le=500)) -> UploadHistoryResponse:
    f = facade()
    if reader not in f._KNOWN_SOURCE_READERS:
        raise HTTPException(status_code=404, detail=f"Unknown reader: {reader}")
    try:
        entries = [_row_to_history_entry(r) for r in f._read_upload_history(reader, limit)]
    except Exception as e:
        return _history_unavailable(e)
    return UploadHistoryResponse(reader=reader, entries=entries, total_count=len(entries))


@router.get("/sources/upload-history")
async def get_all_upload_history(limit: int = Query(default=50, ge=1, le=500)) -> UploadHistoryResponse:
    f = facade()
    try:
        entries = [_row_to_history_entry(r) for r in f._read_upload_history(None, limit)]
    except Exception as e:
        return _history_unavailable(e)
    return UploadHistoryResponse(reader=None, entries=entries, total_count=len(entries))


@router.get("/sources/events", response_model=SourceEventsResponse)
async def get_all_source_events(limit: int = Query(default=50, ge=1, le=500)) -> SourceEventsResponse:
    """Return unified upload+fetch event feed across all readers, newest first.

    Supersedes /sources/upload-history (kept for back-compat).
    """
    f = facade()
    try:
        events = [_row_to_source_event(r) for r in f._read_upload_history(None, limit)]
    except Exception as e:
        return _history_unavailable(e)
    return SourceEventsResponse(reader=None, events=events, total_count=len(events))


@router.get("/sources/events/{reader}", response_model=SourceEventsResponse)
async def get_reader_source_events(reader: str, limit: int = Query(default=20, ge=1, le=500)) -> SourceEventsResponse:
    """Return unified upload+fetch event feed for a single reader, newest first.

    400 for unknown readers (matches the upload endpoint contract).
    """
    f = facade()
    if reader not in f._KNOWN_SOURCE_READERS:
        raise HTTPException(status_code=400, detail=f"Unknown reader: {reader}")
    try:
        events = [_row_to_source_event(r) for r in f._read_upload_history(reader, limit)]
    except Exception as e:
        return _history_unavailable(e)
    return SourceEventsResponse(reader=reader, events=events, total_count=len(events))
