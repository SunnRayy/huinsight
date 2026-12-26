"""Roll a stale attribution boundary row forward to the boundary date (backlog P9;
docs/archive/2026-12-11-attribution-stale-close.md).

A boundary row is a source's latest holdings row on or before the month end. When the asset
traded after that row's snapshot and before the boundary, its quantity is rolled forward by
those events and revalued at the best price known on or before the boundary:

- events: the asset's transactions dated ``(snapshot_date, boundary]`` from the row's own source
  (or a co-authority broker when the row is ``Consolidated``); quantities are signed exactly as
  ``attribution_fx.asset_effects`` signs them (by type, ``|quantity|``), never by the stored sign;
- price: the newest ``market_daily`` close on ``[snapshot_date, boundary]`` (within 0.5×–2× of the
  snapshot price), else the snapshot's own unit price; none → the row is kept as it is;
- currency: native ``q'·p``, CNY at ``RateBook.cny(currency, min(boundary, today))``; unknown →
  the row is kept as it is (never 0).

Then every month end takes its own price (:func:`price_at_boundary`, BACKLOG B50;
docs/archive/2026-12-14-month-end-prices.md). The row's price can belong to another day: an earlier one when
nothing traded since the snapshot, a later one because the price refresh reprices a source's newest row.
For a boundary before today, a row of a market-priced asset is worth its quantity × the newest
``market_daily`` close at most ``PRICE_LOOKBACK_DAYS`` before the boundary × the boundary's dated rate. A
row that cannot be priced like that keeps its own value and says why (``price_kept``).

Before both, the row takes its quantity from the trade ledger where that ledger is proven
(:func:`ledger_quantities`, BACKLOG B52; docs/archive/2026-12-14-month-end-quantities.md): a snapshot can miss a
trade, and the 2025-12-31 baseline rows hold the positions of three weeks later. Such a row is not rolled.

Read only.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Tuple

from src.services.attribution_fx import (
    RateBook,
    _REINVEST,
    _TRADE_BUY,
    _TRADE_SELL,
    _TRANSFER_IN,
    _TRANSFER_OUT,
    _VEST,
)

ROLL_IN = _TRADE_BUY + _REINVEST + _TRANSFER_IN + _VEST  # B54: units a reinvested dividend adds roll too
ROLL_OUT = _TRADE_SELL + _TRANSFER_OUT
# Same tolerance as STALE_READER_LIQUIDATION_QTY_TOLERANCE (src/sync/phases/_shadow.py).
QTY_TOLERANCE = 0.01
# Families the price refresh writes to market_daily (MarketDataService.refresh_portfolio_prices).
PRICED_PREFIXES = ("US_STK_", "US_ETF_", "RSU_", "CN_FUND_", "GOLD_")
PRICED_IDS = ("ALTS_Paper_Gold",)
MARKET_PRICE_BAND = (0.5, 2.0)  # unit guard against the snapshot's own price
NO_ROLL_SOURCES = frozenset({"Financial_Summary_Excel"})
# Units; every real match on 2026 data is exact, the nearest mismatch is almost 2 units (B52).
LEDGER_TOLERANCE = 0.01 + 1e-9
PRICE_LOOKBACK_DAYS = 7  # as fx_effect/assets.py; close_history.MONTH_END_LOOKBACK


def signed_quantity(event: dict) -> float:
    """Units the event moves into (+) or out of (−) the position; 0 for a non-unit event."""
    ttype, qty = event["type"], abs(event["quantity"] or 0.0)
    if ttype in ROLL_IN:
        return qty
    if ttype in ROLL_OUT:
        return -qty
    if ttype == "interest" and event.get("source_system") == "Gold_Excel" and event["quantity"] > 0:
        return qty
    return 0.0


def _as_date(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _market_code(asset_id: str) -> Optional[str]:
    if not (asset_id.startswith(PRICED_PREFIXES) or asset_id in PRICED_IDS):
        return None
    from src.validation.reader_validator import extract_symbol

    return extract_symbol(asset_id)


def _events_by_asset(db, asset_ids: List[str], since: date, boundary: date) -> Dict[str, List[dict]]:
    """Unit-moving events of ``asset_ids`` dated ``(since, boundary]``, oldest first."""
    if not asset_ids:
        return {}
    types = ROLL_IN + ROLL_OUT + ("interest",)
    rows = db.execute(
        f"""
        SELECT asset_id, transaction_date, LOWER(transaction_type), quantity, source_system
        FROM transactions
        WHERE asset_id IN ({", ".join(["?"] * len(asset_ids))})
          AND transaction_date > ? AND transaction_date <= ?
          AND LOWER(transaction_type) IN ({", ".join(["?"] * len(types))})
        ORDER BY transaction_date
        """,
        [*asset_ids, str(since), str(boundary), *types],
    ).fetchall()
    out: Dict[str, List[dict]] = {}
    for asset_id, day, ttype, qty, source in rows:
        out.setdefault(asset_id, []).append({
            "date": _as_date(day), "type": ttype, "source_system": source,
            "quantity": float(qty) if qty is not None else 0.0,
        })
    return out


def _closes(db, codes: Iterable[str], boundary: date) -> Dict[str, Tuple[date, float]]:
    """Newest positive close on or before ``boundary`` per market code: ``code → (date, close)``."""
    codes = sorted(set(codes))
    if not codes:
        return {}
    rows = db.execute(
        f"""
        SELECT code, MAX(date), ARG_MAX(close, date)
        FROM market_daily
        WHERE code IN ({", ".join(["?"] * len(codes))}) AND date <= ? AND close > 0
        GROUP BY code
        """,
        [*codes, str(boundary)],
    ).fetchall()
    return {code: (_as_date(day), float(close)) for code, day, close in rows}


def _own_price(row: dict) -> Optional[float]:
    """The row's native unit price: ``market_price_unit``, unless it contradicts native / quantity.

    Schwab_CSV rows before 2026-03 can hold a CNY price in ``market_price_unit`` beside a USD
    ``market_value_native``; multiplying that price by the rate converted it twice (B44). That native value
    is itself only close: it came from CNY at a flat 7.0 (B49). Used here as a unit guard and last resort.
    """
    own, native, qty = row["market_price_unit"] or None, row.get("market_value_native"), row["quantity"]
    if own is None or not native or not qty:
        return own
    implied = native / qty
    lo, hi = MARKET_PRICE_BAND
    return own if implied <= 0 or lo <= own / implied <= hi else implied


def _price(row: dict, close: Optional[Tuple[date, float]]) -> Tuple[Optional[float], Optional[str], Optional[date]]:
    """(native unit price, basis, price date) for a rolled row, or (None, None, None)."""
    own = _own_price(row)
    snap = _as_date(row["snapshot_date"])
    if close is not None and close[0] >= snap:
        lo, hi = MARKET_PRICE_BAND
        if own is None or lo <= close[1] / own <= hi:
            return close[1], "market_close", close[0]
    if own is not None:
        return own, "snapshot_price", snap
    return None, None, None


def _attaches(event_source: str, row_source: str, coauthority: "frozenset[str]") -> bool:
    return event_source == row_source or (row_source == "Consolidated" and event_source in coauthority)


class _Ledgers:
    """Unit movements and snapshots per (asset, reader source), for :func:`ledger_quantities`."""

    def __init__(self, db, asset_ids: List[str], excluded: Iterable[str]):
        excluded = sorted(excluded)
        ids, out = ", ".join(["?"] * len(asset_ids)), ", ".join(["?"] * len(excluded))
        self.moves: Dict[Tuple[str, str], List[Tuple[date, float]]] = {}
        for asset_id, source, day, ttype, qty in db.execute(
                f"SELECT asset_id, source_system, transaction_date, LOWER(transaction_type), quantity "
                f"FROM transactions WHERE asset_id IN ({ids}) AND source_system NOT IN ({out}) "
                "AND COALESCE(is_provisional, FALSE) = FALSE", [*asset_ids, *excluded]).fetchall():
            units = signed_quantity({"type": ttype, "source_system": source, "quantity": float(qty or 0.0)})
            self.moves.setdefault((asset_id, source), []).append((_as_date(day), units))
        self.snaps: Dict[Tuple[str, str], List[Tuple[date, float]]] = {}
        for asset_id, source, day, qty in db.execute(
                f"SELECT asset_id, source_system, snapshot_date, SUM(quantity) FROM holdings "
                f"WHERE asset_id IN ({ids}) AND source_system NOT IN ({out}) GROUP BY 1, 2, 3",
                [*asset_ids, *excluded]).fetchall():
            self.snaps.setdefault((asset_id, source), []).append((_as_date(day), float(qty or 0.0)))

    def sources(self, asset_id: str) -> List[str]:
        return sorted(s for a, s in self.moves if a == asset_id)

    def at(self, asset_id: str, sources: Iterable[str], day: date) -> float:
        return sum(units for s in sources for d, units in self.moves.get((asset_id, s), ()) if d <= day)

    def opened(self, asset_id: str, day: date) -> bool:
        return any(d <= day for s in self.sources(asset_id) for d, _ in self.moves[(asset_id, s)])

    def proven(self, asset_id: str, sources: List[str], snap_source: str, boundary: date,
               until: Optional[date] = None) -> Optional[float]:
        """The quantity the ledger of ``sources`` gives for ``boundary`` when a ``snap_source`` snapshot on or
        after it (and not after ``until``) holds exactly what that ledger says for its day; else None."""
        for day, qty in self.snaps.get((asset_id, snap_source), ()) if sources else ():
            if day < boundary or (until is not None and day > until) or qty <= 0:
                continue
            if abs(self.at(asset_id, sources, day) - qty) <= LEDGER_TOLERANCE:
                held = self.at(asset_id, sources, boundary)
                return 0.0 if abs(held) <= LEDGER_TOLERANCE else held if held > 0 else None
        return None


def _at_quantity(row: dict, quantity: float, expected: float) -> dict:
    """``row`` with the ledger's quantity at its own unit price. ``expected``: the quantity the row would
    have had by rolling; a difference is kept in ``from_ledger`` for the sync message."""
    before, scale = row["quantity"], (quantity / row["quantity"] if row["quantity"] else 0.0)
    native = row.get("market_value_native")
    out = {**row, "quantity": quantity, "market_value": row["market_value"] * scale,
           "market_value_native": native * scale if native is not None else None, "ledger": True}
    if abs(expected - quantity) > LEDGER_TOLERANCE:
        out["from_ledger"] = {"before": before if row.get("floor") else expected, "quantity": quantity}
    return out


def ledger_quantities(db, used: Dict[str, Tuple[List[dict], List[dict], bool]], boundary: date, *, today: date,
                      coauthority: "frozenset[str]", legacy_sources: Iterable[str], skip: Iterable[str] = ()
                      ) -> Dict[str, Tuple[List[dict], List[dict], bool]]:
    """``used`` (per asset: used rows, all rows, history floor) with the quantities the trade ledger proves.

    - A reader row: its own source's ledger, proven by a snapshot up to the end of the next month.
    - A ``Consolidated`` row: its brokers' ledgers together, proven by a ``Consolidated`` snapshot the same way.
    - A history-floor row: the ledger of the asset's one reader source, proven by any later snapshot. It then
      counts as that reader's row (no source change in the month).
    - A money fund (its ledger mixes money in and out) only leaves the floor: when its ledger agrees with the
      floor row, or, when nothing was recorded by the boundary, with quantity 0 and ``not_opened``.

    Everything else, and every boundary from today on, stays as it is.
    """
    if boundary >= today:
        return used
    from src.services.attribution_balance import money_fund_ids

    skip = set(skip)
    ids = sorted(a for a in used if a not in skip and _market_code(a))
    if not ids:
        return used
    ledgers = _Ledgers(db, ids, set(legacy_sources) | NO_ROLL_SOURCES | {"Insurance_Excel"})
    money_funds = money_fund_ids(db)
    nxt = (boundary.replace(day=1) + timedelta(days=31)).replace(day=1)
    if boundary.day != monthrange(boundary.year, boundary.month)[1]:
        nxt = boundary
    until = nxt.replace(day=monthrange(nxt.year, nxt.month)[1])
    closes = _closes(db, {_market_code(a) for a in ids}, boundary)

    def priceable(asset_id: str, row: dict) -> bool:
        close = closes.get(_market_code(asset_id))  # a false zero row has no value of its own to scale
        return bool(row["quantity"]) or (close is not None
                                         and close[0] >= boundary - timedelta(days=PRICE_LOOKBACK_DAYS))

    def reader_row(asset_id: str, row: dict) -> dict:
        source, snap = row["source_system"], _as_date(row["snapshot_date"])
        names = [s for s in ledgers.sources(asset_id)
                 if s == source or (source == "Consolidated" and s in coauthority)]
        quantity = ledgers.proven(asset_id, names, source, boundary, until)
        if quantity is None or not priceable(asset_id, row):
            return row
        moved = ledgers.at(asset_id, names, boundary) - ledgers.at(asset_id, names, snap)
        return _at_quantity(row, quantity, row["quantity"] + moved)

    out = dict(used)
    for asset_id in ids:
        rows, all_rows, floor = used[asset_id]
        if not floor:
            if asset_id not in money_funds:
                out[asset_id] = ([reader_row(asset_id, r) for r in rows], all_rows, False)
            continue
        sources = ledgers.sources(asset_id)
        if asset_id in money_funds and sources and not ledgers.opened(asset_id, boundary):
            out[asset_id] = ([{**r, "quantity": 0.0, "market_value": 0.0, "market_value_native": 0.0,
                               "ledger": True, "not_opened": True,
                               "from_ledger": {"before": r["quantity"], "quantity": 0.0}} for r in rows],
                             all_rows, False)
            continue
        if len(sources) != 1 or len(rows) != 1:
            continue
        row = rows[0]
        quantity = ledgers.proven(asset_id, sources, sources[0], boundary)
        if quantity is None or not priceable(asset_id, row):
            continue
        if asset_id in money_funds and abs(quantity - row["quantity"]) > LEDGER_TOLERANCE:
            continue
        out[asset_id] = ([_at_quantity({**row, "floor": True}, quantity, row["quantity"])], all_rows, False)
    return out


def roll_row(row: dict, events: List[dict], close, rates: RateBook, rate_day: date,
             coauthority: "frozenset[str]") -> dict:
    """``row`` rolled to the boundary, or ``row`` itself when nothing moved, it cannot be valued, or it
    already has the ledger's quantity at the boundary (B52)."""
    if row.get("ledger"):
        return row
    snap = _as_date(row["snapshot_date"])
    mine = [e for e in events if e["date"] > snap and _attaches(e["source_system"], row["source_system"],
                                                               coauthority)]
    moved = sum(signed_quantity(e) for e in mine)
    if not mine or not moved:
        return row
    qty = row["quantity"] + moved
    if qty < -QTY_TOLERANCE:
        return row  # the events contradict the snapshot: keep it, the residual says so
    rolled = {"from_date": snap, "events": len(mine), "quantity_before": row["quantity"]}
    if abs(qty) <= QTY_TOLERANCE:
        return {**row, "quantity": 0.0, "market_value": 0.0, "market_value_native": 0.0,
                "market_price_unit": None, "rolled": {**rolled, "price_basis": None, "price_date": None}}
    price, basis, price_day = _price(row, close)
    rate = rates.cny(row["currency"], rate_day)
    if price is None or rate is None:
        return row  # no price or no dated rate: unknown stays unknown, the old value stays
    native = qty * price
    return {**row, "quantity": qty, "market_value": native * rate, "market_value_native": native,
            "fx_rate": rate, "market_price_unit": price,
            "rolled": {**rolled, "price_basis": basis, "price_date": price_day}}


