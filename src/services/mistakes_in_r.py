"""The mistakes log's cost shown in the reporting currency R (text-outputs-currency.md T6, the owner's ruling O2).

``est_cost_cny`` is what the owner typed, in CNY, and stays as stored (``field-renames-cny.md`` A4).
``est_cost_in_view`` is that figure in R at the rate of the mistake's own date (basis D: the loss as at
the mistake, ``error_date`` capped at today), so an entry does not move with today's rate:

- CNY view (or no context): the stored figure, no rate read;
- no cost entered: ``est_cost_in_view`` is null and so is the reason (nothing was entered);
- no stored rate within 5 days of the date: null with ``est_cost_in_view_reason = "missing_rate"``.

One preload of the rates over the listed dates (``ReportingContext.preload_rates``), never a query per
entry. Read-only; the writers keep CNY (a write response carries the CNY view).
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, List, Optional

from src.services.money.reporting import ENVELOPE_PAIR
from src.services.returns_in_r import MISSING_RATE

__all__ = ["MISSING_RATE", "with_cost_in_view"]


def _rate_day(error_date, today: date) -> Optional[date]:
    try:
        day = date.fromisoformat(str(error_date)[:10])
    except (TypeError, ValueError):
        return None
    return min(day, today)


def with_cost_in_view(items: Iterable[dict], ctx=None) -> List[dict]:
    """Each entry plus ``est_cost_in_view`` and ``est_cost_in_view_reason`` (see the module doc)."""
    items = [dict(item) for item in items]
    serving_usd = ctx is not None and getattr(ctx, "currency", "CNY") != "CNY"
    if serving_usd:
        days = [d for d in (_rate_day(i.get("error_date"), ctx.today) for i in items
                            if i.get("est_cost_cny") is not None) if d is not None]
        if days:
            ctx.preload_rates(ENVELOPE_PAIR, min(days), max(days))
    for item in items:
        cost = item.get("est_cost_cny")
        value, reason = cost, None
        if cost is not None and serving_usd:
            day = _rate_day(item.get("error_date"), ctx.today)
            converted = ctx.to_r(cost, "CNY", day) if day is not None else None
            if converted is None or converted.amount is None:
                value, reason = None, MISSING_RATE
            else:
                value = round(converted.amount, 2)
        item["est_cost_in_view"] = value
        item["est_cost_in_view_reason"] = reason
    return items
