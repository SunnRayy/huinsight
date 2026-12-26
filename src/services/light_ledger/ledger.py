"""The Gold and RSU ledger as units in and out (light-web-ledger.md §3.1). Reads only.

Stored signs differ per source (AGENTS.md Rule 26): gold rows are magnitudes, RSU sells are negative. Direction
comes from the type here, so both read the same. Within a day, what comes in is counted before what goes out:
a vest and its sell-to-cover share a date.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Dict, Iterable, List, Optional, Tuple

from src.services.light_ledger.authority import RSU

#: Fewer units than this is an empty position (``src/sources/hooks/rsu.py``).
QUANTITY_EPSILON = 1e-6
ACQUISITIONS = ("buy", "vest", "interest")
WEB_KEY = "web:"


@dataclass(frozen=True)
class LedgerRow:
    day: date
    kind: str
    units: float                      # signed: into the position positive
    price: Optional[float]
    net: float
    currency: str
    key: Optional[str] = None         # ``source_event_key``; ``web:<entry id>`` for a web entry
    tx_id: Optional[int] = None


def signed_units(source: str, kind: str, quantity: float) -> float:
    kind = kind.lower()
    if kind in ACQUISITIONS:
        return abs(quantity)
    if "sell" in kind:
        return -abs(quantity)
    # The RSU reader sums the stored quantity of any other row, so its total holds it too.
    return quantity if source == RSU else 0.0


def ordered(rows: Iterable[LedgerRow]) -> List[LedgerRow]:
    return sorted(rows, key=lambda r: (r.day, r.units < 0, float("inf") if r.tx_id is None else r.tx_id))


def ledger(db, source: str, asset_id: Optional[str] = None) -> Dict[str, List[LedgerRow]]:
    """``{asset_id: rows in ledger order}`` of one source from ``transactions``."""
    where, params = (" AND asset_id = ?", [source, asset_id]) if asset_id else ("", [source])
    out: Dict[str, List[LedgerRow]] = {}
    for asset, tx_id, day, kind, qty, price, net, currency, key in db.execute(
            "SELECT asset_id, id, transaction_date, transaction_type, quantity, price_unit, amount_net, currency, "
            f"source_event_key FROM transactions WHERE source_system = ?{where}", params).fetchall():
        kind = str(kind).lower()
        out.setdefault(asset, []).append(LedgerRow(
            day, kind, signed_units(source, kind, float(qty or 0)), None if price is None else float(price),
            float(net or 0), str(currency), key, tx_id))
    return {asset: ordered(rows) for asset, rows in out.items()}


def held(rows: Iterable[LedgerRow]) -> float:
    total = round(sum(r.units for r in rows), 8)
    return 0.0 if abs(total) < QUANTITY_EPSILON else total


def first_shortfall(rows: Iterable[LedgerRow]) -> Optional[Tuple[LedgerRow, float]]:
    """The first row after which fewer than zero units are left, and that balance; None when there is none."""
    balance = 0.0
    for row in ordered(rows):
        balance += row.units
        if balance < -QUANTITY_EPSILON:
            return row, round(balance, 8)
    return None


def unit_cost(source: str, asset_id: str, rows: Iterable[LedgerRow]) -> Optional[float]:
    """Cost of one unit still held, first in first out; None when the rows do not give one."""
    from src.services.portfolio_helpers import replay_fifo_position

    position = replay_fifo_position(asset_id, [
        (r.kind, abs(r.units), r.price, r.net, r.currency, r.day, source) for r in ordered(rows)])
    if position is None or position[0] < QUANTITY_EPSILON:
        return None
    return round(position[1] / position[0], 8)
