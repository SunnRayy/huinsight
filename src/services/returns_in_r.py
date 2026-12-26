"""Balance-sheet payload values in the reporting currency R (returns-in-usd.md A1.1, A2, A3).

The month-end payloads of ``balance_sheet_monthly`` are CNY (AGENTS.md Rule 2); a foreign column
also carries its native amount in a **sibling** column. In R, each column at a month end t is,
**native first** (ADR-030 amendment item 8):

- a foreign column (A2): its native sibling → R at t (USD in a USD view is the identity; HKD is
  × HKDCNY(t) ÷ USDCNY(t)); never its CNY figure ÷ the rate. A non-zero CNY value with no
  sibling, or one side zero and the other not, is unknown (``missing_native``); a CNY value of 0
  with no sibling is 0.
- any other column: CNY ÷ USDCNY(t). No rate within 5 days of t is unknown (``missing_rate``).

``foreign_columns(cfg, keys)`` lists the foreign columns from ``config/fx_exposure.yaml`` (never
from a name suffix) and reports ``foreign_column_unpaired`` / ``unmapped_foreign_column``.
``payload_value_in_r`` sums given columns in R; ``household_point_in_r`` is one net-worth history
point (A3): ``(合计总资产 − Σ foreign CNY) → R + Σ foreign natives → R``, the workbook total kept as
the input it is, its foreign part swapped for natives. ``history_points_in_r`` is the month-end
part of ``/performance/history`` in R: a month that is unknown is left out and counted.
``inputs_in_r`` converts a qualified Returns window (A1.1): each month end is Σ the account
columns in R, each flow native first (``flow_in_r``); any unknown point makes the window unknown.

Dated rates go through ``ctx.rate`` (preloaded once per pair, ``ReportingContext.preload_rates``).
**The CNY view is the identity**: every helper returns the stored CNY figures unchanged.
The pipeline never uses this module.
"""
from __future__ import annotations

import calendar
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.services.money.holdings_value import MISSING_NATIVE, RValue

MISSING_RATE = "missing_rate"
TOTAL_ASSETS = "合计总资产"
LIABILITY_PREFIXES = ("短期负债", "长期负债")
FOREIGN_SUFFIXES = ("_USD", "_HKD")
CURRENCY_PAIRS = {"USD": "USDCNY", "HKD": "HKDCNY"}


@dataclass(frozen=True)
class ForeignColumn:
    cny_column: str      # the payload column holding the CNY value
    native_column: str   # its native sibling
    currency: str        # "USD" | "HKD"
    group: str           # the exposure group key


@dataclass
class ForeignColumns:
    columns: Tuple[ForeignColumn, ...] = ()
    unmapped: Tuple[str, ...] = ()            # foreign-looking payload keys in no group (A2)
    problems: List[Dict[str, str]] = field(default_factory=list)

    def by_cny(self) -> Dict[str, ForeignColumn]:
        return {c.cny_column: c for c in self.columns}

    def currencies(self) -> Tuple[str, ...]:
        return tuple(sorted({c.currency for c in self.columns}))


def foreign_columns(cfg, keys: Iterable[str]) -> ForeignColumns:
    """The payload columns whose exposure currency is not CNY (A2), from ``cfg.groups``:

    - each estimate asset: ``(cny_column, native_column, currency)``;
    - each ``month_end_native_columns`` entry of an exact group: the native column and, as its
      CNY twin, the same name without the ``_<currency>`` suffix; a twin that is not a payload
      key is ``foreign_column_unpaired`` (reported, not converted).

    A payload key ending ``_USD``/``_HKD`` that is no listed column and not a liability is
    ``unmapped``: a month where it is non-zero is unknown in R (``payload_unknown_reason``).
    """
    keys = set(keys)
    columns: Dict[str, ForeignColumn] = {}
    problems: List[Dict[str, str]] = []
    for group in cfg.groups.values():
        for asset in group.assets:
            columns.setdefault(asset.cny_column, ForeignColumn(
                asset.cny_column, asset.native_column, group.currency, group.key))
        suffix = "_" + group.currency
        for native in group.month_end_native_columns:
            twin = native[: -len(suffix)] if native.endswith(suffix) else None
            if not twin or twin not in keys:
                problems.append({"code": "foreign_column_unpaired", "group": group.key, "column": native})
                continue
            columns.setdefault(twin, ForeignColumn(twin, native, group.currency, group.key))
    listed = {c.cny_column for c in columns.values()} | {c.native_column for c in columns.values()}
    listed |= {p["column"] for p in problems}              # an unpaired native is in a group
    unmapped = tuple(sorted(
        k for k in keys
        if k.endswith(FOREIGN_SUFFIXES) and not k.startswith(LIABILITY_PREFIXES) and k not in listed))
    problems += [{"code": "unmapped_foreign_column", "group": "", "column": key} for key in unmapped]
    return ForeignColumns(tuple(columns.values()), unmapped, problems)


