"""Source registry configuration, unmapped-count badges, and freshness endpoints."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException

from src.api.dependencies import get_db
from src.api.routes._errors import api_error_response
from src.api.routes._settings import facade
from src.api.routes._settings.schemas import (
    SourceConfigOut,
    SourceRegistryResponse,
    SourceRegistryUpdateRequest,
)
from src.database.connector import DatabaseConnector

logger = logging.getLogger(__name__)
router = APIRouter()


def _compute_fs_unmapped_count(settings: dict, db: DatabaseConnector | None) -> Optional[int]:
    """ADR-023 / WS-A A3 — cheap unmapped-column count for the financial_summary
    source row's amber chip on the Data Sources page.

    Reuses the same column-scan heuristic as the mappings preview endpoint
    (src.services.reader_mappings.scan_unmapped_columns) against the reader's
    currently resolved uploaded file. Only columns the scan classifies as
    `category='candidate'` are counted — `native`/`computed`/`liability`/
    `ignored` columns are "not melted by design" (ADR-023 A4.1) and would
    otherwise inflate the chip with totals, ratios, liability rows, and
    reader-covered informational duplicates. Returns None whenever the count
    cannot be cheaply computed (no db handle, file missing/unreadable, any
    parse error) — this must NEVER raise or block the main sources list.
    """
    if db is None:
        return None
    f = facade()
    try:
        import pandas as pd  # noqa: PLC0415 — lazy: only this one FS check needs it
        from src.services.reader_mappings import (
            get_ignored_map_keys,
            load_reader_mappings,
            scan_unmapped_columns,
        )

        _resolved_dir, file_path, _fallback, _resolved_files = f._resolve_source_file(
            settings, "financial_summary"
        )
        if not file_path or not Path(file_path).exists():
            return None
        sheet_df = pd.read_excel(file_path, sheet_name="资产负债", header=3, engine="openpyxl")
        merged = load_reader_mappings(db, "financial_summary", "fs_column")
        ignored_keys = get_ignored_map_keys(db, "financial_summary", "fs_column")
        scanned = scan_unmapped_columns(list(sheet_df.columns), merged, ignored_keys=ignored_keys)
        # Only 'candidate' columns are genuinely actionable — native/computed/
        # liability/ignored are "not melted by design" (ADR-023 A4.1).
        return sum(1 for c in scanned if c["category"] == "candidate")
    except Exception as e:
        logger.debug("FS unmapped-column scan failed (non-blocking): %s", e)
        return None


def _compute_id_field_map_unmapped_count(
    settings: dict, db: DatabaseConnector | None, reader_key: str
) -> Optional[int]:
    """ADR-023 WS-B — cheap unmapped-label count for the gold/insurance/rsu
    source rows' amber chip on the Data Sources page.

    Generalizes _compute_fs_unmapped_count's fail-safe-to-None contract to
    the id_field_map kind: scans the reader's currently uploaded file for
    id-source label values (src.api.routes.reader_mappings._extract_field_labels)
    and counts labels not present in the merged (defaults + DB overrides)
    id_field_map. Returns None whenever the count cannot be cheaply computed
    (no db handle, file missing/unreadable, any parse error) — this must
    NEVER raise or block the main sources list.
    """
    if db is None:
        return None
    f = facade()
    try:
        from src.api.routes.reader_mappings import _extract_field_labels, _load_reader_cfg
        from src.services.reader_mappings import load_reader_mappings, scan_unmapped_id_field_map_labels

        _resolved_dir, file_path, _fallback, _resolved_files = f._resolve_source_file(settings, reader_key)
        if not file_path or not Path(file_path).exists():
            return None
        reader_cfg = _load_reader_cfg(reader_key)
        field_labels = _extract_field_labels(reader_cfg, file_path)
        merged = load_reader_mappings(db, reader_key, "id_field_map")
        scanned = scan_unmapped_id_field_map_labels(field_labels, merged)
        return sum(1 for item in scanned if not item["mapped"])
    except Exception as e:
        logger.debug("%s unmapped-label scan failed (non-blocking): %s", reader_key, e)
        return None


def _compute_vocab_unmapped_count(
    settings: dict, db: DatabaseConnector | None, reader_key: str, kind: str
) -> Optional[int]:
    """ADR-023 WS-C — cheap unmapped-value count for the schwab/cn_fund
    source rows' amber chip. Counts ONLY action_map/type_map candidates (an
    unmapped raw action / 操作类型 label melts to 'other' — a genuine gap);
    known_etf/symbol_norm gaps are deliberately not chip-counted (an
    unmapped symbol is the normal case — the A4.1 cries-wolf lesson).
    Fail-safe None on any failure — never blocks the sources list.
    """
    if db is None:
        return None
    try:
        from src.api.routes.reader_mappings import _vocab_file_values
        from src.services.reader_mappings import load_reader_mappings, scan_unmapped_vocab_values

        values = _vocab_file_values(reader_key, kind)
        if values is None:
            return None
        merged = load_reader_mappings(db, reader_key, kind)
        scanned = scan_unmapped_vocab_values(values, merged, kind)
        return sum(1 for item in scanned if not item["mapped"])
    except Exception as e:
        logger.debug("%s/%s vocab unmapped scan failed (non-blocking): %s", reader_key, kind, e)
        return None


def _compute_unmapped_count(settings: dict, db: DatabaseConnector | None, reader_key: str) -> Optional[int]:
    """Dispatch to the right unmapped-count scan for a mapping-managed reader
    (fs_column: financial_summary; id_field_map: gold/insurance/rsu; WS-C
    vocab: schwab action_map, cn_fund type_map), else None. ibkr shares
    schwab's vocabularies (co-authority) and deliberately has no chip."""
    f = facade()
    if reader_key == "financial_summary":
        return f._compute_fs_unmapped_count(settings, db)
    if reader_key in f._ID_FIELD_MAP_READER_YAML:
        return f._compute_id_field_map_unmapped_count(settings, db, reader_key)
    if reader_key == "schwab":
        return f._compute_vocab_unmapped_count(settings, db, "schwab", "action_map")
    if reader_key == "cn_fund":
        return f._compute_vocab_unmapped_count(settings, db, "cn_fund", "type_map")
    return None


