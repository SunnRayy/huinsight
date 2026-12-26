"""Month-End Intake Desk API routes (P13).

Router prefix ``/intake``, mounted in ``ALL_ROUTERS`` → served at ``/api/intake/*``.
All domain logic lives in ``src/services/intake/*``; optional background sync kickoff
stays exclusively in this FastAPI route layer (Spec §0.5 & §2.4).
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from src.api.dependencies import get_db
from src.api.routes._errors import api_error_response
from src.api.routes.sync import begin_full_sync, current_sync
from src.database.connector import DatabaseConnector
from src.services import settings_manager
from src.services.intake.commit import (
    BatchCommitInProgressError,
    IntakeBlockedError,
    IntakeCommitError,
    IntakeWarningsUnconfirmedError,
    LocalSyncDisabledError,
    SyncInProgressError,
    commit_intake_batch,
    get_latest_intake_run,
    record_sync_started_at,
)
from src.services.intake.preflight import run_preflight_validation
from src.services.intake.staging import (
    BatchExpiredError,
    BatchLimitError,
    FileNotInBatchError,
    FileTooLargeError,
    InvalidBatchIdError,
    add_file_to_batch,
    create_batch,
    get_batch,
    max_file_bytes,
    patch_staged_file,
    remove_file_from_batch,
    validate_target_month,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/intake", tags=["intake"])


class CreateBatchRequest(BaseModel):
    target_month: Optional[str] = None


class PatchFileRequest(BaseModel):
    reader_key: Optional[str] = None
    role: Optional[str] = None
    commit_filename: Optional[str] = None


class ValidateBatchRequest(BaseModel):
    target_month: Optional[str] = None


class CommitBatchRequest(BaseModel):
    acknowledge_warnings: bool = False
    trigger_sync: bool = False
    target_month: Optional[str] = None


def _sync_allowed() -> bool:
    return bool(os.getenv("UIS_GCS_BUCKET"))


def _err(status_code: int, code: str, message: str, **extra) -> JSONResponse:
    payload = {"code": code, "message": message}
    payload.update(extra)
    return JSONResponse(status_code=status_code, content={"error": payload})


@router.post("/batches", status_code=201)
def create_intake_batch(body: Optional[CreateBatchRequest] = Body(default=None)):
    """Create an empty ephemeral staging batch."""
    try:
        target_month = body.target_month if body is not None else None
        batch = create_batch(target_month=target_month)
        return batch.to_public_dict(sync_allowed=_sync_allowed())
    except ValueError as exc:
        return _err(422, "ERR_INTAKE_INVALID_TARGET_MONTH", str(exc))
    except Exception as exc:
        logger.exception("create_intake_batch failed")
        return api_error_response(exc, context="intake_create_batch")


@router.post("/batches/{batch_id}/files")
async def upload_intake_file(batch_id: str, file: UploadFile = File(...)):
    """Upload 1 file to a staging batch and auto-classify it."""
    try:
        cap = max_file_bytes()
        chunks = []
        total = 0
        while True:
            chunk = await file.read(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > cap:
                return _err(
                    413,
                    "ERR_INTAKE_FILE_TOO_LARGE",
                    f"File exceeds {cap // (1024 * 1024)} MiB per-file limit.",
                )
            chunks.append(chunk)
        content = b"".join(chunks)

        settings = settings_manager.load_settings()
        batch, _staged = await asyncio.to_thread(
            add_file_to_batch,
            batch_id,
            file.filename or "upload",
            content,
            settings=settings,
        )
        return batch.to_public_dict(sync_allowed=_sync_allowed())
    except InvalidBatchIdError as exc:
        return _err(422, "ERR_INTAKE_INVALID_BATCH_ID", str(exc))
    except BatchExpiredError as exc:
        return _err(410, "ERR_INTAKE_BATCH_EXPIRED", str(exc))
    except FileTooLargeError as exc:
        return _err(413, "ERR_INTAKE_FILE_TOO_LARGE", str(exc))
    except BatchLimitError as exc:
        return _err(422, "ERR_INTAKE_BATCH_LIMIT", str(exc))
    except Exception as exc:
        logger.exception("upload_intake_file failed for batch %s", batch_id)
        return api_error_response(exc, context="intake_upload_file")


@router.patch("/batches/{batch_id}/files/{file_id}")
def override_intake_file(batch_id: str, file_id: str, body: PatchFileRequest):
    """Override reader_key, role, and/or commit_filename for a staged file."""
    try:
        settings = settings_manager.load_settings()
        batch, _staged = patch_staged_file(
            batch_id,
            file_id,
            reader_key=body.reader_key,
            role=body.role,
            commit_filename=body.commit_filename,
            settings=settings,
        )
        return batch.to_public_dict(sync_allowed=_sync_allowed())
    except InvalidBatchIdError as exc:
        return _err(422, "ERR_INTAKE_INVALID_BATCH_ID", str(exc))
    except BatchExpiredError as exc:
        return _err(410, "ERR_INTAKE_BATCH_EXPIRED", str(exc))
    except FileNotInBatchError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        return _err(422, "ERR_INTAKE_INVALID_OVERRIDE", str(exc))
    except Exception as exc:
        logger.exception("override_intake_file failed")
        return api_error_response(exc, context="intake_override_file")


@router.delete("/batches/{batch_id}/files/{file_id}")
def delete_intake_file(batch_id: str, file_id: str):
    """Remove a staged file from a batch."""
    try:
        batch = remove_file_from_batch(batch_id, file_id)
        return batch.to_public_dict(sync_allowed=_sync_allowed())
    except InvalidBatchIdError as exc:
        return _err(422, "ERR_INTAKE_INVALID_BATCH_ID", str(exc))
    except BatchExpiredError as exc:
        return _err(410, "ERR_INTAKE_BATCH_EXPIRED", str(exc))
    except FileNotInBatchError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("delete_intake_file failed")
        return api_error_response(exc, context="intake_delete_file")


@router.post("/batches/{batch_id}/validate")
def validate_intake_batch(
    batch_id: str,
    body: Optional[ValidateBatchRequest] = Body(default=None),
    db: DatabaseConnector = Depends(get_db),
):
    """Run full cross-file pre-flight validation on staged + committed files."""
    try:
        batch, batch_dir = get_batch(batch_id, touch=True)
        explicit = body.target_month if body is not None else None
        effective_month = validate_target_month(explicit) if explicit is not None else batch.target_month
        settings = settings_manager.load_settings()
        report = run_preflight_validation(
            batch.files,
            db,
            batch_dir=batch_dir,
            target_month=effective_month,
            settings=settings,
        )
        return report.to_dict()
    except InvalidBatchIdError as exc:
        return _err(422, "ERR_INTAKE_INVALID_BATCH_ID", str(exc))
    except BatchExpiredError as exc:
        return _err(410, "ERR_INTAKE_BATCH_EXPIRED", str(exc))
    except ValueError as exc:
        return _err(422, "ERR_INTAKE_INVALID_TARGET_MONTH", str(exc))
    except Exception as exc:
        logger.exception("validate_intake_batch failed for batch %s", batch_id)
        return api_error_response(exc, context="intake_validate")


@router.post("/batches/{batch_id}/commit")
async def commit_intake_batch_route(
    batch_id: str,
    background_tasks: BackgroundTasks,
    body: CommitBatchRequest = Body(default_factory=CommitBatchRequest),
    db: DatabaseConnector = Depends(get_db),
):
    """Atomically publish files, import TTFund CLI pull if staged, log history, and optionally kick off Sync."""
    db_path = db.db_path
    try:
        settings = settings_manager.load_settings()
        result = await commit_intake_batch(
            batch_id,
            db,
            settings=settings,
            acknowledge_warnings=body.acknowledge_warnings,
            trigger_sync=body.trigger_sync,
            target_month=body.target_month,
            sync_running=bool(current_sync().get("running")),
            is_sync_running_fn=lambda: bool(current_sync().get("running")),
        )
    except InvalidBatchIdError as exc:
        return _err(422, "ERR_INTAKE_INVALID_BATCH_ID", str(exc))
    except BatchExpiredError as exc:
        return _err(410, "ERR_INTAKE_BATCH_EXPIRED", str(exc))
    except SyncInProgressError as exc:
        return _err(409, exc.code, str(exc))
    except BatchCommitInProgressError as exc:
        return _err(409, exc.code, str(exc))
    except LocalSyncDisabledError as exc:
        return _err(422, exc.code, str(exc))
    except IntakeBlockedError as exc:
        return _err(422, exc.code, str(exc), preflight=exc.report)
    except IntakeWarningsUnconfirmedError as exc:
        return _err(422, exc.code, str(exc), preflight=exc.report)
    except ValueError as exc:
        return _err(422, "ERR_INTAKE_INVALID_REQUEST", str(exc))
    except IntakeCommitError as exc:
        return _err(
            503,
            exc.code,
            str(exc),
            rollback_incomplete=exc.rollback_incomplete,
            unrestored_files=exc.unrestored_files,
        )
    except Exception as exc:
        logger.exception("commit_intake_batch_route unexpected failure for %s", batch_id)
        return api_error_response(exc, context="intake_commit")

    # Optional Sync Kickoff (Route Layer Only) — best-effort sync_started_at update must never fail 200
    if body.trigger_sync and _sync_allowed():
        started = begin_full_sync(background_tasks, started_by="owner")
        if started is not None:
            result["sync_started_at"] = started
            try:
                await record_sync_started_at(db_path, batch_id, started)
            except Exception as exc:
                logger.warning("record_sync_started_at failed after sync kickoff for %s: %s", batch_id, exc)
        else:
            result["sync_started_at"] = None
            result["sync_skipped_reason"] = "sync_in_progress"

    return result


@router.get("/latest")
def get_latest_intake_batch(db: DatabaseConnector = Depends(get_db)):
    """Return latest committed intake_batch_runs record (or {latest: null})."""
    try:
        return {"latest": get_latest_intake_run(db)}
    except Exception as exc:
        logger.exception("get_latest_intake_batch failed")
        return api_error_response(exc, context="intake_latest")
