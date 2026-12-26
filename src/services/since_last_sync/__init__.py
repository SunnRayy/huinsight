"""What changed since the last sync (docs/api-specs/since-last-sync.md).

``compute_since_last_sync`` answers ``GET /performance/since-last-sync``: the two syncs (A1, D2), the
net-worth bridge (A3.2), P&L (A3.4) and the forecast steps (A3.3). Read-only. Amounts are in the
served reporting currency R; the forecast inputs stay in the goal currency G.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from src.services.since_last_sync.pair import candidates, choose_pair

PNL_KEYS = (("lifetime", "lifetime_pl"), ("unrealized", "unrealized_pl"), ("realized", "realized_pl"))


def _pnl(start, end, scope_key: str, r: str):
    if r != "CNY":
        return None, "stored_cny_only"
    a, b = start.metrics.get(scope_key) or {}, end.metrics.get(scope_key) or {}
    out = {}
    for name, key in PNL_KEYS:
        if a.get(key) is None or b.get(key) is None:
            return None, "no_previous_sync_snapshot"
        out[name] = {"before": round(float(a[key]), 2), "after": round(float(b[key]), 2),
                     "change": round(float(b[key]) - float(a[key]), 2)}
    return out, None


def compute_since_last_sync(db, *, include_non_rebalanceable: bool = False, ctx=None,
                            today: Optional[date] = None, cfg=None) -> dict:
    """The ``SinceLastSync`` body of spec A2 (without the envelope)."""
    from src.services.fx_effect.in_r import served
    from src.services.fx_effect.inputs import Inputs
    from src.services.money.reporting import ensure_context
    from src.services.since_last_sync.bridge import net_worth_change
    from src.services.since_last_sync.forecast import forecast_change

    ctx = ensure_context(db, ctx)
    scope_key = "all_assets" if include_non_rebalanceable else "rebalanceable"
    body = {"start": None, "end": None, "start_rule": None, "scope": scope_key,
            "net_worth": None, "net_worth_reason": "no_previous_sync_snapshot",
            "pnl": None, "pnl_reason": "no_previous_sync_snapshot",
            "forecast": None, "forecast_reason": "no_previous_sync_snapshot", "problems": [],
            "computed_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()}
    pair = choose_pair(candidates(db))
    if pair is None:
        return body
    start, end, rule = pair
    if cfg is None:
        from src.services.money.exposure import load_exposure
        cfg = load_exposure(db)
    inputs = Inputs(db, cfg, today or date.today(), r=served(ctx), ctx=ctx)
    net_worth, problems = net_worth_change(db, inputs, cfg, start, end,
                                           all_assets=include_non_rebalanceable)
    pnl, pnl_reason = _pnl(start, end, scope_key, inputs.r)
    forecast, forecast_reason = forecast_change(start, end)
    body.update(start=start.point(), end=end.point(), start_rule=rule,
                net_worth=net_worth, net_worth_reason=None, pnl=pnl, pnl_reason=pnl_reason,
                forecast=forecast, forecast_reason=forecast_reason,
                problems=sorted(set(problems) | set(inputs.problems)))
    return body