def month_end(day: date, today: Optional[date] = None) -> date:
    """The calendar month end of ``day`` (a payload label is the first of its month), not after today."""
    end = day.replace(day=calendar.monthrange(day.year, day.month)[1])
    return min(end, today) if today is not None else end


def _number(value) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_r(ctx, amount: float, currency: str, day: date) -> RValue:
    converted = ctx.to_r(amount, currency, day)
    return RValue(converted.amount) if converted.reason is None else RValue(None, converted.reason)


def column_in_r(payload: dict, name: str, fmap: Dict[str, ForeignColumn], day: date, ctx) -> RValue:
    """One column at month end ``day`` in R (the A1.1 rule). CNY view: the stored figure."""
    cny = _number(payload.get(name))
    if ctx.currency == "CNY":
        return RValue(cny or 0.0)
    column = fmap.get(name)
    if column is None:
        return _to_r(ctx, cny or 0.0, "CNY", day)
    native = _number(payload.get(column.native_column))
    if native is None:
        return RValue(0.0) if not cny else RValue(None, MISSING_NATIVE)
    if (not cny) != (native == 0):
        return RValue(None, MISSING_NATIVE)
    return _to_r(ctx, native, column.currency, day)


def payload_value_in_r(payload: dict, columns: Iterable[str], day: date, ctx,
                       fmap: Optional[Dict[str, ForeignColumn]] = None) -> RValue:
    """Σ the given columns in R at ``day``, per column (never a CNY total ÷ the rate)."""
    total = 0.0
    for name in columns:
        part = column_in_r(payload, name, fmap or {}, day, ctx)
        if not part.known:
            return part
        total += part.value
    return RValue(total)


def payload_unknown_reason(payload: dict, fc: ForeignColumns) -> Optional[str]:
    """``missing_native`` when an unmapped foreign key is non-zero in this month (A2)."""
    return MISSING_NATIVE if any(_number(payload.get(k)) for k in fc.unmapped) else None


def household_point_in_r(payload: dict, day: date, ctx, fc: ForeignColumns,
                         adjust: bool = False) -> Optional[RValue]:
    """One month-end household value in R (A3); None when the month has no ``合计总资产``.

    ``adjust`` subtracts the non-rebalanceable columns, each converted by the same rule.
    """
    from src.services.rebalanceable_filter import non_balanceable_history_keys

    total = _number(payload.get(TOTAL_ASSETS))
    if total is None:
        return None
    if ctx.currency == "CNY":
        marked = non_balanceable_history_keys(payload) if adjust else ()
        return RValue(total - sum(float(payload[k]) for k in marked))
    reason = payload_unknown_reason(payload, fc)
    if reason:
        return RValue(None, reason)
    fmap = fc.by_cny()
    present = [c.cny_column for c in fc.columns if c.cny_column in payload or c.native_column in payload]
    foreign_cny = sum(_number(payload.get(name)) or 0.0 for name in present)
    rest = _to_r(ctx, total - foreign_cny, "CNY", day)
    natives = payload_value_in_r(payload, present, day, ctx, fmap)
    for part in (rest, natives):
        if not part.known:
            return part
    value = rest.value + natives.value
    if adjust:
        marked = payload_value_in_r(payload, non_balanceable_history_keys(payload), day, ctx, fmap)
        if not marked.known:
            return marked
        value -= marked.value
    return RValue(value)


@dataclass
class UnknownPoints:
    """Points left out of a series in R: their count and the first one's reason (A3)."""
    count: int = 0
    first_reason: Optional[str] = None

    def add(self, reason: Optional[str]) -> None:
        self.count += 1
        self.first_reason = self.first_reason or reason

    def headers(self) -> Dict[str, str]:
        out = {"X-History-Points-Unknown": str(self.count)}
        if self.first_reason:
            out["X-History-Unknown-Reason"] = self.first_reason
        return out


