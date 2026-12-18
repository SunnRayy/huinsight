"""The audit pages' live holdings sums in the reporting currency R (text-outputs-currency.md T9.1, T9.2).

A **live** sum over current holdings rows has a native-first path (``money.holdings_value``) and is
served in R: a row whose currency is R gives its ``market_value_native``; any other row its CNY
``market_value`` converted at today's rate; a row of currency R with no native and a non-zero CNY
value is unknown (``missing_native``). Never a stored CNY total divided by a rate. **The CNY view is
the identity**: the route's own values come back unchanged, no rate read.

What a sync *recorded* (the last run's net worth, the per-source reconciliation values, the integrity
gate's check strings) is stored CNY by design: the routes list those fields in ``cny_by_design_fields``
(identical in both views, T2) and this module never touches them. Read-only; the pipeline never uses it.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Tuple

from src.services.money.holdings_value import (
    N_SUM_COLUMNS,
    RTotal,
    RValue,
    is_cny_view,
    value_in_r,
    with_reason,
)

#: Stored (sync-recorded) fields of the two converted routes that stay CNY in every view (T9.2).
PIPELINE_CNY_BY_DESIGN_FIELDS: List[str] = ["last_run.net_worth_after"]
PORTFOLIO_CNY_BY_DESIGN_FIELDS: List[str] = [
    "source_reconciliation[].db_value",
    "source_reconciliation[].prior_value",
    "integrity_grouped[].fails[].actual",
    "integrity_grouped[].fails[].thr",
    "sync_changelog[].detail",
]

__all__ = [
    "MISSING_VALUE",
    "PIPELINE_CNY_BY_DESIGN_FIELDS",
    "PORTFOLIO_CNY_BY_DESIGN_FIELDS",
    "asset_class_values",
    "case_file_value",
    "class_totals",
    "row_value_in_r",
    "source_total_in_r",
    "value_fields",
]


#: A holdings row with no stored ``market_value``: unknown, not zero.
MISSING_VALUE = "missing_value"


def _stored_row_value(ctx, row: Dict[str, Any]) -> RValue:
    """A holdings row's value in R. The row exists, so no stored value is unknown in every view
    (``missing_value``), never 0 (BACKLOG B23, failure class #7)."""
    if row["market_value"] is None:
        return RValue(None, MISSING_VALUE)
    return row_value_in_r(ctx, float(row["market_value"]), row.get("market_value_native"), row.get("currency"))


def row_value_in_r(ctx, market_value, native, currency) -> RValue:
    """One holdings row's value in R, native first (T9.1).

    ``market_value`` is the stored CNY figure and ``native`` its ``market_value_native``. A row with
    neither is simply absent (``None``, no reason), as in the CNY view.
    """
    if is_cny_view(ctx):
        return RValue(market_value)
    if market_value is None and native is None:
        return RValue(None)
    is_r = str(currency or "CNY").upper() == str(ctx.currency)
    if not is_r:
        return value_in_r(ctx, market_value, (None, None, 0))
    missing = 1 if native is None and float(market_value or 0.0) != 0.0 else 0
    return value_in_r(ctx, market_value, (native, market_value, missing))


def _tail(ctx, row: Dict[str, Any]) -> Tuple:
    """The ``r_sums_sql`` columns at the end of a result row (empty in the CNY view)."""
    return () if is_cny_view(ctx) else tuple(list(row.values())[-N_SUM_COLUMNS:])


def source_total_in_r(ctx, row: Dict[str, Any], total_key: str) -> RValue:
    """A pipeline source's live total in R from its freshness row (``total_key`` = the SUM column)."""
    return value_in_r(ctx, float(row[total_key] or 0.0), _tail(ctx, row))


def class_totals(ctx, class_rows: Iterable[Dict[str, Any]]) -> Dict[str, RTotal]:
    """Per asset class, ``RTotal`` of its (class, source) sums; an unknown source makes the class unknown."""
    totals: Dict[str, RTotal] = {}
    for row in class_rows:
        part = value_in_r(ctx, float(row["total_value"] or 0.0), _tail(ctx, row))
        totals.setdefault(row["asset_class"], RTotal(0.0)).add(part)
    return totals


def asset_class_values(ctx, rows: List[Dict[str, Any]]) -> Tuple[List[RValue], RTotal]:
    """Each asset-class-audit row's value in R and their ``RTotal``."""
    values, total = [], RTotal(0.0)
    for row in rows:
        value = _stored_row_value(ctx, row)
        values.append(value)
        total.add(value)
    return values, total


def case_file_value(ctx, row: Dict[str, Any]) -> RValue:
    """The case file's current value (the active row, shadowed or not) in R."""
    return _stored_row_value(ctx, row)


def value_fields(ctx, key: str, value, with_currency: bool = True) -> Dict[str, Any]:
    """``{key: value, key_reason?: reason, value_currency: R}`` for an ``RValue``/``RTotal``."""
    fields: Dict[str, Any] = {key: value.value}
    with_reason(fields, key, value)
    if with_currency:
        fields["value_currency"] = str(ctx.currency)
    return fields
