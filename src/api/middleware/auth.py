from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
from typing import Literal, Optional, Tuple

import bcrypt
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from src.api import bcrypt_pool, stream_tickets, token_cache

logger = logging.getLogger(__name__)

# Matches POST /settings/sources/fetch/<reader> with or without /api prefix.
# Anchored; single path segment (no further slashes) for the reader name.
_IS_SCHEDULER_FETCH_PATH = re.compile(r"^(/api)?/settings/sources/fetch/[^/]+$")

# The ONLY paths the agent token reaches (docs/api-specs/agent-sync.md). Exact match:
# no prefix, trailing-slash or case variants. On these paths the agent token is the
# only credential; everywhere else the X-UIS-Agent-Token header is never read.
AGENT_SYNC_PATHS = frozenset({
    "/agent/sync/start",
    "/api/agent/sync/start",
    "/agent/sync/status",
    "/api/agent/sync/status",
})
AGENT_TOKEN_MIN_LENGTH = 32

# The ONLY paths the dedicated UIS_MCP_TOKEN reaches (docs/api-specs/mcp-and-scenario-packs.md A6).
# Exact match only: no trailing-slash or subpath variants.
MCP_PATHS = frozenset({"/mcp", "/api/mcp"})
MCP_TOKEN_MIN_LENGTH = 32
_mcp_misconfigured_warned = False


def agent_token_check(headers) -> str:
    """'disabled' (UIS_AGENT_TOKEN unset/empty/short), 'unauthorized' or 'ok'."""
    # Stripped: a secret saved with a trailing newline could never match a header value.
    expected = (os.getenv("UIS_AGENT_TOKEN") or "").strip()
    if len(expected) < AGENT_TOKEN_MIN_LENGTH:
        return "disabled"
    given = headers.get("x-uis-agent-token") or ""
    if given and hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8")):
        return "ok"
    return "unauthorized"


def clear_token_cache() -> None:
    """Forget verified bearer tokens. Called on password change and logout-all, and between tests."""
    token_cache.clear()


def auth_enabled() -> bool:
    """Cloud mode or an owner token: either one alone makes the MCP endpoint require its own token."""
    return bool(os.getenv("UIS_AUTH_TOKEN") or os.getenv("UIS_GCS_BUCKET"))


def mcp_token_check(headers) -> Literal["unset", "misconfigured", "unauthorized", "ok"]:
    """4-state MCP bearer-token verdict. ``misconfigured``: under 32 characters, or a copy of UIS_AUTH_TOKEN."""
    global _mcp_misconfigured_warned
    expected = (os.getenv("UIS_MCP_TOKEN") or "").strip()
    if not expected:
        return "unset"
    owner = (os.getenv("UIS_AUTH_TOKEN") or "").strip()
    is_owner_token = hmac.compare_digest(expected.encode("utf-8"), owner.encode("utf-8"))
    if len(expected) < MCP_TOKEN_MIN_LENGTH or is_owner_token:
        if not _mcp_misconfigured_warned:
            _mcp_misconfigured_warned = True
            logger.warning(
                "UIS_MCP_TOKEN must have at least %d characters and differ from UIS_AUTH_TOKEN; "
                "failing closed on MCP endpoints",
                MCP_TOKEN_MIN_LENGTH,
            )
        return "misconfigured"
    auth = headers.get("authorization") or headers.get("Authorization") or ""
    if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].encode("utf-8"), expected.encode("utf-8")):
        return "ok"
    return "unauthorized"


class BearerTokenMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Use raw ASGI scope["path"] (what FastAPI routing matches), never request.url.path,
        # which can be forged via a crafted Host header (e.g. Host: h/api/mcp? or Host: h/health?).
        path = request.scope["path"]

        # Agent sync paths decide alone, before the dev-mode pass-through and every
        # other carve-out: the owner bearer token is not accepted here.
        if path in AGENT_SYNC_PATHS:
            verdict = agent_token_check(request.headers)
            if verdict == "disabled":
                return JSONResponse(status_code=404, content={"detail": "Not Found"})
            if verdict != "ok":
                if path.endswith("/start"):
                    logger.warning("AGENT_SYNC start refused reason=ERR_UNAUTHORIZED")
                return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
            return await call_next(request)

        # Remote MCP Streamable HTTP paths decide BEFORE dev pass-through and BEFORE
        # the non-/api/ GET SPA-shell exemption. A short/misconfigured UIS_MCP_TOKEN
        # always fails closed (never falls into local dev pass-through).
        if path in MCP_PATHS:
            if request.method == "OPTIONS":
                return await call_next(request)
            verdict = mcp_token_check(request.headers)
            if verdict == "ok" or (verdict == "unset" and not auth_enabled()):
                return await call_next(request)
            if verdict in ("unset", "misconfigured") and auth_enabled():
                # Never fall back to the owner password: it opens the whole API, this token only the MCP tools.
                return JSONResponse(
                    status_code=503,
                    content={"error": {
                        "code": "MCP_TOKEN_NOT_CONFIGURED",
                        "message": "The MCP endpoint is off: set UIS_MCP_TOKEN (32 or more characters, "
                                   "different from the login password) on the server.",
                    }},
                )
            return JSONResponse(
                status_code=401,
                content={"detail": "Unauthorized"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Local dev mode: if UIS_AUTH_TOKEN is not set, pass all requests
        if not os.getenv("UIS_AUTH_TOKEN"):
            return await call_next(request)

        # OPTIONS always passes (CORS preflight)
        if request.method == "OPTIONS":
            return await call_next(request)

        # Health checks always pass (no auth required)
        if path in ("/health", "/health/deep"):
            return await call_next(request)

        # Login endpoint passes without token (bootstraps auth)
        if request.method == "POST" and path in ("/auth/login", "/api/auth/login"):
            return await call_next(request)

        # SSE endpoint: accept ?ticket=<ticket> query param (EventSource can't set headers).
        # The ticket is issued by POST /sync/stream-ticket (requires normal Bearer auth),
        # so the password never appears in the URL.  A leaked ticket is time-limited and
        # grants only this read-only log stream — not general API access.
        if request.method == "GET" and path in ("/api/sync/stream", "/sync/stream"):
            ticket = request.query_params.get("ticket")
            if ticket and stream_tickets.validate(ticket):
                return await call_next(request)
            return JSONResponse(
                status_code=401,
                content={"detail": "Unauthorized"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # SPA shell and static assets (non-/api/ GETs) pass always
        if request.method == "GET" and not path.startswith("/api/"):
            return await call_next(request)

        # Cloud Scheduler OIDC carve-out: accept a Google-signed OIDC token from the
        # scheduler service account for the IBKR fetch path ONLY. Falls through to the
        # normal password-bearer check on any failure (so the owner's UI trigger still
        # works on this path).
        if request.method == "POST" and _IS_SCHEDULER_FETCH_PATH.match(path):
            sa_email = os.getenv("UIS_SCHEDULER_SA_EMAIL")
            audience = os.getenv("UIS_SCHEDULER_AUDIENCE")
            oidc_header = request.headers.get("authorization", "")
            if sa_email and audience and oidc_header.startswith("Bearer "):
                if await self._validate_oidc_async(oidc_header[7:], sa_email, audience):
                    return await call_next(request)
            # else: fall through to normal bearer validation below

        # All other requests: require valid Authorization header
        auth_header = request.headers.get("authorization", "")
        if not auth_header.startswith("Bearer "):
            return JSONResponse(
                status_code=401,
                content={"detail": "Unauthorized"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        raw_token = auth_header[7:]
        if not await self._validate_token_async(raw_token):
            return JSONResponse(
                status_code=401,
                content={"detail": "Unauthorized"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        return await call_next(request)

    async def _validate_token_async(self, token: str) -> bool:
        """A token verified in the last minutes passes at once; any other goes to the bcrypt threads,
        so a password check never stalls other requests."""
        if self._is_cached(token):
            return True
        return await bcrypt_pool.run(self._validate_token, token)

    @staticmethod
    def _split_token(token: str) -> Optional[Tuple[str, int]]:
        """``<password>.<version>`` -> its parts, or None for any other shape."""
        password, dot, version = token.rpartition(".")
        if not dot:
            return None
        try:
            return password, int(version)
        except ValueError:
            return None

    def _is_cached(self, token: str) -> bool:
        from src.api import auth_cache
        creds = auth_cache.get()
        parts = self._split_token(token)
        if creds is None or not creds.configured or creds.password_hash is None or parts is None:
            return False
        return parts[1] == creds.token_version and token_cache.contains(
            creds.password_hash, creds.token_version, token)

    def _validate_token(self, token: str) -> bool:
        """Validate bearer token against the in-memory credential cache.

        Format: ``<password>.<version>`` (versioned) or legacy plain token.
        Reads ONLY from the cache — never opens a DB connection — so this
        method is safe to call while a sync holds a read-write DuckDB connection.
        """
        from src.api import auth_cache
        creds = auth_cache.get()
        if creds is None:
            return False  # Cache not yet populated → fail closed

        if "." not in token:
            # Legacy format (no version separator).
            # Accept only when no credentials are configured; in that case fall
            # back to the plain UIS_AUTH_TOKEN env-var value.
            if creds.configured:
                return False  # Credentials exist → reject legacy tokens
            expected = os.getenv("UIS_AUTH_TOKEN", "")
            return bool(expected) and hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))

        parts = self._split_token(token)
        if parts is None:
            return False
        password, version = parts

        if not creds.configured or creds.password_hash is None:
            return False  # Versioned token but no credentials → reject (fail-closed)
        if version != creds.token_version:
            return False
        if token_cache.contains(creds.password_hash, version, token):
            return True

        try:
            valid = bcrypt.checkpw(password.encode(), creds.password_hash.encode())
        except (ValueError, TypeError):
            return False  # Malformed stored hash → reject, not 500
        if valid:
            token_cache.remember(creds.password_hash, version, token)
        return valid

    async def _validate_oidc_async(self, token: str, sa_email: str, audience: str) -> bool:
        """Run the blocking OIDC verify off the event loop so the cert-fetch network
        call never stalls other concurrent requests."""
        return await asyncio.get_event_loop().run_in_executor(
            None, self._validate_oidc, token, sa_email, audience
        )

    def _validate_oidc(self, token: str, expected_sa_email: str, audience: str) -> bool:
        """Validate a Google-signed OIDC id_token from the Cloud Scheduler SA.
        Network-only (no DB). Returns False on any failure (fail-closed)."""
        try:
            from google.auth.transport import requests as g_requests  # noqa: PLC0415
            from google.oauth2 import id_token  # noqa: PLC0415
        except ImportError:
            return False
        try:
            claims = id_token.verify_oauth2_token(token, g_requests.Request(), audience=audience)
        except Exception:
            return False
        # The security boundary is: Google-signed token (verify_oauth2_token) + audience
        # match (enforced above) + the SA email. email_verified is belt-and-suspenders;
        # Google may emit it as a bool, the string "true", or omit it for SA tokens, so
        # reject only when it is explicitly false — never silently 401 a valid scheduler.
        verified = claims.get("email_verified", True)
        if isinstance(verified, str):
            verified = verified.strip().lower() == "true"
        return bool(verified) and claims.get("email") == expected_sa_email
