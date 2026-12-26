"""Read what the owner typed: dates, amounts and text, or a ``LedgerError`` naming the field. No database."""
from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Optional

from src.services.light_ledger.clock import app_today
from src.services.light_ledger.errors import invalid

#: DECIMAL(20, n) holds 20 digits in all, so the whole part has 20 - n.
_DIGITS = 20
MEMO_MAX = 500


def parse_date(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise invalid("ERR_INVALID_DATE", f"{field} must be a date in the form YYYY-MM-DD.", field=field) from None


def past_or_today(value: Any, field: str) -> date:
    """A date the owner can have acted on: never after today in the owner's timezone."""
    day, today = parse_date(value, field), app_today()
    if day > today:
        raise invalid("ERR_FUTURE_DATE", f"{field} is in the future.", field=field, today=today.isoformat())
    return day


def parse_decimal(value: Any, field: str, places: int, *, positive: bool = False,
                  default: Optional[Decimal] = None) -> Decimal:
    """``value`` rounded half up to the column's ``places``; ``positive`` refuses 0, otherwise only a negative is."""
    if value is None or (isinstance(value, str) and not value.strip()):
        if default is not None:
            return default
        raise invalid("ERR_INVALID_AMOUNT", f"{field} is required.", field=field)
    if isinstance(value, bool):
        raise invalid("ERR_INVALID_AMOUNT", f"{field} must be a number.", field=field)
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise invalid("ERR_INVALID_AMOUNT", f"{field} must be a number.", field=field) from None
    if not number.is_finite() or abs(number) >= Decimal(10) ** (_DIGITS - places):
        raise invalid("ERR_INVALID_AMOUNT", f"{field} is out of range.", field=field)
    number = number.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    if number < 0 or (positive and number == 0):
        raise invalid("ERR_INVALID_AMOUNT",
                      f"{field} must be {'above zero' if positive else 'zero or more'}.", field=field)
    return number


def optional_decimal(value: Any, field: str, places: int) -> Optional[Decimal]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return parse_decimal(value, field, places)


def optional_text(value: Any, field: str, limit: int = MEMO_MAX) -> Optional[str]:
    text = str(value).strip() if value is not None else ""
    if len(text) > limit:
        raise invalid("ERR_TEXT_TOO_LONG", f"{field} is longer than {limit} characters.", field=field)
    return text or None
