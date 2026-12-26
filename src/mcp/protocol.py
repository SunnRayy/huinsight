"""Pure JSON-RPC 2.0 + MCP 2025-03-26 protocol dispatcher (sync and async transports, zero FastAPI)."""
from __future__ import annotations

import logging
import re
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Tuple

from src.database.connector import is_transient_conflict
from src.mcp import PROTOCOL_VERSION, SERVER_NAME, SUPPORTED_PROTOCOL_VERSIONS, server_version
from src.mcp._schemas import ALL_TOOL_NAMES, STRICT_TOOL_ARG_KEYS, list_tool_definitions
from src.mcp._serialize import safe_json_dumps
from src.mcp.proposals import ProposalError, ProposalLimitError, ProposalValidationError
from src.mcp.resources import ResourceNotFoundError, list_resources, read_resource
from src.mcp.tools import execute_read_tool, tool_propose_strategy_changes
from src.services.money.reporting import ReportingCurrencyError
from src.services.ratio_engine import RatioRequestError
from src.services.scenario_packs import ScenarioPackError, ScenarioPackNotFoundError
from src.services.valuation.d1_errors import D1ValidationError
from src.services.watchers._common import WatcherError

logger = logging.getLogger(__name__)

MAX_BATCH_SIZE = 20
MAX_BATCH_TOOL_CALLS = 5
_SAFE_ERR_CODE_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")

_SERVER_INSTRUCTIONS = (
    "Huinsight read-only portfolio analytics and draft-only strategy proposal server. "
    "All read tools wrap authoritative Phase 1-2 domain services with zero recalculation. "
    "Strategy proposals are staged as pending_review drafts for human confirmation and never modify live tables."
)

_DOMAIN_TOOL_ERRORS = (
    ReportingCurrencyError,
    D1ValidationError,
    ScenarioPackError,
    ScenarioPackNotFoundError,
    ProposalValidationError,
    ProposalLimitError,
    WatcherError,
    RatioRequestError,
    ValueError,
)

SyncRunner = Callable[[Callable[[Any], Any]], Any]
AsyncRunner = Callable[[Callable[[Any], Any]], Awaitable[Any]]


