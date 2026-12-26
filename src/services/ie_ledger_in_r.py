"""The 月度收支 ledger in the reporting currency R (goals-target-currency.md G5.1, G5.2).

``payload_in_r(payload, mapping, month, ctx)`` returns a copy of one ledger month's payload in which
each CNY **leaf** column (a summed role: invested, redemption, pass_through, income, expense) holds
its R value, so ``ie_ledger.role_totals``, ``destination_buckets`` and every existing sum run on it
unchanged. Basis D (dated): a ledger amount was recorded at its own month, so it converts at the
ledger month's last day, capped at today (``returns_in_r.month_end``). **Native first**:

- a CNY column with a ``_USD`` sibling (``<name>_USD`` mapped ``currency='USD'``): the sibling value
  in R (USD in a USD view is the identity), never the CNY figure ÷ the rate. One side zero and the
  other not (a sibling absent counts as zero) → the month is unknown, ``missing_native``;
- a CNY column without a sibling: CNY ÷ USDCNY(month end); no rate within 5 days → ``missing_rate``;
- a ``_USD`` key with no CNY twin in the mapping and a non-zero value → ``ledger_sibling_unpaired``;
- ``_USD`` columns themselves, the owner's rate column and every other non-summed column
  (computed aggregates, references) reach no total and are left as stored.

**The CNY view is the identity**: the payload itself, no rate read. ``LedgerInR`` is the per-request
form (sibling map built once, rates preloaded once over the months used, A5); ``unknown_summary``
is the ``contributions_summary_v2`` body of a window with a month unknown in R. Read-only.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.services.ie_ledger import LEDGER_CURRENCY, LedgerTotals, _num, role_totals
from src.services.money.holdings_value import MISSING_NATIVE
from src.services.returns_in_r import MISSING_RATE, month_end

LEDGER_SIBLING_UNPAIRED = "ledger_sibling_unpaired"
SIBLING_SUFFIX = "_USD"
SIBLING_CURRENCY = "USD"
SUMMED_ROLES = frozenset({"invested", "redemption", "pass_through", "income", "expense"})

__all__ = ["LEDGER_SIBLING_UNPAIRED", "LedgerInR", "MISSING_NATIVE", "MISSING_RATE", "ledger_siblings",
           "payload_in_r", "unknown_summary", "unknown_totals"]


def ledger_siblings(mapping) -> Tuple[Dict[str, str], Tuple[str, ...]]:
    """``({cny column: its _USD sibling}, unpaired _USD keys)`` from the mapping (never a payload guess).

    A sibling is a ``<name>_USD`` key mapped ``currency='USD'`` whose ``<name>`` is mapped CNY.
    """
    pairs: Dict[str, str] = {}
    unpaired: List[str] = []
    for key, spec in mapping.items():
        if spec.currency != SIBLING_CURRENCY or not key.endswith(SIBLING_SUFFIX):
            continue
        twin = mapping.get(key[: -len(SIBLING_SUFFIX)])
        if twin is not None and twin.currency == LEDGER_CURRENCY:
            pairs[key[: -len(SIBLING_SUFFIX)]] = key
        else:
            unpaired.append(key)
    return pairs, tuple(sorted(unpaired))


NO_SNAPSHOT_DATE = "no_snapshot_date"


def _as_date(month: Any) -> date:
    if isinstance(month, date):
        return month.date() if hasattr(month, "date") else month
    text = str(month)
    return date.fromisoformat(text[:10] if len(text) >= 10 else text[:7] + "-01")


def payload_in_r(payload: dict, mapping, month, ctx, siblings=None) -> Tuple[Optional[dict], Optional[str]]:
    """``(payload with every CNY leaf column in R, None)`` or ``(None, reason)`` for an unknown month."""
    if ctx.currency == LEDGER_CURRENCY:
        return payload, None
    if month is None or str(month).strip() in ("", "None"):   # an undated row has no month-end rate
        return None, NO_SNAPSHOT_DATE
    pairs, unpaired = siblings if siblings is not None else ledger_siblings(mapping)
    raw_by_key = {str(k).strip(): k for k in payload}
    if any(_num(payload[raw_by_key[k]]) for k in unpaired if k in raw_by_key):
        return None, LEDGER_SIBLING_UNPAIRED
    day = month_end(_as_date(month), ctx.today)
    out = dict(payload)
    for twin, sibling in pairs.items():   # a sibling whose CNY twin is absent from the payload
        if twin not in raw_by_key and sibling in raw_by_key and _num(payload[raw_by_key[sibling]]):
            return None, MISSING_NATIVE
    for key, raw_key in raw_by_key.items():
        spec = mapping.get(key)
        if spec is None or spec.currency != LEDGER_CURRENCY or spec.role not in SUMMED_ROLES:
            continue
        cny = _num(payload[raw_key])
        if key in pairs:
            sibling = raw_by_key.get(pairs[key])
            native = _num(payload[sibling]) if sibling is not None else 0.0
            if (cny == 0.0) != (native == 0.0):
                return None, MISSING_NATIVE
            converted = ctx.to_r(native, SIBLING_CURRENCY, day)
        else:
            converted = ctx.to_r(cny, LEDGER_CURRENCY, day)
        if converted.reason is not None:
            return None, converted.reason
        out[raw_key] = converted.amount
    if "amount" in raw_by_key and "type" in raw_by_key and mapping.get("amount") is None:
        # The legacy {amount, type} row (north_star_flows._income_expense_net reads it): CNY too.
        converted = ctx.to_r(_num(payload[raw_by_key["amount"]]), LEDGER_CURRENCY, day)
        if converted.reason is not None:
            return None, converted.reason
        out[raw_by_key["amount"]] = converted.amount
    return out, None


class _UnknownTotals:
    """``LedgerTotals``'s fields, every one None (a month unknown in R)."""

    def __init__(self, buckets: Iterable[str]):
        self.by_bucket = {bucket: None for bucket in buckets}
        self.invested = self.redemption = self.income = self.expense = None
        self.pass_through_in = self.pass_through_out = None
        self.gross_income = self.total_outflow = self.net = None


