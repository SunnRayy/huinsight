"""Every stored row of one ``fx_daily`` pair, read with one query per request (BACKLOG B18).

``RateSeries.rate`` and ``RateSeries.latest`` answer the ``fx.rate`` and ``fx.latest`` rules for any
day without another query. Held per request by ``ReportingContext.rate_series``; never shared
across requests. Read only.
"""
from __future__ import annotations

import bisect
from datetime import date
from typing import List, Optional

from src.services.money.fx import LOOKBACK_DAYS, FxRate, _as_date, _to_rate, _today


class RateSeries:
    """Every stored row of one pair (``rate > 0``), read with **one** query.

    ``rate(on)`` and ``latest(as_of)`` answer exactly as ``rate(db, pair, on)`` and
    ``latest(db, pair, as_of)`` do, for any day, without another query: the newest row on or
    before the day (``(date, pair)`` is the primary key, so there is one), at most 5 days old
    for ``rate``. Held per request (``ReportingContext.rate_series``), never across requests.
    """

    def __init__(self, pair: str, rows: List[FxRate]):
        self.pair = pair
        self._rows = sorted(rows, key=lambda r: r.date)
        self._dates = [r.date for r in self._rows]

    @classmethod
    def load(cls, db, pair: str) -> "RateSeries":
        """One query; a failure (no ``fx_daily`` table) raises."""
        rows = db.execute(
            "SELECT date, rate, source FROM fx_daily WHERE pair = ? AND rate > 0 ORDER BY date",
            [pair],
        ).fetchall()
        return cls(pair, [_to_rate(pair, row) for row in rows])

    def _on_or_before(self, day: date) -> Optional[FxRate]:
        i = bisect.bisect_right(self._dates, day)
        return self._rows[i - 1] if i else None

    def rate(self, on) -> Optional[FxRate]:
        day = _as_date(on)
        row = self._on_or_before(day)
        return row if row is not None and (day - row.date).days <= LOOKBACK_DAYS else None

    def latest(self, as_of=None) -> Optional[FxRate]:
        return self._on_or_before(_today(as_of))