def _payload(raw) -> Any:
    return json.loads(raw) if isinstance(raw, str) else raw


def _label(raw) -> date:
    if isinstance(raw, date):
        return raw.date() if hasattr(raw, "date") else raw
    return date.fromisoformat(str(raw)[:10])


def prepare(rows, ctx, cfg=None) -> Tuple[List[Tuple[date, dict]], ForeignColumns]:
    """Parsed ``(label, payload)`` rows, their foreign columns, and the rates preloaded (A5)."""
    from src.services.money import exposure

    parsed = [(_label(day), _payload(raw)) for day, raw in rows]
    parsed = [(day, data) for day, data in parsed if isinstance(data, dict)]
    keys = {str(k) for _day, data in parsed for k in data}
    fc = foreign_columns(cfg if cfg is not None else exposure.load_exposure(), keys)
    if parsed and ctx.currency != "CNY":
        first, last = month_end(parsed[0][0], ctx.today), month_end(parsed[-1][0], ctx.today)
        for pair in {"USDCNY", *(CURRENCY_PAIRS[c] for c in fc.currencies())}:
            ctx.preload_rates(pair, min(first, last), max(first, last))
    return parsed, fc


def month_points_in_r(rows, ctx, *, adjust: bool, unknown: UnknownPoints,
                      cfg=None) -> List[Tuple[date, float]]:
    """``(label, value in R)`` per payload row with ``合计总资产`` (A3, A4.2); an unknown month is
    left out and counted in ``unknown``. ``rows`` = ``(snapshot_date, payload)`` in date order."""
    parsed, fc = prepare(rows, ctx, cfg)
    points = []
    for label, data in parsed:
        point = household_point_in_r(data, month_end(label, ctx.today), ctx, fc, adjust=adjust)
        if point is None:
            continue
        if not point.known:
            unknown.add(point.reason)
            continue
        points.append((label, float(point.value)))
    return points


def history_points_in_r(rows, ctx, *, adjust: bool, unknown: UnknownPoints, cfg=None) -> List[dict]:
    """The month-end points of ``/performance/history`` in a non-CNY view (A3): as in CNY, a
    month without ``合计总资产`` is skipped, the filtered value is floored at 0 and only positive
    points are kept; a month unknown in R is left out and counted."""
    points = []
    for label, value in month_points_in_r(rows, ctx, adjust=adjust, unknown=unknown, cfg=cfg):
        value = max(value, 0.0) if adjust else value
        if value > 0:
            points.append({"name": label.isoformat(), "value": value})
    return points


# ── Account Returns inputs in R (A1.1, A1.4) ─────────────────────────────────

@dataclass
class InputsInR:
    """A qualified Returns window in R: ``inputs`` (the loader's dict, values and flows in R), or
    None with ``reason`` (``missing_rate`` | ``missing_native``) and, for a rate gap, the earliest
    date without one. ``meta`` keeps the window's dates, states and fingerprint either way."""
    inputs: Optional[dict]
    reason: Optional[str] = None
    missing_rate_from: Optional[date] = None
    meta: Dict[str, Any] = field(default_factory=dict)


_FLOWS_SQL = (
    "SELECT event_date, amount_cny, original_amount, original_currency FROM investment_external_flows "
    "WHERE event_date > ? AND event_date <= ? ORDER BY event_date, flow_id")   # the loader's rows


