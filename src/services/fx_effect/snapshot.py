"""``metrics.fx_snapshot``: native exposure at a sync (docs/api-specs/fx-effect.md A2).

Written by ``record_sync_metrics`` next to ``metrics.fx_used``; two of them make the
``since_last_sync`` period. Shape::

    {"as_of": "2026-11-10",
     "rates": {"USDCNY": {"rate", "date", "source"}, "HKDCNY": {...}},
     "groups": {"us_brokers": {"native": 12345.67}, ...},
     "assets": {"US_STK_VTI": {"native": 2345.67, "group": "us_brokers"}, ...}}

An unknown native amount is ``null`` (never 0). ``group`` on each asset is an addition to the
spec example: the asset level of ``since_last_sync`` needs to know the owning group.

A10.7 (additive, no migration): ``groups`` also carries the ``cny_accounts`` groups (the fund
platform as a whole, QDII included, as its month-end column) and ``assets`` their assets plus
the not-included funds with ``"group": "not_included"``. Natives only (CNY), no reporting context.

since-last-sync.md A3.1 (additive): a constant-value group (insurance, A10.14) is written too, its
latest reader value per asset (``constant_value.latest_values``), so the next sync can see the value
step. The fx-effect engine never reads it: ``group_calc`` handles a constant group before any
snapshot lookup. ``top_class`` and ``rebalanceable`` per asset are added by ``annotate_snapshot``
(``src/services/since_last_sync/record.py``), which needs the sync's portfolio.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from src.services.fx_effect.assets import now_native
from src.services.fx_effect.groups import (
    Point, estimate_asset_native_at, estimate_native_at, exact_native_at,
)
from src.services.fx_effect.inputs import Inputs
from src.services.fx_effect.methods import r2
from src.services.fx_effect.not_included import not_included_natives


def build_fx_snapshot(db, run_rates, today: Optional[date] = None, cfg=None) -> dict:
    """The snapshot for a sync whose rows were written with ``run_rates`` (a ``RunRates``)."""
    if cfg is None:
        from src.services.money.exposure import load_exposure
        cfg = load_exposure()
    today = today or date.today()
    inputs = Inputs(db, cfg, today)
    now = Point("now", today)
    rates = {}
    for pair, run in sorted(run_rates.rates.items()):
        rates[pair] = {"rate": run.rate, "date": run.date.isoformat() if run.date else None,
                       "source": run.source}
    groups, assets = {}, {}
    qdii = not_included_natives(inputs) if cfg.cny_groups else {}
    for group in cfg.all_groups():
        if group.value_source:  # A10.14 constant value: stored for since-last-sync only (A3.1)
            from src.services.fx_effect.constant_value import latest_values
            values = latest_values(inputs, group)
            known = all(v is not None for v in values.values())
            groups[group.key] = {"native": r2(sum(values.values())) if known else None}
            for aid, value in sorted(values.items()):
                assets[aid] = {"native": r2(value), "group": group.key}
            continue
        if group.method == "exact":
            groups[group.key] = {"native": r2(exact_native_at(inputs, group, now))}
            ids = sorted({r.asset_id for r in inputs.current_rows()
                          if r.source in group.holdings_sources and r.currency == group.currency})
            for aid in ids:
                if aid not in qdii:
                    assets[aid] = {"native": r2(now_native(inputs, group, aid)), "group": group.key}
        else:
            groups[group.key] = {"native": r2(estimate_native_at(inputs, group, now))}
            for asset in group.assets:
                assets[asset.asset_id] = {
                    "native": r2(estimate_asset_native_at(inputs, asset, now)), "group": group.key}
    for aid, native in sorted(qdii.items()):
        assets[aid] = {"native": r2(native), "group": "not_included"}
    return {"as_of": today.isoformat(), "rates": rates, "groups": groups, "assets": assets}
