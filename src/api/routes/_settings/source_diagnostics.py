"""Source validation, directory listing, and source health endpoints."""

from __future__ import annotations

import glob
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Response

from src.api.routes._errors import api_error_response
from src.api.routes._settings import facade
from src.api.routes._settings.schemas import (
    SourceFileEntry,
    SourceFilesResponse,
    SourceHealthEntry,
    SourceHealthResponse,
    SourceTestResult,
    TestSourceRequest,
)
from src.services import source_freshness

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/sources/test/{reader}", response_model=SourceTestResult)
def test_source(reader: str, req: Optional[TestSourceRequest] = Body(default=None)):
    """Test whether a source file exists and is in a valid format.

    Optionally accepts { data_dir } in the request body to test a directory that hasn't
    been saved yet — useful for validating a draft path before saving.
    """
    f = facade()
    if reader not in f._KNOWN_SOURCE_READERS:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown reader '{reader}'. Must be one of: {f._KNOWN_SOURCE_READERS}",
        )

    settings = f.settings_manager.load_settings()

    if req and req.data_dir:
        # Test with the provided data_dir override (draft, not yet saved to YAML)
        validated_dir = f._validate_data_dir(req.data_dir)
        registry = settings.get("source_registry", {})
        patterns = registry.get(reader, {}).get("file_patterns", {})
        file_path = ""
        for pat_glob in patterns.values():
            matches = glob.glob(str(Path(validated_dir) / pat_glob))
            if matches:
                candidate = str(sorted(matches)[-1])
                if not file_path:
                    file_path = candidate
    else:
        _resolved_dir, file_path, _fallback_active, _ = f._resolve_source_file(settings, reader)

    file_found = bool(file_path) and Path(file_path).exists()
    file_size_bytes: Optional[int] = None
    file_modified: Optional[str] = None
    is_valid = False
    warnings: List[str] = []
    file_type: Optional[str] = None

    if not file_found:
        warnings = ["File not found"]
        return SourceTestResult(
            reader=reader,
            file_found=False,
            file_path=file_path or None,
            is_valid=False,
            warnings=warnings,
        )

    stat = Path(file_path).stat()
    file_size_bytes = stat.st_size
    file_modified = datetime.fromtimestamp(stat.st_mtime).isoformat()

    is_valid, warnings, file_type = f._validate_file_at_path(reader, Path(file_path))

    return SourceTestResult(
        reader=reader,
        file_found=True,
        file_path=file_path,
        is_valid=is_valid,
        warnings=warnings,
        file_type=file_type,
        file_size_bytes=file_size_bytes,
        file_modified=file_modified,
    )


@router.post("/sources/test-all", response_model=List[SourceTestResult])
def test_all_sources():
    """Test all 6 known source readers. Returns results for each, regardless of individual failures."""
    f = facade()
    settings = f.settings_manager.load_settings()
    results: List[SourceTestResult] = []
    for reader in f._KNOWN_SOURCE_READERS:
        try:
            _resolved_dir, file_path, _fallback_active, _ = f._resolve_source_file(settings, reader)
            file_found = bool(file_path) and Path(file_path).exists()
            if not file_found:
                results.append(SourceTestResult(
                    reader=reader,
                    file_found=False,
                    file_path=file_path or None,
                    is_valid=False,
                    warnings=["File not found"],
                ))
                continue
            stat = Path(file_path).stat()
            file_size_bytes = stat.st_size
            file_modified = datetime.fromtimestamp(stat.st_mtime).isoformat()
            is_valid, warnings, file_type = f._validate_file_at_path(reader, Path(file_path))
            results.append(SourceTestResult(
                reader=reader,
                file_found=True,
                file_path=file_path,
                is_valid=is_valid,
                warnings=warnings,
                file_type=file_type,
                file_size_bytes=file_size_bytes,
                file_modified=file_modified,
            ))
        except Exception as e:
            logger.exception("Unexpected error testing source %r", reader)
            results.append(SourceTestResult(
                reader=reader,
                file_found=False,
                file_path=None,
                is_valid=False,
                warnings=[f"Unexpected error: {e}"],
            ))
    return results


@router.get("/sources/files/{reader}")
def get_source_files(reader: str) -> SourceFilesResponse:
    """List all matching files in the resolved data directory for a reader."""
    f = facade()
    if reader not in f._KNOWN_SOURCE_READERS:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown reader '{reader}'. Must be one of: {f._KNOWN_SOURCE_READERS}",
        )

    settings = f.settings_manager.load_settings()
    resolved_dir, active_file_path, _, resolved_files = f._resolve_source_file(settings, reader)

    if not resolved_dir:
        return SourceFilesResponse(reader=reader, directory="", files=[], total_count=0)

    allowed_exts = f._READER_ALLOWED_EXTS.get(reader, set())

    # Build set of all active canonical paths (one per matched pattern)
    active_canonicals: set[Path] = set()
    for fp in resolved_files.values():
        if fp:
            try:
                active_canonicals.add(Path(fp).resolve())
            except OSError:
                pass

    raw_entries: list[tuple[float, SourceFileEntry]] = []
    try:
        with os.scandir(resolved_dir) as it:
            for entry in it:
                if not entry.is_file(follow_symlinks=False):
                    continue
                if Path(entry.name).suffix.lower() not in allowed_exts:
                    continue
                try:
                    stat = entry.stat(follow_symlinks=False)
                except OSError:
                    continue

                # Determine is_active via canonical path set
                is_active = False
                if active_canonicals:
                    try:
                        entry_path = Path(entry.path).resolve()
                        is_active = entry_path in active_canonicals
                    except OSError:
                        is_active = False

                raw_entries.append((
                    stat.st_mtime,
                    SourceFileEntry(
                        filename=entry.name,
                        file_path=entry.path,
                        file_size_bytes=stat.st_size,
                        file_modified=datetime.fromtimestamp(stat.st_mtime).isoformat(),
                        is_active=is_active,
                    )
                ))
    except OSError:
        return SourceFilesResponse(reader=reader, directory=resolved_dir, files=[], total_count=0)

    # Sort by raw mtime float descending (avoids DST fold ISO string misordering)
    raw_entries.sort(key=lambda t: t[0], reverse=True)
    entries = [e for _, e in raw_entries]

    return SourceFilesResponse(
        reader=reader,
        directory=resolved_dir,
        files=entries,
        total_count=len(entries),
    )