def roll_forward(db, used: Dict[str, List[dict]], boundary: date, *, rates: RateBook, today: date,
                 coauthority: "frozenset[str]", skip: Iterable[str] = ()) -> Dict[str, List[dict]]:
    """Every asset's used boundary rows, each rolled to ``boundary`` where it applies."""
    from src.services.north_star_flows import _is_fs_cash_asset
    from src.sync.phases._common import LEGACY_HOLDING_SOURCES

    skip = set(skip)
    no_roll = NO_ROLL_SOURCES | set(LEGACY_HOLDING_SOURCES)
    candidates = {a: rows for a, rows in used.items()
                  if a not in skip and not _is_fs_cash_asset(a)
                  and any(r["source_system"] not in no_roll and _as_date(r["snapshot_date"]) < boundary
                          for r in rows)}
    if not candidates:
        return used
    since = min(_as_date(r["snapshot_date"]) for rows in candidates.values() for r in rows)
    events = _events_by_asset(db, sorted(candidates), since, boundary)
    moving = {a: candidates[a] for a in candidates if a in events}
    codes = {a: _market_code(a) for a in moving}
    closes = _closes(db, [c for c in codes.values() if c], boundary)
    rate_day = min(boundary, today)
    out = dict(used)
    for asset_id, rows in moving.items():
        close = closes.get(codes[asset_id]) if codes[asset_id] else None
        out[asset_id] = [r if r["source_system"] in no_roll else
                         roll_row(r, events[asset_id], close, rates, rate_day, coauthority)
                         for r in rows]
    return out