def _build_source_registry_response(
    settings: dict, db: DatabaseConnector | None = None
) -> SourceRegistryResponse:
    """Build SourceRegistryResponse from settings dict with enriched file & freshness status."""
    f = facade()
    registry = settings.get("source_registry", {})
    fallback_dir = settings.get("finance_dir")
    sources: list[SourceConfigOut] = []

    from src.fetchers.registry import can_fetch as _can_fetch  # noqa: PLC0415

    last_updates = f._get_last_updates_all()  # one query for all readers (not per-reader)
    freshness_by_reader = f.source_freshness.get_sources_freshness(db, settings)

    for key in f._KNOWN_SOURCE_READERS:
        cfg = registry.get(key, {})
        resolved_dir, file_path, fallback_active, resolved_files = f._resolve_source_file(settings, key)

        file_found = False
        file_size_bytes = None
        file_modified = None
        if file_path and Path(file_path).exists():
            file_found = True
            stat = Path(file_path).stat()
            file_size_bytes = stat.st_size
            file_modified = datetime.fromtimestamp(stat.st_mtime).isoformat()

        # C5: derive label, format, authority, can_fetch, last_update
        label, fmt, source_system = f._get_reader_meta(key)
        authority, authority_note = f._get_authority(source_system)
        can_fetch_flag = _can_fetch(key)
        last_update = last_updates.get(key)
        unmapped_count = f._compute_unmapped_count(settings, db, key)
        fresh = freshness_by_reader[key]

        sources.append(
            SourceConfigOut(
                key=key,
                enabled=cfg.get("enabled", True),
                reader=cfg.get("reader", ""),
                data_dir=cfg.get("data_dir") or None,
                file_patterns=cfg.get("file_patterns", {}),
                asset_prefixes=cfg.get("asset_prefixes", []),
                resolved_dir=resolved_dir or None,
                fallback_active=fallback_active,
                file_found=file_found,
                file_path=file_path or None,
                file_size_bytes=file_size_bytes,
                file_modified=file_modified,
                resolved_files=resolved_files,
                # C5 additions:
                label=label,
                authority=authority,
                authority_note=authority_note,
                format=fmt,
                can_fetch=can_fetch_flag,
                last_update=last_update,
                unmapped_count=unmapped_count,
                data_through=fresh.data_through,
                age_days=fresh.age_days,
                threshold_days=fresh.threshold_days,
                default_threshold_days=fresh.default_threshold_days,
                custom_threshold_days=fresh.custom_threshold_days,
                freshness_exempt=fresh.freshness_exempt,
                stale_status=fresh.stale_status,
                file_stale=fresh.file_stale,
                web_managed=fresh.web_managed,
            )
        )

    return SourceRegistryResponse(sources=sources, fallback_dir=fallback_dir)


