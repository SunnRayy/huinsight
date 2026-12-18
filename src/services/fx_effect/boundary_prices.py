"""Which fund prices the currency effect needs at a period start and does not have (BACKLOG C11).

In the USD view the foreign-asset (QDII) funds are taken out of the CN fund account (A10.4), which
needs each fund's close within 7 days before the start of "this month", YTD and "1 year". One
missing close leaves the whole account unknown (``not_included_unseparable``).

``missing_closes`` runs the engine's own valuation (``assets.asset_native_at``) with a recorder on its
price lookup, so a price is asked for only when the calculation really stopped on it: a fund not held
at that start, or with a refused quantity roll, is never listed. Read-only; the sync passes the
result to ``MarketDataService.backfill_trade_window_prices`` (P3.d; P3.c, ``close_history``,
normally leaves nothing to fetch).
"""
from __future__ import annotations

from datetime import date
from typing import List, Optional, Tuple

from src.services.fx_effect.assets import AssetData, _universe, asset_native_at
from src.services.fx_effect.groups import Point
from src.services.fx_effect.inputs import Inputs
from src.services.fx_effect.periods import resolve_period

PERIODS_WITH_START = ("this_month", "ytd", "1y")


class _Recorder(AssetData):
    def __init__(self, inputs: Inputs):
        super().__init__(inputs)
        self.missed: List[Tuple[str, date]] = []

    def close(self, asset_id: str, day: date) -> Optional[float]:
        found = super().close(asset_id, day)
        if found is None:
            self.missed.append((asset_id, day))
        return found


def missing_closes(db, today: Optional[date] = None, cfg=None) -> List[Tuple[str, date]]:
    """``[(fund id, period start)]`` without a close, oldest start first."""
    if cfg is None:
        from src.services.money.exposure import load_exposure
        cfg = load_exposure(db)
    today = today or date.today()
    groups = [g for g in cfg.cny_groups.values() if g.subtract_not_included]
    if not groups:
        return []
    data = _Recorder(Inputs(db, cfg, today, r="USD"))
    now = Point("now", today)
    for start in sorted({resolve_period(p, None, None, today).t0 for p in PERIODS_WITH_START}):
        point = Point("month_end", start)
        for group in groups:
            funds = _universe(data, group, point, now, qdii=True)
            for asset_id in funds:
                asset_native_at(data, group, asset_id, point, funds)
    return data.missed
