"""Restate RSU_Excel holdings history from the current ledger (backlog B33, option a).

RSU holdings are derived from the RSU workbook ledger (``src/sources/hooks/rsu.py``): each sync
writes one row dated the sync day and older rows are never rewritten. A trade entered late (with
its real, earlier date) therefore leaves every snapshot between the trade date and the entry with
the pre-trade quantity, while ``transactions`` always hold today's ledger.

This step, run in P2 right after the readers, rewrites those rows from the ledger:

- quantity at a row's ``snapshot_date`` = the sum of the asset's stored ``RSU_Excel`` ledger
  quantities dated on or before it. This is the hook's own convention (``quantity.sum()`` over the
  ledger), so a restated row is exactly what the reader would have written that day with today's
  ledger. For vest and sell it equals ``attribution_close.signed_quantity`` (vest +|q|, sell −|q|)
  because the hook refuses a ledger whose sign contradicts its type (``_assert_signs_match_types``);
  the two differ only for an ``other`` row carrying units, where the hook's sum is kept so the
  history agrees with the row written today.
- ``market_value_native`` = ROUND(quantity × the row's own ``market_price_unit``, 2) and
  ``market_value`` (CNY) = ROUND(native × the row's own ``fx_rate``, 2), the rounding of
  ``_update_rsu_prices_from_external_sources``. Price, currency, rate, rate date, ``is_shadow``
  and ``snapshot_date`` are never touched. A zero quantity is worth 0 without a price.

Never: a row created or deleted, ``is_shadow`` changed (AGENTS.md Rule 4), a global
MAX(snapshot_date) (Rule 3; everything is per asset and per row date), a negative quantity
written. Left as they are (and logged): rows of an asset with no ledger rows, rows dated before
the asset's first ledger row, rows whose ledger total is materially negative, and each asset's
newest row (the reader wrote it from today's ledger in this sync, so today's net worth cannot move
through this step). A row whose price or rate is unknown gets its quantity and keeps the value it
cannot recompute.

When a row changes, the earliest changed month is left in ``sync_state`` under
``attribution.RECOMPUTE_FROM_KEY``; the post-P8 ``recompute_after_sync`` recomputes the stored
attribution months from there and clears it (a failed recompute keeps it for the next sync).
"""
from __future__ import annotations

import json
import logging
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

SOURCE = "RSU_Excel"
QTY_TOLERANCE = 1e-6  # the hook's liquidation tolerance (derive_rsu_holdings)


@dataclass(frozen=True)
class RestatedRow:
    snapshot_date: date
    asset_id: str
    old_quantity: float
    new_quantity: float
    old_native: Optional[float]
    new_native: Optional[float]
    old_value: Optional[float]
    new_value: Optional[float]


def _f(v) -> Optional[float]:
    return None if v is None else float(v)


