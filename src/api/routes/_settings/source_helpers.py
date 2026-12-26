"""Shared source-metadata, path/pattern validation, and history-DB helpers."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

from fastapi import HTTPException

from src.api.routes._settings import facade
from src.api.routes._settings.schemas import LastUpdateInfo
from src.database.connector import DatabaseConnector

logger = logging.getLogger(__name__)


def _build_source_system_label_map() -> dict[str, str]:
    """Build a reverse map of source_system → display label from the registry.

    Iterates all known reader keys, calls _get_reader_meta for each, and maps
    the returned source_system to its display label.  Used by _get_authority
    to derive the co-authority peer note dynamically instead of a hardcoded string.
    """
    f = facade()
    mapping: dict[str, str] = {}
    for reader_key in f._KNOWN_SOURCE_READERS:
        label, _fmt, source_system = f._get_reader_meta(reader_key)
        mapping.setdefault(source_system, label)
    return mapping


def _get_reader_meta(reader_key: str) -> tuple[str, str, str]:
    """Return (label, format_enum, source_system) for a reader key.

    Reads from the SourceRegistry singleton (backed by config/readers/*.yaml).
    Falls back gracefully if the key is missing.
    """
    f = facade()
    reg = f.get_registry()
    cfg = reg._config_for_key(reader_key)
    if cfg is None:
        return reader_key, "csv", reader_key
    label = cfg.identity.display_name or reader_key
    raw_fmt = cfg.parsing.format if cfg.parsing else "csv"
    fmt = f._FORMAT_MAP.get(raw_fmt, raw_fmt)
    return label, fmt, cfg.identity.source_system


def _get_authority(source_system: str) -> tuple[str, Optional[str]]:
    """Return (authority_enum, authority_note) for a source_system.

    Co-authority: source_system in the co-authority set → 'co-authority'
    Otherwise: 'authoritative'
    'historical-shadow' and 'non-authoritative' are reserved for future use.

    The co-authority note is derived dynamically from the registry: peer labels
    are looked up via _build_source_system_label_map() so no hardcoded strings
    are needed here.
    """
    f = facade()
    if source_system in f._COAUTHORITY_SYSTEMS:
        sys_label_map = f._build_source_system_label_map()
        peers = f._COAUTHORITY_SYSTEMS - {source_system}
        peer_labels = [sys_label_map.get(p, p) for p in sorted(peers)]
        if peer_labels:
            note = f"Co-authority with {', '.join(sorted(peer_labels))}"
        else:
            note = "Co-authority"
        return "co-authority", note
    return "authoritative", None


def _get_last_updates_all() -> dict[str, LastUpdateInfo]:
    """Return the most recent event (upload|fetch) per reader, keyed by reader.

    Single connection + single query (window function) for ALL readers — avoids
    opening one DuckDB connection per reader on every GET /sources, which also
    cuts read-lock contention with concurrent upload/fetch writes.
    Non-fatal — returns {} on any error (callers treat a missing key as no update).
    """
    f = facade()
    result: dict[str, LastUpdateInfo] = {}
    try:
        with f.connect_read_connection(f._history_db_path()) as conn:
            exists = conn.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_name='source_upload_history'"
            ).fetchone()
            if not exists:
                return result
            cols = conn.execute("PRAGMA table_info('source_upload_history')").fetchall()
            # origin_expr is a column name or a literal — never user input
            origin_expr = "origin" if any(row[1] == "origin" for row in cols) else "'upload'"
            inner = (
                f"SELECT reader, {origin_expr} AS origin, uploaded_at, "
                "ROW_NUMBER() OVER (PARTITION BY reader ORDER BY uploaded_at DESC) AS rn "
                "FROM source_upload_history"
            )
            rows = conn.execute(
                f"SELECT reader, origin, uploaded_at FROM ({inner}) WHERE rn = 1"
            ).fetchall()
            for r in rows:
                at_val = r[2]
                at_str = at_val.isoformat() if hasattr(at_val, "isoformat") else str(at_val)
                result[r[0]] = LastUpdateInfo(origin=r[1] or "upload", at=at_str)
    except Exception as exc:
        logger.debug("Could not batch-fetch last_update: %s", exc)
    return result


def prune_source_files(reader: str, data_dir: str, keep: int = 3) -> list[str]:
    """``source_storage.prune_source_files`` with the current settings."""
    f = facade()
    return f.source_storage.prune_source_files(
        reader, data_dir, keep, settings=f.settings_manager.load_settings()
    )


def _data_through_all(db: DatabaseConnector | None) -> dict[str, str]:
    """Newest real data day per reader_key (fail-closed on DB errors; A4)."""
    return facade().source_freshness.compute_data_through_by_reader(db)


def _validate_file_at_path(reader: str, path: Path) -> tuple:
    """Return (is_valid, warnings, file_type) for a resolved source file path."""
    f = facade()
    return f.source_storage.validate_file_at_path(reader, path, f._VALIDATOR_MAP)


def _validate_data_dir(data_dir: str) -> str:
    """Validate and canonicalize a user-supplied data_dir path.

    Rejects paths that are:
    - Not absolute (checked on raw input before resolve)
    - Contain traversal components (..)
    - Do not resolve to an existing directory

    Returns the canonicalized absolute path string, or raises HTTPException(422).
    """
    raw = Path(data_dir).expanduser()
    if not raw.is_absolute():
        raise HTTPException(status_code=422, detail="data_dir must be an absolute path")
    if ".." in raw.parts:
        raise HTTPException(status_code=422, detail="Path traversal not allowed")
    if os.environ.get("UIS_GCS_BUCKET") and str(raw).startswith("/tmp/sources/"):
        Path(raw).mkdir(parents=True, exist_ok=True)
        return str(Path(raw).resolve())
    try:
        p = raw.resolve(strict=True)
    except FileNotFoundError:
        raise HTTPException(status_code=422, detail=f"data_dir does not exist: {raw}")
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid path: {e}")
    if not p.is_dir():
        raise HTTPException(status_code=422, detail=f"data_dir is not a directory: {p}")
    return str(p)


def _validate_file_patterns(merged: dict[str, str]) -> list[str]:
    errors = []
    if len(merged) > 5:
        errors.append(f"Max 5 patterns allowed, got {len(merged)}")
    for key, val in merged.items():
        if not key or not isinstance(key, str) or not key.strip():
            errors.append(f"Invalid pattern key: {key!r}")
        if not val or not isinstance(val, str) or not val.strip():
            errors.append(f"Invalid or empty pattern value for key {key!r}")
        elif "/" in val or "\\" in val or ".." in val or val.startswith("~") or val.startswith("/"):
            errors.append(f"Pattern value must not contain path separators or be absolute: {val!r}")
    return errors


def _stored_record_context(currency, response):
    """The ``cny_by_design`` context, resolved on one short read-only connection of its own
    (settings_manager opens another for the history read); an unreadable DB gives ``db=None``."""
    from src.api.dependencies import cny_by_design_context  # noqa: PLC0415

    f = facade()
    try:
        conn = f.connect_read_connection(f._history_db_path())
    except Exception:
        conn = None
    try:
        return cny_by_design_context(conn, currency, response)
    finally:
        if conn is not None:
            conn.close()
