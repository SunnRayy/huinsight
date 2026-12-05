"""Convert money between CNY, USD and HKD (docs/api-specs/money-conversion-layer.md A4).

``convert(db, amount, native, on, to)`` is the one conversion every read path uses once its
endpoint serves a reporting currency (WS-5b onward). Rates come from ``fx_daily`` only:

- ``on`` given: each leg is the dated rate ``fx.rate(db, pair, on)`` (5-day lookback),
  memoised through ``ctx`` when one is passed.
- ``on is None``: "today"; each leg is ``ctx.today_rate(pair)`` when ``ctx`` is given (one
  value per request), else ``fx.latest(db, pair)``.

A leg that is unknown makes the result unknown (``amount None``, ``reason "missing_rate"``):
never 0, never the configured fallback. The fallback belongs to ``ctx.usd_cny_today()`` in the
CNY view only (reporting-currency.md A6). No rounding here; routes round their output fields.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional, Tuple

from src.services.money import fx

SUPPORTED = ("CNY", "USD", "HKD")

Reason = Literal["missing_rate", "missing_native", "unsupported_currency"]


@dataclass(frozen=True)
class Conversion:
    amount: Optional[float]      # in `to`; None when unknown
    rate: Optional[float]        # `to` per 1 `native` actually applied; 1.0 for identity
    rate_date: Optional[date]    # observation date (the older of the two legs for a cross rate)
    source: Optional[str]        # fx_daily.source, "identity", or "<leg>×<leg>" for a cross rate
    reason: Optional[Reason]


_UNKNOWN_RATE = Conversion(None, None, None, None, "missing_rate")

Leg = Tuple[float, Optional[date], Optional[str]]  # CNY per 1 unit, observation date, source


def _code(currency) -> str:
    return str(currency or "").strip().upper()


def _leg(db, currency: str, on, ctx) -> Optional[Leg]:
    """CNY per 1 unit of ``currency`` (USD or HKD) at ``on`` (None = today); None = unknown."""
    pair = fx.CURRENCY_PAIR[currency]
    if ctx is not None:
        if on is None:
            today = ctx.today_rate(pair)
            if today.basis not in ("stored", "stale") or today.rate is None:
                return None  # the configured fallback is never a conversion rate
            return today.rate, today.date, today.source
        row = ctx.rate(pair, on)
    else:
        row = fx.latest(db, pair) if on is None else fx.rate(db, pair, on)
    return None if row is None else (row.rate, row.date, row.source)


def convert(db, amount, native: str, on: Optional[date], to: str, *, ctx=None) -> Conversion:
    """``amount`` in ``native`` expressed in ``to`` at ``on`` (A4 table)."""
    src_code, dst_code = _code(native), _code(to)
    if src_code not in SUPPORTED or dst_code not in SUPPORTED:
        return Conversion(None, None, None, None, "unsupported_currency")
    if amount is None:
        return Conversion(None, None, None, None, "missing_native")
    if src_code == dst_code:
        return Conversion(amount, 1.0, None, "identity", None)  # the amount object, unchanged

    src_leg = None if src_code == "CNY" else _leg(db, src_code, on, ctx)
    dst_leg = None if dst_code == "CNY" else _leg(db, dst_code, on, ctx)
    if (src_code != "CNY" and src_leg is None) or (dst_code != "CNY" and dst_leg is None):
        return _UNKNOWN_RATE

    value = float(amount)
    if dst_leg is None:      # native → CNY
        rate, rate_date, source = src_leg
        return Conversion(value * rate, rate, rate_date, source, None)
    if src_leg is None:      # CNY → foreign: a division, not × (1/r)
        rate, rate_date, source = dst_leg
        return Conversion(value / rate, 1.0 / rate, rate_date, source, None)
    # foreign → foreign through CNY, both legs at the same date
    dates = [d for d in (src_leg[1], dst_leg[1]) if d is not None]
    return Conversion(value * src_leg[0] / dst_leg[0], src_leg[0] / dst_leg[0],
                      min(dates) if dates else None, f"{src_leg[2]}×{dst_leg[2]}", None)


def cross_rate(db, native: str, to: str, on: Optional[date], *, ctx=None) -> Conversion:
    """The rate ``to`` per 1 ``native`` as a Conversion of the amount 1."""
    return convert(db, 1.0, native, on, to, ctx=ctx)