def jsonrpc_result(req_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def jsonrpc_error(req_id: Any, code: int, message: str, *, data: Any = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _tool_ok(text: str) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": False}


def _tool_error(exc: Exception) -> Dict[str, Any]:
    code = getattr(exc, "code", None)
    if not code:
        raw = str(exc).strip()
        code = raw if _SAFE_ERR_CODE_RE.fullmatch(raw) else "ERR_INVALID_TOOL_ARGUMENT"
    details = list(getattr(exc, "details", None) or [])
    if isinstance(exc, (ReportingCurrencyError, ScenarioPackError, ProposalError)):
        message = str(exc)
    else:
        message = str(code)
    payload = {"error": {"code": str(code), "message": message, "details": details}}
    return {"content": [{"type": "text", "text": safe_json_dumps(payload)}], "isError": True}


def _initialize_result(params: Mapping[str, Any]) -> Dict[str, Any]:
    requested = params.get("protocolVersion")
    negotiated = requested if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
    return {
        "protocolVersion": negotiated,
        "capabilities": {
            "tools": {"listChanged": False},
            "resources": {"subscribe": False, "listChanged": False},
        },
        "serverInfo": {"name": SERVER_NAME, "version": server_version()},
        "instructions": _SERVER_INSTRUCTIONS,
    }


def _parse_envelope(msg: Any) -> Tuple[Optional[Dict[str, Any]], bool, Any, str, Dict[str, Any]]:
    """Return ``(immediate_error, is_notification, req_id, method, params)``."""
    if not isinstance(msg, Mapping):
        return jsonrpc_error(None, -32600, "Invalid Request"), False, None, "", {}
    has_id = "id" in msg
    req_id = msg.get("id")
    if has_id and (isinstance(req_id, bool) or not isinstance(req_id, (str, int))):
        return jsonrpc_error(None, -32600, "Invalid Request"), False, None, "", {}
    if msg.get("jsonrpc") != "2.0":
        return jsonrpc_error(req_id if has_id else None, -32600, "Invalid Request"), False, None, "", {}
    method = msg.get("method")
    if not isinstance(method, str) or not method:
        return jsonrpc_error(req_id if has_id else None, -32600, "Invalid Request"), False, None, "", {}
    raw_params = msg.get("params")
    if raw_params is None:
        params: Dict[str, Any] = {}
    elif isinstance(raw_params, Mapping):
        params = dict(raw_params)
    else:
        return jsonrpc_error(req_id if has_id else None, -32602, "Invalid params: params_must_be_object"), False, None, "", {}
    return None, (not has_id), req_id, method, params


def _prepare_tool_call(
    req_id: Any,
    params: Mapping[str, Any],
    *,
    allow_proposals: bool,
) -> Tuple[Optional[Dict[str, Any]], str, Dict[str, Any]]:
    name = params.get("name")
    if not isinstance(name, str) or not name:
        return jsonrpc_error(req_id, -32602, "Invalid params: missing_tool_name"), "", {}
    if name not in ALL_TOOL_NAMES:
        return jsonrpc_error(req_id, -32602, "Invalid params: unknown_tool"), "", {}
    raw_args = params.get("arguments")
    if raw_args is None:
        args: Dict[str, Any] = {}
    elif isinstance(raw_args, Mapping):
        args = dict(raw_args)
    else:
        return jsonrpc_error(req_id, -32602, "Invalid params: arguments_must_be_object"), "", {}
    if name == "propose_strategy_changes" and not allow_proposals:
        return jsonrpc_error(req_id, -32003, "proposals_disabled_in_readonly_mode"), "", {}
    allowed_keys = STRICT_TOOL_ARG_KEYS.get(name)
    if allowed_keys is not None:
        unknown = [k for k in args if k not in allowed_keys]
        if unknown:
            return jsonrpc_error(req_id, -32602, "Invalid params: unknown_arguments"), "", {}
    return None, name, args


_KNOWN_DOMAIN_EXCEPTIONS = (
    ReportingCurrencyError,
    D1ValidationError,
    ScenarioPackError,
    ScenarioPackNotFoundError,
    ProposalValidationError,
    ProposalLimitError,
    WatcherError,
    RatioRequestError,
)


def _map_execution_error(req_id: Any, exc: Exception, *, is_tool_call: bool) -> Dict[str, Any]:
    if isinstance(exc, ResourceNotFoundError):
        return jsonrpc_error(req_id, -32002, "Resource not found", data={"uri": exc.uri})
    if is_transient_conflict(exc):
        return jsonrpc_error(req_id, -32001, "database_temporarily_busy")
    if is_tool_call and isinstance(exc, _DOMAIN_TOOL_ERRORS):
        if not isinstance(exc, _KNOWN_DOMAIN_EXCEPTIONS):
            raw = str(exc).strip()
            if not _SAFE_ERR_CODE_RE.fullmatch(raw):
                logger.warning("MCP unexpected ValueError during tool call", exc_info=True)
        return jsonrpc_result(req_id, _tool_error(exc))
    logger.exception("MCP internal error during request handling")
    return jsonrpc_error(req_id, -32603, f"Internal error ({type(exc).__name__})")


def handle_message(
    msg: Any,
    *,
    read_runner: SyncRunner,
    write_runner: Optional[SyncRunner] = None,
    allow_proposals: bool = False,
    settings: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Handle one parsed JSON-RPC 2.0 message synchronously (stdio transport)."""
    err, is_notif, req_id, method, params = _parse_envelope(msg)
    if err is not None:
        return None if is_notif else err
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if is_notif:
        return None
    if method == "initialize":
        return jsonrpc_result(req_id, _initialize_result(params))
    if method == "ping":
        return jsonrpc_result(req_id, {})
    if method == "tools/list":
        return jsonrpc_result(req_id, {"tools": list_tool_definitions(allow_proposals=allow_proposals)})
    if method == "resources/list":
        return jsonrpc_result(req_id, {"resources": list_resources()})
    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            return jsonrpc_error(req_id, -32602, "Invalid params: missing_resource_uri")
        try:
            res = read_runner(lambda db: read_resource(db, uri, settings=settings))
            return jsonrpc_result(req_id, res)
        except Exception as exc:
            return _map_execution_error(req_id, exc, is_tool_call=False)
    if method == "tools/call":
        prep_err, name, args = _prepare_tool_call(req_id, params, allow_proposals=allow_proposals)
        if prep_err is not None:
            return prep_err
        try:
            if name == "propose_strategy_changes":
                if write_runner is None:
                    return jsonrpc_error(req_id, -32003, "proposals_disabled_in_readonly_mode")
                text = write_runner(lambda db: safe_json_dumps(tool_propose_strategy_changes(db, args)))
            else:
                text = read_runner(lambda db: execute_read_tool(db, name, args, settings=settings))
            return jsonrpc_result(req_id, _tool_ok(text))
        except Exception as exc:
            return _map_execution_error(req_id, exc, is_tool_call=True)
    return jsonrpc_error(req_id, -32601, "Method not found")


async def handle_message_async(
    msg: Any,
    *,
    read_runner: AsyncRunner,
    write_runner: Optional[AsyncRunner] = None,
    allow_proposals: bool = False,
    settings: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Handle one parsed JSON-RPC 2.0 message asynchronously (Streamable HTTP transport)."""
    err, is_notif, req_id, method, params = _parse_envelope(msg)
    if err is not None:
        return None if is_notif else err
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if is_notif:
        return None
    if method == "initialize":
        return jsonrpc_result(req_id, _initialize_result(params))
    if method == "ping":
        return jsonrpc_result(req_id, {})
    if method == "tools/list":
        return jsonrpc_result(req_id, {"tools": list_tool_definitions(allow_proposals=allow_proposals)})
    if method == "resources/list":
        return jsonrpc_result(req_id, {"resources": list_resources()})
    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            return jsonrpc_error(req_id, -32602, "Invalid params: missing_resource_uri")
        try:
            res = await read_runner(lambda db: read_resource(db, uri, settings=settings))
            return jsonrpc_result(req_id, res)
        except Exception as exc:
            return _map_execution_error(req_id, exc, is_tool_call=False)
    if method == "tools/call":
        prep_err, name, args = _prepare_tool_call(req_id, params, allow_proposals=allow_proposals)
        if prep_err is not None:
            return prep_err
        try:
            if name == "propose_strategy_changes":
                if write_runner is None:
                    return jsonrpc_error(req_id, -32003, "proposals_disabled_in_readonly_mode")
                text = await write_runner(lambda db: safe_json_dumps(tool_propose_strategy_changes(db, args)))
            else:
                text = await read_runner(lambda db: execute_read_tool(db, name, args, settings=settings))
            return jsonrpc_result(req_id, _tool_ok(text))
        except Exception as exc:
            return _map_execution_error(req_id, exc, is_tool_call=True)
    return jsonrpc_error(req_id, -32601, "Method not found")


def _batch_refusal(batch: List[Any]) -> Optional[Dict[str, Any]]:
    """Refuse a whole batch before any of it runs. Tool calls query the database, so they have a lower cap."""
    if len(batch) == 0:
        return jsonrpc_error(None, -32600, "Invalid Request")
    if len(batch) > MAX_BATCH_SIZE:
        return jsonrpc_error(None, -32600, f"Batch size exceeds limit of {MAX_BATCH_SIZE}")
    calls = sum(1 for item in batch if isinstance(item, Mapping) and item.get("method") == "tools/call")
    if calls > MAX_BATCH_TOOL_CALLS:
        return jsonrpc_error(
            None, -32600,
            f"Batch has {calls} tools/call requests; the limit is {MAX_BATCH_TOOL_CALLS}. Split it into smaller batches",
            data={"code": "ERR_MCP_BATCH_TOOL_CALL_LIMIT", "limit": MAX_BATCH_TOOL_CALLS, "received": calls},
        )
    return None


def dispatch_jsonrpc(
    payload: Any,
    *,
    read_runner: SyncRunner,
    write_runner: Optional[SyncRunner] = None,
    allow_proposals: bool = False,
    settings: Optional[Dict[str, Any]] = None,
) -> Any:
    """Dispatch a single message or a JSON-RPC 2.0 batch synchronously."""
    if isinstance(payload, list):
        refusal = _batch_refusal(payload)
        if refusal is not None:
            return refusal
        responses: List[Dict[str, Any]] = []
        for item in payload:
            resp = handle_message(
                item,
                read_runner=read_runner,
                write_runner=write_runner,
                allow_proposals=allow_proposals,
                settings=settings,
            )
            if resp is not None:
                responses.append(resp)
        return responses if responses else None
    return handle_message(
        payload,
        read_runner=read_runner,
        write_runner=write_runner,
        allow_proposals=allow_proposals,
        settings=settings,
    )


async def dispatch_jsonrpc_async(
    payload: Any,
    *,
    read_runner: AsyncRunner,
    write_runner: Optional[AsyncRunner] = None,
    allow_proposals: bool = False,
    settings: Optional[Dict[str, Any]] = None,
) -> Any:
    """Dispatch a single message or a JSON-RPC 2.0 batch asynchronously."""
    if isinstance(payload, list):
        refusal = _batch_refusal(payload)
        if refusal is not None:
            return refusal
        responses: List[Dict[str, Any]] = []
        for item in payload:
            resp = await handle_message_async(
                item,
                read_runner=read_runner,
                write_runner=write_runner,
                allow_proposals=allow_proposals,
                settings=settings,
            )
            if resp is not None:
                responses.append(resp)
        return responses if responses else None
    return await handle_message_async(
        payload,
        read_runner=read_runner,
        write_runner=write_runner,
        allow_proposals=allow_proposals,
        settings=settings,
    )
