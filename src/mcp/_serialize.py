"""Safe JSON serialization and strict argument parsing for MCP tools and resources."""
from __future__ import annotations

import dataclasses
import json
import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Collection, Mapping, Optional

_ISO_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def scrub_json_value(value: Any) -> Any:
    """Recursively convert dataclasses, Decimals, dates, and non-finite floats to JSON-safe types."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        fval = float(value)
        return fval if math.isfinite(fval) else None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        to_dict = getattr(value, "to_dict", None)
        raw = to_dict() if callable(to_dict) else dataclasses.asdict(value)
        return scrub_json_value(raw)
    if isinstance(value, Mapping):
        return {str(k): scrub_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [scrub_json_value(item) for item in value]
    item_fn = getattr(value, "item", None)
    if callable(item_fn):
        return scrub_json_value(item_fn())
    return str(value)


def safe_json_dumps(value: Any) -> str:
    """Serialize any domain payload to UTF-8 JSON with strict allow_nan=False."""
    return json.dumps(scrub_json_value(value), ensure_ascii=False, allow_nan=False)


def parse_iso_day(raw: Any, *, code: str = "invalid_date") -> Optional[date]:
    """Parse an optional YYYY-MM-DD date string; raise ValueError(code) on invalid input."""
    if raw is None:
        return None
    if isinstance(raw, (bool, datetime)):
        raise ValueError(code)
    if isinstance(raw, date):
        return raw
    if not isinstance(raw, str):
        raise ValueError(code)
    text = raw.strip()
    if not text:
        return None
    if not _ISO_DAY_RE.fullmatch(text):
        raise ValueError(code)
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(code) from exc


def parse_bounded_int(
    raw: Any,
    *,
    default: int,
    low: int,
    high: int,
    code: str = "invalid_integer",
) -> int:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < low or raw > high:
        raise ValueError(code)
    return raw


def parse_bool(raw: Any, *, default: bool, code: str = "invalid_boolean") -> bool:
    if raw is None:
        return default
    if not isinstance(raw, bool):
        raise ValueError(code)
    return raw


def parse_enum(
    raw: Any,
    allowed: Collection[str],
    *,
    default: Optional[str] = None,
    code: str = "invalid_enum",
) -> str:
    if raw is None:
        if default is not None:
            return default
        raise ValueError(code)
    if not isinstance(raw, str):
        raise ValueError(code)
    cleaned = raw.strip()
    if not cleaned:
        if default is not None:
            return default
        raise ValueError(code)
    if cleaned not in allowed:
        raise ValueError(code)
    return cleaned
