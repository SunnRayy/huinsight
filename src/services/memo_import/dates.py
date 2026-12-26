"""Field-direction-aware year-less date normalization for extracted memo proposals."""
from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Tuple

from src.services.light_ledger.clock import app_today

_FULL_SLASH_RE = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$")
_FULL_CN_RE = re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})[日号]?$")
_YEARLESS_SEP_RE = re.compile(r"^(\d{1,2})[-/](\d{1,2})$")
_YEARLESS_CN_RE = re.compile(r"^(\d{1,2})月(\d{1,2})[日号]?$")

FORWARD_DATE_FIELDS: Dict[str, Tuple[str, ...]] = {
    "obligation": ("due_date",),
    "cash_earmark": ("deadline_date",),
    "asset_thesis": ("next_review_date",),
    "deviation_exemption": ("expires_on",),
}

BACKWARD_DATE_FIELDS: Dict[str, Tuple[str, ...]] = {
    "valuation_anchor": ("denominator_as_of",),
}


def _date_with_leap_guard(
    year: int, month: int, day: int, field_name: str, warnings: List[str]
) -> Optional[date]:
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    if month == 2 and day == 29 and not calendar.isleap(year):
        clamped = date(year, 2, 28)
        warnings.append(f"leap_day_clamped:{field_name}:{clamped.isoformat()}")
        return clamped
    max_day = calendar.monthrange(year, month)[1]
    if day > max_day:
        return None
    return date(year, month, day)


def _resolve_yearless_date(
    raw: str,
    memo_date: date,
    *,
    direction: str,
    field_name: str,
    warnings: List[str],
) -> Optional[date]:
    text = raw.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    m_full = _FULL_SLASH_RE.fullmatch(text) or _FULL_CN_RE.fullmatch(text)
    if m_full:
        try:
            return date(int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3)))
        except ValueError:
            return None
    m_sep = _YEARLESS_SEP_RE.fullmatch(text)
    m_cn = _YEARLESS_CN_RE.fullmatch(text) if not m_sep else None
    m = m_sep or m_cn
    if not m:
        return None
    month, day = int(m.group(1)), int(m.group(2))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None

    memo_md = (memo_date.month, memo_date.day)
    target_md = (month, day)
    if direction == "forward":
        target_year = memo_date.year if target_md >= memo_md else memo_date.year + 1
    else:
        target_year = memo_date.year if target_md <= memo_md else memo_date.year - 1
    return _date_with_leap_guard(target_year, month, day, field_name, warnings)


def normalize_extracted_dates(
    entity_type: str,
    payload: Mapping[str, Any],
    memo_date: date,
    *,
    today: Optional[date] = None,
) -> Tuple[Dict[str, Any], List[str]]:
    """Normalize year-less dates with field-direction awareness and past-deadline warnings."""
    on = today or app_today()
    out = dict(payload)
    warnings: List[str] = []

    for field_name in FORWARD_DATE_FIELDS.get(entity_type, ()):
        raw = out.get(field_name)
        if not isinstance(raw, str) or not raw.strip():
            continue
        resolved = _resolve_yearless_date(
            raw, memo_date, direction="forward", field_name=field_name, warnings=warnings
        )
        if resolved is not None:
            out[field_name] = resolved.isoformat()
            if resolved < on:
                warnings.append(f"extracted_date_in_past:{entity_type}:{resolved.isoformat()}")

    for field_name in BACKWARD_DATE_FIELDS.get(entity_type, ()):
        raw = out.get(field_name)
        if not isinstance(raw, str) or not raw.strip():
            continue
        resolved = _resolve_yearless_date(
            raw, memo_date, direction="backward", field_name=field_name, warnings=warnings
        )
        if resolved is not None:
            out[field_name] = resolved.isoformat()

    return out, warnings
