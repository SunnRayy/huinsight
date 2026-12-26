"""Read-only inputs of the currency effect (docs/api-specs/fx-effect.md A1, A2).

One ``Inputs`` per request loads each table once: the dated rates (``fx.rate``, memoized; with
the request's ``ctx``, every row of a pair from one query, ``ReportingContext.rate_series``),
the current holdings rows with their native amounts, the workbook month-end payloads, the
dated external flows and the sync snapshots. Nothing here writes.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Tuple

from src.services.money import fx
from src.services.money.rate_series import RateSeries
from src.services.money.native import has_native_columns

logger = logging.getLogger(__name__)

RATE_MATCH = 1e-8  # two stored rates closer than this are the same rate
# Reader trade types and their quantity sign (AGENTS.md Rule 26); the asset-level flows (A2).
TRADE_SIGNS = {"buy": 1, "adjustment_buy": 1, "vest": 1, "transfer_in": 1,
               "sell": -1, "transfer_out": -1}


@dataclass(frozen=True)
class RateRef:
    pair: str
    date: Optional[date]
    rate: float
    source: str

    def as_dict(self) -> dict:
        return {"pair": self.pair, "date": self.date.isoformat() if self.date else None,
                "rate": self.rate, "source": self.source}


@dataclass(frozen=True)
class HoldingRow:
    asset_id: str
    name: Optional[str]
    source: Optional[str]
    currency: str
    quantity: Optional[float]
    market_value: Optional[float]
    native: Optional[float]
    fx_rate: Optional[float]
    fx_date: Optional[date]


@dataclass(frozen=True)
class Flow:
    day: date
    amount: float             # F_i, native, positive = money in
    amount_cny: float         # as recorded on the flow
    recorded_rate: float      # fx_cny_per_native of the flow
    source: str


def _float(value) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out else None  # NaN → unknown


def _as_date(value) -> Optional[date]:
    if value is None:
        return None
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


class Inputs:
    """``r`` is the served reporting currency (fx-effect.md A10.2); amounts are in R.

    ``ctx`` (the request's ``ReportingContext``, optional): rates come from its per-request
    ``rate_series`` (one query per pair, BACKLOG B18) with the same ``fx.rate`` / ``fx.latest``
    rules; without it each day is looked up on its own, as before."""

    def __init__(self, db, cfg, today: date, r: str = "CNY", ctx=None):
        self.db, self.cfg, self.today, self.r, self.ctx = db, cfg, today, r, ctx
        self.problems: List[str] = []
        self._first_trades: Dict[tuple, Optional[date]] = {}
        self._rates: Dict[Tuple[str, date], Optional[fx.FxRate]] = {}
        self._end_rates: Dict[str, Optional[RateRef]] = {}
        self._rows: Optional[List[HoldingRow]] = None
        self._payloads: Optional[Dict[date, dict]] = None
        self._flows: Dict[Tuple, List[Flow]] = {}
        self._classes: Dict[str, Tuple[Optional[str], str]] = {}

    def problem(self, code: str) -> None:
        if code not in self.problems:
            self.problems.append(code)

    # ── rates ────────────────────────────────────────────────────────────────
    def _series(self, pair: str) -> Optional[RateSeries]:
        return self.ctx.rate_series(pair) if self.ctx is not None else None

    def rate(self, pair: str, day: date) -> Optional[fx.FxRate]:
        key = (pair, day)
        if key not in self._rates:
            series = self._series(pair)
            if series is not None:
                self._rates[key] = series.rate(day)
                return self._rates[key]
            try:
                self._rates[key] = fx.rate(self.db, pair, day)
            except Exception as exc:  # no fx_daily table
                logger.warning("fx_effect: rate lookup failed (%s)", type(exc).__name__)
                self._rates[key] = None
        return self._rates[key]

    def rate_ref(self, pair: str, day: date) -> Optional[RateRef]:
        row = self.rate(pair, day)
        return RateRef(pair, row.date, row.rate, row.source) if row else None

    def end_rate(self, pair: str) -> Optional[RateRef]:
        """r1 at *now* (A1): the one rate the current rows carry, else the newest stored row."""
        if pair in self._end_rates:
            return self._end_rates[pair]
        currency = pair[:3]
        carried = [r for r in self.current_rows()
                   if r.currency == currency and r.native not in (None, 0.0)]
        ref: Optional[RateRef] = None
        if carried:
            rates = {round(r.fx_rate, 8) if r.fx_rate is not None else None for r in carried}
            dates = {r.fx_date for r in carried}
            if len(rates) == 1 and None not in rates and len(dates) == 1 and None not in dates:
                day = dates.pop()
                value = carried[0].fx_rate
                stored = self.rate(pair, day)
                source = (stored.source if stored is not None and stored.date == day
                          and abs(stored.rate - value) < RATE_MATCH else "sync")
                ref = RateRef(pair, day, value, source)
            elif len(rates) == 1 and None not in rates:
                self.problem("undated_valuation_rate")
            else:
                self.problem("mixed_valuation_rates")
        if ref is None:
            series = self._series(pair)
            try:
                row = (series.latest(self.today) if series is not None
                       else fx.latest(self.db, pair, self.today))
            except Exception as exc:
                logger.warning("fx_effect: latest rate failed (%s)", type(exc).__name__)
                row = None
            ref = RateRef(pair, row.date, row.rate, row.source) if row else None
        self._end_rates[pair] = ref
        return ref

    # ── current holdings ─────────────────────────────────────────────────────
    def current_rows(self) -> List[HoldingRow]:
        """Active rows at each asset's latest snapshot (Consolidated wins, as in net worth)."""
        if self._rows is not None:
            return self._rows
        native = has_native_columns(self.db)
        cols = ("CAST(h.market_value_native AS DOUBLE), CAST(h.fx_rate AS DOUBLE), h.fx_date"
                if native else "NULL, NULL, NULL")
        rows = self.db.execute(f"""
            WITH lpa AS (SELECT asset_id, MAX(snapshot_date) AS d FROM holdings
                         WHERE is_shadow = FALSE GROUP BY asset_id)
            SELECT h.asset_id, h.asset_name, h.source_system, UPPER(COALESCE(h.currency, 'CNY')),
                   CAST(h.quantity AS DOUBLE), CAST(h.market_value AS DOUBLE), {cols}
            FROM holdings h JOIN lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.d
            WHERE h.is_shadow = FALSE ORDER BY h.asset_id, h.source_system""").fetchall()
        self._rows = [HoldingRow(r[0], r[1], r[2], r[3], _float(r[4]), _float(r[5]), _float(r[6]),
                                 _float(r[7]), _as_date(r[8])) for r in rows]
        return self._rows

    def classes(self, asset_ids) -> Dict[str, Tuple[Optional[str], str]]:
        """``asset_id → (registry asset_class, top class)`` (taxonomy COALESCE, Rule 5 table)."""
        wanted = sorted({a for a in asset_ids if a and a not in self._classes})
        if wanted:
            marks = ", ".join("?" * len(wanted))
            try:
                rows = self.db.execute(f"""
                    SELECT r.canonical_id, MAX(r.asset_class),
                           COALESCE(MAX(p.name), MAX(tc.name), MAX(r.asset_class), 'Unclassified')
                    FROM asset_registry r LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
                    LEFT JOIN taxonomy_classes p ON tc.parent_id = p.id
                    WHERE r.canonical_id IN ({marks}) GROUP BY r.canonical_id""", wanted).fetchall()
            except Exception:
                rows = self.db.execute(
                    f"SELECT canonical_id, MAX(asset_class), COALESCE(MAX(asset_class), 'Unclassified') "
                    f"FROM asset_registry WHERE canonical_id IN ({marks}) GROUP BY canonical_id",
                    wanted).fetchall()
            for aid, sub, top in rows:
                self._classes[aid] = (sub, top)
            for aid in wanted:
                self._classes.setdefault(aid, (None, "Unclassified"))
        return {a: self._classes.get(a, (None, "Unclassified")) for a in asset_ids}

    # ── workbook month ends ──────────────────────────────────────────────────
    def payloads(self) -> Dict[date, dict]:
        if self._payloads is None:
            self._payloads = {}
            try:
                rows = self.db.execute("SELECT snapshot_date, payload FROM balance_sheet_monthly "
                                       "WHERE snapshot_date IS NOT NULL").fetchall()
            except Exception as exc:
                logger.warning("fx_effect: balance_sheet_monthly unreadable (%s)", type(exc).__name__)
                rows = []
            for day, payload in rows:
                data = json.loads(payload) if isinstance(payload, str) else payload
                if isinstance(data, dict):
                    self._payloads[_as_date(day)] = data
        return self._payloads

    def latest_label(self, on_or_before: Optional[date] = None) -> Optional[date]:
        labels = [d for d in self.payloads() if on_or_before is None or d <= on_or_before]
        return max(labels) if labels else None

    def column(self, label: date, column: str) -> Optional[float]:
        """The month's value, or None when the row, the key or the value is absent."""
        payload = self.payloads().get(label)
        return _float(payload.get(column)) if payload is not None else None

    def valued_before(self, column: str, label: date) -> bool:
        return any(d < label and _float(p.get(column)) is not None
                   for d, p in self.payloads().items())

    # ── dated external flows ─────────────────────────────────────────────────
    def flows(self, currency: str, sources) -> List[Flow]:
        key = (currency, tuple(sorted(sources)))
        if key not in self._flows:
            if not sources:
                self._flows[key] = []
                return []
            marks = ", ".join("?" * len(key[1]))
            try:
                rows = self.db.execute(f"""
                    SELECT event_date, CAST(original_amount AS DOUBLE), CAST(amount_cny AS DOUBLE),
                           CAST(fx_cny_per_native AS DOUBLE), source
                    FROM investment_external_flows
                    WHERE UPPER(original_currency) = ? AND source IN ({marks})
                    ORDER BY event_date, flow_id""", [currency, *key[1]]).fetchall()
            except Exception as exc:
                logger.warning("fx_effect: external flows unreadable (%s)", type(exc).__name__)
                self.problem("external_flows_unavailable")
                rows = []
            self._flows[key] = [Flow(_as_date(r[0]), float(r[1]), float(r[2]), float(r[3]), r[4])
                                for r in rows]
        return self._flows[key]

    def first_trade(self, sources, asset_id: Optional[str] = None) -> Optional[date]:
        """The earliest reader trade of ``sources`` (one asset, or all), None when there is none."""
        key = (tuple(sorted(sources)), asset_id)
        if key not in self._first_trades:
            day = None
            if key[0]:
                types = sorted(TRADE_SIGNS)
                where = " AND asset_id = ?" if asset_id else ""
                row = self.db.execute(
                    f"SELECT MIN(transaction_date) FROM transactions WHERE source_system IN "
                    f"({', '.join('?' * len(key[0]))}) AND LOWER(transaction_type) IN "
                    f"({', '.join('?' * len(types))}) AND COALESCE(is_provisional, FALSE) = FALSE"
                    + where, [*key[0], *types, *([asset_id] if asset_id else [])]).fetchone()
                day = _as_date(row[0]) if row else None
            self._first_trades[key] = day
        return self._first_trades[key]

    # ── sync snapshots (since_last_sync) ─────────────────────────────────────
    def last_snapshots(self) -> List[dict]:
        """The two newest ``metrics.fx_snapshot`` objects of full syncs (``trigger`` sync or agent,
        as since-last-sync.md A1), older first; fewer when absent."""
        try:
            rows = self.db.execute(
                "SELECT metrics FROM sync_metrics_log WHERE trigger IN ('sync', 'agent') "
                "ORDER BY id DESC LIMIT 200").fetchall()
        except Exception:
            return []
        found = []
        for (metrics,) in rows:
            data = json.loads(metrics) if isinstance(metrics, str) else (metrics or {})
            snap = data.get("fx_snapshot") if isinstance(data, dict) else None
            if isinstance(snap, dict) and snap.get("as_of"):
                found.append(snap)
            if len(found) == 2:
                break
        return list(reversed(found))
