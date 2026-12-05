"""The AI context's portfolio semantics in the reporting currency R (text-outputs-currency.md T10.3).

``portfolio_semantics.py`` computes the CNY figures; the P&L engine carries native and CNY values
(``AssetPnL``); R is applied here, through ``pnl/in_r.PnlInR`` and ``summary_totals_in_r`` (native first,
money-conversion-layer.md §A9 items 3-4). The CNY view returns the existing functions' results unchanged.
Totals are sums of per-asset R figures, never a CNY total ÷ the rate; ratios are recomputed from the R
figures. An unknown figure is ``None`` and its reason is named ``<field>_reason`` (summary: ``reasons``).
"""
from __future__ import annotations

from typing import Any

from src.services.money.holdings_value import RValue
from src.services.money.reporting import ensure_context
from src.services.pnl import Scope, compute_portfolio_pnl
from src.services.pnl.in_r import PnlInR, r_add, round_to, summary_totals_in_r
from src.services.pnl.pnl_math import calculate_unrealized_pl_values
from src.services.pnl.return_measures import invested_measures, pct
from src.services.portfolio_semantics import (
    _WEALTHOS_CASH_EQUIV_KEYWORDS, build_portfolio_summary_semantics,
)
from src.services.rebalanceable_filter import fetch_non_rebalanceable_asset_ids

_SUMMARY_FIELDS = ("net_worth", "total_cost_basis", "total_unrealized_pl", "unrealized_pl_pct",
                   "total_realized_pl", "total_lifetime_pl")
_TOTAL_KEYS = {"total_unrealized_pl": "total_unrealized", "total_realized_pl": "total_realized",
               "total_lifetime_pl": "total_lifetime", "unrealized_pl_pct": "return_pct"}


def summary_semantics_in_r(db: Any, include_non_rebalanceable: bool, ctx: Any) -> dict:
    """``build_portfolio_summary_semantics`` in R: the CNY view calls that function itself."""
    ctx = ensure_context(db, ctx)
    if ctx.currency == "CNY":
        return build_portfolio_summary_semantics(db, include_non_rebalanceable=include_non_rebalanceable, ctx=ctx)
    portfolio = compute_portfolio_pnl(db, scope=Scope(), ctx=ctx)
    excluded = set() if include_non_rebalanceable else fetch_non_rebalanceable_asset_ids(db)
    totals = summary_totals_in_r(portfolio.assets, PnlInR(ctx), excluded_ids=excluded,
                                 apply_name_filter=not include_non_rebalanceable)
    out = {field: round_to(totals[_TOTAL_KEYS.get(field, field)], 2) for field in _SUMMARY_FIELDS}
    out.update(asset_count=totals["asset_count"], snapshot_date=portfolio.snapshot_date,
               reasons=totals.get("reasons", {}))
    return out


def _is_cash(asset_class: str) -> bool:
    return any(keyword in asset_class for keyword in _WEALTHOS_CASH_EQUIV_KEYWORDS)


def _unknown_row(row: dict, reason: str) -> dict:
    return {**row, "market_value": None, "cost_basis": None, "lifetime_pl": None, "unrealized_pct": None,
            "lifetime_return_pct": None, "return_pct": None, "market_value_reason": reason}


def _traded(a, row: dict, conv: PnlInR, today_fx: float, invested_cny) -> dict:
    """A traded asset's R figures: cost, lifetime (price-based unrealized + realized) and the ratios."""
    asset_class = str(row.get("asset_class") or "Unknown")
    cost = conv.cost(a, row["cost_basis"])
    unrealized_cny, unrealized_native = calculate_unrealized_pl_values(
        market_value=float(a.market_value_cny or 0.0), quantity=float(a.quantity or 0.0),
        cost_price_unit=float(a.cost_price_unit or 0.0), market_price_unit=float(a.market_price_unit or 0.0),
        currency=str(a.currency or "CNY"), top_class=asset_class, sub_class=asset_class, today_fx=today_fx)
    unrealized = conv.price(a, unrealized_cny, unrealized_native)
    realized = conv.realized(a, a.realized_cny)
    lifetime = r_add(unrealized, realized)
    invested = conv.invested(a.asset_id, invested_cny)
    denominator = cost.value if cost.value != 0 else abs(realized.value or 0.0)
    return_pct = None if lifetime.value is None or cost.value is None else (
        round(lifetime.value / denominator * 100.0, 2) if denominator else 0.0)
    return {
        "cost_basis": cost, "lifetime_pl": lifetime,
        "unrealized_pct": RValue(pct(unrealized.value, cost.value), unrealized.reason or cost.reason),
        "lifetime_return_pct": RValue(pct(lifetime.value, invested.value), lifetime.reason or invested.reason),
        "return_pct": RValue(return_pct, lifetime.reason or cost.reason),
    }


def active_holdings_in_r(db: Any, rows: list, ctx: Any) -> list:
    """The rows of ``fetch_wealthos_active_holdings`` with ``market_value``, ``cost_basis``, ``lifetime_pl``
    in R and the ratios recomputed from them (the CNY view returns ``rows`` unchanged). A row's unknown
    figure is ``None`` with ``<field>_reason``; a CNY-null (balance-only cost) stays ``None`` with none."""
    ctx = ensure_context(db, ctx)
    if ctx.currency == "CNY":
        return rows
    portfolio = compute_portfolio_pnl(
        db, scope=Scope(positive_positions_only=True, resolve_taxonomy=False), ctx=ctx)
    current = {a.asset_id: a for a in portfolio.assets if a.is_current}
    measures, natives = invested_measures(db, portfolio.today_fx)
    conv = PnlInR(ctx, invested_native=natives)
    out = []
    for row in rows:
        a = current.get(row["asset_id"])
        if a is None:
            out.append(_unknown_row(row, "missing_native"))
            continue
        mv = conv.market_value(a)
        if row.get("cost_basis") is None:                       # balance-only: cost unknown, as in CNY
            figures = {"cost_basis": RValue(None), "lifetime_pl": RValue(None), "unrealized_pct": RValue(None),
                       "lifetime_return_pct": RValue(None), "return_pct": RValue(None)}
        elif _is_cash(str(row.get("asset_class") or "Unknown")):  # cash: cost = value, a genuine zero gain
            figures = {"cost_basis": mv, "lifetime_pl": RValue(0.0), "unrealized_pct": RValue(None),
                       "lifetime_return_pct": RValue(None), "return_pct": RValue(0.0)}
        else:
            figures = _traded(a, row, conv, portfolio.today_fx, measures.get(a.asset_id, (None, None))[0])
        figures["market_value"] = mv
        item = {**row, **{name: part.value for name, part in figures.items()}}
        item.update({f"{name}_reason": part.reason for name, part in figures.items() if part.reason})
        out.append(item)
    return out
