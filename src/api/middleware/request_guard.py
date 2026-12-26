"""Outermost middleware: Host and Origin checks, and a byte limit on every request body.

Pure ASGI, not ``BaseHTTPMiddleware``: it has to count the body while it streams in, before any code buffers
it. ``POST /auth/login`` is public, so without this limit anybody could make the server hold a body of any size.
Contract: docs/api-specs/auth.md, "Request guard".
"""
from __future__ import annotations

import logging
import re
from typing import Any, Awaitable, Callable, Dict, List, MutableMapping, Optional, Tuple

from starlette.responses import JSONResponse

from src.api import allowed_origins

logger = logging.getLogger(__name__)

Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]

KIB = 1024
MIB = 1024 * KIB

DEFAULT_BODY_LIMIT = 1 * MIB
UPLOAD_BODY_LIMIT = 30 * MIB
BODY_LIMITS: Dict[str, int] = {
    "/auth/login": 4 * KIB,
    "/mcp": 256 * KIB,
    "/memo-import/propose-json": 512 * KIB,
    "/memo-import/parse": 2 * MIB,
}
#: Every route that takes a file. tests/api/test_request_guard.py fails when a new UploadFile route is missing here.
UPLOAD_PATHS = re.compile(
    r"^/(?:settings/sources/upload/[^/]+"
    r"|settings/import-adapters/[^/]+/upload"
    r"|intake/batches/[^/]+/files"
    r"|performance/ttfund-cli-import)$"
)
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def route_path(path: str) -> str:
    """Path without the ``/api`` mount prefix and trailing slashes, so no spelling gets a looser limit."""
    if path == "/api" or path.startswith("/api/"):
        path = path[4:]
    return path.rstrip("/") or "/"


def body_limit(path: str) -> int:
    clean = route_path(path)
    if clean in BODY_LIMITS:
        return BODY_LIMITS[clean]
    return UPLOAD_BODY_LIMIT if UPLOAD_PATHS.match(clean) else DEFAULT_BODY_LIMIT


def _header_values(scope: MutableMapping[str, Any], name: bytes) -> List[str]:
    return [value.decode("latin-1") for key, value in scope.get("headers") or [] if key.lower() == name]


def _size_text(limit: int) -> str:
    return f"{limit // MIB} MiB" if limit >= MIB else f"{limit // KIB} KiB"


class RequestGuardMiddleware:
    """Add this LAST (``add_middleware`` wraps outward), so it runs before auth, CORS and body parsing."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: MutableMapping[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        origins = _header_values(scope, b"origin")
        refusal = self._refuse_source(scope, origins)
        limit = body_limit(scope["path"])
        if refusal is None and self._declared_length(scope) > limit:
            refusal = (413, "PAYLOAD_TOO_LARGE", f"Request body exceeds the {_size_text(limit)} limit")
        if refusal is not None:
            await self._send_error(scope, receive, send, origins, *refusal)
            return
        await self._run_counted(scope, receive, send, origins, limit)

    @staticmethod
    def _refuse_source(scope: MutableMapping[str, Any], origins: List[str]) -> Optional[Tuple[int, str, str]]:
        hosts = _header_values(scope, b"host")
        # No Host at all is an HTTP/1.0 client, never a browser, so it cannot be a rebound page.
        if len(hosts) > 1 or (hosts and not allowed_origins.is_allowed_host(hosts[0])):
            return 400, "HOST_NOT_ALLOWED", "Host header is not allowed"
        if not origins:
            return None  # CLI, curl, Cloud Scheduler and desktop MCP clients send no Origin
        allowed = len(origins) == 1 and allowed_origins.is_allowed_origin(origins[0])
        if route_path(scope["path"]) == "/mcp":
            # MCP 2025-03-26 Streamable HTTP: the server MUST validate Origin on every connection.
            return None if allowed else (403, "ORIGIN_NOT_ALLOWED", "Origin is not allowed")
        if scope["method"] not in _UNSAFE_METHODS or allowed:
            return None
        if len(origins) == 1 and allowed_origins.is_same_origin(origins[0], hosts[0] if hosts else None):
            return None
        return 403, "ORIGIN_NOT_ALLOWED", "Origin is not allowed"

    @staticmethod
    def _declared_length(scope: MutableMapping[str, Any]) -> int:
        sizes = [int(value) for value in _header_values(scope, b"content-length") if value.strip().isdigit()]
        return max(sizes, default=0)

    async def _run_counted(self, scope: MutableMapping[str, Any], receive: Receive, send: Send,
                           origins: List[str], limit: int) -> None:
        received = 0
        started = False
        cut_off = False

        async def counted_receive() -> Message:
            nonlocal received, cut_off
            if cut_off:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] != "http.request":
                return message
            received += len(message.get("body") or b"")
            if received <= limit:
                return message
            cut_off = True
            if not started:
                # Answer from here: FastAPI turns an exception raised while it reads the body into a 400.
                await self._send_error(scope, receive, send, origins, 413, "PAYLOAD_TOO_LARGE",
                                       f"Request body exceeds the {_size_text(limit)} limit")
            return {"type": "http.disconnect"}

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if cut_off and not started:
                return  # the 413 is already out; drop whatever the app says about the cut-off body
            started = True
            await send(message)

        try:
            await self.app(scope, counted_receive, guarded_send)
        except Exception:
            if not cut_off or started:
                raise

    async def _send_error(self, scope: MutableMapping[str, Any], receive: Receive, send: Send,
                          origins: List[str], status: int, code: str, message: str) -> None:
        logger.warning("REQUEST_GUARD refused method=%s status=%d reason=%s", scope["method"], status, code)
        headers = {"Connection": "close"} if status == 413 else {}
        if len(origins) == 1 and allowed_origins.is_allowed_origin(origins[0]):
            # Outside CORSMiddleware, so an allowed page would otherwise see only a network error.
            headers.update({"Access-Control-Allow-Origin": origins[0], "Access-Control-Allow-Credentials": "true",
                            "Vary": "Origin"})
        response = JSONResponse(status_code=status, content={"error": {"code": code, "message": message}},
                                headers=headers)
        await response(scope, receive, send)
