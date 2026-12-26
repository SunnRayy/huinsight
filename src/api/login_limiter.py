"""Failed-login limit per client: a sliding window in memory, at most ``MAX_CLIENTS`` clients.

One process serves the app (Cloud Run ``max-instances=1``), so process memory is enough. An attempt is counted
before the password check and forgotten when it succeeds, so parallel guesses cannot pass the limit together.
"""
from __future__ import annotations

import ipaddress
import math
import os
import threading
import time
from collections import OrderedDict, deque
from typing import Deque, Optional

from starlette.requests import Request

MAX_FAILURES = 10
WINDOW_SECONDS = 60.0
MAX_CLIENTS = 1024

_attempts: "OrderedDict[str, Deque[float]]" = OrderedDict()  # least recently active client first
_lock = threading.Lock()


def client_key(request: Request) -> str:
    """Caller address. IPv6 is grouped by /64, the block one subscriber controls."""
    raw = request.client.host if request.client else "unknown"
    if os.getenv("K_SERVICE") or os.getenv("UIS_GCS_BUCKET"):
        # Google's front end appends the real address as the LAST entry; earlier ones are the caller's own text.
        forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[-1].strip()
        raw = forwarded or raw
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return raw[:64]
    if address.version == 6:
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


def _drop_expired(now: float) -> None:
    for key in [k for k, times in _attempts.items() if not times or times[-1] <= now - WINDOW_SECONDS]:
        del _attempts[key]


def begin_attempt(key: str) -> Optional[int]:
    """Count one attempt. ``None`` = go on; a number = refuse, and allow a retry after that many seconds."""
    now = time.monotonic()
    with _lock:
        times = _attempts.get(key)
        if times is None:
            if len(_attempts) >= MAX_CLIENTS:
                _drop_expired(now)
            while len(_attempts) >= MAX_CLIENTS:
                _attempts.popitem(last=False)
            times = _attempts[key] = deque()
        while times and times[0] <= now - WINDOW_SECONDS:
            times.popleft()
        _attempts.move_to_end(key)
        if len(times) >= MAX_FAILURES:
            return max(1, math.ceil(times[0] + WINDOW_SECONDS - now))
        times.append(now)
        return None


def succeeded(key: str) -> None:
    """The password was right: forget this client's failures."""
    with _lock:
        _attempts.pop(key, None)


def reset_for_tests() -> None:
    with _lock:
        _attempts.clear()


def tracked_clients() -> int:
    with _lock:
        return len(_attempts)
