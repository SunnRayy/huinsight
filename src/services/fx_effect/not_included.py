"""Not-included funds (QDII) in the currency effect (docs/api-specs/fx-effect.md A9.10, A10.4).

A CNY fund holding foreign assets is shown, never split: its NAV already holds a currency move
the data cannot separate. Two uses:

- ``not_included_values`` / ``not_included_in_r``: the current non-zero funds, their value and
  count (in R: Σ CNY values ÷ u1 in the USD view).
- ``group_calc_in_r``: a ``cny_accounts`` group with ``subtract_not_included`` (the fund platform)
  is the account minus its QDII part. Both parts use the exact method, which is linear in V and
  F, so ``cn_funds = exact(platform) − Σ_QDII exact(V0_q, V1_q, trades_q)`` holds to the cent;
  any QDII term unknown → the group is ``null`` with ``not_included_unseparable``.
"""
from __future__ import annotations

from typing import Dict

from src.services.fx_effect.groups import Point, group_calc
from src.services.fx_effect.inputs import Inputs
from src.services.fx_effect.methods import NOT_INCLUDED_UNSEPARABLE, Calc, r2, subtract, unknown


def _spec(inputs: Inputs):
    return inputs.cfg.not_included


def is_not_included(inputs: Inputs, asset_id: str) -> bool:
    """A fund whose registry class is a not-included sub class (A9.10), current or not."""
    spec = _spec(inputs)
    if not spec.sub_classes or not spec.holdings_sources:
        return False
    return inputs.classes([asset_id])[asset_id][0] in spec.sub_classes


def not_included_values(inputs: Inputs) -> Dict[str, float]:
    """``{asset_id: CNY value}`` of the not-included funds (A9.10): current, non-zero."""
    spec = _spec(inputs)
    if not spec.sub_classes or not spec.holdings_sources:
        return {}
    rows = [r for r in inputs.current_rows()
            if r.source in spec.holdings_sources and r.currency == "CNY"]
    classes = inputs.classes([r.asset_id for r in rows])
    values: Dict[str, float] = {}
    for row in rows:
        if classes[row.asset_id][0] in spec.sub_classes and row.market_value:
            values[row.asset_id] = values.get(row.asset_id, 0.0) + row.market_value
    return {k: v for k, v in values.items() if v}


def not_included_natives(inputs: Inputs) -> Dict[str, float]:
    """``{asset_id: native CNY amount}`` of the same funds (the sync snapshot, A10.7)."""
    held = not_included_values(inputs)
    natives: Dict[str, float] = {}
    for row in inputs.current_rows():
        if row.asset_id in held and row.source in _spec(inputs).holdings_sources \
                and row.currency == "CNY":
            value = row.native if row.native is not None else row.market_value
            natives[row.asset_id] = natives.get(row.asset_id, 0.0) + (value or 0.0)
    return natives


def not_included_in_r(inputs: Inputs) -> dict:
    """``{value, asset_count}`` (A10.8): the CNY value in the CNY view, ÷ u1 in the USD view."""
    held = not_included_values(inputs)
    total = sum(held.values())
    if inputs.r == "CNY":
        return {"value": r2(total) or 0.0, "asset_count": len(held)}
    end = inputs.end_rate("USDCNY")
    if not total:
        value = 0.0
    else:
        value = r2(total / end.rate) if end is not None and end.rate else None
    return {"value": value, "asset_count": len(held)}


def asset_data(inputs: Inputs):
    """The request's ``AssetData`` (quantity and close caches), shared by every caller."""
    data = getattr(inputs, "_asset_data", None)
    if data is None:
        from src.services.fx_effect.assets import AssetData
        data = AssetData(inputs)
        inputs._asset_data = data
    return data


def group_calc_in_r(inputs: Inputs, group, point0: Point, point1: Point) -> Calc:
    """``groups.group_calc``, with the QDII part taken out where the group asks for it."""
    calc = group_calc(inputs, group, point0, point1)
    if not getattr(group, "subtract_not_included", False) or not calc.known:
        return calc
    from src.services.fx_effect.assets import _universe, asset_calc

    data = asset_data(inputs)
    funds = _universe(data, group, point0, point1, qdii=True)
    parts = [asset_calc(data, group, aid, point0, point1, funds)[0] for aid in funds]
    if any(not part.known for part in parts):
        return unknown(NOT_INCLUDED_UNSEPARABLE, group.method)
    if not parts:
        return calc
    out = subtract(calc, parts)
    out.method = group.method
    return out
