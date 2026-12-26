"""Thin HTTP router for Phase 3B Strategy Import Confirmation Desk (/memo-import/*)."""
from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from src.api.dependencies import get_db
from src.api.routes._db_write import write_in_thread
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector, is_transient_conflict
from src.mcp.proposals import ProposalError, ProposalLimitError
from src.services.llm_client import LLMAllModelsFailedError, llm_keys_configured
from src.services.memo_import import MemoImportError
from src.services.memo_import.applier import apply_proposal_batch
from src.services.memo_import.parser import preflight_and_prepare, run_llm_extraction, stage_parsed_batch
from src.services.memo_import.queue import get_batch_detail, list_batches
from src.services.memo_import.queue_mutations import (
    bulk_select_items,
    delete_proposal_item,
    discard_proposal_batch,
    patch_proposal_item,
    propose_json_batch,
)
from src.services.memo_import.undo import undo_proposal_batch

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/memo-import", tags=["Memo Import"])

_REFUSED = (MemoImportError, ProposalError)

#: One parse at a time in this process: each holds worker threads for minutes and spends LLM quota.
_PARSING = threading.Lock()


class MemoParseFileInput(BaseModel):
    filename: str
    content: str
    memo_date: Optional[str] = None


class MemoParseRequest(BaseModel):
    files: List[MemoParseFileInput]
    source_label: Optional[str] = None
    archive_memos: bool = False
    language: Optional[str] = None


class ProposeJsonRequest(BaseModel):
    source_label: Optional[str] = None
    summary: Optional[str] = None
    source_memo_id: Optional[int] = None
    items: Any = None


class PatchProposalItemRequest(BaseModel):
    selected: Optional[bool] = None
    payload: Optional[Dict[str, Any]] = None
    target_id: Optional[int] = None
    edited_fields: Optional[List[str]] = None  # payload fields the owner changed on screen


class BulkSelectionRequest(BaseModel):
    selected: bool
    item_ids: Optional[List[int]] = None


class ApplyBatchRequest(BaseModel):
    review_token: str = ""
    item_ids: Optional[List[int]] = None


class UndoBatchRequest(BaseModel):
    force: bool = False
    reason: Optional[str] = None


class DiscardBatchRequest(BaseModel):
    reason: Optional[str] = None


def _domain_error_response(exc: MemoImportError) -> JSONResponse:
    body: Dict[str, Any] = {
        "error": {"code": exc.code, "message": str(exc)},
    }
    if exc.extra:
        body.update(exc.extra)
    return JSONResponse(status_code=exc.status_code, content=body)


def _unexpected_error(exc: Exception) -> JSONResponse:
    if isinstance(exc, LLMAllModelsFailedError):
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "llm_unavailable",
                    "message": "All configured LLM models failed while parsing memos.",
                }
            },
        )
    if is_transient_conflict(exc):
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "database_temporarily_busy",
                    "message": "Database is temporarily busy; please retry.",
                }
            },
        )
    logger.exception("memo_import endpoint failed")
    return api_error_response(exc, context="memo_import")


def _proposal_error_response(exc: ProposalError) -> JSONResponse:
    if isinstance(exc, ProposalLimitError):
        if exc.code == "proposal_pending_queue_full":
            return JSONResponse(status_code=422, content={"error": {"code": "ERR_PROPOSAL_QUEUE_FULL", "message": str(exc)}})
        if exc.code == "proposal_payload_too_large":
            return JSONResponse(status_code=413, content={"error": {"code": "ERR_MEMO_PAYLOAD_TOO_LARGE", "message": str(exc)}})
    return JSONResponse(status_code=422, content={"error": {"code": exc.code, "message": str(exc)}})


async def _run_write(db: DatabaseConnector, work: Callable[[DatabaseConnector], Any]) -> Any:
    try:
        return await write_in_thread(db, work, refused=_REFUSED)
    except MemoImportError as exc:
        return _domain_error_response(exc)
    except ProposalError as exc:
        return _proposal_error_response(exc)
    except Exception as exc:
        return _unexpected_error(exc)


