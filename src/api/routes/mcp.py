"""Thin FastAPI router for stateless MCP 2025-03-26 Streamable HTTP transport.

No database connection is open while a request body arrives: a slow client would otherwise hold a read-only
DuckDB connection and block every write and the GCS flush. Each tool call opens its own short one, in a worker
thread, at most ``MAX_CONCURRENT_READS`` at a time.
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Callable
from weakref import WeakKeyDictionary

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from src.api.dependencies import get_db_path, validate_operational_database
from src.api.routes._db_write import write_path_in_thread
from src.database.connector import connect_readonly_with_retry
from src.mcp import PROTOCOL_VERSION
from src.mcp._serialize import safe_json_dumps
from src.mcp.proposals import ProposalLimitError, ProposalValidationError
from src.mcp.protocol import dispatch_jsonrpc_async, jsonrpc_error
from src.services.settings_manager import load_settings

MAX_MCP_BODY_BYTES = 262_144
MAX_CONCURRENT_READS = 2
_MCP_HEADERS = {"MCP-Protocol-Version": PROTOCOL_VERSION}
_METHOD_NOT_ALLOWED_BODY = {
    "error": {
        "code": "ERR_MCP_METHOD_NOT_ALLOWED",
        "message": "Stateless MCP Streamable HTTP endpoint accepts POST only",
    }
}

router = APIRouter(prefix="/mcp", tags=["MCP"])

# One semaphore per event loop: Python 3.9 binds an asyncio.Semaphore to the loop it is created on.
_read_slots: "WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = WeakKeyDictionary()


def _read_slot() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    if loop not in _read_slots:
        _read_slots[loop] = asyncio.Semaphore(MAX_CONCURRENT_READS)
    return _read_slots[loop]


def _read_once(db_path: str, fn: Callable[[Any], Any]) -> Any:
    with connect_readonly_with_retry(db_path) as ro:
        validate_operational_database(ro)
        return fn(ro)


def _proposals_allowed() -> bool:
    return (os.getenv("UIS_MCP_ALLOW_PROPOSALS") or "").strip().lower() in ("1", "true", "yes")


@router.get("")
async def mcp_get_not_allowed():
    return JSONResponse(status_code=405, content=_METHOD_NOT_ALLOWED_BODY, headers={"Allow": "POST"})


@router.delete("")
async def mcp_delete_not_allowed():
    return JSONResponse(status_code=405, content=_METHOD_NOT_ALLOWED_BODY, headers={"Allow": "POST"})


@router.post("")
async def mcp_post(request: Request, db_path: str = Depends(get_db_path)):
    """Stateless JSON-RPC 2.0 + MCP 2025-03-26 endpoint over Streamable HTTP."""
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type != "application/json":
        return JSONResponse(
            status_code=415,
            content={
                "error": {
                    "code": "ERR_MCP_UNSUPPORTED_MEDIA_TYPE",
                    "message": "Content-Type must be application/json",
                }
            },
        )

    raw_body = await request.body()
    if len(raw_body) > MAX_MCP_BODY_BYTES:
        return JSONResponse(
            status_code=413,
            content={
                "error": {
                    "code": "ERR_MCP_PAYLOAD_TOO_LARGE",
                    "message": "Request payload exceeds 256 KiB limit",
                }
            },
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
        # Reject lone surrogates (e.g. \ud800) up front as -32700 Parse error before dispatch/encoding.
        safe_json_dumps(payload).encode("utf-8")
    except (ValueError, RecursionError, UnicodeError):
        return JSONResponse(
            status_code=400,
            content=jsonrpc_error(None, -32700, "Parse error"),
            headers=_MCP_HEADERS,
        )

    settings = load_settings()
    allow_proposals = _proposals_allowed()

    async def _read_runner(fn: Callable[[Any], Any]) -> Any:
        async with _read_slot():
            return await run_in_threadpool(_read_once, db_path, fn)

    async def _write_runner(fn: Callable[[Any], Any]) -> Any:
        # A writable open would create a missing database file, so check it read-only first.
        await _read_runner(lambda _ro: None)
        return await write_path_in_thread(
            db_path,
            fn,
            refused=(ProposalValidationError, ProposalLimitError),
        )

    result = await dispatch_jsonrpc_async(
        payload,
        read_runner=_read_runner,
        write_runner=_write_runner if allow_proposals else None,
        allow_proposals=allow_proposals,
        settings=settings,
    )
    if result is None:
        return Response(status_code=202, headers=_MCP_HEADERS)
    return JSONResponse(status_code=200, content=result, headers=_MCP_HEADERS)
