"""Constant-value estimate groups (docs/api-specs/fx-effect.md A10.14; the owner's ruling 2026-11-22).

A ``cny_accounts`` group with ``value: latest_constant`` (the insurance policy) has no dated flows
and no workbook column of its own (the Financial Summary column differs from the policy's own
value, so it is not used). For a USD reader it is an **estimate held at its reader's latest
holdings value, constant over the period**: on the estimate grid of the period (A9 item 3) every
point holds ``V_latest``, so the currency effect is ``V_latest · (r1 − r0)``, summed per segment.

- ``V_latest`` = Σ the current rows (each asset's latest non-shadow snapshot, as net worth uses)
  of the group's ``holdings_sources`` in CNY. A row with a quantity and no value is unknown
  (``missing_native``), never 0. No current row, or a value of 0 = nothing held = a measured 0.
- The value is used even when its snapshot is older than the period end (the owner accepted that net
  worth uses the same value). No point needs a stored value, so ``since_last_sync`` does not wait
  for snapshots that carry the group. ``build_fx_snapshot`` stores the latest value for
  since-last-sync (its A3.1) only; nothing here reads it.
- Period ``all`` is unknown (``start_before_history``): the date the policy began to hold value
  is not in the data, and the latest value carried back to the first stored rate would be made up.
- Currency effect only: ``price_effect`` and ``total_change`` are ``null`` with ``price_reason``
  ``constant_value`` (the estimate does not see the value change at all).
- The CNY view never lists the group (E = R).
"""
from __future__ import annotations

from typing import Dict, List, Optional

from src.services.fx_effect.assets import Row
from src.services.fx_effect.groups import Point, estimate_calc, estimate_grid
from src.services.fx_effect.inputs import Inputs
from src.services.fx_effect.methods import (
    MISSING_NATIVE, START_BEFORE_HISTORY, Calc, add_calcs, estimate, unknown,
)
from src.services.money.exposure import LATEST_CONSTANT

CONSTANT_VALUE = "constant_value"  # price_reason: latest value held constant, no price split


def is_constant(group) -> bool:
    return getattr(group, "value_source", None) == LATEST_CONSTANT


def latest_values(inputs: Inputs, group) -> Dict[str, Optional[float]]:
    """``{asset_id: latest CNY value}`` of the group's current rows; None = unknown."""
    out: Dict[str, Optional[float]] = {}
    for row in inputs.current_rows():
        if row.source not in group.holdings_sources or row.currency != group.currency:
            continue
        value = row.native if row.native is not None else row.market_value
        if value is None and not row.quantity:
            continue  # an empty row: nothing held
        previous = out.get(row.asset_id, 0.0)
        out[row.asset_id] = None if value is None or previous is None else previous + value
    return out


def _constant(calc: Calc) -> Calc:
    calc.balance_only()
    calc.price_reason = CONSTANT_VALUE
    return calc


def constant_calc(inputs: Inputs, group, value: Optional[float], point0: Point,
                  point1: Point) -> Calc:
    if value is None:
        return _constant(unknown(MISSING_NATIVE, "estimate"))
    if value == 0:
        return _constant(estimate([]))  # nothing held: a measured 0 in any period
    if point0.kind == "origin":
        return _constant(unknown(START_BEFORE_HISTORY, "estimate"))
    grid = estimate_grid(inputs, point0, point1)
    return _constant(estimate_calc(inputs, group.currency, grid, lambda _point: value))


def constant_group(inputs: Inputs, group, point0: Point, point1: Point) -> Calc:
    """Σ of the asset rows (the estimate is linear in V), so they add up to the group."""
    values = latest_values(inputs, group)
    calcs = [constant_calc(inputs, group, v, point0, point1) for v in values.values()]
    if not calcs:
        calcs = [constant_calc(inputs, group, 0.0, point0, point1)]
    calc = _constant(add_calcs(calcs)) if len(calcs) > 1 else calcs[0]
    calc.method = "estimate"
    return calc


def constant_asset_rows(inputs: Inputs, group, point0: Point, point1: Point) -> List[Row]:
    """One row per asset with a non-zero (or unknown) latest value."""
    names = {r.asset_id: r.name for r in inputs.current_rows() if r.name}
    return [Row(aid, names.get(aid) or aid, None, group.key, group.currency,
                constant_calc(inputs, group, value, point0, point1))
            for aid, value in sorted(latest_values(inputs, group).items()) if value != 0]
