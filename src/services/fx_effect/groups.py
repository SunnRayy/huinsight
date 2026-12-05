"""Group (account) level of the currency effect (docs/api-specs/fx-effect.md A2).

A group is one account group of ``config/fx_exposure.yaml``. Exact groups (``us_brokers``,
``rsu``; ``cn_funds``, ``gold`` for a USD reader) use native values at the two points and the
dated external flows between them; estimate groups (deposits, bonds, CNY balances) use the
workbook's month-end balances on a monthly grid. Rates are into the served currency R
(``rate_in_r``, A10.2): in the CNY view they are the Phase 1 pair rates, the same objects.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import List, Optional, Tuple

from src.services.fx_effect.inputs import Inputs, RateRef
from src.services.fx_effect.methods import (
    NO_SNAPSHOT, START_BEFORE_HISTORY, Calc, add_calcs, estimate, exact, unknown,
)
from src.services.fx_effect.periods import (
    month_end, month_ends_between, month_label, previous_month_end,
)
from src.services.money.fx import CURRENCY_PAIR

GROUP_LABELS = {  # EN, zh-CN (docs/i18n-glossary.md, "needs owner ruling")
    "us_brokers": ("US brokerage accounts", "美元券商账户"),
    "rsu": ("RSU", "RSU"),
    "usd_deposits": ("USD deposits", "美元存款"),
    "usd_bonds": ("USD bonds", "美元债券"),
    "hkd_deposit": ("HKD deposit", "HKD存款"),
    "cn_funds": ("CNY funds", "人民币基金"),             # A10.3 (USD view)
    "gold": ("Gold (CNY)", "黄金（人民币）"),
    "cny_balances": ("CNY balances", "人民币余额"),
    "insurance": ("Insurance (CNY)", "保险（人民币）"),  # A10.14 (USD view)
}
REMAINDER_LABELS = {
    "us_brokers": ("USD cash and unassigned", "美元现金及未分配"),
    "rsu": ("RSU unassigned", "RSU 未分配"),
    "cn_funds": ("Fund platform cash and unassigned", "基金平台现金及未分配"),
    "gold": ("Gold unassigned", "黄金未分配"),
}


def group_label(key: str):
    return GROUP_LABELS.get(key, (key, None))


def remainder_label(key: str):
    en, cn = group_label(key)
    return REMAINDER_LABELS.get(key, (f"{en}: unassigned", f"{cn}：未分配" if cn else None))


@dataclass(frozen=True)
class Point:
    kind: str                     # origin | month_end | now | snapshot
    day: Optional[date] = None    # month end, today (now) or the snapshot's as_of
    snapshot: Optional[dict] = None


ORIGIN = Point("origin")


def snapshot_point(snap: dict) -> Point:
    return Point("snapshot", date.fromisoformat(str(snap["as_of"])[:10]), snap)


def rate_at(inputs: Inputs, pair: str, point: Point) -> Optional[RateRef]:
    if point.kind == "origin":
        return None
    if point.kind == "now":
        return inputs.end_rate(pair)
    if point.kind == "snapshot":
        raw = ((point.snapshot or {}).get("rates") or {}).get(pair) or {}
        if raw.get("rate") is None:
            return None
        day = raw.get("date")
        return RateRef(pair, date.fromisoformat(day[:10]) if day else None, float(raw["rate"]),
                       str(raw.get("source") or "sync"))
    return inputs.rate_ref(pair, point.day)


@dataclass(frozen=True)
class RRate:
    """A rate into R: units of R per 1 unit of the exposure currency (A10.2)."""
    rate: float
    date: Optional[date]
    legs: Tuple[str, ...] = ()


def _into_usd(currency: str, usd, leg) -> Optional[RRate]:
    """CNY → USD = 1 ÷ USDCNY; HKD → USD = HKDCNY ÷ USDCNY, dated by the older leg."""
    if usd is None or (currency != "CNY" and leg is None):
        return None
    if currency == "CNY":
        return RRate(1.0 / usd.rate, usd.date, ("USDCNY",))
    dates = [d for d in (leg.date, usd.date) if d is not None]
    return RRate(leg.rate / usd.rate, min(dates) if dates else None,
                 (CURRENCY_PAIR[currency], "USDCNY"))


def rate_in_r(inputs: Inputs, currency: str, point: Point):
    """``r_E→R`` at a point (None when a leg is unknown). E = R → 1; the CNY view returns the
    Phase 1 ``RateRef`` of the pair itself, so no CNY number moves."""
    if currency == inputs.r:
        return RRate(1.0, point.day)
    if inputs.r == "CNY":
        return rate_at(inputs, CURRENCY_PAIR[currency], point)
    leg = None if currency == "CNY" else rate_at(inputs, CURRENCY_PAIR[currency], point)
    return _into_usd(currency, rate_at(inputs, "USDCNY", point), leg)


def dated_rate_in_r(inputs: Inputs, currency: str, day: date):
    """``r_E→R`` on a flow or trade date (``fx.rate``, 5-day lookback, memoised)."""
    if currency == inputs.r:
        return RRate(1.0, day)
    if inputs.r == "CNY":
        return inputs.rate(CURRENCY_PAIR[currency], day)
    leg = None if currency == "CNY" else inputs.rate(CURRENCY_PAIR[currency], day)
    return _into_usd(currency, inputs.rate("USDCNY", day), leg)


def flow_bounds(point0: Point, point1: Point, today: date):
    """Flows dated in ``(lower, upper]``; lower None = from the first flow."""
    lower = None if point0.kind == "origin" else point0.day
    upper = today if point1.kind == "now" else point1.day
    return lower, upper


def in_bounds(day: date, lower: Optional[date], upper: date) -> bool:
    return (lower is None or day > lower) and day <= upper


# ── exact groups ─────────────────────────────────────────────────────────────

def _had_flow_by(inputs: Inputs, group, day: date) -> bool:
    return any(f.day <= day for f in inputs.flows(group.currency, group.flow_sources))


def exact_native_at(inputs: Inputs, group, point: Point) -> Optional[float]:
    if point.kind == "origin":
        return 0.0
    if point.kind == "snapshot":
        entry = ((point.snapshot or {}).get("groups") or {}).get(group.key) or {}
        value = entry.get("native")
        return float(value) if value is not None else None
    if point.kind == "now":
        total = 0.0
        for row in inputs.current_rows():
            if row.source not in group.holdings_sources or row.currency != group.currency:
                continue
            if row.native is None:
                if row.quantity or row.market_value:
                    return None
                continue
            total += row.native
        return total
    if not group.month_end_native_columns:
        return None
    label = month_label(point.day)
    total = 0.0
    for column in group.month_end_native_columns:
        value = inputs.column(label, column)
        if value is None:
            # Absent: 0 when the account was not open yet (no flow by then, or the column
            # never held a value before this month); otherwise the month end is unknown.
            if _had_flow_by(inputs, group, point.day) and inputs.valued_before(column, label):
                return None
            value = 0.0
        total += value
    return total


def starts_before_history(inputs: Inputs, group) -> bool:
    """A10.3: the group held value before its first external flow (a trade of its holdings
    sources, or a non-zero month-end column, dated before it), so ``all`` cannot start at 0."""
    flows = inputs.flows(group.currency, group.flow_sources)
    first_flow = min((f.day for f in flows), default=None)
    first_trade = inputs.first_trade(group.holdings_sources)
    if first_trade is not None and (first_flow is None or first_trade < first_flow):
        return True
    for label in inputs.payloads():
        if first_flow is not None and month_end(label) >= first_flow:
            continue
        if any(inputs.column(label, c) for c in group.month_end_native_columns):
            return True
    return False


def cny_group_reason(inputs: Inputs, group, point0: Point, point1: Point) -> Optional[str]:
    """Why a ``cny_accounts`` group is unknown before any arithmetic (A10.3, A10.7)."""
    for point in (point0, point1):
        if point.kind == "snapshot" and group.key not in ((point.snapshot or {}).get("groups") or {}):
            return NO_SNAPSHOT  # the snapshot predates the CNY groups
    if group.method == "exact" and point0.kind == "origin" and starts_before_history(inputs, group):
        return START_BEFORE_HISTORY
    return None


def exact_group(inputs: Inputs, group, point0: Point, point1: Point) -> Calc:
    if group.currency == "CNY":
        reason = cny_group_reason(inputs, group, point0, point1)
        if reason is not None:
            return unknown(reason, "exact")
    r0, r1 = rate_in_r(inputs, group.currency, point0), rate_in_r(inputs, group.currency, point1)
    lower, upper = flow_bounds(point0, point1, inputs.today)
    used = []
    for flow in inputs.flows(group.currency, group.flow_sources):
        if in_bounds(flow.day, lower, upper):
            used.append((flow, dated_rate_in_r(inputs, group.currency, flow.day)))
    calc = exact(exact_native_at(inputs, group, point0), r0.rate if r0 else None,
                 exact_native_at(inputs, group, point1), r1.rate if r1 else None,
                 [(f.amount, r.rate if r else None) for f, r in used])
    calc.flows = used
    return calc


# ── estimate groups ──────────────────────────────────────────────────────────

def estimate_asset_native_at(inputs: Inputs, asset, point: Point) -> Optional[float]:
    """An estimate asset's native balance at a month end (or now: the latest month end).

    A blank native column is 0 unless the CNY column holds a value; a whole month missing from
    the workbook is unknown once the column has held a value before (otherwise 0: not open yet).
    """
    if point.kind == "origin":
        return 0.0
    if point.kind == "snapshot":
        entry = ((point.snapshot or {}).get("assets") or {}).get(asset.asset_id) or {}
        value = entry.get("native")
        return float(value) if value is not None else None
    latest = inputs.latest_label(inputs.today)
    if latest is None:
        return 0.0
    label = latest if point.kind == "now" else min(month_label(point.day), latest)
    if label not in inputs.payloads():
        return None if inputs.valued_before(asset.native_column, label) else 0.0
    value = inputs.column(label, asset.native_column)
    if value is not None:
        return value
    cny = inputs.column(label, asset.cny_column)
    return None if cny not in (None, 0.0) else 0.0


def estimate_native_at(inputs: Inputs, group, point: Point) -> Optional[float]:
    values = [estimate_asset_native_at(inputs, a, point) for a in group.assets]
    return None if any(v is None for v in values) else float(sum(values))


def estimate_grid(inputs: Inputs, point0: Point, point1: Point) -> List[Point]:
    """``point0``, each month end between, ``point1``; the origin starts before the first month."""
    if point0.kind == "snapshot" or point1.kind == "snapshot":
        return [point0, point1]
    if point0.kind == "origin":
        first = min(inputs.payloads(), default=None)
        if first is None:
            return []
        point0 = Point("month_end", previous_month_end(first))
    end_day = inputs.today if point1.kind == "now" else point1.day
    if end_day <= point0.day:
        return [point0, point1]
    middle = [Point("month_end", d) for d in month_ends_between(point0.day, end_day)]
    return [point0, *middle, point1]


def estimate_calc(inputs: Inputs, currency: str, grid: List[Point], native_at) -> Calc:
    points = []
    for point in grid:
        ref = rate_in_r(inputs, currency, point)  # memoized; only used where a balance is held
        points.append((native_at(point), ref.rate if ref else None))
    return estimate(points)


def estimate_asset(inputs: Inputs, group, asset, point0: Point, point1: Point) -> Calc:
    if group.currency == "CNY":
        reason = cny_group_reason(inputs, group, point0, point1)
        if reason is not None:
            return unknown(reason, "estimate").balance_only()
    grid = estimate_grid(inputs, point0, point1)
    return estimate_calc(inputs, group.currency, grid,
                         lambda p: estimate_asset_native_at(inputs, asset, p))


def estimate_group(inputs: Inputs, group, point0: Point, point1: Point) -> Calc:
    """Σ of the group's assets (the estimate is linear in V), so asset rows add up exactly."""
    calc = add_calcs([estimate_asset(inputs, group, a, point0, point1) for a in group.assets])
    calc.method = "estimate"
    return calc


def group_calc(inputs: Inputs, group, point0: Point, point1: Point) -> Calc:
    if getattr(group, "value_source", None):  # A10.14: latest value held constant (insurance)
        from src.services.fx_effect.constant_value import constant_group
        return constant_group(inputs, group, point0, point1)
    if group.method == "exact":
        return exact_group(inputs, group, point0, point1)
    return estimate_group(inputs, group, point0, point1)