@router.post("/parse", status_code=201)
async def post_parse_memos(request: MemoParseRequest, db: DatabaseConnector = Depends(get_db)):
    """Preflight caps, close DB before LLM extraction, then stage in one atomic transaction.

    A second parse while one is running answers 429 instead of queueing.
    """
    if not llm_keys_configured():
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "llm_not_configured",
                    "message": "No LLM API key is configured. Set GEMINI_API_KEY, DEEPSEEK_API_KEY, or ANTHROPIC_API_KEY.",
                }
            },
        )
    if not _PARSING.acquire(blocking=False):
        return JSONResponse(
            status_code=429,
            content={
                "error": {
                    "code": "ERR_MEMO_PARSE_BUSY",
                    "message": "Another memo parse is still running. Wait for it to finish, then try again.",
                }
            },
            headers={"Retry-After": "30"},
        )
    db_path = db.db_path
    try:
        # In a thread: splitting large files is pure Python work and would stall every other request.
        prepared = await asyncio.to_thread(preflight_and_prepare, db, [f.model_dump() for f in request.files])
        # Release read-only DuckDB connection strictly BEFORE LLM network I/O!
        db.close()
        extracted = await asyncio.to_thread(
            run_llm_extraction,
            prepared,
            db_path=db_path,
            language=request.language,
        )
        return await write_in_thread(
            db,
            lambda w: stage_parsed_batch(
                w,
                prepared,
                extracted,
                source_label=request.source_label,
                archive_memos=request.archive_memos,
            ),
            refused=_REFUSED,
        )
    except MemoImportError as exc:
        return _domain_error_response(exc)
    except ProposalError as exc:
        return _proposal_error_response(exc)
    except Exception as exc:
        return _unexpected_error(exc)
    finally:
        _PARSING.release()


@router.post("/propose-json", status_code=201)
async def post_propose_json(request: ProposeJsonRequest, db: DatabaseConnector = Depends(get_db)):
    """Stage structured JSON proposals directly into V236 queue (works with zero LLM keys)."""
    return await _run_write(
        db,
        lambda w: propose_json_batch(
            w,
            source_label=request.source_label,
            summary=request.summary,
            source_memo_id=request.source_memo_id,
            items=request.items,
        ),
    )


@router.get("/batches")
async def get_proposal_batches(
    status: str = "pending_review",
    limit: int = 50,
    db: DatabaseConnector = Depends(get_db),
):
    try:
        return list_batches(db, status=status, limit=limit)
    except MemoImportError as exc:
        return _domain_error_response(exc)
    except ProposalError as exc:
        return _proposal_error_response(exc)
    except Exception as exc:
        return _unexpected_error(exc)


@router.get("/batches/{batch_id}")
async def get_proposal_batch_detail(batch_id: int, db: DatabaseConnector = Depends(get_db)):
    try:
        return get_batch_detail(db, batch_id)
    except MemoImportError as exc:
        return _domain_error_response(exc)
    except ProposalError as exc:
        return _proposal_error_response(exc)
    except Exception as exc:
        return _unexpected_error(exc)


@router.patch("/batches/{batch_id}/items/{item_id}")
async def patch_batch_item(
    batch_id: int,
    item_id: int,
    request: PatchProposalItemRequest,
    db: DatabaseConnector = Depends(get_db),
):
    fields_set = set(request.model_fields_set)
    return await _run_write(
        db,
        lambda w: patch_proposal_item(
            w,
            batch_id,
            item_id,
            fields_set=fields_set,
            selected=request.selected,
            payload=request.payload,
            target_id=request.target_id,
            edited_fields=request.edited_fields,
        ),
    )


@router.delete("/batches/{batch_id}/items/{item_id}")
async def delete_batch_item(batch_id: int, item_id: int, db: DatabaseConnector = Depends(get_db)):
    return await _run_write(db, lambda w: delete_proposal_item(w, batch_id, item_id))


@router.patch("/batches/{batch_id}/selection")
async def patch_batch_selection(
    batch_id: int,
    request: BulkSelectionRequest,
    db: DatabaseConnector = Depends(get_db),
):
    return await _run_write(
        db,
        lambda w: bulk_select_items(w, batch_id, selected=request.selected, item_ids=request.item_ids),
    )


@router.post("/batches/{batch_id}/apply")
async def post_apply_batch(
    batch_id: int,
    request: ApplyBatchRequest,
    db: DatabaseConnector = Depends(get_db),
):
    return await _run_write(
        db,
        lambda w: apply_proposal_batch(
            w, batch_id, review_token=request.review_token, item_ids=request.item_ids
        ),
    )


@router.post("/batches/{batch_id}/undo")
async def post_undo_batch(
    batch_id: int,
    request: Optional[UndoBatchRequest] = Body(default=None),
    db: DatabaseConnector = Depends(get_db),
):
    body = request or UndoBatchRequest()
    return await _run_write(
        db,
        lambda w: undo_proposal_batch(w, batch_id, force=body.force, reason=body.reason),
    )


@router.post("/batches/{batch_id}/discard")
async def post_discard_batch(
    batch_id: int,
    request: Optional[DiscardBatchRequest] = Body(default=None),
    db: DatabaseConnector = Depends(get_db),
):
    body = request or DiscardBatchRequest()
    return await _run_write(db, lambda w: discard_proposal_batch(w, batch_id, reason=body.reason))
