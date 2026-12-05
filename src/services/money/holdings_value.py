"""Current holdings value in the reporting currency R (money-conversion-layer.md §A9 items 2, 8).

A current holdings row in R, **native first** (§A4): a row whose currency is R contributes its
``market_value_native``; any other row contributes its CNY ``market_value`` converted to R at
the request's today rate (``ctx.to_r(x, "CNY")``). An aggregate in R is the sum of those
per-row figures, never a CNY total ÷ the rate.

How an endpoint uses it:

- ``r_sums_sql(ctx)`` is appended to the SELECT list of a query that already sums
  ``market_value`` (CNY). In the USD view it adds three columns for the rows whose currency is
  R: the sum of their ``market_value_native``, the sum of their CNY ``market_value``, and the
  count of such rows with no native amount (and a non-zero CNY value). In the CNY view it adds
  nothing, so the CNY query and its result are unchanged.
- ``value_in_r(ctx, total_cny, sums)`` turns one result row into an ``RValue``. The CNY view
  returns ``total_cny`` unchanged (the same object; the identity). The USD view returns
  ``Σ R natives + (total_cny − Σ R rows' CNY) → R``, or ``None`` with ``"missing_native"`` when
  an R row has no native amount, or ``None`` with the conversion's reason when today's rate is
  unknown. Never 0 for unknown.

``RTotal`` adds ``RValue``s (an unknown part makes the total unknown) and ``share_pct`` is the
share of a value in a total, unknown when either is. The pipeline never uses this module;
stored tables stay CNY (AGENTS.md Rule 2).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Sequence

from src.services.money.reporting import SUPPORTED_REPORTING

#: Columns ``r_sums_sql`` appends in a non-CNY view.
N_SUM_COLUMNS = 3

MISSING_NATIVE = "missing_native"


@dataclass(frozen=True)
class RValue:
    value: Any                   # in R; the CNY view passes the SQL value through unchanged
    reason: Optional[str] = None  # None when known; else "missing_native" | "missing_rate"

    @property
    def known(self) -> bool:
        return self.reason is None


def is_cny_view(ctx) -> bool:
    return ctx.currency == "CNY"


def r_sums_sql(ctx, alias: str = "h", when: Optional[str] = None) -> str:
    """SELECT-list fragment (leading comma) of the three R-row sums; ``""`` in the CNY view.

    ``when`` restricts the sums to rows matching an SQL condition (the cash share of the KPI).
    """
    if is_cny_view(ctx):
        return ""
    code = str(ctx.currency)
    if code not in SUPPORTED_REPORTING:  # the served currency is CNY/USD by construction
        raise ValueError("unsupported reporting currency")
    is_r = f"UPPER(COALESCE({alias}.currency, 'CNY')) = '{code}'"
    if when:
        is_r = f"({is_r}) AND ({when})"
    return (
        f", SUM(CASE WHEN {is_r} THEN CAST({alias}.market_value_native AS DOUBLE) END)"
        f", SUM(CASE WHEN {is_r} THEN CAST({alias}.market_value AS DOUBLE) END)"
        f", COUNT(CASE WHEN {is_r} AND {alias}.market_value_native IS NULL"
        f" AND COALESCE(CAST({alias}.market_value AS DOUBLE), 0) <> 0 THEN 1 END)"
    )


def value_in_r(ctx, total_cny, sums: Sequence = ()) -> RValue:
    """One SQL row's value in R (§A9 item 2). ``sums`` = the ``r_sums_sql`` columns."""
    if is_cny_view(ctx):
        return RValue(total_cny)
    r_native, r_cny, r_missing = (tuple(sums) + (None, None, 0))[:N_SUM_COLUMNS]
    if r_missing:
        return RValue(None, MISSING_NATIVE)
    others_cny = float(total_cny or 0.0) - float(r_cny or 0.0)
    converted = ctx.to_r(others_cny, "CNY")
    if converted.amount is None:
        return RValue(None, converted.reason)
    return RValue(float(r_native or 0.0) + converted.amount)


class RTotal:
    """A running sum of ``RValue``s; one unknown part makes it unknown (its reason kept)."""

    __slots__ = ("value", "reason")

    def __init__(self, start: Any = 0.0) -> None:
        self.value: Any = start
        self.reason: Optional[str] = None

    def add(self, part) -> "RTotal":
        value, reason = (part.value, part.reason) if isinstance(part, (RValue, RTotal)) else (part, None)
        if self.reason is None and reason is not None:
            self.value, self.reason = None, reason
        elif self.reason is None:
            self.value = self.value + value
        return self

    @property
    def known(self) -> bool:
        return self.reason is None

    def rvalue(self) -> RValue:
        return RValue(self.value, self.reason)


def share_pct(value, total) -> Optional[float]:
    """``value / total × 100``; 0.0 for a non-positive total (as every caller did); None if unknown."""
    if value is None or total is None:
        return None
    return (value / total * 100.0) if total > 0 else 0.0


def round2(value) -> Optional[float]:
    return None if value is None else round(value, 2)


def with_reason(payload: dict, field: str, part) -> dict:
    """``payload[field + "_reason"]`` when ``part`` is unknown (the key exists only then)."""
    reason = getattr(part, "reason", None)
    if reason is not None:
        payload[f"{field}_reason"] = reason
    return payload


def plus(a, b):
    """``a + b``; None when either is unknown (an unknown part makes the sum unknown)."""
    return None if a is None or b is None else a + b


def sort_key(value) -> float:
    """Sort key that places an unknown value last in a descending sort."""
    return float("-inf") if value is None else value
