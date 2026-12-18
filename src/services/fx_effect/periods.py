"""Periods of the currency effect (docs/api-specs/fx-effect.md A1, decision D8).

A period is two points. ``t0`` is a month end, the origin (``all``: before the first foreign
flow, V0 = 0) or the earlier sync snapshot; ``t1`` is a month end, *now* or the later sync
snapshot. Pure date arithmetic: no DB.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from typing import Optional

PERIODS = ("this_month", "ytd", "1y", "all", "since_last_sync")
GROUP_BYS = ("total", "account", "class", "asset")
SERIES_MIN_MONTHS, SERIES_MAX_MONTHS, SERIES_DEFAULT_MONTHS = 1, 60, 12


class PeriodError(ValueError):
    """A request the contract refuses (answered with HTTP 400)."""


@dataclass(frozen=True)
class Period:
    kind: str                 # one of PERIODS, or "custom"
    t0: Optional[date]        # month end; None for "all" (origin) and "since_last_sync"
    t1: Optional[date]        # month end; None = now (or the later snapshot for since_last_sync)


def month_end(day: date) -> date:
    return date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])


def is_month_end(day: date) -> bool:
    return day == month_end(day)


def previous_month_end(day: date) -> date:
    """Last day of the month before ``day``'s month."""
    first = day.replace(day=1)
    return month_end(date(first.year - 1, 12, 1) if first.month == 1 else
                     date(first.year, first.month - 1, 1))


def months_before(end: date, months: int) -> date:
    """The month end ``months`` calendar months before the month end ``end``."""
    index = end.year * 12 + end.month - 1 - months
    year, month = divmod(index, 12)
    return month_end(date(year, month + 1, 1))


def month_label(day: date) -> date:
    """The ``balance_sheet_monthly`` label of a month: its first day (values are month end)."""
    return day.replace(day=1)


def month_ends_between(t0: date, t1: date):
    """Month ends strictly after ``t0`` and strictly before ``t1``, oldest first."""
    out = []
    current = month_end(t0)
    if current <= t0:
        current = months_before(current, -1)
    while current < t1:
        out.append(current)
        current = months_before(current, -1)
    return out


def _parse_date(value: str, name: str) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise PeriodError(f"{name} is not a date (YYYY-MM-DD)") from exc


def resolve_period(period: Optional[str], from_: Optional[str], to: Optional[str],
                   today: date) -> Period:
    """The two points of a request; ``PeriodError`` for every 400 case of spec A3."""
    if from_ is not None or to is not None:
        if period is not None:
            raise PeriodError("give either period or from/to, not both")
        if from_ is None:
            raise PeriodError("to needs from")
        t0 = _parse_date(from_, "from")
        if not is_month_end(t0):
            raise PeriodError("from must be a month end")
        t1 = None
        if to is not None:
            t1 = _parse_date(to, "to")
            if not is_month_end(t1):
                raise PeriodError("to must be a month end")
            if t1 > today:
                raise PeriodError("to is in the future")
        if t0 >= (t1 or today):
            raise PeriodError("from must be before to")
        return Period("custom", t0, t1)
    kind = (period or "all").strip().lower()
    if kind not in PERIODS:
        raise PeriodError(f"period must be one of {', '.join(PERIODS)}")
    this_t0 = previous_month_end(today)
    if kind == "this_month":
        return Period(kind, this_t0, None)
    if kind == "ytd":
        return Period(kind, date(today.year - 1, 12, 31), None)
    if kind == "1y":
        return Period(kind, months_before(this_t0, 12), None)
    return Period(kind, None, None)  # all, since_last_sync


def validate_group_by(group_by: Optional[str]) -> str:
    value = (group_by or "total").strip().lower()
    if value not in GROUP_BYS:
        raise PeriodError(f"group_by must be one of {', '.join(GROUP_BYS)}")
    return value


def validate_months(months: Optional[int]) -> int:
    value = SERIES_DEFAULT_MONTHS if months is None else int(months)
    if not SERIES_MIN_MONTHS <= value <= SERIES_MAX_MONTHS:
        raise PeriodError(f"months must be {SERIES_MIN_MONTHS}-{SERIES_MAX_MONTHS}")
    return value
