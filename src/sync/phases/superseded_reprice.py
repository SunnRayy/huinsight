"""Reprice superseded holdings snapshots that carry a later close (backlog B43, after B42 / V225).

The price refresh (``_update_from_dsa`` / ``_dsa_predicate`` in ``src/sync/dsa_sync.py``) reprices
only the newest row of each (asset_id, source_system), to the latest close, and that close can be
dated after the row's snapshot_date. When a later sync's reader then writes a snapshot dated before
that close, the old newest row becomes superseded while still carrying the later price, so its
month-end value uses a price from after its own date (the damage V225 repaired once, and the
advisory check ``superseded_rows_not_repriced`` reports).

This step, run in P2 right after the readers (``orchestrator._run_phase2_ingest``, step 2.4.10a,
before the B33 RSU restatement, which recomputes RSU values from the stored price), repeats V225's
repair on every sync. Signature, matching, windows, rounding and columns are V225's
(``src/database/migrations/225_reprice_superseded_history.sql``):

- signature: a non-legacy row that is not the newest of its (asset_id, source_system) and whose
  ``CAST(price_updated_at AS DATE)`` is later than the next snapshot_date of the same pair;
- ``market_price_unit`` = the newest ``market_daily`` close (> 0) on or before snapshot_date and at
  most ``CLOSE_LOOKBACK_DAYS`` before it, matched with ``dsa_sync._MD_MATCH``;
  ``market_value_native`` = ROUND(quantity x close, 2);
- USD/HKD: ``fx_rate``/``fx_date`` = the newest ``fx_daily`` rate > 0 within ``fx.LOOKBACK_DAYS``
  on or before snapshot_date, ``market_value`` = ROUND(native x rate, 2); CNY: ``market_value`` =
  native, ``fx_rate``/``fx_date`` kept;
- ``price_updated_at`` = the close's date, ``price_source`` = ``PRICE_SOURCE``, ``updated_at`` = now.

Never: quantity, is_shadow, snapshot_date or cost columns touched; the newest row of any
(asset_id, source_system) touched (it has no next snapshot); a row created or deleted; a legacy row
(``attribution.BOUNDARY_LEGACY_SOURCES``: the PIS family and 'AIA') touched. Rows without a close,
a rate, a quantity or a supported currency are left as they are and returned as notes. A repaired
row no longer matches the signature, so a second run changes nothing. The newest row is untouched,
so today's net worth cannot move through this step.

When a row is repriced, the earliest repriced month is left in ``sync_state`` under
``attribution.RECOMPUTE_FROM_KEY`` (an earlier pending hint wins); the post-P8
``recompute_after_sync`` recomputes the stored attribution months from there.

No archive table (retention, AGENTS.md Rule 25: a per-sync archive would grow without bound); the
cloud's timestamped GCS backups of every flush cover reversal.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import List, Optional, Tuple

from src.services.attribution import BOUNDARY_LEGACY_SOURCES
from src.services.money.fx import CURRENCY_PAIR, LOOKBACK_DAYS as FX_LOOKBACK_DAYS
from src.sync.dsa_sync import _MD_MATCH

logger = logging.getLogger(__name__)

PRICE_SOURCE = "superseded_restated_close"
CLOSE_LOOKBACK_DAYS = 7  # V225's close window


@dataclass(frozen=True)
class SupersededRow:
    id: int
    asset_id: str
    source_system: str
    snapshot_date: date
    currency: str
    old_price_updated_at: object
    close: object = None
    close_date: Optional[date] = None
    fx_rate: object = None
    fx_date: Optional[date] = None
    market_value_native: object = None
    market_value: object = None
    reason: Optional[str] = None      # None = repriceable; else why the row is left


def _plan_sql() -> str:
    legacy = ", ".join(f"'{s}'" for s in sorted(BOUNDARY_LEGACY_SOURCES))
    foreign = ", ".join(f"'{c}'" for c in sorted(CURRENCY_PAIR))
    supported = ", ".join(f"'{c}'" for c in ["CNY"] + sorted(CURRENCY_PAIR))
    return f"""
    WITH next_dates AS (
        SELECT asset_id, source_system, snapshot_date,
               LEAD(snapshot_date) OVER (PARTITION BY asset_id, source_system ORDER BY snapshot_date)
                   AS next_snapshot_date
        FROM (SELECT DISTINCT asset_id, source_system, snapshot_date FROM holdings)
    ),
    damaged AS (
        SELECT h.id, h.asset_id, h.source_system, h.snapshot_date,
               UPPER(COALESCE(h.currency, 'CNY')) AS currency, h.quantity,
               h.fx_rate, h.fx_date, h.price_updated_at
        FROM holdings h
        JOIN next_dates n
          ON n.asset_id = h.asset_id AND n.source_system = h.source_system
         AND n.snapshot_date = h.snapshot_date
        WHERE n.next_snapshot_date IS NOT NULL
          AND h.price_updated_at IS NOT NULL
          AND CAST(h.price_updated_at AS DATE) > n.next_snapshot_date
          AND h.source_system NOT IN ({legacy})
    ),
    closes AS (
        SELECT d.id, md.date AS close_date, md.close,
               ROW_NUMBER() OVER (PARTITION BY d.id ORDER BY md.date DESC, md.id DESC) AS rn
        FROM damaged d
        JOIN market_daily md ON {_MD_MATCH.format(h="d")}
        WHERE md.date <= d.snapshot_date
          AND md.date >= d.snapshot_date - {int(CLOSE_LOOKBACK_DAYS)}
          AND md.close > 0
    ),
    rates AS (
        SELECT d.id, f.date AS rate_date, f.rate,
               ROW_NUMBER() OVER (PARTITION BY d.id ORDER BY f.date DESC) AS rn
        FROM damaged d
        JOIN fx_daily f ON f.pair = d.currency || 'CNY'
        WHERE d.currency IN ({foreign})
          AND f.date <= d.snapshot_date
          AND f.date >= d.snapshot_date - {int(FX_LOOKBACK_DAYS)}
          AND f.rate > 0
    ),
    priced AS (
        SELECT d.*, c.close AS new_close, c.close_date, r.rate, r.rate_date,
               ROUND(CAST(d.quantity AS DOUBLE) * CAST(c.close AS DOUBLE), 2) AS native_calc,
               CASE
                   WHEN c.close IS NULL THEN 'no_close'
                   WHEN d.quantity IS NULL THEN 'no_quantity'
                   WHEN d.currency NOT IN ({supported}) THEN 'unsupported_currency'
                   WHEN d.currency <> 'CNY' AND r.rate IS NULL THEN 'no_fx_rate'
                   ELSE NULL
               END AS reason
        FROM damaged d
        LEFT JOIN closes c ON c.id = d.id AND c.rn = 1
        LEFT JOIN rates r ON r.id = d.id AND r.rn = 1
    )
    SELECT id, asset_id, source_system, snapshot_date, currency, price_updated_at,
           new_close, close_date,
           CASE WHEN currency = 'CNY' THEN fx_rate ELSE CAST(rate AS DECIMAL(20,10)) END,
           CASE WHEN currency = 'CNY' THEN fx_date ELSE rate_date END,
           CAST(native_calc AS DECIMAL(20,2)),
           CAST(CASE WHEN currency = 'CNY' THEN native_calc
                     ELSE ROUND(native_calc * CAST(rate AS DOUBLE), 2) END AS DECIMAL(20,2)),
           reason
    FROM priced
    ORDER BY snapshot_date, asset_id, source_system
    """


def plan_superseded_reprice(connector) -> List[SupersededRow]:
    """Read only: every signature row, with its new values (``reason`` None) or why it is left."""
    out: List[SupersededRow] = []
    for (hid, asset_id, source, snap, cur, old_pu, close, close_date, fx_rate, fx_date, native,
         value, reason) in connector.execute(_plan_sql()).fetchall():
        if reason is not None:
            close = close_date = fx_rate = fx_date = native = value = None
        out.append(SupersededRow(hid, asset_id, source, snap, cur, old_pu, close, close_date,
                                 fx_rate, fx_date, native, value, reason))
    return out


def reprice_superseded_rows(connector) -> Tuple[int, int, List[str]]:
    """Apply the plan in one transaction. Returns (rows repriced, rows left, notes on rows left)."""
    from src.sync.phases.rsu_restate import _request_attribution_recompute

    connector.execute("BEGIN TRANSACTION")
    try:
        plan = plan_superseded_reprice(connector)
        todo = [r for r in plan if r.reason is None]
        left = [r for r in plan if r.reason is not None]
        for r in todo:
            connector.execute(
                """
                UPDATE holdings
                SET market_price_unit = ?,
                    market_value_native = ?,
                    market_value = ?,
                    fx_rate = ?,
                    fx_date = ?,
                    price_updated_at = CAST(CAST(? AS DATE) AS TIMESTAMP),
                    price_source = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND price_updated_at IS NOT DISTINCT FROM ?
                """,
                [r.close, r.market_value_native, r.market_value, r.fx_rate, r.fx_date,
                 r.close_date, PRICE_SOURCE, r.id, r.old_price_updated_at],
            )
        first_month = None
        if todo:
            earliest = min(r.snapshot_date for r in todo).replace(day=1)
            first_month = _request_attribution_recompute(connector, earliest, by="superseded_reprice")
        connector.execute("COMMIT")
    except Exception:
        connector.execute("ROLLBACK")
        raise
    notes = [f"{r.asset_id} {r.source_system} {r.snapshot_date}: {r.reason}" for r in left]
    for note in notes:
        logger.info("superseded_reprice: left %s", note)
    if todo:
        logger.info("superseded_reprice: %d superseded rows repriced to their own day's close "
                    "(%d left); attribution from %s", len(todo), len(left), first_month)
    return len(todo), len(left), notes