def _account_rows(db, ctx, first: date, last: date, cfg=None):
    """Month-end payloads ``{month end: payload}``, flow rows and foreign columns of ``[first, last]``,
    read once per request (``ctx.cached``; every later window lies inside the first) and the rates
    preloaded once per pair (A5)."""
    loaded = ctx.cached(("account_rows",), list)
    for lo, hi, payloads, flows, fc in loaded:
        if lo <= first and last <= hi:
            return payloads, [row for row in flows if first < _label(row[0]) <= last], fc
    from src.financial_analysis.twr import INVESTMENT_VALUE_COLUMNS
    from src.services.money import exposure

    rows = db.execute("SELECT snapshot_date, payload FROM balance_sheet_monthly WHERE snapshot_date >= ? "
                      "AND snapshot_date <= ? ORDER BY snapshot_date", [first.replace(day=1), last]).fetchall()
    payloads = {month_end(_label(day)): data for day, data in ((d, _payload(raw)) for d, raw in rows)
                if isinstance(data, dict)}
    fc = foreign_columns(cfg if cfg is not None else exposure.load_exposure(),
                         {str(k) for data in payloads.values() for k in data})
    flows = db.execute(_FLOWS_SQL, [first, last]).fetchall()
    # Only the pairs this window needs: USDCNY, the account columns' and the flows' currencies.
    codes = {c.currency for c in fc.columns if c.cny_column in INVESTMENT_VALUE_COLUMNS}
    codes |= {str(row[3] or "").strip().upper() for row in flows}
    for pair in {"USDCNY", *(CURRENCY_PAIRS[code] for code in codes & set(CURRENCY_PAIRS))}:
        ctx.preload_rates(pair, first, min(last, ctx.today))
    loaded.append((first, last, payloads, flows, fc))
    return payloads, flows, fc


def flow_in_r(ctx, day: date, amount_cny, original_amount, original_currency) -> RValue:
    """One dated flow in R (A1.1), native first: a foreign flow is its ``original_amount`` (null →
    ``missing_native``, never ``amount_cny`` ÷ the rate); a CNY flow is ``amount_cny`` at ``day``."""
    code = str(original_currency or "").strip().upper()
    if code == "CNY":
        return _to_r(ctx, float(amount_cny), "CNY", day)
    if code not in CURRENCY_PAIRS or _number(original_amount) is None:
        return RValue(None, MISSING_NATIVE)
    return _to_r(ctx, float(original_amount), code, day)


def inputs_in_r(db, inputs: Optional[dict], ctx, cfg=None) -> InputsInR:
    """The qualified inputs of ``load_investment_return_inputs`` converted point by point to R
    (A1.1): each month end Σ the account columns in R (``column_in_r``, never the CNY total ÷ u),
    each flow by ``flow_in_r``. The window, review state and fingerprint are the loader's,
    unchanged. **CNY view: the inputs themselves** (the identity; no query)."""
    from src.financial_analysis.twr import INVESTMENT_VALUE_COLUMNS

    if inputs is None or ctx.currency == "CNY":
        return InputsInR(inputs)
    meta = {k: v for k, v in inputs.items() if k not in ("snapshots", "cashflows")}
    snapshots, cashflows = inputs["snapshots"], inputs["cashflows"]
    payloads, flow_rows, fc = _account_rows(db, ctx, snapshots[0]["date"], snapshots[-1]["date"], cfg)
    if len(flow_rows) != len(cashflows) or any(
            abs(float(row[1]) - flow["amount"]) > 1e-9 for row, flow in zip(flow_rows, cashflows)):
        return InputsInR(None, "input_changed_or_incomplete", meta=meta)   # read between the loads
    fmap = fc.by_cny()
    # A foreign-looking key whose twin is an account column but no group lists it: never ÷ u.
    unlisted = [k for k in fc.unmapped if k.rsplit("_", 1)[0] in INVESTMENT_VALUE_COLUMNS]
    unknown: List[Tuple[date, str]] = []
    values = []
    for point in snapshots:
        payload = payloads.get(point["date"])
        if payload is None:
            return InputsInR(None, "input_changed_or_incomplete", meta=meta)
        value = (RValue(None, MISSING_NATIVE) if any(_number(payload.get(k)) for k in unlisted) else
                 payload_value_in_r(payload, INVESTMENT_VALUE_COLUMNS, min(point["date"], ctx.today), ctx, fmap))
        if value.known:
            values.append({"date": point["date"], "value": float(value.value)})
        else:
            unknown.append((point["date"], value.reason))
    flows = []
    for (day, amount_cny, original, currency), flow in zip(flow_rows, cashflows):
        value = flow_in_r(ctx, min(flow["date"], ctx.today), amount_cny, original, currency)
        if value.known:
            flows.append({"date": flow["date"], "amount": float(value.value)})
        else:
            unknown.append((flow["date"], value.reason))
    if unknown:
        gaps = sorted(day for day, reason in unknown if reason == MISSING_RATE)
        reason = MISSING_RATE if gaps else sorted(unknown)[0][1]
        return InputsInR(None, reason, gaps[0] if gaps else None, meta)
    return InputsInR({**inputs, "snapshots": values, "cashflows": flows}, meta=meta)
