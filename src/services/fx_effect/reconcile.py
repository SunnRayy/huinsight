"""Reconciliation with the existing FX line (docs/api-specs/fx-effect.md A4, period ``all``).

``usd_flow_fx_effect`` (``src/services/pnl/bridge.py``, the lifetime bridge's FX line; it was
``/performance/summary``'s ``fx_effect_cny`` until Program DCY Phase 2 removed it) is Σ (amount_cny − F_i × today's rate): positive when the dollar
falls. With V0 = 0 the exact groups' currency effect is Σ F_i·(r1 − r_i), so

    currency effect + bridge = Σ F_i·(r_recorded,i − r_daily,i)   (when r1 = today's rate)

``rate_source_difference`` is that right-hand side (each flow's own ``fx_cny_per_native``
against ``fx_daily``), and ``difference`` is what is left after it; within 1 yuan or the
response gets ``reconciliation_gap``. CNY only (A10.6): the USD view answers ``null`` with
``reconciliation_cny_only`` (``engine.compute_fx_effect``); the bridge line is a CNY quantity.
"""
from __future__ import annotations

import logging
from typing import Optional, Sequence, Tuple

from src.services.fx_effect.inputs import Inputs
from src.services.fx_effect.methods import Calc, r2

logger = logging.getLogger(__name__)

GAP_TOLERANCE_CNY = 1.0


def bridge_fx(db, ctx=None) -> Optional[float]:
    """The bridge's FX line, at the request's stored rate (``ctx.usd_cny_today()``: ``fx.latest``
    → fallback; ``ctx`` None → a CNY context of its own)."""
    from src.services.pnl.bridge import usd_flow_fx_effect
    from src.services.pnl.engine import _resolve_today_fx

    try:
        return usd_flow_fx_effect(db, _resolve_today_fx(db, ctx))
    except Exception:  # a pre-Returns DB has no flow tables
        logger.debug("fx_effect: bridge fx line unavailable", exc_info=True)
        return None


def reconcile(inputs: Inputs, exact_groups: Sequence[Tuple[object, Calc]]) -> Optional[dict]:
    """The A4 object, or None (``reconciliation_unavailable``) when a term is unknown."""
    usd = [(g, c) for g, c in exact_groups if getattr(g, "currency", None) == "USD"]
    if not usd or any(not calc.known for _, calc in usd):
        inputs.problem("reconciliation_unavailable")
        return None
    bridge = bridge_fx(inputs.db, inputs.ctx)
    if bridge is None:
        inputs.problem("reconciliation_unavailable")
        return None
    effect = sum(calc.currency_effect for _, calc in usd)
    rate_source = sum(flow.amount * (flow.recorded_rate - daily.rate)
                      for _, calc in usd for flow, daily in calc.flows if daily is not None)
    difference = effect + bridge - rate_source
    if abs(difference) > GAP_TOLERANCE_CNY:
        inputs.problem("reconciliation_gap")
    return {
        "bridge_fx": r2(bridge),
        "exact_groups_currency_effect": r2(effect),
        "rate_source_difference": r2(rate_source),
        "difference": r2(difference),
    }
