"""Atomic 3-phase commit orchestrator for Month-End Intake (P13).

Zero imports from ``src.api`` or ``fastapi``.
Spec: ``docs/api-specs/month-end-intake.md`` §2.3.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.financial_analysis.flow_coverage import extend_flow_coverage
from src.services import source_storage
from src.services.db_write import write_in_thread
from src.services.intake.filenames import NON_READER_DIR_KEYS
from src.services.intake.preflight import PreflightReport, run_preflight_validation
from src.services.intake.publish import (
    IntakeCommitError,
    prune_after_commit,
    publish_files_phase1,
    resolve_dest_dir,
    rollback_files,
)
from src.services.intake.staging import (
    StagedFile,
    delete_batch,
    get_batch,
    staged_file_path,
    validate_target_month,
)
from src.services.sync_metrics_log import record_sync_metrics
from src.sources.ttfund_cli import import_cli_pull

logger = logging.getLogger(__name__)

_COMMIT_LOCK = threading.Lock()
_COMMIT_IN_PROGRESS: bool = False
_MAX_BATCH_RUNS = 50


class SyncInProgressError(RuntimeError):
    code = "ERR_SYNC_IN_PROGRESS"


class BatchCommitInProgressError(RuntimeError):
    code = "ERR_INTAKE_ALREADY_COMMITTING"


class LocalSyncDisabledError(ValueError):
    code = "ERR_LOCAL_SYNC_DISABLED"


class IntakeBlockedError(ValueError):
    code = "ERR_INTAKE_BLOCKED"

    def __init__(self, message: str, report: Dict[str, Any]) -> None:
        super().__init__(message)
        self.report = report


class IntakeWarningsUnconfirmedError(ValueError):
    code = "ERR_INTAKE_WARNINGS_UNCONFIRMED"

    def __init__(self, message: str, report: Dict[str, Any]) -> None:
        super().__init__(message)
        self.report = report


async def commit_intake_batch(
    batch_id: str,
    db: Any,
    *,
    settings: Dict[str, Any],
    acknowledge_warnings: bool = False,
    trigger_sync: bool = False,
    target_month: Optional[str] = None,
    sync_running: bool = False,
    staging_root: Optional[Path] = None,
    is_sync_running_fn: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Execute strict 3-phase commit for a staged intake batch (Spec §2.3)."""
    global _COMMIT_IN_PROGRESS
    if sync_running:
        raise SyncInProgressError("A sync is currently running; commit is blocked until it finishes.")

    bucket = os.getenv("UIS_GCS_BUCKET") or None
    if trigger_sync and not bucket:
        raise LocalSyncDisabledError(
            "Triggering Sync on commit is disabled on localhost mirrors (UIS_GCS_BUCKET is unset)."
        )

    with _COMMIT_LOCK:
        if is_sync_running_fn is not None and is_sync_running_fn():
            raise SyncInProgressError("A sync is currently running; commit is blocked until it finishes.")
        if _COMMIT_IN_PROGRESS:
            raise BatchCommitInProgressError("Another intake commit is already in progress.")
        _COMMIT_IN_PROGRESS = True

    try:
        batch, batch_dir = get_batch(batch_id, staging_root=staging_root, touch=True)
        effective_month = validate_target_month(target_month) if target_month is not None else batch.target_month

        report: PreflightReport = await asyncio.to_thread(
            run_preflight_validation,
            batch.files,
            db,
            batch_dir=batch_dir,
            target_month=effective_month,
            settings=settings,
        )
        if report.fail_count > 0:
            raise IntakeBlockedError(
                f"Intake pre-flight failed with {report.fail_count} blocking check(s).",
                report.to_dict(),
            )
        if report.warn_count > 0 and not acknowledge_warnings:
            raise IntakeWarningsUnconfirmedError(
                f"Intake pre-flight has {report.warn_count} warning(s) requiring acknowledgement.",
                report.to_dict(),
            )

        reader_items: List[Tuple[StagedFile, Path, Path]] = []
        ttfund_item: Optional[Tuple[StagedFile, Path]] = None
        for sf in batch.files:
            src_path = staged_file_path(batch_dir, sf)
            if sf.reader_key == "ttfund_cli_pull":
                ttfund_item = (sf, src_path)
            elif sf.reader_key not in NON_READER_DIR_KEYS:
                dest_dir = resolve_dest_dir(settings, sf.reader_key, bucket)
                reader_items.append((sf, src_path, dest_dir))

        if is_sync_running_fn is not None and is_sync_running_fn():
            raise SyncInProgressError("A sync started before commit publish began.")

        # Read TTFund bytes BEFORE Phase 1 publish so a missing staged file fails before touching disk/GCS
        ttfund_bytes = ttfund_item[1].read_bytes() if ttfund_item else None
        ttfund_name = ttfund_item[0].original_filename if ttfund_item else None

        # Phase 1: Publish files off the event loop (OUTSIDE write_in_thread)
        published = await asyncio.to_thread(publish_files_phase1, reader_items, bucket)

        # Re-check sync immediately before Phase 2 DB write; roll back Phase 1 if a sync started
        if is_sync_running_fn is not None and is_sync_running_fn():
            incomplete, unrestored = await asyncio.to_thread(rollback_files, published, bucket)
            if incomplete:
                raise IntakeCommitError(
                    "A sync started during file publish and rollback was incomplete.",
                    rollback_incomplete=True,
                    unrestored_files=unrestored,
                )
            raise SyncInProgressError("A sync started during file publish; published files were rolled back.")

        files_summary = [
            {
                "reader_key": sf.reader_key,
                "role": sf.role,
                "original_filename": sf.original_filename,
                "commit_filename": sf.commit_filename,
                "size_bytes": sf.size_bytes,
            }
            for sf in batch.files
        ]

        # Phase 2: Ensure DDL outside transaction, then execute single atomic DML transaction
        def _db_work(writable: Any) -> Optional[Dict[str, Any]]:
            ttfund_res: Optional[Dict[str, Any]] = None
            source_storage.ensure_upload_history_table(writable)
            writable.execute("BEGIN TRANSACTION")
            try:
                if ttfund_bytes is not None:
                    ttfund_res = import_cli_pull(writable, ttfund_bytes, commit=False)
                    ttfund_res["coverage"] = extend_flow_coverage(writable, commit=False)
                    note = json.dumps(
                        {
                            "action": "ttfund_cli_import",
                            "origin": "intake_batch",
                            "batch_id": batch_id,
                            "file": ttfund_name,
                            **{k: v for k, v in ttfund_res.items() if k != "coverage"},
                        },
                        ensure_ascii=False,
                    )
                    ttfund_res["sync_log_id"] = record_sync_metrics(
                        writable, settings, trigger="ttfund_cli_import", note=note
                    )

                now_local = datetime.now()
                for action in published:
                    writable.execute(
                        """
                        INSERT INTO source_upload_history
                            (reader, filename, file_size_bytes, uploaded_at, is_valid, warnings, previous_filename, origin)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        [
                            action.reader_key,
                            action.commit_filename,
                            action.size_bytes,
                            now_local,
                            True,
                            json.dumps([]),
                            action.previous_filename,
                            "intake_batch",
                        ],
                    )

                writable.execute(
                    """
                    INSERT INTO intake_batch_runs (
                        batch_id, target_month, file_count, files_json,
                        pass_count, info_count, warn_count, fail_count,
                        warnings_acknowledged, checks_json, sync_started_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                    """,
                    [
                        batch_id,
                        report.target_month,
                        len(batch.files),
                        json.dumps(files_summary, ensure_ascii=False),
                        report.pass_count,
                        report.info_count,
                        report.warn_count,
                        report.fail_count,
                        bool(acknowledge_warnings),
                        json.dumps([c.to_dict() for c in report.checks], ensure_ascii=False),
                    ],
                )
                writable.execute(
                    """
                    DELETE FROM intake_batch_runs
                    WHERE batch_id NOT IN (
                        SELECT batch_id FROM intake_batch_runs
                        ORDER BY committed_at DESC
                        LIMIT ?
                    )
                    """,
                    [_MAX_BATCH_RUNS],
                )
                writable.execute("COMMIT")
            except Exception:
                try:
                    writable.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            return ttfund_res

        try:
            ttfund_result = await write_in_thread(db, _db_work)
        except Exception as exc:
            logger.exception("Intake Phase 2 DB commit failed for batch %s", batch_id)
            incomplete, unrestored = await asyncio.to_thread(rollback_files, published, bucket)
            raise IntakeCommitError(
                f"Database commit failed ({type(exc).__name__}); published files rolled back.",
                rollback_incomplete=incomplete,
                unrestored_files=unrestored,
            ) from exc

        # Phase 3: Per-role retention prune + staging cleanup (off the event loop)
        await asyncio.to_thread(prune_after_commit, published, settings, bucket)
        await asyncio.to_thread(delete_batch, batch_id, staging_root=staging_root)

        return {
            "batch_id": batch_id,
            "committed": True,
            "target_month": report.target_month,
            "committed_files": [
                {
                    "reader_key": a.reader_key,
                    "role": a.role,
                    "filename": a.commit_filename,
                }
                for a in published
            ],
            "ttfund_imported": ttfund_result,
            "sync_started_at": None,
            "sync_skipped_reason": None,
        }
    finally:
        with _COMMIT_LOCK:
            _COMMIT_IN_PROGRESS = False


def get_latest_intake_run(db: Any) -> Optional[Dict[str, Any]]:
    """Return the most recent committed intake_batch_runs row, or None."""
    row = db.execute(
        """
        SELECT batch_id, target_month, file_count, files_json,
               pass_count, info_count, warn_count, fail_count,
               warnings_acknowledged, checks_json, sync_started_at, committed_at
        FROM intake_batch_runs
        ORDER BY committed_at DESC
        LIMIT 1
        """
    ).fetchone()
    if not row:
        return None
    committed_at = row[11].isoformat() if hasattr(row[11], "isoformat") else str(row[11])
    return {
        "batch_id": row[0],
        "target_month": row[1],
        "file_count": int(row[2]),
        "files": json.loads(row[3]) if isinstance(row[3], str) else (row[3] or []),
        "pass_count": int(row[4]),
        "info_count": int(row[5]),
        "warn_count": int(row[6]),
        "fail_count": int(row[7]),
        "warnings_acknowledged": bool(row[8]),
        "checks": json.loads(row[9]) if isinstance(row[9], str) else (row[9] or []),
        "sync_started_at": row[10],
        "committed_at": committed_at,
    }


async def record_sync_started_at(db_path: str, batch_id: str, sync_started_at: str) -> None:
    """Best-effort update of intake_batch_runs.sync_started_at after sync kickoff. Never raises."""
    from src.database.connector import connect_writable_with_retry  # noqa: PLC0415
    from src.services.db_write import _WRITING  # noqa: PLC0415
    from src.storage.gcs_flush import mark_dirty  # noqa: PLC0415

    def _upd() -> None:
        with connect_writable_with_retry(db_path) as writable, _WRITING:
            writable.execute(
                "UPDATE intake_batch_runs SET sync_started_at = ? WHERE batch_id = ?",
                [sync_started_at, batch_id],
            )
        mark_dirty()

    try:
        await asyncio.to_thread(_upd)
    except Exception as exc:
        logger.warning("Could not record sync_started_at for intake batch %s: %s", batch_id, exc)
