"""Ephemeral staging store for Month-End Intake batches (P13).

Storage root: ``Path(tempfile.gettempdir()) / "uis_intake" / <batch_id>``.
Enforces Cloud Run memory/HTTP limits, max 5 concurrent batches with LRU
eviction, 60-minute idle TTL, and strict UUID4 batch_id validation.
Zero imports from ``src.api`` or ``fastapi``.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.services.intake.classifier import (
    VALID_READER_ROLES,
    classify_file,
    extract_report_date,
    is_single_snapshot_role,
    suggest_commit_filename,
    validate_commit_filename,
)
from src.services.intake.filenames import sanitize_basename

BATCH_TTL_MINUTES = 60
MAX_OPEN_BATCHES = 5
MAX_FILES_PER_BATCH = 20
MAX_BATCH_BYTES = 100 * 1024 * 1024  # 100 MiB
MAX_FILE_BYTES_CLOUD = 25 * 1024 * 1024  # 25 MiB (under Cloud Run 32 MiB HTTP/1 cap)
MAX_FILE_BYTES_LOCAL = 50 * 1024 * 1024  # 50 MiB

_TARGET_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_BATCH_LOCK = threading.Lock()


class BatchExpiredError(Exception):
    """Batch missing or exceeded 60-minute idle TTL (HTTP 410)."""


class InvalidBatchIdError(ValueError):
    """Batch ID is not a valid UUID4."""


class FileTooLargeError(ValueError):
    """Single uploaded file exceeds per-file size cap (HTTP 413)."""


class BatchLimitError(ValueError):
    """Batch exceeds file count or total byte limit (HTTP 422 / 413)."""


class FileNotInBatchError(KeyError):
    """Requested file_id is not in this staging batch (HTTP 404)."""


@dataclass
class StagedFile:
    file_id: str
    original_filename: str
    stored_name: str
    size_bytes: int
    reader_key: str
    role: str
    confidence: str
    detected_by: str
    report_date: Optional[str]
    suggested_filename: str
    commit_filename: str
    target_pattern: Optional[str]
    reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class StagingBatch:
    batch_id: str
    target_month: Optional[str]
    created_at: str
    last_activity_at: str
    expires_at: str
    files: List[StagedFile]

    def total_bytes(self) -> int:
        return sum(f.size_bytes for f in self.files)

    def to_public_dict(self, *, sync_allowed: bool) -> Dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "target_month": self.target_month,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "sync_allowed": sync_allowed,
            "files": [f.to_dict() for f in self.files],
        }


def default_staging_root() -> Path:
    return Path(tempfile.gettempdir()) / "uis_intake"


def max_file_bytes() -> int:
    return MAX_FILE_BYTES_CLOUD if os.getenv("UIS_GCS_BUCKET") else MAX_FILE_BYTES_LOCAL


def validate_target_month(target_month: Optional[str]) -> Optional[str]:
    if target_month is None or target_month == "":
        return None
    if not isinstance(target_month, str) or not _TARGET_MONTH_RE.match(target_month):
        raise ValueError("target_month must be in YYYY-MM format")
    return target_month


def validate_batch_id(batch_id: str) -> str:
    try:
        parsed = uuid.UUID(batch_id, version=4)
    except (ValueError, AttributeError, TypeError) as exc:
        raise InvalidBatchIdError("Invalid batch_id format") from exc
    if str(parsed) != batch_id:
        raise InvalidBatchIdError("Invalid batch_id format")
    return batch_id


def _now_utc(now: Optional[datetime] = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    return now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_utc(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _meta_path(batch_dir: Path) -> Path:
    return batch_dir / "metadata.json"


def _write_meta(batch_dir: Path, batch: StagingBatch) -> None:
    payload = {
        "batch_id": batch.batch_id,
        "target_month": batch.target_month,
        "created_at": batch.created_at,
        "last_activity_at": batch.last_activity_at,
        "expires_at": batch.expires_at,
        "files": [f.to_dict() for f in batch.files],
    }
    tmp = batch_dir / f".metadata.{uuid.uuid4().hex}.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, _meta_path(batch_dir))


def _read_meta(batch_dir: Path) -> Optional[StagingBatch]:
    meta = _meta_path(batch_dir)
    if not meta.is_file():
        return None
    data = json.loads(meta.read_text(encoding="utf-8"))
    files = [StagedFile(**item) for item in data.get("files", [])]
    return StagingBatch(
        batch_id=data["batch_id"],
        target_month=data.get("target_month"),
        created_at=data["created_at"],
        last_activity_at=data["last_activity_at"],
        expires_at=data["expires_at"],
        files=files,
    )


def _purge_expired_and_enforce_cap(root: Path, *, now: datetime, reserve_slot: bool = False) -> None:
    if not root.is_dir():
        return
    live: List[tuple[datetime, Path]] = []
    for entry in root.iterdir():
        if not entry.is_dir():
            continue
        try:
            batch = _read_meta(entry)
        except Exception:
            shutil.rmtree(entry, ignore_errors=True)
            continue
        if batch is None or _parse_iso_utc(batch.expires_at) <= now:
            shutil.rmtree(entry, ignore_errors=True)
            continue
        live.append((_parse_iso_utc(batch.last_activity_at), entry))

    limit = MAX_OPEN_BATCHES - (1 if reserve_slot else 0)
    if len(live) > limit:
        live.sort(key=lambda item: item[0])  # oldest idle first
        for _, victim in live[: len(live) - limit]:
            shutil.rmtree(victim, ignore_errors=True)


def create_batch(
    *,
    target_month: Optional[str] = None,
    staging_root: Optional[Path] = None,
    now: Optional[datetime] = None,
) -> StagingBatch:
    clean_month = validate_target_month(target_month)
    ts = _now_utc(now)
    root = staging_root or default_staging_root()
    root.mkdir(parents=True, exist_ok=True)
    _purge_expired_and_enforce_cap(root, now=ts, reserve_slot=True)

    batch_id = str(uuid.uuid4())
    batch_dir = root / batch_id
    batch_dir.mkdir(parents=True, exist_ok=False)
    expires = ts + timedelta(minutes=BATCH_TTL_MINUTES)
    batch = StagingBatch(
        batch_id=batch_id,
        target_month=clean_month,
        created_at=_iso_utc(ts),
        last_activity_at=_iso_utc(ts),
        expires_at=_iso_utc(expires),
        files=[],
    )
    _write_meta(batch_dir, batch)
    return batch


def get_batch(
    batch_id: str,
    *,
    staging_root: Optional[Path] = None,
    now: Optional[datetime] = None,
    touch: bool = False,
) -> tuple[StagingBatch, Path]:
    validate_batch_id(batch_id)
    ts = _now_utc(now)
    root = staging_root or default_staging_root()
    batch_dir = root / batch_id
    if not batch_dir.is_dir():
        raise BatchExpiredError("Intake batch not found or expired")
    batch = _read_meta(batch_dir)
    if batch is None or _parse_iso_utc(batch.expires_at) <= ts:
        shutil.rmtree(batch_dir, ignore_errors=True)
        raise BatchExpiredError("Intake batch expired")
    if touch:
        batch.last_activity_at = _iso_utc(ts)
        batch.expires_at = _iso_utc(ts + timedelta(minutes=BATCH_TTL_MINUTES))
        _write_meta(batch_dir, batch)
    return batch, batch_dir


def staged_file_path(batch_dir: Path, staged: StagedFile) -> Path:
    return batch_dir / staged.stored_name


def add_file_to_batch(
    batch_id: str,
    original_filename: str,
    content: bytes,
    settings: Optional[Dict[str, Any]] = None,
    *,
    staging_root: Optional[Path] = None,
    now: Optional[datetime] = None,
) -> tuple[StagingBatch, StagedFile]:
    per_file_limit = max_file_bytes()
    size = len(content)
    if size > per_file_limit:
        raise FileTooLargeError(f"File exceeds {per_file_limit // (1024 * 1024)} MiB per-file limit")

    with _BATCH_LOCK:
        batch, batch_dir = get_batch(batch_id, staging_root=staging_root, now=now, touch=True)
        if len(batch.files) >= MAX_FILES_PER_BATCH:
            raise BatchLimitError(f"Batch exceeds maximum of {MAX_FILES_PER_BATCH} files")
        if batch.total_bytes() + size > MAX_BATCH_BYTES:
            raise BatchLimitError(f"Batch exceeds maximum of {MAX_BATCH_BYTES // (1024 * 1024)} MiB total")

        clean_orig = sanitize_basename(original_filename or "upload")
        file_id = uuid.uuid4().hex[:12]
        ext = Path(clean_orig).suffix.lower()
        safe_ext = ext if re.fullmatch(r"\.[a-z0-9]{1,8}", ext) else ""
        stored_name = f"{file_id}{safe_ext}"
        dest = batch_dir / stored_name
        dest.write_bytes(content)

        classification = classify_file(dest, clean_orig, settings)
        commit_name = classification.commit_filename
        suggested_name = classification.suggested_filename
        if not is_single_snapshot_role(classification.reader_key, classification.role):
            used = {(f.reader_key, f.commit_filename) for f in batch.files}
            if (classification.reader_key, commit_name) in used:
                p_cand = Path(commit_name)
                m_seq = re.match(r"^(.*)-(\d+)$", p_cand.stem)
                base_stem = m_seq.group(1) if m_seq else p_cand.stem
                seq = (int(m_seq.group(2)) + 1) if m_seq else 2
                while (classification.reader_key, f"{base_stem}-{seq:02d}{p_cand.suffix}") in used:
                    seq += 1
                commit_name = f"{base_stem}-{seq:02d}{p_cand.suffix}"
                suggested_name = commit_name

        staged = StagedFile(
            file_id=file_id, original_filename=clean_orig, stored_name=stored_name,
            size_bytes=size, reader_key=classification.reader_key, role=classification.role,
            confidence=classification.confidence, detected_by=classification.detected_by,
            report_date=classification.report_date, suggested_filename=suggested_name,
            commit_filename=commit_name, target_pattern=classification.target_pattern,
            reason=classification.reason,
        )
        batch.files.append(staged)
        _write_meta(batch_dir, batch)
        return batch, staged


def patch_staged_file(
    batch_id: str,
    file_id: str,
    *,
    reader_key: Optional[str] = None,
    role: Optional[str] = None,
    commit_filename: Optional[str] = None,
    settings: Optional[Dict[str, Any]] = None,
    staging_root: Optional[Path] = None,
    now: Optional[datetime] = None,
) -> tuple[StagingBatch, StagedFile]:
    with _BATCH_LOCK:
        batch, batch_dir = get_batch(batch_id, staging_root=staging_root, now=now, touch=True)
        target = next((f for f in batch.files if f.file_id == file_id), None)
        if target is None:
            raise FileNotInBatchError(f"File {file_id!r} not found in batch")

        new_reader = reader_key if reader_key is not None else target.reader_key
        new_role = role if role is not None else target.role
        if (new_reader, new_role) not in VALID_READER_ROLES:
            raise ValueError(f"Invalid reader_key/role combination: {new_reader}:{new_role}")

        path = staged_file_path(batch_dir, target)
        rep_date = target.report_date
        if (new_reader, new_role) != (target.reader_key, target.role):
            rep_date = extract_report_date(path, new_reader, new_role)

        suggested, primary_pattern = suggest_commit_filename(
            target.original_filename, new_reader, new_role, rep_date, settings
        )
        new_commit = commit_filename if commit_filename is not None else (
            suggested if (new_reader, new_role) != (target.reader_key, target.role) else target.commit_filename
        )

        ok, err = validate_commit_filename(new_commit, new_reader, new_role, settings)
        if not ok:
            raise ValueError(err or "Invalid commit_filename")

        target.reader_key, target.role, target.report_date = new_reader, new_role, rep_date
        target.suggested_filename, target.commit_filename = suggested, new_commit
        target.target_pattern = primary_pattern
        target.detected_by, target.confidence, target.reason = "manual", "high", None
        _write_meta(batch_dir, batch)
        return batch, target


def remove_file_from_batch(
    batch_id: str,
    file_id: str,
    *,
    staging_root: Optional[Path] = None,
    now: Optional[datetime] = None,
) -> StagingBatch:
    with _BATCH_LOCK:
        batch, batch_dir = get_batch(batch_id, staging_root=staging_root, now=now, touch=True)
        target = next((f for f in batch.files if f.file_id == file_id), None)
        if target is None:
            raise FileNotInBatchError(f"File {file_id!r} not found in batch")
        batch.files = [f for f in batch.files if f.file_id != file_id]
        try:
            staged_file_path(batch_dir, target).unlink(missing_ok=True)
        except OSError:
            pass
        _write_meta(batch_dir, batch)
        return batch


def delete_batch(batch_id: str, *, staging_root: Optional[Path] = None) -> None:
    validate_batch_id(batch_id)
    root = staging_root or default_staging_root()
    with _BATCH_LOCK:
        shutil.rmtree(root / batch_id, ignore_errors=True)
