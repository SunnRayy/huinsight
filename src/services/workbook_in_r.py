"""The workbook pages in the reporting currency R (text-outputs-currency.md T3, T4).

``balance_sheet_monthly`` payloads and ``income_expense_monthly`` payloads are CNY as the owner's
Excel holds them (AGENTS.md Rule 2). In a non-CNY view each **money leaf** is served in R, **native
first** (ADR-030 amendment item 8), and everything that is not a leaf is left as stored or served
``null`` and named in ``columns_not_converted``: an Excel aggregate converted would be a CNY total
divided by a rate. **The CNY view is the identity**: the items themselves, no rate read.

Balance sheet (T3.1 key classes, T3.2 column rule over ``returns_in_r.column_in_r`` at the month end
``returns_in_r.month_end``): an asset column listed in ``config/fx_exposure.yaml`` → its native
sibling; a liability ``<name>`` whose ``<name>_USD``/``_HKD`` key exists → that sibling; any other
leaf → CNY ÷ u(month end). A snapshot with one unknown leaf has **every** leaf ``null`` and a
reason (T3.3): a page that sums leaves must not show a partial total.

Ledger (T4): ``ie_ledger_in_r.LedgerInR`` per month (G5.1); a month unknown in R has every summed
leaf ``null`` and its reason. Read-only; the pipeline never uses this module.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.services.ie_ledger_in_r import NO_SNAPSHOT_DATE, SUMMED_ROLES, LedgerInR
from src.services.money.holdings_value import RValue
from src.services.returns_in_r import (
    CURRENCY_PAIRS,
    FOREIGN_SUFFIXES,
    LIABILITY_PREFIXES,
    ForeignColumn,
    ForeignColumns,
    column_in_r,
    foreign_columns,
    month_end,
)

FOREIGN_COLUMN_UNPAIRED = "foreign_column_unpaired"
META_KEYS = frozenset({"record_key", "snapshot_date", "transaction_date", "日期", "asset_id", "source_system"})
MONEY_PREFIXES = ("RMB", "美元", "HKD存款_", "创业股权投资", "投资资产_", "固定资产_", "短期负债_", "长期负债_")
MONEY_KEYS = frozenset({"其他负债"})
LIABILITY_KEYS = frozenset({"其他负债"})
QUANTITY_SUFFIX = "(克)"

__all__ = ["balance_snapshots_in_r", "classify_balance_key", "ledger_months_in_r", "liability_leaves_in_r"]


def _numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_liability(name: str) -> bool:
    return name.startswith(LIABILITY_PREFIXES) or name in LIABILITY_KEYS


def classify_balance_key(key: str, value: Any, rate_columns: Iterable[str], listed: Iterable[str] = ()) -> str:
    """T3.1: ``meta | native | quantity | rate | money | other`` of one payload key.

    ``listed``: the CNY columns of ``config/fx_exposure.yaml`` (a listed asset is a money leaf
    whatever its name; T3.2 converts it from its native sibling).
    """
    if key in META_KEYS or not _numeric(value):
        return "meta"
    if key.endswith(FOREIGN_SUFFIXES):
        return "native"
    if key.endswith(QUANTITY_SUFFIX):
        return "quantity"
    if key in set(rate_columns):
        return "rate"
    if key.startswith(MONEY_PREFIXES) or key in MONEY_KEYS or key in set(listed):
        return "money"
    return "other"


def _pairs(fc: ForeignColumns, keys: Iterable[str]) -> List[str]:
    codes = set(fc.currencies()) | {k[-3:] for k in keys if k.endswith(FOREIGN_SUFFIXES)}
    return sorted({"USDCNY", *(CURRENCY_PAIRS[c] for c in codes if c in CURRENCY_PAIRS)})


def _liability_map(item: dict, fmap: Dict[str, ForeignColumn]) -> Dict[str, ForeignColumn]:
    """``fmap`` plus each liability leaf with a ``<name>_USD`` / ``_HKD`` twin (T3.2, lead ruling L2)."""
    out = dict(fmap)
    for name in item:
        if not _is_liability(name) or name.endswith(FOREIGN_SUFFIXES):
            continue
        for suffix in FOREIGN_SUFFIXES:
            if name + suffix in item:
                out[name] = ForeignColumn(name, name + suffix, suffix[1:], "liability")
    return out


def _unpaired(item: dict, fc: ForeignColumns) -> bool:
    """A foreign-looking key with no CNY twin or group, non-zero (T3.2 ``foreign_column_unpaired``)."""
    suspects = set(fc.unmapped) | {p["column"] for p in fc.problems}
    for key in item:
        if (_is_liability(key) and key.endswith(FOREIGN_SUFFIXES) and key[:-4] not in item):
            suspects.add(key)
    return any(_numeric(item.get(key)) and item[key] for key in suspects)


def _convert_item(item: dict, day: date, ctx, fc: ForeignColumns, rate_columns) -> Tuple[dict, Optional[str], List[str]]:
    """``(item with leaves in R, reason, leaf names)``; the leaves of an unknown item are not converted."""
    kinds = {k: classify_balance_key(k, v, rate_columns, fc.by_cny()) for k, v in item.items()}
    leaves = [k for k, kind in kinds.items() if kind == "money"]
    if _unpaired(item, fc):
        return item, FOREIGN_COLUMN_UNPAIRED, leaves
    fmap = _liability_map(item, fc.by_cny())
    out = dict(item)
    for name in leaves:
        value: RValue = column_in_r(item, name, fmap, day, ctx)
        if not value.known:
            return item, value.reason, leaves
        out[name] = value.value
    return out, None, leaves


def _null(item: dict, rate_columns, listed=()) -> Tuple[dict, List[str]]:
    """The item with every money leaf and aggregate ``null`` (natives, grams, rates, meta as stored)."""
    out, other = dict(item), []
    for key, value in item.items():
        kind = classify_balance_key(key, value, rate_columns, listed)
        if kind in ("money", "other"):
            out[key] = None
            if kind == "other":
                other.append(key)
    return out, other


def balance_snapshots_in_r(snapshots: List[Tuple[Optional[date], List[dict]]], ctx,
                           cfg=None) -> Tuple[List[Tuple[List[dict], Optional[str]]], List[str]]:
    """``([(items, reason)] per snapshot, columns_not_converted)`` for ``[(label, items)]``.

    ``label`` is the snapshot's first-of-month date (None → ``no_snapshot_date``). CNY view: the
    items themselves, every reason None, nothing unconverted.
    """
    if ctx.currency == "CNY":
        return [(items, None) for _label, items in snapshots], []
    from src.services.money import exposure  # noqa: PLC0415 — lazy, as returns_in_r.prepare

    cfg = cfg if cfg is not None else exposure.load_exposure()
    rate_columns = set(cfg.workbook_rate_columns.values())
    keys = {str(k) for _label, items in snapshots for item in items for k in item}
    fc = foreign_columns(cfg, keys)
    ends = [month_end(label, ctx.today) for label, _items in snapshots if label is not None]
    if ends:
        for pair in _pairs(fc, keys):
            ctx.preload_rates(pair, min(ends), max(ends))
    served, not_converted = [], set()
    for label, items in snapshots:
        if label is None:
            nulled = [_null(item, rate_columns, fc.by_cny()) for item in items]
            served.append(([out for out, _o in nulled], NO_SNAPSHOT_DATE))
            not_converted.update(k for _o, other in nulled for k in other)
            continue
        day = month_end(label, ctx.today)
        converted = [_convert_item(item, day, ctx, fc, rate_columns) for item in items]
        reason = next((r for _o, r, _l in converted if r), None)
        if reason:
            nulled = [_null(item, rate_columns, fc.by_cny()) for item in items]
            served.append(([out for out, _o in nulled], reason))
            not_converted.update(k for _o, other in nulled for k in other)
            continue
        outs = []
        for out, _r, _l in converted:
            for key, value in list(out.items()):
                if classify_balance_key(key, value, rate_columns, fc.by_cny()) == "other":
                    out[key] = None
                    not_converted.add(key)
            outs.append(out)
        served.append((outs, None))
    return served, sorted(not_converted)


def liability_leaves_in_r(payload: dict, label: date, ctx, cfg=None) -> Dict[str, RValue]:
    """The leaf liability columns of one payload in R (T3.2, for the export's liabilities, 5e-6).

    CNY view: the stored figures. A leaf unknown in R carries its reason; never CNY ÷ u where a
    native twin exists.
    """
    from src.services.money import exposure  # noqa: PLC0415

    cfg = cfg if cfg is not None else exposure.load_exposure()
    fc = foreign_columns(cfg, payload.keys())
    if ctx.currency != "CNY":
        for pair in _pairs(fc, payload.keys()):
            ctx.preload_rates(pair, month_end(label, ctx.today), month_end(label, ctx.today))
    fmap = _liability_map(payload, fc.by_cny())
    day = month_end(label, ctx.today)
    return {name: column_in_r(payload, name, fmap, day, ctx) for name, value in payload.items()
            if _is_liability(name) and not name.endswith(FOREIGN_SUFFIXES) and _numeric(value)}


def ledger_months_in_r(months: List[Tuple[Any, List[dict]]], mapping, ctx) -> Tuple[List[Tuple[List[dict], Optional[str]]], List[str]]:
    """``([(items, reason)] per month, columns_not_converted)`` for ``[(month, items)]`` (T4).

    Summed leaves → R (``LedgerInR``); ``_USD`` siblings, references and meta as stored; computed,
    ignored and unmapped numeric keys ``null`` and listed. A month unknown in R: every summed leaf
    ``null`` plus its reason. CNY view: the items themselves.
    """
    if ctx.currency == "CNY":
        return [(items, None) for _month, items in months], []
    ledger = LedgerInR(mapping, ctx, [month for month, _items in months])
    stripped = {str(k).strip(): v for k, v in mapping.items()}
    served, not_converted = [], set()
    for month, items in months:
        outs, reason = [], None
        for item in items:
            converted, why = ledger.payload(item, month)
            reason = reason or why
            outs.append((converted, item))
        result = []
        for converted, item in outs:
            out = dict(item if reason else converted)
            for key, value in item.items():
                spec = stripped.get(str(key).strip())
                if not _numeric(value) or key in META_KEYS:
                    continue
                if spec is not None and spec.role in SUMMED_ROLES and spec.currency == "CNY":
                    if reason:
                        out[key] = None
                elif spec is not None and (spec.role == "reference" or spec.currency != "CNY"):
                    continue
                elif key == "amount" and "type" in item and spec is None and not reason:
                    continue
                else:
                    out[key] = None
                    not_converted.add(key)
            result.append(out)
        served.append((result, reason))
    return served, sorted(not_converted)
