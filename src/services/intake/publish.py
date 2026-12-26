"""Phase 1 file publish, rollback, and Phase 3 per-role retention for Month-End Intake.

Zero imports from ``src.api`` or ``fastapi``.
"""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.services import source_storage
from src.services.intake.filenames import role_patterns_for
from src.services.intake.staging import StagedFile
from src.storage.gcs import (
    delete_source_from_gcs,
    prune_source_blobs,
    upload_source_to_gcs,
)

logger = logging.getLogger(__name__)


class IntakeCommitError(RuntimeError):
    code = "ERR_INTAKE_COMMIT_FAILED"

    def __init__(
        self,
        message: str,
        *,
        rollback_incomplete: bool = False,
        unrestored_files: Optional[List[str]] = None,
    ) -> None:
        super().__init__(message)
        self.rollback_incomplete = rollback_incomplete
        self.unrestored_files = list(unrestored_files or [])


@dataclass
class PublishedAction:
    reader_key: str
    role: str
    commit_filename: str
    dest_path: Path
    backup_path: Optional[Path]
    was_new: bool
    previous_filename: Optional[str]
    size_bytes: int


def resolve_dest_dir(settings: Dict[str, Any], reader_key: str, bucket: Optional[str]) -> Path:
    resolved_dir, _, _, _ = source_storage.resolve_source_file(settings, reader_key)
    if not resolved_dir:
        raise ValueError(f"No directory configured for reader '{reader_key}'")
    dest_dir = Path(resolved_dir)
    if not dest_dir.is_dir():
        if bucket and str(dest_dir).startswith("/tmp/"):
            dest_dir.mkdir(parents=True, exist_ok=True)
        else:
            raise ValueError(f"Configured directory does not exist for reader '{reader_key}'")
    return dest_dir


def rollback_files(
    published_actions: List[PublishedAction],
    bucket: Optional[str],
) -> Tuple[bool, List[str]]:
    """Restore overwritten files (local FIRST, then GCS) and delete newly created files."""
    unrestored: List[str] = []
    for action in reversed(published_actions):
        try:
            if not action.was_new:
                if action.backup_path is None or not action.backup_path.exists():
                    raise FileNotFoundError(f"Backup missing for {action.commit_filename}")
                os.replace(str(action.backup_path), str(action.dest_path))
                if bucket:
                    upload_source_to_gcs(bucket, action.reader_key, str(action.dest_path))
            else:
                if action.dest_path.exists():
                    action.dest_path.unlink()
                if bucket:
                    delete_source_from_gcs(bucket, action.reader_key, action.dest_path.name)
        except Exception as exc:
            logger.error("Rollback failed for %s/%s: %s", action.reader_key, action.commit_filename, exc)
            unrestored.append(f"{action.reader_key}/{action.commit_filename}")
    return bool(unrestored), unrestored


def publish_files_phase1(
    reader_items: List[Tuple[StagedFile, Path, Path]],
    bucket: Optional[str],
) -> List[PublishedAction]:
    """Atomically write reader files locally and push to GCS; rollback all on any failure."""
    published: List[PublishedAction] = []
    ts_base = datetime.now().strftime("%Y%m%dT%H%M%S%f")

    for idx, (sf, src_path, dest_dir) in enumerate(reader_items):
        dest_path = dest_dir / sf.commit_filename
        was_new = not dest_path.exists()
        previous_filename = dest_path.name if not was_new else None
        backup_path: Optional[Path] = None
        tmp_path: Optional[str] = None

        try:
            if not was_new:
                backup_path = dest_dir / f"{dest_path.name}.bak.{ts_base}_{idx}"
                shutil.copy2(str(dest_path), str(backup_path))

            tmp_fd, tmp_path = tempfile.mkstemp(dir=dest_dir, suffix=".intake.tmp")
            with os.fdopen(tmp_fd, "wb") as out_f:
                out_f.write(src_path.read_bytes())
                out_f.flush()
                os.fsync(out_f.fileno())
            os.replace(tmp_path, dest_path)
            tmp_path = None

            action = PublishedAction(
                reader_key=sf.reader_key,
                role=sf.role,
                commit_filename=sf.commit_filename,
                dest_path=dest_path,
                backup_path=backup_path,
                was_new=was_new,
                previous_filename=previous_filename,
                size_bytes=sf.size_bytes,
            )
            published.append(action)

            if bucket:
                upload_source_to_gcs(bucket, sf.reader_key, str(dest_path))
        except Exception as exc:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            incomplete, unrestored = rollback_files(published, bucket)
            raise IntakeCommitError(
                f"File publish failed for {sf.reader_key}/{sf.commit_filename} ({type(exc).__name__})",
                rollback_incomplete=incomplete,
                unrestored_files=unrestored,
            ) from exc
    return published


def prune_after_commit(
    published: List[PublishedAction],
    settings: Dict[str, Any],
    bucket: Optional[str],
) -> None:
    """Phase 3: Per-role-pattern retention prune locally & in GCS, protecting committed files."""
    by_role: Dict[Tuple[str, str, Path], List[PublishedAction]] = {}
    for action in published:
        by_role.setdefault((action.reader_key, action.role, action.dest_path.parent), []).append(action)

    for (reader_key, role, dest_dir), actions in by_role.items():
        protected = {a.commit_filename for a in actions}
        keep = max(3, len(protected))
        patterns = role_patterns_for(reader_key, role, settings)
        for pat in patterns:
            try:
                source_storage.prune_role_files(dest_dir, pat, keep, protected=protected)
            except Exception as exc:
                logger.warning("Intake retention local prune failed for %s:%s: %s", reader_key, role, exc)
            if bucket:
                try:
                    prune_source_blobs(bucket, reader_key, keep=keep, pattern=pat, protected=protected)
                except Exception as exc:
                    logger.warning("Intake retention GCS prune failed for %s:%s: %s", reader_key, role, exc)
        try:
            source_storage.prune_backups(dest_dir, patterns, keep=3)
        except Exception as exc:
            logger.warning("Intake retention backup prune failed for %s:%s: %s", reader_key, role, exc)
