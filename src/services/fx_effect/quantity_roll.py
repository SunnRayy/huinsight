"""Fund quantities before the first fund snapshot (docs/api-specs/fx-effect.md A10.11, session 3b).

For a fund-platform asset with no non-legacy holdings row on or before a month end t0, the
quantity at t0 is rolled back from the asset's first non-legacy snapshot S₁ through its reader
transactions::

    q(t0) = q(S₁) − Σ signed quantity of its transactions in (t0, S₁]

Signs: buy, adjustment_buy, dividend_reinvest, transfer_in +; sell, transfer_out −. The
transactions come from ``select_transaction_sources`` (provisional rows left out, as for the
asset flows). The result is **accepted only if** rolling forward from q(t0) through the same
transactions reproduces the quantity of every later snapshot within 0.01 units, and
q(t0) ≥ −0.01 (a value in (−0.01, 0) counts as 0). Anything else is unknown: the caller serves
``missing_native``, never 0.

The value at t0 is q(t0) × the ``market_daily`` close within 7 days before t0 (``AssetData.close``);
no close → unknown. Read-only: it reads ``transactions`` and ``holdings`` only, nothing is stored.

``Roll.status`` says why for the mirror check (counts only): ``accepted``, ``no_snapshot`` (no
non-legacy row in the group's sources), ``quantity_missing`` (a signed trade without a
quantity), ``forward_mismatch`` (a later snapshot off by more than 0.01 units) or ``negative``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Tuple

QTY_SIGNS = {"buy": 1, "adjustment_buy": 1, "dividend_reinvest": 1, "transfer_in": 1,
             "sell": -1, "transfer_out": -1}
TOLERANCE = 0.01   # units (A10.11)
_EPS = 1e-9        # float noise on top of the tolerance

ACCEPTED = "accepted"
NO_SNAPSHOT = "no_snapshot"
QUANTITY_MISSING = "quantity_missing"
FORWARD_MISMATCH = "forward_mismatch"
NEGATIVE = "negative"


@dataclass(frozen=True)
class Roll:
    status: str
    quantity: Optional[float] = None   # q(t0) when accepted
    first_snapshot: Optional[date] = None

    @property
    def accepted(self) -> bool:
        return self.status == ACCEPTED


def applies(group) -> bool:
    """The fund platform only (A10.11): the CNY exact group that holds the not-included funds."""
    return group.currency == "CNY" and group.method == "exact" \
        and bool(getattr(group, "subtract_not_included", False))


def _day(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def snapshots(db, asset_id: str, sources) -> List[Tuple[date, float]]:
    """``[(snapshot_date, Σ quantity)]`` of the asset's non-legacy rows in ``sources``, oldest
    first. No ``is_shadow`` filter: an older reader row is a superseded snapshot, still history."""
    from src.sync.phases._common import LEGACY_HOLDING_SOURCES

    wanted = [s for s in sources if s not in LEGACY_HOLDING_SOURCES]
    if not wanted:
        return []
    rows = db.execute(
        f"SELECT snapshot_date, SUM(CAST(COALESCE(quantity, 0) AS DOUBLE)) FROM holdings "
        f"WHERE asset_id = ? AND source_system IN ({', '.join('?' * len(wanted))}) "
        "GROUP BY snapshot_date ORDER BY snapshot_date", [asset_id, *wanted]).fetchall()
    return [(_day(d), float(q or 0.0)) for d, q in rows]


def signed_trades(db, asset_id: str, resolver=None) -> List[Tuple[date, Optional[float]]]:
    """``[(date, signed quantity or None)]`` of the asset's reader transactions, oldest first."""
    from src.services.transaction_source_selector import select_transaction_sources

    sources = select_transaction_sources(db, asset_id, resolver=resolver)
    if not sources:
        return []
    types = sorted(QTY_SIGNS)
    rows = db.execute(
        f"""SELECT transaction_date, LOWER(transaction_type), CAST(quantity AS DOUBLE)
            FROM transactions WHERE asset_id = ?
              AND source_system IN ({", ".join("?" * len(sources))})
              AND LOWER(transaction_type) IN ({", ".join("?" * len(types))})
              AND COALESCE(is_provisional, FALSE) = FALSE
            ORDER BY transaction_date""", [asset_id, *sources, *types]).fetchall()
    return [(_day(d), None if q is None else QTY_SIGNS[t] * abs(q)) for d, t, q in rows]


def roll_back(snaps: List[Tuple[date, float]], trades: List[Tuple[date, Optional[float]]],
              t0: date) -> Roll:
    """The A10.11 derivation and its two checks on already-loaded rows (pure)."""
    snaps = [(d, q) for d, q in snaps if d > t0]
    if not snaps:
        return Roll(NO_SNAPSHOT)
    first_day, first_qty = snaps[0]
    last_day = snaps[-1][0]
    window = [(d, q) for d, q in trades if t0 < d <= last_day]
    if any(q is None for _, q in window):
        return Roll(QUANTITY_MISSING, first_snapshot=first_day)
    q0 = first_qty - sum(q for d, q in window if d <= first_day)
    for day, qty in snaps[1:]:
        predicted = q0 + sum(q for d, q in window if d <= day)
        if abs(predicted - qty) > TOLERANCE + _EPS:
            return Roll(FORWARD_MISMATCH, first_snapshot=first_day)
    if q0 < -TOLERANCE - _EPS:
        return Roll(NEGATIVE, first_snapshot=first_day)
    return Roll(ACCEPTED, max(q0, 0.0), first_day)


class QuantityRoll:
    """Per-request cache of snapshots, trades and rolls (one ``AssetData`` owns one)."""

    def __init__(self, db, resolver=None):
        self.db, self.resolver = db, resolver
        self._snaps: Dict[Tuple[str, tuple], List[Tuple[date, float]]] = {}
        self._trades: Dict[str, List[Tuple[date, Optional[float]]]] = {}
        self._rolls: Dict[Tuple[str, tuple, date], Roll] = {}

    def roll(self, asset_id: str, sources, t0: date) -> Roll:
        key = (asset_id, tuple(sorted(sources)), t0)
        if key not in self._rolls:
            if key[:2] not in self._snaps:
                self._snaps[key[:2]] = snapshots(self.db, asset_id, key[1])
            if asset_id not in self._trades:
                self._trades[asset_id] = signed_trades(self.db, asset_id, self.resolver)
            self._rolls[key] = roll_back(self._snaps[key[:2]], self._trades[asset_id], t0)
        return self._rolls[key]

    def statuses(self) -> Dict[Tuple[str, date], str]:
        """``{(asset_id, t0): status}`` of every roll made so far (the mirror check)."""
        return {(aid, t0): roll.status for (aid, _, t0), roll in self._rolls.items()}
