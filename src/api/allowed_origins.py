"""Browser origins and Host names this API trusts (docs/api-specs/auth.md, "Request guard").

One module for CORS (``src/api/main.py``) and ``RequestGuardMiddleware``, so the two can never disagree.
``UIS_ALLOWED_ORIGIN`` may hold several origins, comma-separated: a Cloud Run service answers on two URL forms.
A ``*`` in it is ignored. It would switch off the cross-site check, and the bundled frontend is same-origin.
"""
from __future__ import annotations

import os
import re
from typing import FrozenSet, List, NamedTuple, Optional
from urllib.parse import urlsplit

#: CORS default when ``UIS_ALLOWED_ORIGIN`` is unset: the Vite dev server and the API itself, never ``*``.
LOCAL_DEV_ORIGINS = (
    "http://localhost:5003",
    "http://127.0.0.1:5003",
    "http://[::1]:5003",
    "http://localhost:8008",
    "http://127.0.0.1:8008",
    "http://[::1]:8008",
)
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
#: ``testserver`` is Starlette's TestClient host. A single-label name cannot be registered in public DNS.
_FIXED_HOSTS = LOOPBACK_HOSTS | {"testserver"}
_CLOUD_RUN_SUFFIX = ".run.app"
_DEFAULT_PORTS = {"http": 80, "https": 443}
_HOST_RE = re.compile(r"^(?:\[(?P<v6>[0-9A-Fa-f:.]+)\]|(?P<name>[A-Za-z0-9._-]+))(?::(?P<port>\d{1,5}))?$")


class Origin(NamedTuple):
    scheme: str
    host: str
    port: int


def parse_origin(raw: Optional[str]) -> Optional[Origin]:
    """``scheme://host[:port]`` with nothing after it, or ``None`` (``null``, a path, user info, a bad port)."""
    text = (raw or "").strip()
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname or parts.path or parts.query or parts.fragment:
        return None
    if parse_host(parts.netloc) is None:  # user info, spaces and other characters no browser sends
        return None
    return Origin(scheme, parts.hostname.lower().rstrip("."), port or _DEFAULT_PORTS[scheme])


def parse_host(raw: Optional[str]) -> Optional[str]:
    """Lower-case name of a Host header value without its port, or ``None`` when it is not a valid one."""
    match = _HOST_RE.match((raw or "").strip())
    if match is None:
        return None
    return (match.group("v6") or match.group("name")).lower().rstrip(".") or None


def _entries(env_name: str) -> List[str]:
    values = (part.strip().rstrip("/") for part in (os.getenv(env_name) or "").split(","))
    return [value for value in values if value and value != "*"]


def configured_origins() -> FrozenSet[Origin]:
    parsed = (parse_origin(value) for value in _entries("UIS_ALLOWED_ORIGIN"))
    return frozenset(origin for origin in parsed if origin is not None)


def cors_allow_origins() -> List[str]:
    """Value for ``CORSMiddleware(allow_origins=...)``."""
    return _entries("UIS_ALLOWED_ORIGIN") or list(LOCAL_DEV_ORIGINS)


def is_allowed_origin(raw: Optional[str]) -> bool:
    """Loopback on any port, or an origin listed in ``UIS_ALLOWED_ORIGIN``."""
    origin = parse_origin(raw)
    return origin is not None and (origin.host in LOOPBACK_HOSTS or origin in configured_origins())


def is_same_origin(raw_origin: Optional[str], raw_host: Optional[str]) -> bool:
    """The page was served by the very host it calls. Use only after ``is_allowed_host(raw_host)``.

    Needed because a Cloud Run service has two URL forms and ``UIS_ALLOWED_ORIGIN`` may name the other one.
    """
    origin = parse_origin(raw_origin)
    if origin is None or origin.scheme != "https":
        return False
    return origin == parse_origin(f"https://{(raw_host or '').strip()}")


def is_allowed_host(raw: Optional[str]) -> bool:
    """DNS-rebinding defence: a rebound page keeps the attacker's own name in ``Host``."""
    host = parse_host(raw)
    if host is None:
        return False
    if host in _FIXED_HOSTS or host.endswith(_CLOUD_RUN_SUFFIX):
        return True
    audience = parse_origin((os.getenv("UIS_SCHEDULER_AUDIENCE") or "").strip().rstrip("/"))
    names = {origin.host for origin in configured_origins()}
    if audience is not None:
        names.add(audience.host)
    return host in names
