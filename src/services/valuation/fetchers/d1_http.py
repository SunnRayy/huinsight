"""One GET for the D1 fetchers: the run's time budget decides every wait (valuation-d1-engine.md F5).

The shared client's own retries are off here. It would obey a ``Retry-After`` of any length, and one source
could then hold the whole run for hours.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, Optional, Sequence

import requests

from src.services.valuation import d1_config as cfg
from src.services.valuation.d1_errors import D1FetchError
from src.utils.http_client import http_get

logger = logging.getLogger(__name__)


class RunBudget:
    """Time left for one refresh, shared by its threads. Only read after it is created."""

    def __init__(self, seconds: float = cfg.RUN_BUDGET_SECONDS, *,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self._clock, self._sleep = clock, sleep
        self._deadline = clock() + seconds

    def remaining(self) -> float:
        return self._deadline - self._clock()

    def read_timeout(self, limit: float) -> float:
        """The timeout for the next request, cut to what is left."""
        left = self.remaining()
        if left < cfg.MIN_REQUEST_SECONDS:
            raise D1FetchError("budget_exhausted", f"{left:.0f}s left")
        return min(limit, left)

    def sleep(self, seconds: float) -> None:
        if seconds >= self.remaining():
            raise D1FetchError("budget_exhausted", f"no room to wait {seconds:.0f}s")
        self._sleep(seconds)


def d1_get(url: str, *, source: str, budget: RunBudget, headers: Optional[Dict[str, str]] = None,
           params: Optional[Dict[str, Any]] = None, limit_statuses: Sequence[int] = (429,),
           limit_waits: Sequence[float] = ()) -> requests.Response:
    """A response below 400, or ``D1FetchError``.

    ``limit_statuses`` mean "too many requests": each of ``limit_waits`` buys one more try. A timeout,
    connection error or 5xx is tried once more after a short wait.
    """
    waits = iter(limit_waits)
    retried = False
    while True:
        read = budget.read_timeout(cfg.READ_TIMEOUT[source])
        transient = True
        try:
            response = http_get(url, timeout=(min(cfg.CONNECT_TIMEOUT, read), read), headers=headers,
                                params=params, retry_statuses=False, respect_retry_after=False,
                                retry_connection=False)
        except requests.Timeout as exc:
            code, detail = "timeout", type(exc).__name__
        except requests.RequestException as exc:
            code, detail = "network_error", type(exc).__name__
        else:
            status = response.status_code
            if status < 400:
                return response
            code, detail = "http_error", f"HTTP {status}"
            if status in limit_statuses:
                wait = next(waits, None)
                if wait is None:
                    raise D1FetchError("rate_limited", f"{source} {detail}")
                logger.info("D1 %s: %s, waiting %.0fs", source, detail, wait)
                budget.sleep(wait)
                continue
            transient = status >= 500
        if retried or not transient:
            raise D1FetchError(code, f"{source} {detail}")
        retried = True
        budget.sleep(cfg.RETRY_WAIT_SECONDS)


def json_body(response: requests.Response, source: str) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise D1FetchError("bad_payload", f"{source}: not JSON") from exc
