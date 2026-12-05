"""Top movers in the reporting currency R (docs/api-specs/top-movers.md; money-conversion-layer.md §A9).

The route (``GET /performance/movers``, ``src/api/routes/performance.py``) keeps the price
logic; these helpers carry the money part:

- an asset's value is its current value in R, native first (``holdings_value.value_in_r``);
- ``pl_impact = value × (1 − p_then/p_now)``: the price ratio is FX-free, so ``pct_change`` is
  identical in every view and only the value it multiplies is in R;
- a group's ``pl_impact`` is the sum of its assets' R impacts and its ``pct_change`` is
  recomputed from them (§A9 item 4).

An asset whose value in R is unknown (the USD view, an R-currency row without a native amount)
has ``market_value`` and ``pl_impact`` None with ``value_reason``; a group containing it is
None the same way and sorts last. The CNY view returns exactly the figures it always did.
"""
from __future__ import annotations

from typing import Optional, Sequence

from src.services.money.holdings_value import plus, value_in_r


def mover_value(ctx, market_value_cny, sums: Sequence = ()) -> Optional[float]:
    """One asset's current value in R (CNY view: ``float(mv or 0.0)`` as before)."""
    part = value_in_r(ctx, market_value_cny, sums)
    return float(part.value or 0.0) if part.known else None


def mover_row(asset: dict, pct_change: float, then_over_now: float, window_covered: bool) -> dict:
    """The asset-level mover row: ``pl_impact = value × (1 − p_then/p_now)``."""
    value = asset["market_value"]
    pl_impact = None if value is None else round(value * (1.0 - then_over_now), 2)
    row = {
        "key": asset["asset_id"],
        "name": asset["name"],
        "top_class": asset["top_class"],
        "sub_class": asset["sub_class"],
        "pct_change": round(pct_change, 4),
        "pl_impact": pl_impact,
        "market_value": value,
        "window_covered": window_covered,
        "asset_count": 1,
    }
    if value is None:
        row["value_reason"] = "missing_native"
    return row


def add_to_group(group: dict, asset: dict) -> None:
    """Accumulate one asset row into its group (Σ impact, Σ value then, Σ value now)."""
    value, impact = asset["market_value"], asset["pl_impact"]
    group["sum_pl_impact"] = plus(group["sum_pl_impact"], impact)
    group["sum_mv_then"] = plus(group["sum_mv_then"], None if value is None else value - impact)
    group["sum_mv_now"] = plus(group["sum_mv_now"], value)


def group_row(group: dict) -> dict:
    """The class-level row: ``pct_change = Σ impact / Σ (value × p_then/p_now) × 100``."""
    impact, then = group["sum_pl_impact"], group["sum_mv_then"]
    if impact is None or then is None:
        pct = None
    else:
        pct = round((impact / then * 100.0) if then != 0 else 0.0, 4)
    row = {
        "key": group["key"],
        "name": group["name"],
        "pct_change": pct,
        "pl_impact": None if impact is None else round(impact, 2),
        "market_value": None if group["sum_mv_now"] is None else round(group["sum_mv_now"], 2),
        "window_covered": group["window_covered"],
        "asset_count": group["asset_count"],
    }
    if impact is None:
        row["value_reason"] = "missing_native"
    return row


def impact_sort_key(pl_impact) -> float:
    """``|pl_impact|`` for the descending sort; an unknown impact sorts last."""
    return -1.0 if pl_impact is None else abs(pl_impact)
