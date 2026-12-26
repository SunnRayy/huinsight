"""Shared resilient HTTP client for all external data fetches.

Provides a module-level requests.Session with automatic retry/backoff
(2 retries, 0.5s backoff, on 429/5xx) and connection pooling.

Usage
-----
    from src.utils.http_client import http_get

    resp = http_get("https://example.com/api/data", timeout=15)
    data = resp.json()
"""

from __future__ import annotations

import logging
import threading
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

# Browser-like User-Agent required by some APIs (CNN, goldprice.org) that
# block the default python-requests UA with 403/418 responses.
_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

_DEFAULT_TIMEOUT = 15  # seconds — allows 2 retries within a 45s window

# Thread-local storage so each thread gets its own Sessions (thread-safe), one per set of retry options.
_local = threading.local()


def _capped_retry(max_retry_after: float) -> type[Retry]:
    """A Retry class that waits at most ``max_retry_after`` seconds for a ``Retry-After`` header."""

    class CappedRetry(Retry):
        def get_retry_after(self, response: Any) -> float | None:
            seconds = super().get_retry_after(response)
            return None if seconds is None else min(seconds, max_retry_after)

    return CappedRetry


def _build_retry(
    retry_statuses: bool,
    respect_retry_after: bool,
    max_retry_after: float | None,
    retry_connection: bool,
) -> Retry:
    retry_class = Retry if max_retry_after is None else _capped_retry(max_retry_after)
    options: dict[str, Any] = {}
    if not retry_connection:
        # connect=0 / other=0 fail at the first error; read=False keeps a read timeout a ReadTimeout.
        options.update(connect=0, read=False, other=0)
    return retry_class(
        total=2,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504] if retry_statuses else [],
        allowed_methods={"GET", "POST"},
        # urllib3 retries 413/429/503 that carry Retry-After even when they are not in the list above.
        respect_retry_after_header=respect_retry_after and retry_statuses,
        raise_on_status=False,
        **options,
    )


def get_session(
    *,
    retry_statuses: bool = True,
    respect_retry_after: bool = True,
    max_retry_after: float | None = None,
    retry_connection: bool = True,
) -> requests.Session:
    """Return this thread's resilient Session for these retry options, creating it if needed."""
    key = (retry_statuses, respect_retry_after, max_retry_after, retry_connection)
    sessions = _local.__dict__.setdefault("sessions", {})
    if key not in sessions:
        adapter = HTTPAdapter(
            max_retries=_build_retry(*key),
            pool_connections=10,
            pool_maxsize=20,
        )
        session = requests.Session()
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        session.headers.update({"User-Agent": _BROWSER_UA})
        sessions[key] = session
    return sessions[key]


def http_get(
    url: str,
    *,
    timeout: float | tuple[float, float] = _DEFAULT_TIMEOUT,
    headers: dict[str, str] | None = None,
    retry_statuses: bool = True,
    respect_retry_after: bool = True,
    max_retry_after: float | None = None,
    retry_connection: bool = True,
    **kwargs: Any,
) -> requests.Response:
    """Perform a GET request using the resilient session.

    With the defaults a transient 429/5xx or connection error is retried up to 2 times and a
    ``Retry-After`` header is obeyed **without a limit**, so one 429 can hold the call for hours. A caller
    with its own time budget switches the retries off and does its own waiting.

    Parameters
    ----------
    url:
        The URL to fetch.
    timeout:
        Read timeout in seconds (default 15), or ``(connect, read)``.
    headers:
        Extra headers to merge with the default browser UA.
    retry_statuses:
        False: a 429 or 5xx is returned at once.
    respect_retry_after:
        False: retries use the backoff only and ignore ``Retry-After``.
    max_retry_after:
        Longest wait, in seconds, a ``Retry-After`` header may ask for. None: no limit.
    retry_connection:
        False: a connection error or timeout is raised at once.
    **kwargs:
        Forwarded to ``session.get``.
    """
    session = get_session(retry_statuses=retry_statuses, respect_retry_after=respect_retry_after,
                          max_retry_after=max_retry_after, retry_connection=retry_connection)
    merged_headers = {}
    if headers:
        merged_headers.update(headers)
    return session.get(url, timeout=timeout, headers=merged_headers or None, **kwargs)
