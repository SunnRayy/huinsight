"""Revalue current foreign holdings rows at the run rate (docs/api-specs/native-values.md A3 row 9).

``_update_from_dsa`` reprices current active rows that have a market price. This step covers
the rest of the current foreign rows, so one sync values every current USD/HKD row at one rate:
``CASH_USD`` rows (no market price) and the broker rows shadowed behind a ``Consolidated`` row
(``consolidated_equals_sum`` compares those, so they must move with it).

What is revalued: rows whose currency has a run rate, of a non-legacy source, with a native
amount and a stored rate, whose rate or rate date differs from the run rate, and that are the
current row of their (asset, source) — the greatest ``snapshot_date`` whatever ``is_shadow``.
A shadowed current row is revalued only at its source's newest snapshot date: an asset that
left its source keeps its last row as it was (principle 4, superseded history is never
restated). Rows with no stored rate (tombstones, and the backfilled rows whose
``market_value`` holds the native amount, A2) are not touched; WS-2 does not repair them.
"""
from __future__ import annotations

import logging

from src.services.money.fx import CURRENCY_PAIR, RunRates

logger = logging.getLogger(__name__)

_REVALUE_SQL = """
UPDATE holdings
SET market_value = ROUND(CAST(market_value_native AS DOUBLE) * CAST(? AS DOUBLE), 2),
    fx_rate = CAST(? AS DECIMAL(20,10)),
    fx_date = CAST(? AS DATE),
    updated_at = CURRENT_TIMESTAMP
WHERE UPPER(currency) = ?
  AND source_system NOT IN ({legacy})
  AND market_value_native IS NOT NULL
  AND fx_rate IS NOT NULL
  AND (fx_rate IS DISTINCT FROM CAST(? AS DECIMAL(20,10))
       OR fx_date IS DISTINCT FROM CAST(? AS DATE))
  AND snapshot_date = (
      SELECT MAX(c.snapshot_date) FROM holdings c
      WHERE c.asset_id = holdings.asset_id AND c.source_system = holdings.source_system
  )
  AND (is_shadow = FALSE OR snapshot_date = (
      SELECT MAX(s.snapshot_date) FROM holdings s WHERE s.source_system = holdings.source_system
  ))
RETURNING source_system
"""


def revalue_current_foreign_rows(connector, rates: RunRates) -> int:
    """Set ``market_value``, ``fx_rate``, ``fx_date`` from the native amount and the run rate.

    Returns the number of rows revalued. ``market_value_native`` is never changed here.
    """
    from src.sync.phases._common import LEGACY_HOLDING_SOURCES

    legacy = ", ".join(f"'{s}'" for s in sorted(LEGACY_HOLDING_SOURCES))
    sql = _REVALUE_SQL.format(legacy=legacy)
    total = 0
    for currency in sorted(CURRENCY_PAIR):
        run = rates.for_currency(currency)
        if run is None:
            continue
        rate = round(float(run.rate), 10)
        rows = connector.execute(
            sql, [rate, rate, run.date, currency, rate, run.date],
        ).fetchall()
        if rows:
            by_source: dict = {}
            for (source,) in rows:
                by_source[source] = by_source.get(source, 0) + 1
            logger.info("FX revalue: %d %s row(s) at %.4f (%s): %s", len(rows), currency,
                        rate, run.date or "fallback", by_source)
        total += len(rows)
    return total