@router.get("/sources/health", response_model=SourceHealthResponse)
def get_sources_health(response: Response = None, currency: Optional[str] = Query(None)):
    """Return per-reader health metrics combining sync history with A4 freshness status.

    ``net_value_cny`` is the last sync record's stored value: CNY by design (T9.3)."""
    from src.api.dependencies import cny_by_design_context  # noqa: PLC0415

    f = facade()
    health_data = f.settings_manager.get_source_health(f._history_db_path())
    settings_cfg = f.settings_manager.load_settings()
    by_source = health_data.get("by_source_after") or {}
    last_sync_at = health_data.get("last_sync_at")
    db_ok = health_data.get("db_available", False)

    freshness_by_reader: dict[str, source_freshness.SourceFreshness] = {}
    conn = None
    conn_exc: Optional[Exception] = None
    try:
        conn = f.connect_read_connection(f._history_db_path())
    except Exception as exc:
        conn = None
        conn_exc = exc
    try:
        ctx = cny_by_design_context(conn, currency, response)
        if db_ok:
            if conn is None:
                logger.warning("get_sources_health failed to open read connection: %s", conn_exc)
                return api_error_response(conn_exc or RuntimeError("DB unavailable"), context="sources_health")
            try:
                freshness_by_reader = f.source_freshness.get_sources_freshness(conn, settings_cfg)
            except Exception as exc:
                logger.exception("get_sources_health freshness query failed")
                return api_error_response(exc, context="sources_health")
    finally:
        if conn is not None:
            conn.close()

    # Parse last_sync_at to datetime for pending_sync comparison
    last_sync_dt = None
    if last_sync_at:
        try:
            last_sync_dt = datetime.fromisoformat(last_sync_at)
        except Exception:
            last_sync_dt = None

    entries: List[SourceHealthEntry] = []
    all_healthy = True

    for reader in f._KNOWN_SOURCE_READERS:
        _, file_path, _, _ = f._resolve_source_file(settings_cfg, reader)
        file_found = bool(file_path) and Path(file_path).exists()

        file_modified: Optional[str] = None
        file_size_bytes: Optional[int] = None
        file_mtime_dt = None

        if file_found:
            stat = Path(file_path).stat()
            file_mtime_dt = datetime.fromtimestamp(stat.st_mtime)
            file_modified = file_mtime_dt.isoformat()
            file_size_bytes = stat.st_size

        fresh = freshness_by_reader.get(reader)
        file_stale = bool(fresh.file_stale) if fresh is not None else False
        web_managed = bool(fresh.web_managed) if fresh is not None else False

        label = f._READER_LABEL_MAP.get(reader, reader)
        source_entry = by_source.get(label)
        row_count: Optional[int] = None
        net_value_cny: Optional[float] = None
        if isinstance(source_entry, dict):
            raw_count = source_entry.get("count")
            try:
                row_count = int(raw_count) if raw_count is not None else None
            except (ValueError, TypeError):
                row_count = None
            raw_value = source_entry.get("value")
            try:
                net_value_cny = float(raw_value) if raw_value is not None else None
            except (ValueError, TypeError):
                net_value_cny = None

        # Determine status
        if not db_ok:
            status = "unknown"
            all_healthy = False
        elif web_managed:
            status = "ok"  # there is no file to find, sync or go stale
        elif not file_found:
            status = "missing"
            all_healthy = False
        elif last_sync_at is None:
            status = "never_synced"
            all_healthy = False
        elif last_sync_dt is not None and file_mtime_dt is not None:
            # Both are naive local datetimes — compare directly
            if file_mtime_dt > last_sync_dt:
                status = "pending_sync"
            elif file_stale:
                status = "stale"
                all_healthy = False
            else:
                status = "ok"
        elif file_stale:
            status = "stale"
            all_healthy = False
        else:
            status = "ok"

        entries.append(SourceHealthEntry(
            reader=reader,
            last_sync_at=last_sync_at,
            row_count=row_count,
            net_value_cny=net_value_cny,
            file_path=file_path,
            file_modified=file_modified,
            file_size_bytes=file_size_bytes,
            file_stale=file_stale,
            web_managed=web_managed,
            status=status,
        ))

    return SourceHealthResponse(
        sources=entries,
        last_sync_at=last_sync_at,
        all_healthy=all_healthy,
        **ctx.envelope(),
    )