def _as_date(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _ledger(db) -> Dict[str, Tuple[List[date], List[float]]]:
    """Per asset: ledger dates (ascending) and the running quantity total at each date."""
    rows = db.execute(
        """
        SELECT asset_id, CAST(transaction_date AS DATE) AS d, SUM(CAST(quantity AS DOUBLE))
        FROM transactions
        WHERE source_system = ? AND quantity IS NOT NULL
        GROUP BY asset_id, d
        ORDER BY asset_id, d
        """,
        [SOURCE],
    ).fetchall()
    out: Dict[str, Tuple[List[date], List[float]]] = {}
    for asset_id, d, qty in rows:
        dates, totals = out.setdefault(asset_id, ([], []))
        dates.append(_as_date(d))
        totals.append((totals[-1] if totals else 0.0) + float(qty))
    return out


def plan_restatement(db) -> Tuple[List[RestatedRow], List[str]]:
    """Read only: the RSU_Excel rows whose quantity differs from the ledger, and notes on rows left."""
    ledger = _ledger(db)
    rows = db.execute(
        """
        SELECT snapshot_date, asset_id, quantity, market_price_unit, fx_rate,
               market_value_native, market_value
        FROM holdings
        WHERE source_system = ?
        ORDER BY asset_id, snapshot_date
        """,
        [SOURCE],
    ).fetchall()
    newest: Dict[str, date] = {}
    for snap, asset_id, *_ in rows:
        newest[asset_id] = max(newest.get(asset_id, _as_date(snap)), _as_date(snap))

    plan: List[RestatedRow] = []
    notes: List[str] = []
    for snap, asset_id, qty, price, fx_rate, native, value in rows:
        snap = _as_date(snap)
        if asset_id not in ledger:
            continue                                    # no ledger rows at all: untouched
        dates, totals = ledger[asset_id]
        i = bisect_right(dates, snap)
        if i == 0:
            notes.append(f"{asset_id} {snap}: predates the ledger, left as it is")
            continue
        new_qty = totals[i - 1]
        old_qty = _f(qty) or 0.0
        if abs(new_qty) < QTY_TOLERANCE:
            new_qty = 0.0
        if abs(new_qty - old_qty) <= QTY_TOLERANCE:
            continue
        if snap == newest[asset_id]:
            notes.append(f"{asset_id} {snap}: newest row {old_qty:g} differs from the ledger "
                         f"{new_qty:g}; left to the reader")
            continue
        if new_qty < 0:
            notes.append(f"{asset_id} {snap}: ledger total {new_qty:g} is negative, left as it is")
            continue
        new_qty = round(new_qty, 8)
        new_native, new_value = _f(native), _f(value)
        if new_qty == 0:
            new_native, new_value = 0.0, 0.0
        elif price is None:
            notes.append(f"{asset_id} {snap}: no unit price, quantity restated, value kept")
        else:
            new_native = round(new_qty * float(price), 2)
            if fx_rate is None:
                notes.append(f"{asset_id} {snap}: no fx_rate, native restated, CNY value kept")
            else:
                new_value = round(new_native * float(fx_rate), 2)
        plan.append(RestatedRow(snap, asset_id, old_qty, new_qty, _f(native), new_native,
                                _f(value), new_value))
    return plan, notes


def _request_attribution_recompute(db, first_month: date, by: str = "rsu_restate") -> date:
    """Keep the earliest month to recompute in sync_state (an earlier pending hint wins).

    ``by`` names the step in the hint (informational; also used by superseded_reprice).
    """
    from src.services.attribution import RECOMPUTE_FROM_KEY

    pending = db.execute("SELECT value FROM sync_state WHERE key = ?", [RECOMPUTE_FROM_KEY]).fetchone()
    if pending and pending[0]:
        try:
            first_month = min(first_month, date.fromisoformat(json.loads(pending[0])["from"]))
        except (ValueError, KeyError, TypeError):
            logger.warning("%s: unreadable %s hint %r replaced", by, RECOMPUTE_FROM_KEY, pending[0])
    db.execute(
        """
        INSERT INTO sync_state (key, value, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at
        """,
        [RECOMPUTE_FROM_KEY, json.dumps({"from": first_month.isoformat(), "by": by})],
    )
    return first_month


def restate_rsu_holdings(db) -> Tuple[List[RestatedRow], Optional[date], List[str]]:
    """Apply the plan in one transaction. Returns (rows changed, recompute-from month, notes)."""
    plan, notes = plan_restatement(db)
    if not plan:
        return [], None, notes
    db.execute("BEGIN TRANSACTION")
    try:
        for r in plan:
            db.execute(
                """
                UPDATE holdings
                SET quantity = ?, market_value_native = ?, market_value = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE source_system = ? AND asset_id = ? AND snapshot_date = ?
                """,
                [r.new_quantity, r.new_native, r.new_value, SOURCE, r.asset_id, r.snapshot_date],
            )
        earliest = min(r.snapshot_date for r in plan).replace(day=1)
        first_month = _request_attribution_recompute(db, earliest)
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    for note in notes:
        logger.info("rsu_restate: %s", note)
    logger.info("rsu_restate: %d RSU_Excel rows restated; attribution from %s", len(plan), first_month)
    return plan, first_month, notes
