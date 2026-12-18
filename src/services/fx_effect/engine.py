"""The currency-effect engine behind ``/performance/fx-effect`` and ``/series``.

Spec: docs/api-specs/fx-effect.md A1–A5, A9, A10. Read-only: one ``Inputs`` per request, nothing
written. Amounts are in the served reporting currency R (``ctx``, default CNY), 2 dp, positive =
gain in R; an unknown effect is ``null`` with a reason. The response lists the groups whose
exposure currency is not R (``in_r.listed_groups``, A10.1). Estimate rows carry the currency
effect only (``price_reason: "balance_only"``); the total's price effect and total change cover
the exact groups (``price_scope``, A9.16). The series is currency only. The CNY view is Phase 1.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional, Tuple

from src.services.fx_effect import in_r
from src.services.fx_effect.assets import Row, class_rows, estimate_asset_rows, exact_asset_rows
from src.services.fx_effect.constant_value import constant_asset_rows, is_constant
from src.services.fx_effect.groups import ORIGIN, Point, group_label, rate_at, snapshot_point
from src.services.fx_effect.inputs import Inputs
from src.services.fx_effect.methods import NO_SNAPSHOT, Calc, combine_method, r2, total_of, unknown
from src.services.fx_effect.not_included import (  # noqa: F401  (not_included_values: re-export)
    asset_data, group_calc_in_r, not_included_in_r, not_included_values,
)
from src.services.fx_effect.periods import (
    Period, month_label, months_before, previous_month_end, resolve_period, validate_group_by,
    validate_months,
)
from src.services.fx_effect.reconcile import reconcile
from src.services.money.fx import PAIRS

DEFAULT_RATE_TOLERANCE_PCT = 0.5  # workbook vs daily rate (D1), when the config gives none


def _exposure(db, cfg):
    if cfg is not None:
        return cfg
    from src.services.money.exposure import load_exposure
    return load_exposure(db)


def _context(db, ctx):
    from src.services.money.reporting import ensure_context
    return ensure_context(db, ctx)


def _start(db, cfg, today: date, ctx):
    """``(inputs, listed groups)`` for the served R, with the config problems recorded."""
    inputs = Inputs(db, cfg, today, r=in_r.served(ctx), ctx=ctx)
    groups = in_r.listed_groups(cfg, inputs.r)
    for code in in_r.config_problems(cfg, groups):
        inputs.problem(code)
    in_r.end_rate_problem(inputs, ctx)
    return inputs, groups


def _points(period: Period, inputs: Inputs) -> Optional[Tuple[Point, Point]]:
    now = Point("now", inputs.today)
    if period.kind == "all":
        return ORIGIN, now
    if period.kind == "since_last_sync":
        snaps = inputs.last_snapshots()
        if len(snaps) < 2:
            return None
        return snapshot_point(snaps[0]), snapshot_point(snaps[1])
    end = Point("month_end", period.t1) if period.t1 else now
    return Point("month_end", period.t0), end


def _change_pct(start, end) -> Optional[float]:
    if start is None or end is None or not start.rate:
        return None
    return round((end.rate / start.rate - 1.0) * 100.0, 2)


def _rates(inputs: Inputs, points) -> dict:
    out = {}
    for pair in PAIRS:
        start = rate_at(inputs, pair, points[0]) if points else None
        end = rate_at(inputs, pair, points[1]) if points else None
        out[pair] = {"start": start.as_dict() if start else None,
                     "end": end.as_dict() if end else None, "change_pct": _change_pct(start, end)}
    return out


def _row_dict(row: Row) -> dict:
    calc = row.calc
    return {"key": row.key, "label": row.label, "label_cn": row.label_cn, "group": row.group,
            "currency": row.currency, **calc.as_effect(),
            "native_start": calc.native_start, "native_end": calc.native_end,
            "net_flows_native": calc.net_flows_native, "value_end": calc.value_end,
            "is_remainder": row.is_remainder}


def _group_rows(groups, calcs) -> List[Row]:
    rows = []
    for group, calc in zip(groups, calcs):
        label, label_cn = group_label(group.key)
        rows.append(Row(group.key, label, label_cn, group.key, group.currency, calc))
    return rows


def _detail_rows(inputs: Inputs, groups, calcs, points, group_by: str) -> List[Row]:
    if group_by == "total":
        return []
    if group_by == "account" or points is None:
        return _group_rows(groups, calcs)
    data = asset_data(inputs)
    rows: List[Row] = []
    for group, calc in zip(groups, calcs):
        if is_constant(group):
            rows += constant_asset_rows(inputs, group, *points)
        elif group.method == "exact":
            rows += exact_asset_rows(data, group, calc, *points)
        else:
            rows += estimate_asset_rows(inputs, group, *points)
    return class_rows(inputs, rows) if group_by == "class" else rows


def _group_calcs(inputs: Inputs, groups, points) -> List[Calc]:
    if points is None:
        return [unknown(NO_SNAPSHOT, g.method) for g in groups]
    return [group_calc_in_r(inputs, g, *points) for g in groups]


def compute_fx_effect(db, *, period: Optional[str] = None, from_: Optional[str] = None,
                      to: Optional[str] = None, group_by: Optional[str] = "total",
                      today: Optional[date] = None, cfg=None, ctx=None) -> dict:
    """The ``FxEffectResponse`` of spec A3 / A10.8 in R; ``PeriodError`` for the 400 cases."""
    today = today or date.today()
    resolved = resolve_period(period, from_, to, today)
    group_by = validate_group_by(group_by)
    cfg = _exposure(db, cfg)
    ctx = _context(db, ctx)
    inputs, groups = _start(db, cfg, today, ctx)
    points = _points(resolved, inputs)
    calcs = _group_calcs(inputs, groups, points)
    rates = _rates(inputs, points)
    rows = _detail_rows(inputs, groups, calcs, points, group_by)
    total = total_of(calcs, [g.key for g in groups], [g.method == "exact" for g in groups])
    in_r.apply_coverage(inputs, groups, total)
    reconciliation = None
    if resolved.kind == "all" and inputs.r != "CNY":
        inputs.problem(in_r.RECONCILIATION_CNY_ONLY)  # A10.6: a CNY quantity of the bridge
    elif resolved.kind == "all":
        reconciliation = reconcile(
            inputs, [(g, c) for g, c in zip(groups, calcs) if g.method == "exact"])
    if points is None:
        from_date, to_date = None, today.isoformat()
    else:
        from_date = points[0].day.isoformat() if points[0].day else None
        to_date = points[1].day.isoformat()
    return {
        "period": resolved.kind, "from_date": from_date, "to_date": to_date,
        "reporting_currency": inputs.r, "rates": rates,
        "exposure_rates": in_r.exposure_rates(inputs, groups, points),
        "total": total,
        "rows": [_row_dict(r) for r in rows],
        "not_included": not_included_in_r(inputs),
        "reconciliation": reconciliation,
        "problems": list(inputs.problems),
        "computed_at": datetime.now().isoformat(timespec="seconds"),
    }


def _workbook_rate(inputs: Inputs, label: date) -> Optional[float]:
    column = inputs.cfg.workbook_rate_columns.get("USD")
    return inputs.column(label, column) if column else None


def series_item(inputs: Inputs, groups, point0: Point, point1: Point, partial: bool) -> dict:
    calcs = [group_calc_in_r(inputs, g, point0, point1) for g in groups]
    known = [c for c in calcs if c.known]
    start = rate_at(inputs, "USDCNY", point0)
    end = rate_at(inputs, "USDCNY", point1)
    month_end_day = point1.day
    workbook = None if partial else _workbook_rate(inputs, month_label(month_end_day))
    diff = None
    if workbook is not None and end is not None and end.rate:
        diff = round((workbook / end.rate - 1.0) * 100.0, 2)
    tolerance = inputs.cfg.workbook_rate_tolerance_pct
    tolerance = DEFAULT_RATE_TOLERANCE_PCT if tolerance is None else tolerance
    return {
        "month": month_end_day.strftime("%Y-%m"),
        "usd_rate_start": start.as_dict() if start else None,
        "usd_rate_end": end.as_dict() if end else None,
        "currency_effect": r2(sum(c.currency_effect for c in known)) if known else None,
        "by_group": {g.key: c.currency_effect for g, c in zip(groups, calcs)},
        "method": combine_method(c.method for c in known),
        "partial": partial,
        "workbook_usd_rate": workbook,
        "rate_diff_pct": diff,
        "rate_diff_flag": diff is not None and abs(diff) > tolerance,
    }


def compute_series(db, *, months: Optional[int] = None, today: Optional[date] = None,
                   cfg=None, ctx=None) -> dict:
    """Month-by-month currency effect (spec A5, A10.8) in R, oldest first, the current month last
    (partial). The rate fields are rates: the same in both views."""
    months = validate_months(months)
    today = today or date.today()
    cfg = _exposure(db, cfg)
    inputs, groups = _start(db, cfg, today, _context(db, ctx))
    in_r.apply_coverage(inputs, groups)
    this_t0 = previous_month_end(today)
    items = []
    for back in range(months - 1, -1, -1):
        if back == 0:
            point0, point1 = Point("month_end", this_t0), Point("now", today)
        else:
            point0 = Point("month_end", months_before(this_t0, back))
            point1 = Point("month_end", months_before(this_t0, back - 1))
        items.append(series_item(inputs, groups, point0, point1, partial=back == 0))
    return {"months": months, "reporting_currency": inputs.r, "items": items,
            "problems": list(inputs.problems),
            "computed_at": datetime.now().isoformat(timespec="seconds")}