def _close_currency(asset_id: str) -> str:
    return "USD" if asset_id.startswith(("US_STK_", "US_ETF_", "RSU_")) else "CNY"


def _kept(row: dict, reason: str) -> dict:
    return {**row, "price_kept": reason}


def price_at_boundary(db, used: Dict[str, List[dict]], boundary: date, *, rates: RateBook, today: date,
                      skip: Iterable[str] = ()) -> Dict[str, List[dict]]:
    """Every used row of a market-priced asset at the boundary's own close and rate (module docstring, B50).

    Runs after :func:`roll_forward`, history-floor (PIS) rows included: their prices are not the
    boundary's either. Not before today's boundary: the current month's end keeps the live rows, so it
    equals today's net worth. Left alone: ``skip`` (workbook estimates), Financial Summary rows, rows
    without units, money funds (price 1), and assets without a market price.
    """
    if boundary >= today:
        return used
    from src.services.attribution_balance import money_fund_ids

    skip = set(skip)
    codes = {a: _market_code(a) for a in used if a not in skip}
    codes = {a: code for a, code in codes.items() if code}
    if not codes:
        return used
    money_funds = money_fund_ids(db)
    closes = _closes(db, codes.values(), boundary)
    oldest = boundary - timedelta(days=PRICE_LOOKBACK_DAYS)
    lo, hi = MARKET_PRICE_BAND

    def priced(asset_id: str, row: dict) -> dict:
        if not row["quantity"] or row["source_system"] in NO_ROLL_SOURCES:
            return row
        close = closes.get(codes[asset_id])
        if close is None or close[0] < oldest:
            return _kept(row, "no_close")
        if (row["currency"] or "CNY").upper() != _close_currency(asset_id):
            return _kept(row, "currency")
        own = _own_price(row)
        if own and not lo <= close[1] / own <= hi:
            return _kept(row, "unit_guard")
        rate = rates.cny(row["currency"], boundary)
        if rate is None:
            return _kept(row, "no_rate")
        native = row["quantity"] * close[1]
        out = {**row, "market_value": native * rate, "market_value_native": native, "fx_rate": rate,
               "market_price_unit": close[1], "price_date": close[0]}
        if row.get("rolled"):
            out["rolled"] = {**row["rolled"], "price_basis": "market_close", "price_date": close[0]}
        return out

    out = dict(used)
    for asset_id in codes:
        if asset_id not in money_funds:
            out[asset_id] = [priced(asset_id, r) for r in used[asset_id]]
    return out