@router.get("/sources", response_model=SourceRegistryResponse)
def get_sources(db: DatabaseConnector = Depends(get_db)):
    """Return source_registry with enriched file status and per-source freshness (A4)."""
    f = facade()
    settings = f.settings_manager.load_settings()
    try:
        return f._build_source_registry_response(settings, db=db)
    except Exception as exc:
        logger.exception("get_sources failed")
        return api_error_response(exc, context="settings_sources")


@router.put("/sources", response_model=SourceRegistryResponse)
def update_sources(req: SourceRegistryUpdateRequest, db: DatabaseConnector = Depends(get_db)):
    """Update source configs (data_dir, enabled, file_patterns). Only existing sources are modified."""
    f = facade()
    updates: dict = {}
    settings = f.settings_manager.load_settings()
    for s in req.sources:
        if s.key not in f._KNOWN_SOURCE_READERS:
            raise HTTPException(status_code=404, detail=f"Unknown reader: {s.key}")
        fields: dict = {}
        if s.enabled is not None:
            fields["enabled"] = s.enabled
        # Handle data_dir: empty string means clear to null
        if s.data_dir is not None:
            if s.data_dir == "":
                fields["data_dir"] = None
            else:
                fields["data_dir"] = f._validate_data_dir(s.data_dir)
        if s.file_patterns is not None:
            existing_patterns = settings.get("source_registry", {}).get(s.key, {}).get("file_patterns", {})
            merged_patterns = {**existing_patterns, **s.file_patterns}
            errs = f._validate_file_patterns(merged_patterns)
            if errs:
                raise HTTPException(status_code=422, detail=errs)
            fields["file_patterns"] = merged_patterns
        if fields:
            updates[s.key] = fields

    try:
        f.settings_manager.save_source_registry(updates)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error saving source registry")
        raise HTTPException(status_code=500, detail=f"Could not save source registry: {e}")

    settings = f.settings_manager.load_settings()
    f.mark_dirty()
    active_db = db if hasattr(db, "execute") else None
    try:
        return f._build_source_registry_response(settings, db=active_db)
    except Exception as exc:
        logger.exception("update_sources response build failed")
        return api_error_response(exc, context="settings_sources")


@router.put("/sources/{reader}/freshness")
async def update_source_freshness(
    reader: str,
    body: dict = Body(...),
    db: DatabaseConnector = Depends(get_db),
):
    """Persist per-source staleness threshold and exempt flag (A4, V233)."""
    f = facade()
    if reader not in f._KNOWN_SOURCE_READERS:
        raise HTTPException(status_code=404, detail=f"Unknown reader: {reader}")
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="Body must be a JSON object")

    raw_days = body.get("threshold_days")
    raw_exempt = body.get("exempt", False)
    sf = f.source_freshness
    try:
        sf.validate_freshness_input(reader, raw_days, raw_exempt)
    except sf.UnknownReaderError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except sf.InvalidFreshnessError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    settings = f.settings_manager.load_settings()

    def _save(writable: DatabaseConnector):
        return sf.save_source_freshness(
            writable,
            reader,
            threshold_days=raw_days,
            exempt=raw_exempt,
            settings=settings,
        ).to_dict()

    try:
        return await f.write_in_thread(
            db,
            _save,
            refused=(sf.UnknownReaderError, sf.InvalidFreshnessError),
        )
    except sf.UnknownReaderError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except sf.InvalidFreshnessError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("update_source_freshness failed for %r", reader)
        return api_error_response(exc, context="source_freshness")
