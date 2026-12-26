"""P&L in the reporting currency R (money-conversion-layer.md §A9 items 2-4).

The engine computes native and CNY figures (``AssetPnL``); R is applied here, at the
formatter boundary (§A3). Per asset, in a non-CNY view (the §A9 item 3 table), **native first**:

- market value: an asset whose currency is R → Σ ``market_value_native`` of its current rows
  (``None`` with ``missing_native`` when a row has none); any other asset → its CNY value → R
  at the request's today rate.
- price-based figures (cost, unrealized, a formatter's own invested basis): an R asset → its
  native figure (quantity × cost unit, the native price gain); any other asset → the CNY figure
  → R. A cash equivalent's cost is its value.
- realized: ``realized_native`` when ``realized_currency`` is R, else CNY → R.
- invested (the per-asset XIRR flows): the native total when the flows are in R, else CNY → R.
- owner-entered figures (manual cost, manual realized) are CNY as entered → R at their entry
  date ``COALESCE(as_of_date, updated_at)``; no rate within 5 days → ``None``, ``missing_rate``.

Every figure is an ``RValue`` (``money/holdings_value.py``): a value, or ``None`` with a reason;
never 0 for unknown. A balance-only asset's unknown cost stays ``None`` with no reason (its CNY
null contract). **The CNY view is the identity**: each method returns the CNY figure it was
given, the same object, so a CNY body is unchanged. Totals are sums of per-asset R figures
(``summary_totals_in_r``, ``add_into``), never a CNY total ÷ the rate.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, Optional, Tuple

from src.services.currency import is_cash_equivalent_asset
from src.services.money.holdings_value import MISSING_NATIVE, RTotal, RValue, plus
from src.services.money.reporting import ensure_context
from src.services.pnl.aggregate import is_excluded_value, summary_totals
from src.services.pnl.models import AssetPnL

MISSING_RATE = "missing_rate"


def r_add(a, b) -> RValue:
    """``a + b`` of two ``RValue``/``RTotal``; unknown (first reason kept) when either is."""
    reason = a.reason or b.reason
    return RValue(None, reason) if reason else RValue(plus(a.value, b.value))


def r_sub(a, b) -> RValue:
    reason = a.reason or b.reason
    if reason:
        return RValue(None, reason)
    return RValue(None if a.value is None or b.value is None else a.value - b.value)


def or_zero(part: RValue) -> RValue:
    """A known-but-absent figure (``None`` with no reason) counts as 0 in a sum."""
    return RValue(0.0) if part.value is None and part.reason is None else part


def ratio_pct(numerator, denominator) -> Optional[float]:
    """``numerator / denominator × 100``; 0.0 for a zero denominator (every formatter's rule);
    ``None`` when either is unknown."""
    if numerator is None or denominator is None:
        return None
    return (numerator / denominator * 100) if denominator != 0 else 0.0


def round_to(value, digits: int) -> Optional[float]:
    return None if value is None else round(value, digits)


def sum_known(values: Iterable) -> Optional[float]:
    """``sum(values)``; ``None`` when any value is unknown."""
    total = 0
    for value in values:
        total = plus(total, value)
    return total


def reasons(**parts) -> Dict[str, str]:
    """``{"<field>_reason": reason}`` for the unknown parts only (the key exists only then)."""
    return {f"{name}_reason": part.reason for name, part in parts.items()
            if part is not None and part.reason}


def add_into(bucket: dict, key: str, part: RValue) -> None:
    """``bucket[key] += part``; once a part is unknown the sum is ``None`` and
    ``bucket["reasons"][key]`` keeps the first reason."""
    if part.reason:
        bucket["reasons"].setdefault(key, part.reason)
    bucket[key] = plus(bucket[key], part.value)


@dataclass(frozen=True)
class AssetR:
    """One engine record in R (the §A9 item 3 table)."""

    market_value: RValue
    cost_basis: RValue
    unrealized: RValue
    realized: RValue
    lifetime: RValue

    @property
    def return_pct(self) -> Optional[float]:
        cost, unrealized = self.cost_basis.value, self.unrealized.value
        return (unrealized / cost * 100.0) if cost and unrealized is not None else None


class PnlInR:
    """Per-request converter of P&L figures into the context's served currency."""

    def __init__(self, ctx, *, invested_native: Optional[Dict[str, Tuple[float, Optional[str]]]] = None):
        self.ctx = ctx
        self.code = str(ctx.currency)
        self.identity = self.code == "CNY"
        self.invested_native = invested_native or {}
        self._flows: Dict[int, AssetR] = {}

    @classmethod
    def for_request(cls, db, ctx, **kwargs) -> "PnlInR":
        """``ctx`` may be FastAPI's ``Depends`` marker (a route called from Python): CNY."""
        return cls(ensure_context(db, ctx), **kwargs)

    def is_r(self, currency) -> bool:
        return str(currency or "CNY").upper() == self.code

    def from_cny(self, amount, on=None) -> RValue:
        if self.identity or amount is None:
            return RValue(amount)
        conversion = self.ctx.to_r(amount, "CNY", on)
        return RValue(conversion.amount, conversion.reason)

    def _entered(self, a: AssetPnL, amount) -> RValue:
        """An owner-entered CNY figure → R at its entry date (§A9 item 3)."""
        if a.manual_entry_date is None:
            return RValue(None, MISSING_RATE)
        return self.from_cny(amount, a.manual_entry_date)

    def market_value(self, a: AssetPnL) -> RValue:
        if self.identity:
            return RValue(a.market_value_cny)
        if self.is_r(a.currency):
            if a.market_value_native is not None:
                return RValue(a.market_value_native)
            return RValue(0.0) if not a.market_value_cny else RValue(None, MISSING_NATIVE)
        return self.from_cny(a.market_value_cny)

    def flow_asset(self, a: AssetPnL) -> AssetR:
        """A flow-tracked record in R, from its own flows and balances: never value − cost of another date."""
        if id(a) not in self._flows:
            flows = a.flow_tracked.in_currency(self.code)
            reason = flows.reason
            # An asset without a figure adds nothing to a total, as in the CNY view. A missing rate is
            # different: the CNY view has the figure, so the total in R is unknown too.
            realized = RValue(None, reason) if reason == MISSING_RATE else RValue(flows.realized or 0.0)
            self._flows[id(a)] = AssetR(self.market_value(a), RValue(flows.cost_basis, reason),
                                        RValue(flows.unrealized, reason), realized, RValue(flows.lifetime, reason))
        return self._flows[id(a)]

    def cost(self, a: AssetPnL, cny) -> RValue:
        """The engine's cost basis (``cny`` = ``cost_basis_cny`` or a formatter's 0.0) in R."""
        if self.identity:
            return RValue(cny, a.flow_reason if a.flow_reason == MISSING_RATE else None)
        if a.flow_tracked is not None:
            return self.flow_asset(a).cost_basis
        if cny is None:
            return RValue(None)
        if "cost" in a.manual_applied:
            return self._entered(a, cny)
        if self.is_r(a.currency):
            if is_cash_equivalent_asset(a.top_class, a.sub_class):
                return self.market_value(a)
            return RValue(float(a.cost_price_unit or 0.0) * float(a.quantity or 0.0))
        return self.from_cny(cny)

    def price(self, a: AssetPnL, cny, native) -> RValue:
        """A price-based figure a formatter computed (CNY, native): native for an R asset."""
        if self.identity or cny is None:
            return RValue(cny)
        if self.is_r(a.currency):
            return RValue(native)
        return self.from_cny(cny)

    def realized(self, a: AssetPnL, cny) -> RValue:
        if self.identity:
            return RValue(None, MISSING_RATE) if a.flow_reason == MISSING_RATE else RValue(cny)
        if a.flow_tracked is not None:
            return self.flow_asset(a).realized
        if "realized" in a.manual_applied:
            return self._entered(a, cny)
        if self.is_r(a.realized_currency):
            return RValue(float(a.realized_native or 0.0))
        return self.from_cny(cny)

    def invested(self, asset_id: str, cny) -> RValue:
        """Total invested (per-asset XIRR flows, ``invested_measures``) in R."""
        if self.identity or cny is None:
            return RValue(cny)
        native, currency = self.invested_native.get(asset_id, (None, None))
        if native is not None and self.is_r(currency):
            return RValue(native)
        return self.from_cny(cny)

    def asset(self, a: AssetPnL) -> AssetR:
        """The engine record in R: the same null contract as its CNY fields."""
        if self.identity:
            realized = RValue(None, MISSING_RATE) if a.flow_reason == MISSING_RATE else RValue(a.realized_cny)
            return AssetR(RValue(a.market_value_cny), RValue(a.cost_basis_cny, a.flow_reason),
                          RValue(a.unrealized_cny, a.flow_reason), realized,
                          RValue(a.lifetime_cny, a.flow_reason))
        if a.flow_tracked is not None:
            return self.flow_asset(a)
        mv = self.market_value(a)
        cost = self.cost(a, a.cost_basis_cny)
        if "cost" in a.manual_applied:   # value − entered cost, as the engine's CNY figure
            unrealized = r_sub(mv, cost)
        else:
            unrealized = self.price(a, a.unrealized_cny, a.unrealized_native)
        realized = self.realized(a, a.realized_cny)
        if a.lifetime_cny is None:
            lifetime = RValue(None)
        elif a.cost_basis_cny is not None:
            lifetime = r_add(or_zero(unrealized), realized)
        else:
            lifetime = realized
        return AssetR(mv, cost, unrealized, realized, lifetime)

    def has_known_cost(self, a: AssetPnL) -> bool:
        """View-aware cost predicate: a native-USD flow asset can have a known cost in USD even when CNY lacks a
        historical rate, and a ``missing_rate`` cost must propagate into totals rather than drop silently."""
        if a.flow_tracked is None:
            return a.has_known_cost
        r = self.asset(a)
        return r.cost_basis.value is not None or (not a.flow_tracked_period and r.cost_basis.reason == MISSING_RATE)

    def has_measured_return(self, a: AssetPnL) -> bool:
        """View-aware return predicate for flow-tracked assets (native-first and ``missing_rate``-propagating)."""
        if a.flow_tracked is None:
            return a.has_measured_return
        r = self.asset(a)
        return r.lifetime.value is not None or r.lifetime.reason == MISSING_RATE


#: ``summary_totals`` key → the ``/performance/summary`` field its reason is named after.
_SUMMARY_FIELDS = {"net_worth": "net_worth", "total_cost_basis": "total_cost_basis",
                   "total_unrealized": "total_unrealized_pl", "total_realized": "total_realized_pl",
                   "total_lifetime": "total_lifetime_pl", "return_pct": "unrealized_pl_pct"}


def summary_totals_in_r(assets, conv: PnlInR, *, excluded_ids, apply_name_filter: bool) -> dict:
    """``summary_totals`` from per-asset R figures; the CNY view returns ``summary_totals`` itself unless a
    flow-tracked asset carries ``missing_rate`` (which must propagate as ``None`` + reason rather than a partial sum).

    Unknown totals are ``None`` and ``out["reasons"]`` holds ``{"<field>_reason": reason}``.
    """
    if conv.identity and not any(a.flow_reason == MISSING_RATE for a in assets):
        return summary_totals(assets, excluded_ids=excluded_ids, apply_name_filter=apply_name_filter)
    net_worth, cost, measurable, unrealized, realized = (RTotal() for _ in range(5))
    count = 0
    for a in assets:
        r = conv.asset(a)
        if a.is_current and not is_excluded_value(a, excluded_ids, apply_name_filter):
            net_worth.add(r.market_value)
            count += 1
            if conv.has_known_cost(a):
                cost.add(r.cost_basis)
                measurable.add(r.market_value)
                unrealized.add(or_zero(r.unrealized))
        if a.asset_id not in excluded_ids:
            realized.add(r.realized)
    lifetime = r_add(unrealized, realized)
    ret = RValue(ratio_pct(unrealized.value, cost.value), unrealized.reason or cost.reason)
    parts = {"net_worth": net_worth, "total_cost_basis": cost, "measurable_value": measurable,
             "total_unrealized": unrealized, "total_realized": realized, "total_lifetime": lifetime,
             "return_pct": ret}
    out = {key: part.value for key, part in parts.items()}
    out["asset_count"] = count
    out["reasons"] = reasons(**{_SUMMARY_FIELDS[k]: p for k, p in parts.items() if k in _SUMMARY_FIELDS})
    return out
