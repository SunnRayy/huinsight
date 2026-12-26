"""Cold-start compaction of the cloud DB into 16 KiB blocks (ADR-031, authorized by the owner 2026-12-25).

``maybe_auto_compact`` runs in the lifespan after the DB download and before the first connection. When the
file is over the threshold and the cooldown has passed, a child process does all the work on a COPY:

    named snapshot → compact_database (every row verified) → cooldown stamp → conditional upload

The parent swaps the compacted file in only after GCS accepted it. A child process, because a hard limit
needs something that can be killed: a DuckDB call or an upload in a thread cannot be. So whatever goes
wrong, the downloaded file is still there, unchanged, and the service starts on it.

Environment:
    UIS_AUTO_COMPACT_ENABLED        "0" turns it off (default "1")
    UIS_AUTO_COMPACT_THRESHOLD_MB   file size in MiB above which it runs (default 64)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb

from src.database.compaction import COMPACT_BLOCK_SIZE, compact_database
from src.storage import gcs
from src.storage.backup_history import backup_timestamp

DEFAULT_THRESHOLD_MB = 64
COOLDOWN = timedelta(days=7)
# After an attempt that did not end in a compacted DB. Without it every cold start would repeat the attempt
# and leave one more named snapshot (kept 180 days).
RETRY_AFTER = timedelta(days=1)
HARD_TIMEOUT_SECONDS = 90  # Cloud Run's default startup probe allows 240 s in total
MIN_COMPACTED_BYTES = 1024 * 1024  # the startup guard and maint_db --pull-cloud refuse less
MEMORY_LIMIT = "512MB"
STATE_KEY = "last_auto_compact_at"
SNAPSHOT_REASON = "auto-pre-compact"

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DB_NAME = "unified.duckdb"
_RESULT_NAME = "result.json"
_UPLOAD_MARKER = "upload-started"


def _log(severity: str, status: str, **fields) -> None:
    """One JSON line; Cloud Logging reads it as a structured entry (logging has no handler at startup)."""
    print(json.dumps({"severity": severity, "message": f"auto-compact: {status}", "event": "auto_compact",
                      "status": status, **fields}), flush=True)


# ── Parent process ───────────────────────────────────────────────────────────

def maybe_auto_compact(bucket_name: str, db_path: str) -> str:
    """Compact the freshly downloaded DB when it is due. Returns the outcome; never raises."""
    try:
        reason = _skip_reason(db_path)
        if reason:
            return reason
        return _compact_in_child(bucket_name, db_path)
    except Exception as exc:
        _log("WARNING", "failed", error=type(exc).__name__)
        return "failed"


def _skip_reason(db_path: str) -> str | None:
    if os.getenv("UIS_AUTO_COMPACT_ENABLED", "1") == "0":
        return "disabled"
    threshold_mb = float(os.getenv("UIS_AUTO_COMPACT_THRESHOLD_MB") or DEFAULT_THRESHOLD_MB)
    if os.path.getsize(db_path) <= threshold_mb * 1024 * 1024:
        return "below-threshold"
    last = _last_compacted_at(db_path)
    if last is not None and datetime.now(timezone.utc) - last < COOLDOWN:
        _log("WARNING", "cooldown", last_auto_compact_at=last.isoformat())
        return "cooldown"
    if gcs.get_known_generation() is None:
        return "no-baseline"
    return None


def _last_compacted_at(db_path: str) -> datetime | None:
    conn = duckdb.connect(db_path, read_only=True)
    try:
        row = conn.execute("SELECT value FROM sync_state WHERE key = ?", [STATE_KEY]).fetchone()
    except duckdb.CatalogException:  # no sync_state table: never compacted
        return None
    finally:
        conn.close()
    return datetime.fromisoformat(row[0]) if row else None


def _compact_in_child(bucket_name: str, db_path: str) -> str:
    started = time.monotonic()
    generation = gcs.get_known_generation()
    work = Path(tempfile.mkdtemp(prefix="uis-auto-compact-", dir=Path(db_path).parent))
    try:
        try:
            result = _run_child(bucket_name, db_path, generation, work)
        except subprocess.TimeoutExpired:
            result = {"status": "timeout"}
        except Exception as exc:
            result = {"status": "failed", "error": type(exc).__name__}

        if result["status"] == "compacted":
            # Baseline first: both files hold the same data, so it is right for either of them.
            gcs.set_known_generation(result["generation"])
            os.replace(work / _DB_NAME, db_path)
        elif (work / _UPLOAD_MARKER).exists():
            # Refused because another instance wrote, or killed before the answer came back: either way
            # the object may no longer be the generation we hold. Start on what is there now.
            fresh = work / "fresh.duckdb"
            result["redownloaded"] = gcs.download_db_from_gcs(bucket_name, str(fresh))
            if result["redownloaded"]:
                os.replace(fresh, db_path)
        _log("INFO" if result["status"] in ("compacted", "recent-attempt") else "WARNING",
             seconds=round(time.monotonic() - started, 1), **result)
        return result["status"]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _run_child(bucket_name: str, db_path: str, generation: int, work: Path) -> dict:
    """Run compact_and_upload in a process that is killed at the limit. Its stderr goes to the service log."""
    subprocess.run(_child_command(bucket_name, db_path, generation, work),
                   cwd=_REPO_ROOT, timeout=HARD_TIMEOUT_SECONDS, check=True,
                   env={**os.environ, "TMPDIR": str(work)})  # so its temp files go with the work folder
    return json.loads((work / _RESULT_NAME).read_text(encoding="utf-8"))


def _child_command(bucket_name: str, db_path: str, generation: int, work: Path) -> list[str]:
    return [sys.executable, "-m", "src.storage.auto_compact", bucket_name, db_path, str(generation), str(work)]


# ── Child process ────────────────────────────────────────────────────────────

def compact_and_upload(bucket_name: str, db_path: str, generation: int, work: Path) -> dict:
    """Leave the compacted DB in ``work`` and in GCS. ``db_path`` is only read."""
    bucket = gcs._get_client().bucket(bucket_name)
    if _attempted_recently(bucket):
        return {"status": "recent-attempt"}
    snapshot = gcs.create_named_snapshot(bucket, SNAPSHOT_REASON)

    target = work / _DB_NAME
    shutil.copyfile(db_path, target)
    before_bytes = target.stat().st_size
    proof = compact_database(str(target), block_size=COMPACT_BLOCK_SIZE, skip_local_backup=True,
                             memory_limit=MEMORY_LIMIT, threads=1)
    _stamp(target)  # after the proof: the one row that differs from the original
    after_bytes = target.stat().st_size
    if not MIN_COMPACTED_BYTES <= after_bytes < before_bytes:
        raise RuntimeError(f"compacted size {after_bytes} is not usable (was {before_bytes})")

    (work / _UPLOAD_MARKER).touch()
    try:
        # No conflict copy: this file holds nothing that the snapshot does not.
        upload = gcs.upload_db_to_gcs(bucket_name, str(target), expected_generation=generation,
                                      keep_conflict_copy=False)
    except gcs.GCSGenerationConflictError:
        return {"status": "conflict", "snapshot": snapshot}
    return {"status": "compacted", "generation": upload.generation, "snapshot": snapshot,
            "before_bytes": before_bytes, "after_bytes": after_bytes,
            "tables_verified": proof["tables_verified"]}


def _attempted_recently(bucket) -> bool:
    """Each attempt starts with a snapshot, so the newest one dates the last attempt."""
    now = datetime.now(timezone.utc)
    never = datetime.min.replace(tzinfo=timezone.utc)
    return any(now - backup_timestamp(blob.name, never) < RETRY_AFTER
               for blob in bucket.list_blobs(prefix="backups/named/") if f"_{SNAPSHOT_REASON}_" in blob.name)


def _stamp(db_path: Path) -> None:
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO sync_state (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            [STATE_KEY, datetime.now(timezone.utc).isoformat()])
        conn.execute("CHECKPOINT")
    finally:
        conn.close()


def _main(argv: list[str]) -> None:
    bucket_name, db_path, generation, work = argv
    result = compact_and_upload(bucket_name, db_path, int(generation), Path(work))
    (Path(work) / _RESULT_NAME).write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    _main(sys.argv[1:])
