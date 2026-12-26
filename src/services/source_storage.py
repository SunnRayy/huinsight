"""Where source files live, how they are checked, recorded and pruned.

Shared by the settings routes and the month-end intake desk (docs/api-specs/month-end-intake.md section 0.5).
No import of ``src.api``, ``fastapi`` or the settings manager: callers pass the loaded settings in.
"""
from __future__ import annotations

import fnmatch
import glob
import logging
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.sources.registry import get_registry
from src.storage.source_files import ensure_sources_ready

logger = logging.getLogger(__name__)


def reader_config(settings: Dict[str, Any], reader: str) -> Dict[str, Any]:
    """``source_registry.<reader>`` of the loaded settings; ``{}`` when it is not there."""
    return ((settings or {}).get("source_registry") or {}).get(reader) or {}


def resolve_source_file(settings: dict, reader_name: str) -> Tuple[str, str, bool, Dict[str, str]]:
    """The directory of a reader and the file it would read, as the readers resolve them.

    Returns ``(resolved_dir, file_path, fallback_active, resolved_files)``: the directory used, the
    alphabetically last match of the first pattern that matches ("" when none does), whether ``data_dir``
    was empty and the shared folder is used, and the match per pattern key (only keys with a match).
    In cloud mode the first call downloads the source files, or raises ``SourcesNotReadyError``.
    """
    ensure_sources_ready()
    reader_cfg = reader_config(settings, reader_name)
    data_dir = reader_cfg.get("data_dir") or ""
    fallback_active = False

    finance_dir_override = os.environ.get("UIS_FINANCE_DIR")
    if finance_dir_override:
        data_dir = str(Path(finance_dir_override) / reader_name)
    elif not data_dir:
        fallback_active = True
        data_dir = settings.get("finance_dir", "")

    patterns = reader_cfg.get("file_patterns", {})
    file_path = ""
    resolved_files: Dict[str, str] = {}
    if patterns and data_dir:
        for pat_key, pat_glob in patterns.items():
            matches = glob.glob(str(Path(data_dir) / pat_glob))
            if matches:
                matched = str(sorted(matches)[-1])
                resolved_files[pat_key] = matched
                if not file_path:
                    file_path = matched  # primary = first match found

    return data_dir or "", file_path, fallback_active, resolved_files


def validate_file_at_path(reader: str, path: Path, validator_map: Optional[Dict[str, str]] = None) -> tuple:
    """``(is_valid, warnings, file_type)`` of a source file, by its reader's format validator."""
    validators = get_registry().validator_map() if validator_map is None else validator_map
    validator_name = validators.get(reader)
    if validator_name:
        try:
            from src.validation import source_format_validator  # noqa: PLC0415

            result = getattr(source_format_validator, validator_name)(path)
            return result.is_valid, result.warnings, result.file_type
        except Exception as e:
            logger.warning("%s format validation failed: %s", reader, e)
            return False, [f"Validation error: {e}"], None

    ext = path.suffix.lower()
    if ext in (".xlsx", ".xls"):
        return True, [], None
    return False, [f"Unexpected file extension: {ext!r}"], None


def ensure_upload_history_table(conn) -> None:
    """Create ``source_upload_history`` when absent, and add its ``origin`` column to a table from before C5.

    Rows of such a table read as 'upload'.
    """
    conn.execute("CREATE SEQUENCE IF NOT EXISTS seq_source_upload_history_id START 1")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS source_upload_history (
            id INTEGER PRIMARY KEY DEFAULT nextval('seq_source_upload_history_id'),
            reader VARCHAR NOT NULL,
            filename VARCHAR NOT NULL,
            file_size_bytes BIGINT,
            uploaded_at TIMESTAMP NOT NULL,
            is_valid BOOLEAN,
            warnings JSON,
            previous_filename VARCHAR,
            origin VARCHAR DEFAULT 'upload'
        )
    """)
    try:
        cols = conn.execute("PRAGMA table_info('source_upload_history')").fetchall()
        if "origin" not in {row[1] for row in cols}:
            conn.execute("ALTER TABLE source_upload_history ADD COLUMN origin VARCHAR DEFAULT 'upload'")
    except Exception as exc:
        # Surface (don't swallow): a failed origin migration breaks the events feed,
        # which would otherwise show an empty feed with no error.
        logger.warning(
            "source_upload_history origin-column migration failed: %s — "
            "events feed (origin) may be unavailable until resolved.", exc
        )


def prune_source_files(reader: str, data_dir: str, keep: int = 3, *, settings: Dict[str, Any]) -> List[str]:
    """Keep the newest ``keep`` files (by mtime) of every configured pattern of a reader, and as many backups.

    Never deletes the newest file. Returns the deleted basenames.
    """
    patterns = reader_config(settings, reader).get("file_patterns", {})
    deleted: List[str] = []
    dir_path = Path(data_dir)
    if not dir_path.is_dir():
        return deleted
    for pattern in patterns.values():
        deleted += prune_role_files(dir_path, pattern, keep)
    # Readers can share a data_dir (Schwab and IBKR both live in the Finance dir), so only backups whose base
    # name matches one of THIS reader's patterns are looked at.
    deleted += prune_backups(dir_path, patterns.values(), keep)
    return deleted


def prune_role_files(dir_path: Path, pattern: str, keep: int, protected: Iterable[str] = ()) -> List[str]:
    """Delete the files matching ``pattern`` beyond the newest ``keep``. A ``protected`` name is never deleted."""
    kept = set(protected)
    matches = [m for m in Path(dir_path).glob(pattern) if m.is_file()]
    matches.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return _unlink_all(m for m in matches[max(keep, 1):] if m.name not in kept)


def prune_backups(dir_path: Path, patterns: Iterable[str], keep: int) -> List[str]:
    """Delete ``<name>.bak.<ts>`` files beyond the newest ``keep`` per name, for names matching ``patterns``."""
    globs = list(patterns)
    by_base: Dict[str, List[Path]] = {}
    for bak in Path(dir_path).glob("*.bak.*"):
        base = bak.name.split(".bak.")[0]
        if bak.is_file() and any(fnmatch.fnmatch(base, g) for g in globs):
            by_base.setdefault(base, []).append(bak)
    deleted: List[str] = []
    for files in by_base.values():
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        deleted += _unlink_all(files[max(keep, 1):])
    return deleted


def _unlink_all(paths: Iterable[Path]) -> List[str]:
    deleted = []
    for path in paths:
        try:
            path.unlink()
            logger.info("Retention: pruned source file %s", path)
            deleted.append(path.name)
        except OSError as exc:
            logger.warning("Retention: could not delete %s: %s", path, exc)
    return deleted
