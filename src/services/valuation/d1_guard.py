"""Single-flight lock and limits of the D1 refresh (valuation-d1-engine.md A3), per process.

Separate from ``collector._refresh_lock`` and its daily count: the two refreshes never block each other.
"""
from __future__ import annotations

import math
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Dict, Iterator, List, Sequence, Tuple
from zoneinfo import ZoneInfo

from src.services.valuation import d1_config as cfg
from src.services.valuation.d1_errors import D1RateLimited, D1RefreshInProgress

_lock = threading.Lock()
_last_run: Dict[str, float] = {}              # unit → monotonic seconds of its last network run
_forced_runs: Tuple[date, int] = (date.min, 0)


@contextmanager
def single_flight() -> Iterator[None]:
    if not _lock.acquire(blocking=False):
        raise D1RefreshInProgress("a D1 refresh is already running")
    try:
        yield
    finally:
        _lock.release()


def _seconds_to_midnight() -> int:
    now = datetime.now(ZoneInfo(cfg.TIMEZONE))
    midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=now.tzinfo)
    return max(1, math.ceil((midnight - now).total_seconds()))


def admit(units: Sequence[str], *, forced: bool, today: date) -> List[str]:
    """The units whose 60 seconds are over. ``D1RateLimited`` when none is, or the day's forced runs are used
    up. A unit that never ran has nothing to wait for. Call with the lock held."""
    global _forced_runs
    now = time.monotonic()
    waits = {unit: cfg.KEY_COOLDOWN_SECONDS - (now - _last_run[unit]) if unit in _last_run else 0.0
             for unit in units}
    ready = [unit for unit in units if waits[unit] <= 0]
    if not ready:
        raise D1RateLimited(max(1, math.ceil(min(waits.values()))))
    if forced:
        used = _forced_runs[1] if _forced_runs[0] == today else 0
        if used >= cfg.forced_daily_limit():
            raise D1RateLimited(_seconds_to_midnight())
        _forced_runs = (today, used + 1)
    record(ready)
    return ready


def record(units: Sequence[str]) -> None:
    """Start the 60 seconds. Called when a run starts and again when its requests are done."""
    now = time.monotonic()
    for unit in units:
        _last_run[unit] = now


def reset_for_tests() -> None:
    global _forced_runs
    with _lock:
        _last_run.clear()
        _forced_runs = (date.min, 0)
