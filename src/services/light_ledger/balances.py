"""The month-by-month balances of a bank asset, from one source, on the day each one is true
(light-web-ledger.md §2.2 items 1 and 5).

- A Financial Summary (or Consolidated) row labelled ``YYYY-MM-01`` holds the value of the **end** of that month
  (data-pipeline-v6.md), so its effective date is that month end. Read by its label, a mid-month deposit would
  look newer than a balance that already contains it.
- One source per asset. Two sources that both cover a pension would make consecutive balances jump between them.
- ``is_shadow`` is not a filter: an older row of the chosen source is a superseded snapshot, still history.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

#: Their month-start label means the month end.
MONTH_LABEL_SOURCES = ("Financial_Summary_Excel", "Consolidated")
_LEGACY_PREFIX = "PIS"


@dataclass(frozen=True)
class Balance:
    """One balance. ``stored`` is the CNY value; ``native`` the same amount in ``currency`` when it was recorded."""

    effective: date
    label: date
    stored: float
    native: Optional[float]
    currency: str
    source: str
    name: Optional[str] = None


def month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def effective_date(label: date, source: Optional[str]) -> date:
    """The day a holdings row is true: the month end for a month-start label of a monthly source, else its date."""
    return month_end(label) if source in MONTH_LABEL_SOURCES and label.day == 1 else label


def _source_rank(source: str, newest: date) -> Tuple[int, int]:
    """Smallest first: the Financial Summary, Consolidated, any other reader, then the legacy PIS copies. Among
    equals, the source reported last."""
    if source in MONTH_LABEL_SOURCES:
        rank = MONTH_LABEL_SOURCES.index(source)
    else:
        rank = 3 if source.startswith(_LEGACY_PREFIX) else 2
    return rank, -newest.toordinal()


def balance_history(db, asset_ids: Iterable[str]) -> Dict[str, List[Balance]]:
    """``{asset_id: balances by effective date}`` in one query. An asset without a row is absent."""
    wanted = sorted({a for a in asset_ids if a})
    if not wanted:
        return {}
    rows = db.execute(
        "SELECT asset_id, COALESCE(source_system, ''), snapshot_date, SUM(market_value), "
        "CASE WHEN COUNT(*) = COUNT(market_value_native) THEN SUM(market_value_native) END, "
        "MAX(COALESCE(currency, 'CNY')), MAX(asset_name) FROM holdings "
        f"WHERE asset_id IN ({', '.join('?' for _ in wanted)}) AND market_value IS NOT NULL "
        "GROUP BY 1, 2, 3 ORDER BY 1, 2, 3", wanted).fetchall()
    by_source: Dict[str, Dict[str, List[Balance]]] = defaultdict(lambda: defaultdict(list))
    for asset_id, source, label, stored, native, currency, name in rows:
        by_source[asset_id][source].append(Balance(
            effective_date(label, source), label, float(stored), None if native is None else float(native),
            str(currency).upper(), source, name))
    out = {}
    for asset_id, sources in by_source.items():
        chosen = min(sources, key=lambda s: _source_rank(s, max(b.label for b in sources[s])))
        latest_of_day = {b.effective: b for b in sorted(sources[chosen], key=lambda b: b.label)}
        out[asset_id] = [latest_of_day[day] for day in sorted(latest_of_day)]
    return out


def latest_on_or_before(balances: Sequence[Balance], day: date) -> Optional[Balance]:
    found = None
    for balance in balances:
        if balance.effective > day:
            break
        found = balance
    return found


def exactly_on(balances: Sequence[Balance], day: date) -> Optional[Balance]:
    return next((b for b in balances if b.effective == day), None)
