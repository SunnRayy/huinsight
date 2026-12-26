"""Transactional source-file upload and fetcher ingestion endpoints."""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from src.api.routes._errors import api_error_response
from src.api.routes._settings import facade
from src.api.routes._settings.schemas import FetchResult, UploadResult

logger = logging.getLogger(__name__)
router = APIRouter()


def _upload_refused_in_web_mode(reader: str) -> Optional[JSONResponse]:
    """409 while the web ledger is the source: the sync would not read the file (light-web-ledger.md §3.3)."""
    from src.services.light_ledger.authority import READER_SOURCES, web_readers

    f = facade()
    path = f._history_db_path()
    if reader not in READER_SOURCES or not os.path.exists(path):
        return None
    try:
        conn = f.connect_read_connection(path)
        try:
            cutover = web_readers(conn).get(reader)
        finally:
            conn.close()
    except Exception as exc:
        return api_error_response(exc, context="upload_source_file")
    if cutover is None:
        return None
    return JSONResponse(status_code=409, content={"error": {
        "code": "ERR_SOURCE_IN_WEB_MODE",
        "message": "This ledger is kept on the web since its cut-over. Switch it back to the workbook to upload.",
        "reader": reader, "cutover_date": cutover.isoformat()}})


@router.post("/sources/upload/{reader}", response_model=UploadResult)
def upload_source_file(reader: str, file: UploadFile = File(...)):
    """Upload a source data file for a reader. Saves to configured directory, auto-validates."""
    f = facade()
    if reader not in f._KNOWN_SOURCE_READERS:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown reader '{reader}'. Must be one of: {f._KNOWN_SOURCE_READERS}",
        )
    refused = f._upload_refused_in_web_mode(reader)
    if refused is not None:
        return refused

    filename = file.filename or ""
    ext = Path(filename).suffix.lower()
    allowed = f._READER_ALLOWED_EXTS[reader]
    if ext not in allowed:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid file type for '{reader}': got {ext!r}, expected one of {sorted(allowed)}",
        )

    settings = f.settings_manager.load_settings()
    resolved_dir, _, _, _ = f._resolve_source_file(settings, reader)
    if not resolved_dir:
        raise HTTPException(
            status_code=422,
            detail=f"No directory configured for reader '{reader}'. Set data_dir first.",
        )
    dest_dir = Path(resolved_dir)
    if not dest_dir.is_dir():
        if os.environ.get("UIS_GCS_BUCKET") and str(dest_dir).startswith("/tmp/"):
            dest_dir.mkdir(parents=True, exist_ok=True)
        else:
            raise HTTPException(
                status_code=422,
                detail=f"Configured directory does not exist: {resolved_dir}",
            )

    # Derive a safe destination filename from upload filename (strip path components)
    safe_name = Path(filename).name
    if not safe_name:
        raise HTTPException(status_code=422, detail="Could not determine filename from upload")

    bucket = os.getenv("UIS_GCS_BUCKET")

    # Write to a temp file in the DESTINATION directory (same filesystem → atomic rename)
    tmp_path: Optional[str] = None
    try:
        tmp_fd, tmp_path = tempfile.mkstemp(dir=dest_dir, suffix=".upload.tmp")
        total_bytes = 0
        try:
            with os.fdopen(tmp_fd, "wb") as tmp_f:
                while True:
                    chunk = file.file.read(64 * 1024)  # 64 KB chunks, sync read
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > f._UPLOAD_MAX_BYTES:
                        raise HTTPException(status_code=413, detail="File exceeds 50 MB limit")
                    tmp_f.write(chunk)
                tmp_f.flush()
                os.fsync(tmp_f.fileno())
        except HTTPException:
            raise
        except Exception as e:
            logger.exception("Error reading upload for reader %r", reader)
            raise HTTPException(status_code=500, detail="Error reading upload. Check server logs.") from e

        # Refuse a workbook saved without formula results before it replaces the current file:
        # the readers would see blanks and the sync would store ¥0 (2026-11-09).
        if ext in (".xlsx", ".xlsm"):
            from src.sources.workbook_formulas import describe, uncached_formula_cells
            found = uncached_formula_cells(tmp_path)
            if found:
                raise HTTPException(status_code=422, detail=describe(safe_name, found))

        # Atomic publish first (validation is informational — file is always placed)
        dest_path = dest_dir / safe_name
        pre_warnings: List[str] = []

        # Backup existing file before overwrite
        previous_filename: Optional[str] = None
        backup_path: Optional[Path] = None
        if dest_path.exists():
            previous_filename = dest_path.name  # Set here, before backup attempt
            timestamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
            backup_path = dest_dir / f"{dest_path.name}.bak.{timestamp}"
            try:
                f.shutil.copy2(str(dest_path), str(backup_path))
            except OSError as e:
                if bucket:
                    raise HTTPException(status_code=500, detail="Could not create backup for transactional upload") from e
                logger.warning("Failed to backup %s before overwrite: %s", dest_path, e)
                pre_warnings = pre_warnings + [f"Backup failed: {e}"]
                # Non-fatal — upload proceeds; failure surfaced in warnings

        os.replace(tmp_path, dest_path)
        tmp_path = None  # prevent cleanup

        if bucket:
            try:
                f.upload_source_to_gcs(bucket, reader, str(dest_path))
            except Exception as e:
                logger.warning("Failed to upload source file %s for %r to GCS: %s", dest_path, reader, e)
                try:
                    if backup_path and backup_path.exists():
                        os.replace(str(backup_path), str(dest_path))
                    elif dest_path.exists():
                        os.unlink(dest_path)
                except OSError as rollback_error:
                    logger.error("Rollback failed for %s after GCS upload error: %s", dest_path, rollback_error)
                return JSONResponse(
                    status_code=503,
                    content={"error": "GCS upload failed; source not committed"},
                )

        # Validate on final path (correct filename — important for Schwab type detection)
        is_valid, val_warnings, file_type = f._validate_file_at_path(reader, dest_path)
        warnings: List[str] = pre_warnings + list(val_warnings)

        # Check whether filename matches any configured file_pattern (warn if not)
        reader_cfg = settings.get("source_registry", {}).get(reader, {})
        patterns = reader_cfg.get("file_patterns", {})
        if patterns:
            import fnmatch  # noqa: PLC0415
            pattern_list = list(patterns.values()) if isinstance(patterns, dict) else patterns
            if not any(fnmatch.fnmatch(safe_name, p) for p in pattern_list):
                warnings = list(warnings) + [
                    f"Filename '{safe_name}' does not match configured pattern(s) {pattern_list}. "
                    "File may not be found on next sync."
                ]

        # Record upload event in DuckDB with origin='upload' (non-fatal if DB unavailable)
        try:
            import json as _json  # noqa: PLC0415
            with f._duckdb.connect(f._history_db_path()) as conn:
                f._ensure_upload_history_table(conn)
                conn.execute(
                    """INSERT INTO source_upload_history
                       (reader, filename, file_size_bytes, uploaded_at, is_valid, warnings, previous_filename, origin)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    [reader, safe_name, total_bytes, datetime.now(), is_valid,
                     _json.dumps(list(warnings)), previous_filename, "upload"]
                )
        except f._duckdb.IOException as e:
            logger.warning("Failed to record upload history for %r (DB lock contention — concurrent upload?): %s", reader, e)
            # Non-fatal — upload already succeeded
        except Exception as e:
            logger.warning("Failed to record upload history for %r: %s", reader, e)
            # Non-fatal — upload already succeeded

        # C5 retention: prune source files + GCS blobs (non-fatal)
        try:
            f.prune_source_files(reader, str(dest_dir))
        except Exception as e:
            logger.warning("Retention: local prune failed for %r: %s", reader, e)
        if bucket:
            try:
                f.prune_source_blobs(bucket, reader)
            except Exception as e:
                logger.warning("Retention: GCS prune failed for %r: %s", reader, e)

        f.mark_dirty()
        return UploadResult(
            reader=reader,
            file_path=str(dest_path),
            file_size_bytes=total_bytes,
            is_valid=is_valid,
            warnings=warnings,
            file_type=file_type,
        )
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@router.post("/sources/fetch/{reader}", response_model=FetchResult)
def fetch_source(reader: str) -> FetchResult:
    """Trigger a fetch for a reader with a registered fetcher (currently: ibkr).

    Steps (mirrors the upload path's transactional discipline):
    1. Validate: 400 if reader unknown or not can_fetch.
    2. Resolve data_dir (same chain as upload).
    3. Call the reader's fetcher → new file path.
    4. Push to GCS if UIS_GCS_BUCKET set; on GCS failure → rollback (delete new file) + 503.
    5. Record event with origin='fetch' (non-fatal).
    6. Run retention (local + GCS, non-fatal).
    7. mark_dirty().

    Token/query-id are never exposed to the client — server-side only.
    Maps FlexFetchError → HTTP 502.
    """
    import json as _json  # noqa: PLC0415
    from src.fetchers.ibkr_flex import FlexFetchError  # noqa: PLC0415
    from src.fetchers.registry import can_fetch as _can_fetch, fetch as _fetch  # noqa: PLC0415

    f = facade()
    if reader not in f._KNOWN_SOURCE_READERS:
        raise HTTPException(status_code=400, detail=f"Unknown reader: {reader}")
    if not _can_fetch(reader):
        raise HTTPException(
            status_code=400,
            detail=f"Reader '{reader}' has no registered fetcher (can_fetch=false).",
        )

    settings = f.settings_manager.load_settings()
    resolved_dir, _, _, _ = f._resolve_source_file(settings, reader)
    if not resolved_dir:
        raise HTTPException(
            status_code=422,
            detail=f"No directory configured for reader '{reader}'. Set data_dir first.",
        )
    dest_dir = Path(resolved_dir)
    if not dest_dir.is_dir():
        bucket_env = os.environ.get("UIS_GCS_BUCKET")
        if bucket_env and str(dest_dir).startswith("/tmp/"):
            dest_dir.mkdir(parents=True, exist_ok=True)
        else:
            raise HTTPException(
                status_code=422,
                detail=f"Configured directory does not exist: {resolved_dir}",
            )

    bucket = os.getenv("UIS_GCS_BUCKET")
    new_file_path: Optional[Path] = None

    try:
        new_file_path = _fetch(reader, dest_dir)
    except EnvironmentError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except FlexFetchError as e:
        raise HTTPException(status_code=502, detail=f"IBKR Flex fetch failed: {e}") from e
    except Exception as e:
        logger.exception("Unexpected error fetching source for reader %r", reader)
        raise HTTPException(status_code=500, detail=f"Fetch failed: {e}") from e

    file_size_bytes = new_file_path.stat().st_size
    fetched_at = datetime.now().isoformat()

    if bucket:
        try:
            f.upload_source_to_gcs(bucket, reader, str(new_file_path))
        except Exception as e:
            logger.warning("GCS push failed after fetch for %r: %s", reader, e)
            try:
                new_file_path.unlink(missing_ok=True)
            except OSError as rollback_err:
                logger.error("Rollback failed after GCS push error for %r: %s", reader, rollback_err)
            return JSONResponse(
                status_code=503,
                content={"error": "GCS upload failed; fetched file not committed"},
            )

    # Read line count from the new file
    try:
        text = new_file_path.read_text(encoding="utf-8", errors="replace")
        line_count = len(text.splitlines())
    except Exception:
        line_count = 0

    # Record fetch event (non-fatal)
    try:
        with f._duckdb.connect(f._history_db_path()) as conn:
            f._ensure_upload_history_table(conn)
            conn.execute(
                """INSERT INTO source_upload_history
                   (reader, filename, file_size_bytes, uploaded_at, is_valid, warnings, previous_filename, origin)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                [reader, new_file_path.name, file_size_bytes, datetime.now(),
                 True, _json.dumps([]), None, "fetch"]
            )
    except Exception as e:
        logger.warning("Failed to record fetch event for %r: %s", reader, e)

    # Retention (non-fatal)
    pruned: list[str] = []
    try:
        pruned.extend(f.prune_source_files(reader, str(dest_dir)))
    except Exception as e:
        logger.warning("Retention: local prune failed for %r: %s", reader, e)
    if bucket:
        try:
            gcs_deleted = f.prune_source_blobs(bucket, reader)
            pruned.extend(gcs_deleted)
        except Exception as e:
            logger.warning("Retention: GCS prune failed for %r: %s", reader, e)

    f.mark_dirty()

    return FetchResult(
        reader=reader,
        file_path=str(new_file_path),
        file_size_bytes=file_size_bytes,
        line_count=line_count,
        fetched_at=fetched_at,
        pruned=pruned,
    )
