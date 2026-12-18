"""The currency-effect arithmetic (ADR-030 §3; docs/api-specs/fx-effect.md terms). Pure: no DB.

Exact method, one position or account, native values ``V0``, ``V1``, rates ``r0``, ``r1``
(units of the reporting currency R per native unit, fx-effect.md A10.2) and native flows ``F_i`` at rates ``r_i`` (money in positive)::

    currency effect = V0·(r1 − r0) + Σ F_i·(r1 − r_i)
    price effect    = (V1 − V0 − Σ F_i)·r1
    total change    = currency effect + price effect

Estimate method (monthly balances, no flows): per month ``V_s·Δr + (V_e − V_s)·Δr/2``. Balances
cannot separate a price move from money paid in or out, so an estimate reports the currency effect
only: ``price_effect`` and ``total_change`` are None with ``price_reason = "balance_only"``
(spec A9.16). A total's price effect and total change cover the exact groups only (``price_scope``).

A rate is only required where it multiplies a non-zero amount: unknown is unknown (reason
``missing_rate`` / ``missing_native``), never a constant.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence, Tuple

MISSING_RATE = "missing_rate"
MISSING_NATIVE = "missing_native"
NO_SNAPSHOT = "no_previous_sync_snapshot"
NOT_CONFIGURED = "not_configured"
PERIOD_NOT_SUPPORTED = "period_not_supported"
NOT_INCLUDED = "not_included"
START_BEFORE_HISTORY = "start_before_history"          # A10.3: held value before its first flow
NOT_INCLUDED_UNSEPARABLE = "not_included_unseparable"  # A10.4: the QDII part unknown at a point
BALANCE_ONLY = "balance_only"  # price_reason: monthly balances, no price split (A9.16)


def r2(value: Optional[float]) -> Optional[float]:
    """An amount (in R) to 2 dp (``-0.0`` printed as ``0.0``); None stays None."""
    if value is None:
        return None
    out = round(float(value), 2)
    return 0.0 if out == 0 else out


@dataclass
class Calc:
    """One effect. ``reason`` set ⇔ the three amounts are None. ``price_reason`` set ⇔ the
    price effect and total change are None while the currency effect may be known (estimate)."""
    currency_effect: Optional[float] = None
    price_effect: Optional[float] = None
    total_change: Optional[float] = None
    method: Optional[str] = None
    reason: Optional[str] = None
    price_reason: Optional[str] = None
    native_start: Optional[float] = None
    native_end: Optional[float] = None
    net_flows_native: Optional[float] = None
    value_end: Optional[float] = None
    flows: list = field(default_factory=list)  # group level: the flows used (reconciliation)

    @property
    def known(self) -> bool:
        return self.reason is None and self.currency_effect is not None

    def as_effect(self) -> dict:
        return {"currency_effect": self.currency_effect, "price_effect": self.price_effect,
                "total_change": self.total_change, "method": self.method, "reason": self.reason,
                "price_reason": self.price_reason}

    def balance_only(self) -> "Calc":
        """Drop the price split (estimate method, A9.16); the currency effect is kept."""
        self.price_effect = None
        self.total_change = None
        self.price_reason = BALANCE_ONLY
        return self


def unknown(reason: str, method: Optional[str] = None, **natives) -> Calc:
    return Calc(method=method, reason=reason, **natives)


def finish(currency: float, price: float, method: str, *, v0, v1, flows_native,
           r1: Optional[float]) -> Calc:
    """Round each effect to 2 dp; the total is the sum of the rounded parts (identity exact)."""
    c, p = r2(currency), r2(price)
    return Calc(currency_effect=c, price_effect=p, total_change=r2(c + p), method=method,
                native_start=r2(v0), native_end=r2(v1), net_flows_native=r2(flows_native),
                value_end=r2(v1 * r1) if r1 is not None else (0.0 if v1 == 0 else None))


def exact(v0: Optional[float], r0: Optional[float], v1: Optional[float], r1: Optional[float],
          flows: Iterable[Tuple[float, Optional[float]]], method: str = "exact") -> Calc:
    """Exact method. ``flows`` = ``(F_i, r_i)``; any needed but unknown input → reason."""
    flows = list(flows)
    if v0 is None or v1 is None or any(amount is None for amount, _ in flows):
        return unknown(MISSING_NATIVE, method, native_start=r2(v0), native_end=r2(v1))
    total_flows = sum(float(amount) for amount, _ in flows)
    needs_r1 = v0 != 0 or v1 != 0 or any(amount != 0 for amount, _ in flows)
    if (needs_r1 and r1 is None) or (v0 != 0 and r0 is None) or any(
            amount != 0 and rate is None for amount, rate in flows):
        return unknown(MISSING_RATE, method, native_start=r2(v0), native_end=r2(v1),
                       net_flows_native=r2(total_flows))
    if not needs_r1:
        return finish(0.0, 0.0, method, v0=0.0, v1=0.0, flows_native=0.0, r1=r1)
    currency = (float(v0) * (r1 - r0) if v0 != 0 else 0.0) + sum(
        float(amount) * (r1 - rate) for amount, rate in flows if amount != 0)
    price = (float(v1) - float(v0) - total_flows) * r1
    return finish(currency, price, method, v0=v0, v1=v1, flows_native=total_flows, r1=r1)


def estimate(points: Sequence[Tuple[Optional[float], Optional[float]]]) -> Calc:
    """Estimate method over a grid of ``(native V, rate r)`` points, oldest first.

    Each segment adds ``V_s·Δr + (V_e − V_s)·Δr/2``; a rate is needed only where the
    segment holds a balance. Currency effect only: the balance change includes money paid in
    or out, so the price effect and total change are None, ``price_reason`` ``balance_only``.
    """
    if not points:
        return finish(0.0, 0.0, "estimate", v0=0.0, v1=0.0, flows_native=0.0,
                      r1=None).balance_only()
    if any(v is None for v, _ in points):
        return unknown(MISSING_NATIVE, "estimate", native_start=r2(points[0][0]),
                       native_end=r2(points[-1][0])).balance_only()
    currency = 0.0
    for (v_s, r_s), (v_e, r_e) in zip(points, points[1:]):
        if v_s == 0 and v_e == 0:
            continue
        if r_s is None or r_e is None:
            return unknown(MISSING_RATE, "estimate", native_start=r2(points[0][0]),
                           native_end=r2(points[-1][0])).balance_only()
        delta = r_e - r_s
        currency += v_s * delta + (v_e - v_s) * delta / 2.0
    v0, v1, r1 = points[0][0], points[-1][0], points[-1][1]
    return finish(currency, 0.0, "estimate", v0=v0, v1=v1, flows_native=0.0,
                  r1=r1).balance_only()


def combine_method(methods: Iterable[Optional[str]]) -> Optional[str]:
    found = {m for m in methods if m}
    if not found:
        return None
    return found.pop() if len(found) == 1 else "mixed"


def _exact_price(calcs: Sequence[Calc], keys: Sequence[str], exact_flags: Sequence[bool]):
    """``(price_effect, total_change, price_reason, price_scope)`` of the exact groups (A9.16)."""
    scope = [key for key, flag in zip(keys, exact_flags) if flag]
    members = [calc for calc, flag in zip(calcs, exact_flags) if flag]
    if not calcs:
        return None, None, NOT_CONFIGURED, scope
    if not members:
        return None, None, BALANCE_ONLY, scope
    for calc in members:
        if not calc.known or calc.price_effect is None:
            return None, None, calc.reason or calc.price_reason or NOT_CONFIGURED, scope
    c = r2(sum(m.currency_effect for m in members))
    p = r2(sum(m.price_effect for m in members))
    return p, r2(c + p), None, scope


def total_of(calcs: Sequence[Calc], keys: Sequence[str],
             exact_flags: Optional[Sequence[bool]] = None) -> dict:
    """The total row: ``currency_effect`` = Σ the known groups' currency effect, with
    ``complete`` false and ``missing`` naming each unknown group; ``price_effect`` and
    ``total_change`` = Σ the **exact** groups only (``price_scope`` lists them), null with
    ``price_reason`` when one is unknown or there is none (spec A9.16).

    ``exact_flags`` marks the exact groups (default: ``calc.method == "exact"``). No group at
    all → null with reason ``not_configured``; every group unknown → null with the first
    group's reason.
    """
    if exact_flags is None:
        exact_flags = [calc.method == "exact" for calc in calcs]
    missing: List[str] = [key for key, calc in zip(keys, calcs) if not calc.known]
    known = [calc for calc in calcs if calc.known]
    price, change, price_reason, scope = _exact_price(calcs, keys, exact_flags)
    out = {"complete": not missing and bool(calcs), "missing": missing}
    if not calcs:
        out.update(currency_effect=None, method=None, reason=NOT_CONFIGURED)
    elif not known:
        out.update(currency_effect=None, method=None, reason=calcs[0].reason)
    else:
        out.update(currency_effect=r2(sum(k.currency_effect for k in known)),
                   method=combine_method(k.method for k in known), reason=None)
    out.update(price_effect=price, total_change=change, price_reason=price_reason,
               price_scope=scope)
    return out


def subtract(group: Calc, parts: Sequence[Calc]) -> Calc:
    """The remainder row: group − Σ parts, so the rows add up to the group to the cent."""
    if not group.known:
        return unknown(group.reason, group.method)
    for part in parts:
        if not part.known:
            return unknown(part.reason, group.method)
    def _rest(attr):
        values = [getattr(x, attr) for x in [group, *parts]]
        return None if any(v is None for v in values) else r2(values[0] - sum(values[1:]))

    c = r2(group.currency_effect - sum(p.currency_effect for p in parts))
    rest = Calc(currency_effect=c, method=group.method,
                native_start=_rest("native_start"), native_end=_rest("native_end"),
                net_flows_native=_rest("net_flows_native"), value_end=_rest("value_end"))
    no_price = next((x for x in [group, *parts] if x.price_effect is None), None)
    if no_price is not None:
        rest.price_reason = no_price.price_reason or BALANCE_ONLY
        return rest
    rest.price_effect = r2(group.price_effect - sum(q.price_effect for q in parts))
    rest.total_change = r2(c + rest.price_effect)
    return rest


def add_calcs(calcs: Sequence[Calc]) -> Calc:
    """Σ of rows (class aggregation): unknown if any member is unknown."""
    no_price = next((x for x in calcs if x.price_effect is None and x.price_reason), None)
    price_reason = no_price.price_reason if no_price is not None else None
    for calc in calcs:
        if not calc.known:
            out = unknown(calc.reason, combine_method(c.method for c in calcs))
            out.price_reason = price_reason
            return out

    def _sum(attr):
        values = [getattr(c, attr) for c in calcs]
        return None if any(v is None for v in values) else r2(sum(values))

    c = r2(sum(x.currency_effect for x in calcs))
    out = Calc(currency_effect=c, method=combine_method(x.method for x in calcs),
               native_start=_sum("native_start"), native_end=_sum("native_end"),
               net_flows_native=_sum("net_flows_native"), value_end=_sum("value_end"))
    if price_reason is not None or any(x.price_effect is None for x in calcs):
        out.price_reason = price_reason or BALANCE_ONLY
        return out
    out.price_effect = r2(sum(x.price_effect for x in calcs))
    out.total_change = r2(c + out.price_effect)
    return out