def unknown_totals(buckets: Iterable[str]) -> _UnknownTotals:
    return _UnknownTotals(buckets)


class LedgerInR:
    """One request's ledger conversion: the sibling map once, the rates preloaded once (A5)."""

    def __init__(self, mapping, ctx, days: Iterable[Any] = ()):
        self.mapping, self.ctx = mapping, ctx
        self.cny = ctx is None or ctx.currency == LEDGER_CURRENCY
        self.siblings = None if self.cny else ledger_siblings(mapping)
        dated = [day for day in days if day is not None and str(day).strip() not in ("", "None")]
        ends = [month_end(_as_date(day), ctx.today) for day in dated] if not self.cny else []
        if ends:
            ctx.preload_rates("USDCNY", min(ends), max(ends))

    def payload(self, payload: dict, month) -> Tuple[Optional[dict], Optional[str]]:
        if self.cny:
            return payload, None
        return payload_in_r(payload, self.mapping, month, self.ctx, self.siblings)

    def totals(self, payload: dict, month, cny_totals: LedgerTotals, buckets) -> Tuple[Any, Optional[str]]:
        """The month's ``LedgerTotals`` in R (the CNY totals themselves in the CNY view)."""
        if self.cny:
            return cny_totals, None
        converted, reason = self.payload(payload, month)
        if converted is None:
            return unknown_totals(cny_totals.by_bucket), reason
        return role_totals(converted, self.mapping, buckets=buckets), None


_MONEY_KEYS = ("gross_invested_ttm", "redemptions_ttm", "pass_through_in_ttm", "pass_through_out_ttm",
               "income_ttm", "income_basis_ttm", "expense_basis_ttm", "net_external_ttm",
               "internal_realloc_ttm", "investment_numerator_ttm", "savings_rate_ttm",
               "investment_rate_ttm", "undeployed_cash_ttm")


def unknown_summary(db, series: list, window: list, reason: str, buckets, ctx) -> dict:
    """``contributions_summary_v2`` for a window with a month unknown in R (G5.2): every money field
    and both rates null, ``unavailable_reason`` set; the window and RSU (basis T, its own rate) kept."""
    from src.services.rsu_contributions import rsu_retained_ttm  # noqa: PLC0415 — import-cycle guard

    rsu_retained = rsu_retained_ttm(db, window[0]["month"], window[-1]["month"], ctx=ctx)["retained"]
    return {
        "series": series,
        **{key: None for key in _MONEY_KEYS},
        "rsu_retained_ttm": rsu_retained,
        "by_destination_ttm": {bucket: None for bucket in buckets},
        "window_start_month": window[0]["month"],
        "window_end_month": window[-1]["month"],
        "months_with_contribution": None,
        "months_with_contribution_window": len(window),
        "unavailable_reason": reason,
    }
