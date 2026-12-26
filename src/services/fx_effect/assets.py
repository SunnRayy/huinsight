"""Asset level of the currency effect, with the remainder row (docs/api-specs/fx-effect.md A2).

Exact groups: per asset, V at a month end = its quantity there (``attribution._boundary_by_asset``:
the latest snapshot on or before it, rolled forward over the asset's trades between that snapshot
and the month end, B39) × the ``market_daily`` close within 7 days before it; V now = the native
of its current rows; F_i = its trades from ``select_transaction_sources``, magnitude ``abs(amount_net)`` (else
``quantity × price_unit``) signed by ``LOWER(transaction_type)`` (AGENTS.md Rule 26), at the
trade date's rate. Transfers whose quantities cancel inside the period (shares moved from one
broker of the group to another) are not flows. The remainder (group − Σ assets) is the account's cash and anything not
assigned. Estimate groups: one estimate per asset, which add up to the group exactly.

CNY exact groups (USD view, A10.3): an asset traded on or before a month end with no
non-legacy row on or before it is unknown there (``missing_native``), never 0, unless the
fund-platform roll of A10.11 (``quantity_roll.py``, session 3b) derives its quantity there; the
not-included (QDII) funds get no row (``not_included.py`` takes them out of the group).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from src.services.fx_effect.groups import (
    Point, dated_rate_in_r, estimate_asset, flow_bounds, in_bounds, rate_in_r, remainder_label,
)
from src.services.fx_effect.inputs import TRADE_SIGNS, Inputs
from src.services.fx_effect.methods import Calc, add_calcs, exact, subtract
from src.services.fx_effect.quantity_roll import QuantityRoll, applies

PRICE_LOOKBACK_DAYS = 7
TRANSFERS = frozenset({"transfer_in", "transfer_out"})


@dataclass
class Row:
    key: str
    label: str
    label_cn: Optional[str]
    group: str
    currency: str
    calc: Calc
    is_remainder: bool = False
    top_class: Optional[str] = None


class AssetData:
    """Per-request caches for quantities, closes and trades."""

    def __init__(self, inputs: Inputs):
        self.inputs = inputs
        self._resolver = None
        self._qty: Dict[date, dict] = {}
        self._rolls: Optional[QuantityRoll] = None
        self._rates = None

    def resolver(self):
        if self._resolver is None:
            from src.identity.authority_resolver import AuthorityResolver
            self._resolver = AuthorityResolver()
        return self._resolver

    def rolls(self) -> QuantityRoll:
        if self._rolls is None:
            self._rolls = QuantityRoll(self.inputs.db, self.resolver())
        return self._rolls

    def quantities(self, day: date, asset_ids: List[str]) -> dict:
        """Per asset, its boundary row at ``day``: the attribution boundary (B39), so a snapshot
        older than a trade before ``day`` is rolled forward by it (same rules as attribution:
        own-source or co-authority events, legacy floor and workbook estimate assets never rolled,
        no price or rate → the snapshot as it is). Only ``quantity`` and ``is_legacy`` are read."""
        from src.services.attribution import _boundary_by_asset
        from src.services.attribution_fx import RateBook
        if day not in self._qty:
            self._qty[day] = {}
        missing = [a for a in asset_ids if a not in self._qty[day]]
        if missing:
            if self._rates is None:
                self._rates = RateBook(self.inputs.db)
            found = _boundary_by_asset(self.inputs.db, day, today=self.inputs.today, rates=self._rates,
                                       skip=self._estimate_assets(), asset_ids=missing)
            for aid in missing:
                self._qty[day][aid] = found.get(aid)
        return self._qty[day]

    def _estimate_assets(self) -> set:
        """The workbook assets of the estimate groups: never rolled (as ``attribution_in_r``)."""
        return {a.asset_id for g in self.inputs.cfg.all_groups() if g.method == "estimate"
                for a in g.assets}

    def close(self, asset_id: str, day: date) -> Optional[float]:
        from src.validation.reader_validator import extract_symbol
        row = self.inputs.db.execute(
            "SELECT CAST(close AS DOUBLE) FROM market_daily WHERE code = ? AND date <= ? "
            "AND date >= ? AND close > 0 ORDER BY date DESC LIMIT 1",
            [extract_symbol(asset_id), day, day - timedelta(days=PRICE_LOOKBACK_DAYS)]).fetchone()
        return float(row[0]) if row else None

    def trades(self, asset_id: str, lower: Optional[date], upper: date) -> List[Tuple[date, Optional[float]]]:
        from src.services.transaction_source_selector import select_transaction_sources
        sources = select_transaction_sources(self.inputs.db, asset_id, resolver=self.resolver())
        if not sources:
            return []
        types = sorted(TRADE_SIGNS)
        rows = self.inputs.db.execute(
            f"""SELECT transaction_date, LOWER(transaction_type), CAST(quantity AS DOUBLE),
                       CAST(price_unit AS DOUBLE), CAST(amount_net AS DOUBLE)
                FROM transactions WHERE asset_id = ?
                  AND source_system IN ({", ".join("?" * len(sources))})
                  AND LOWER(transaction_type) IN ({", ".join("?" * len(types))})
                  AND COALESCE(is_provisional, FALSE) = FALSE
                ORDER BY transaction_date""", [asset_id, *sources, *types]).fetchall()
        rows = [(day if isinstance(day, date) else date.fromisoformat(str(day)[:10]), *rest)
                for day, *rest in rows]
        rows = [r for r in rows if in_bounds(r[0], lower, upper)]
        moved = sum(TRADE_SIGNS[t] * abs(q or 0.0) for _, t, q, _, _ in rows if t in TRANSFERS)
        internal = abs(moved) < 1e-9  # out of one broker and into another: no flow
        out = []
        for day, ttype, qty, price, amount_net in rows:
            if internal and ttype in TRANSFERS:
                continue
            if amount_net:
                magnitude = abs(amount_net)
            elif qty and price:
                magnitude = abs(qty * price)
            elif not qty:
                magnitude = 0.0
            else:
                magnitude = None  # a trade with quantity and no amount or price
            out.append((day, None if magnitude is None else TRADE_SIGNS[ttype] * magnitude))
        return out


def now_native(inputs: Inputs, group, asset_id: str) -> Optional[float]:
    total = 0.0
    for row in inputs.current_rows():
        if row.asset_id != asset_id or row.source not in group.holdings_sources \
                or row.currency != group.currency:
            continue
        if row.native is None:
            if row.quantity or row.market_value:
                return None
            continue
        total += row.native
    return total


def asset_native_at(data: AssetData, group, asset_id: str, point: Point,
                    universe: List[str]) -> Optional[float]:
    if point.kind == "origin":
        return 0.0
    if point.kind == "now":
        return now_native(data.inputs, group, asset_id)
    if point.kind == "snapshot":
        assets = (point.snapshot or {}).get("assets") or {}
        if asset_id not in assets:
            return 0.0
        value = (assets[asset_id] or {}).get("native")
        return float(value) if value is not None else None
    info = data.quantities(point.day, universe).get(asset_id)
    if info and info.get("not_opened"):
        return None  # B52: nothing recorded by then, yet the history floor had units: unknown, not 0
    if (not info or info.get("is_legacy")) and applies(group):
        return rolled_native(data, group, asset_id, point.day, info)
    if not info or not info.get("quantity"):
        if group.currency == "CNY" and (not info or info.get("is_legacy")):
            first = data.inputs.first_trade(group.holdings_sources, asset_id)
            if first is not None and first <= point.day:
                return None  # A10.3: traded by then, no reader row: unknown, not "not held"
        return 0.0
    if info.get("is_legacy"):
        return None
    close = data.close(asset_id, point.day)
    return None if close is None else info["quantity"] * close


def rolled_native(data: AssetData, group, asset_id: str, day: date, info) -> Optional[float]:
    """A10.11: a fund-platform asset with no non-legacy row on or before ``day``. Not traded by
    then and no legacy quantity → 0 (not held, as in 3a); else the rolled quantity × the close,
    unknown when the roll is refused or there is no close."""
    first = data.inputs.first_trade(group.holdings_sources, asset_id)
    if (first is None or first > day) and not (info and info.get("quantity")):
        return 0.0
    roll = data.rolls().roll(asset_id, group.holdings_sources, day)
    if not roll.accepted:
        return None
    if not roll.quantity:
        return 0.0
    close = data.close(asset_id, day)
    return None if close is None else roll.quantity * close


def _universe(data: AssetData, group, point0: Point, point1: Point, qdii: bool = False) -> List[str]:
    """The group's assets held at a point or traded in between; ``qdii`` = only its
    not-included funds (A10.4) instead of all the others."""
    inputs = data.inputs
    sources = list(group.holdings_sources)
    ids = {r.asset_id for r in inputs.current_rows()
           if r.source in sources and r.currency == group.currency} if point1.kind == "now" else set()
    lower, upper = flow_bounds(point0, point1, inputs.today)
    if sources:
        marks = ", ".join("?" * len(sources))
        rows = inputs.db.execute(
            f"SELECT DISTINCT asset_id, transaction_date FROM transactions "
            f"WHERE source_system IN ({marks}) AND UPPER(COALESCE(currency, 'CNY')) = ? "
            f"AND LOWER(transaction_type) IN ({', '.join('?' * len(TRADE_SIGNS))})",
            [*sources, group.currency, *sorted(TRADE_SIGNS)]).fetchall()
        ids |= {aid for aid, day in rows if aid and in_bounds(
            day if isinstance(day, date) else date.fromisoformat(str(day)[:10]), lower, upper)}
        if group.currency == "CNY":  # A10.3: held later and traded by then: maybe held at t0
            rows = inputs.db.execute(
                f"SELECT DISTINCT t.asset_id FROM transactions t WHERE t.source_system IN ({marks}) "
                f"AND LOWER(t.transaction_type) IN ({', '.join('?' * len(TRADE_SIGNS))}) "
                "AND t.transaction_date <= ? AND EXISTS (SELECT 1 FROM holdings h WHERE "
                f"h.asset_id = t.asset_id AND h.source_system IN ({marks}))",
                [*sources, *sorted(TRADE_SIGNS), upper, *sources]).fetchall()
            ids |= {r[0] for r in rows if r[0]}
        for point in (point0, point1):
            if point.kind == "month_end":
                held = inputs.db.execute(
                    f"SELECT DISTINCT asset_id FROM holdings WHERE source_system IN ({marks}) "
                    "AND UPPER(COALESCE(currency, 'CNY')) = ? AND snapshot_date <= ?",
                    [*sources, group.currency, point.day]).fetchall()
                ids |= {r[0] for r in held if r[0]}
    for point in (point0, point1):
        if point.kind == "snapshot":
            owners = {group.key, "not_included"} if qdii else {group.key}
            ids |= {aid for aid, entry in ((point.snapshot or {}).get("assets") or {}).items()
                    if (entry or {}).get("group") in owners}
    ids.discard(group.cash_asset_id)
    if group.currency == "CNY" and ids:  # the QDII funds are never split (A10.1, A10.4)
        from src.services.fx_effect.not_included import is_not_included
        ids = {i for i in ids if is_not_included(inputs, i) == qdii}
    return sorted(i for i in ids if i)


def _names(inputs: Inputs, asset_ids: List[str]) -> Dict[str, str]:
    names = {r.asset_id: r.name for r in inputs.current_rows() if r.name}
    missing = [a for a in asset_ids if a not in names]
    if missing:
        rows = inputs.db.execute(
            f"SELECT asset_id, MAX(asset_name) FROM holdings WHERE asset_id IN "
            f"({', '.join('?' * len(missing))}) GROUP BY asset_id", missing).fetchall()
        names.update({a: n for a, n in rows if n})
    return {a: names.get(a) or a for a in asset_ids}


def asset_calc(data: AssetData, group, aid: str, point0: Point, point1: Point,
               universe: List[str]):
    """One asset by the A2 asset rule, in R: ``(calc, trades)``."""
    inputs = data.inputs
    r0 = rate_in_r(inputs, group.currency, point0)
    r1 = rate_in_r(inputs, group.currency, point1)
    trades = data.trades(aid, *flow_bounds(point0, point1, inputs.today))
    flows = [(amount, dated_rate_in_r(inputs, group.currency, day)) for day, amount in trades]
    calc = exact(asset_native_at(data, group, aid, point0, universe), r0.rate if r0 else None,
                 asset_native_at(data, group, aid, point1, universe), r1.rate if r1 else None,
                 [(amount, fx_row.rate if fx_row else None) for amount, fx_row in flows])
    return calc, trades


def exact_asset_rows(data: AssetData, group, group_calc: Calc, point0: Point,
                     point1: Point) -> List[Row]:
    inputs = data.inputs
    universe = _universe(data, group, point0, point1)
    names = _names(inputs, universe)
    rows: List[Row] = []
    for aid in universe:
        calc, trades = asset_calc(data, group, aid, point0, point1, universe)
        if calc.known and calc.currency_effect == 0 and calc.price_effect == 0 \
                and not calc.native_start and not calc.native_end and not trades:
            continue  # held neither at the ends nor in between
        rows.append(Row(aid, names[aid], None, group.key, group.currency, calc))
    label, label_cn = remainder_label(group.key)
    rest = subtract(group_calc, [r.calc for r in rows])
    rows.append(Row(group.cash_asset_id or f"{group.key}:unassigned", label, label_cn, group.key,
                    group.currency, rest, is_remainder=True))
    return rows


def estimate_asset_rows(inputs: Inputs, group, point0: Point, point1: Point) -> List[Row]:
    names = _names(inputs, [a.asset_id for a in group.assets])
    return [Row(a.asset_id, names[a.asset_id], None, group.key, group.currency,
                estimate_asset(inputs, group, a, point0, point1)) for a in group.assets]


def class_rows(inputs: Inputs, rows: List[Row]) -> List[Row]:
    """Asset rows summed per (group, top class); remainder rows stay their own rows."""
    from src.services.taxonomy_display import get_class_name_cn_map

    classes = inputs.classes([r.key for r in rows if not r.is_remainder])
    cn = get_class_name_cn_map(inputs.db)
    buckets: Dict[Tuple[str, str], List[Row]] = {}
    out: List[Row] = []
    for row in rows:
        if row.is_remainder:
            continue
        top = classes.get(row.key, (None, "Unclassified"))[1]
        buckets.setdefault((row.group, top), []).append(row)
    for (group_key, top), members in buckets.items():
        out.append(Row(top, top, cn.get(top), group_key, members[0].currency,
                       add_calcs([m.calc for m in members]), top_class=top))
    out.extend(r for r in rows if r.is_remainder)
    return out
