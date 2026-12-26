"""Input checks and JSON types shared by the D1 services (valuation-d1-engine.md A4–A6).

Checks raise ``D1ValidationError`` with a code the page can show. Outputs are plain JSON types, so an MCP
tool can return a service result as it is.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from src.services.valuation import d1_config as cfg
from src.services.valuation.d1_errors import D1ValidationError


def shanghai_today() -> date:
    return datetime.now(ZoneInfo(cfg.TIMEZONE)).date()


def shanghai_day(utc_naive: Optional[datetime]) -> Optional[date]:
    """The Asia/Shanghai day of a stored UTC timestamp."""
    if utc_naive is None:
        return None
    return utc_naive.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(cfg.TIMEZONE)).date()


def check_number(value: Any, code: str, *, above: Optional[float] = None, low: Optional[float] = None,
                 high: Optional[float] = None) -> float:
    if isinstance(value, bool):
        raise D1ValidationError(code)
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise D1ValidationError(code)
    if (not math.isfinite(number) or (above is not None and number <= above)
            or (low is not None and number < low) or (high is not None and number > high)):
        raise D1ValidationError(code)
    return number


def check_day(value: Any, code: str) -> date:
    if isinstance(value, datetime):
        raise D1ValidationError(code)
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise D1ValidationError(code)


def check_notes(value: Any) -> Optional[str]:
    """Kept as typed, apart from outer spaces."""
    if value is None:
        return None
    text = str(value).strip()
    if len(text) > cfg.MAX_NOTES_CHARS:
        raise D1ValidationError("notes_too_long")
    return text or None


def as_float(value: Any, digits: Optional[int] = None) -> Optional[float]:
    if value is None:
        return None
    return float(value) if digits is None else round(float(value), digits)


def iso_day(value: Optional[date]) -> Optional[str]:
    return None if value is None else value.isoformat()


def iso_utc(value: Optional[datetime]) -> Optional[str]:
    """A stored UTC timestamp with its zone: ``2026-12-23T01:05:12+00:00``."""
    return None if value is None else value.replace(tzinfo=timezone.utc).isoformat()
