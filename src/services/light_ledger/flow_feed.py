"""Dated flows as money in and out, for the cash-flow report and Monthly Attribution (light-web-ledger.md §2.2
item 7). Reads only.

A bank product's month-over-month balance change used to be a candidate the owner tagged by hand. From the month
of its opening on, the dated flows say what was moved, so those months take ``in`` as an external contribution
and ``out`` as a withdrawal, and the month's tag is not used. Months before the opening keep their tags.

One tag stays in force: ``internal_transfer`` — on a whole asset-month (``fs_cash_delta``) or on an individual
dated flow (``manual_asset_flows``). The owner said that money came from (or went to) an account of their own,
so those flows, in and out, are part of the asset's return but no contribution or withdrawal. Every report of
contributions reads ``external_flows``, and the page explains a row with ``contribution_reason``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Dict, FrozenSet, List, Optional, Tuple

from src.services.light_ledger.balances import latest_on_or_before
from src.services.light_ledger.manual_flows_pnl import Flow, FlowTracking, load_flow_tracking, table_exists

#: A month whose balance moves by more than this share of its opening value, beyond the logged flows, was very
#: likely not interest: an advisory anomaly, and no income in attribution (§2.2 item 8).
ANOMALY_SHARE = 0.15
ANOMALY_MIN = 1000.0          # CNY
#: In the opening month, money moved before the opening day is not logged. Only a small rest is read as interest.
OPENING_MONTH_SHARE = 0.01

UNRECONCILED = "manual_flows_unreconciled"
OPENING_MONTH = "manual_flows_opening_month"
RATE_MISSING = "fx_rate_missing"          # attribution_fx.FX_RATE_MISSING

#: Why a row is no contribution (``contribution_reason``).
INTERNAL_TRANSFER, OPENING_BALANCE = "internal_transfer_tag", "opening_balance"
OPENING_REQUIRED, SUPERSEDED = "opening_required", "superseded_by_reader_ledger"


def is_anomaly(gain: float, opening: float, floor: float = ANOMALY_MIN) -> bool:
    return abs(gain) >= floor and abs(gain) / max(opening, 1.0) > ANOMALY_SHARE


@dataclass(frozen=True)
class ExternalFlow:
    """One dated movement: ``amount`` is signed, money in positive."""

    asset_id: str
    day: date
    amount: float
    currency: str


def signed(flow: Flow) -> float:
    return -flow.amount if flow.direction == "out" else flow.amount


def _converted(flow: Flow, rates, rate_day: date) -> Optional[float]:
    rate = rates.get(flow.currency, min(flow.day, rate_day))
    return None if rate is None else signed(flow) * rate


def _internal_months(db) -> FrozenSet[Tuple[str, str]]:
    """``(asset_id, YYYY-MM)`` of the balance changes the owner tagged ``internal_transfer``."""
    from src.services.north_star_flows import _parse_fs_cash_key

    keys = (_parse_fs_cash_key(row[0]) for row in db.execute(
        "SELECT source_row_key FROM cash_flow_tags "
        "WHERE source_table = 'fs_cash_delta' AND classification = 'internal_transfer'").fetchall())
    return frozenset((key["asset_id"], key["month"]) for key in keys if key is not None)


def _internal_flow_ids(db) -> FrozenSet[int]:
    """``manual_asset_flows.id`` of dated flows the owner tagged ``internal_transfer``."""
    ids = set()
    for (raw_key,) in db.execute(
        "SELECT source_row_key FROM cash_flow_tags "
        "WHERE source_table = 'manual_asset_flows' AND classification = 'internal_transfer'"
    ).fetchall():
        try:
            ids.add(int(str(raw_key).strip()))
        except (TypeError, ValueError):
            continue
    return frozenset(ids)


class FlowFeed:
    """The flow-tracked assets of one request or sync. Empty before V234 and while nothing is logged."""

    def __init__(self, db) -> None:
        from src.services.pnl.manual import load_manual_overrides, superseded_override_ids

        self.tracking: Dict[str, FlowTracking] = {}
        self._internal: FrozenSet[Tuple[str, str]] = frozenset()        # (asset_id, YYYY-MM)
        self._internal_flow_ids: FrozenSet[int] = frozenset()           # manual_asset_flows.id
        if not table_exists(db, "manual_asset_flows"):
            return
        loaded = load_flow_tracking(db, load_manual_overrides(db))
        # A reader ledger that took the asset over wins, exactly as in the P&L engine.
        taken = superseded_override_ids(db, loaded.keys()) if loaded else frozenset()
        self.tracking = {a: t for a, t in loaded.items() if t.opening is not None and a not in taken}
        if self.tracking:
            self._internal = _internal_months(db)
            self._internal_flow_ids = _internal_flow_ids(db)

    def replaces(self, asset_id: Optional[str], month: str) -> bool:
        """Do dated flows stand in for this asset's balance-change tag in ``month`` (``YYYY-MM``)?"""
        tracked = self.tracking.get(asset_id or "")
        return tracked is not None and month >= f"{tracked.opening.day:%Y-%m}"

    def is_internal(self, asset_id: str, month: str) -> bool:
        """Did the owner tag this asset-month as money moved between their own accounts?"""
        return (asset_id, month) in self._internal

    def internal_tag_source(self, asset_id: str, flow: Flow) -> Optional[str]:
        """Where an ``internal_transfer`` tag on ``flow`` comes from: ``"flow"``, ``"month"``, or None."""
        if flow.direction == "opening":
            return None
        if flow.id is not None and flow.id in self._internal_flow_ids:
            return "flow"
        if self.is_internal(asset_id, f"{flow.day:%Y-%m}"):
            return "month"
        return None

    def is_flow_internal(self, asset_id: str, flow: Flow) -> bool:
        """Did the owner tag this dated flow — or its month — as money moved between their own accounts?"""
        return self.internal_tag_source(asset_id, flow) is not None

    def replaced_assets(self, month: str) -> List[str]:
        """The assets whose tag of ``month`` is not used. An ``internal_transfer`` tag still is: it counts as 0."""
        return sorted(a for a in self.tracking if self.replaces(a, month) and not self.is_internal(a, month))

    def external_flows(self, first: Optional[date] = None, before: Optional[date] = None) -> List[ExternalFlow]:
        """Every contribution and withdrawal after its asset's opening, by date, in ``[first, before)``. Also those
        newer than the last balance: the money moved, whatever the balance says yet."""
        return self._moves(first, before, internal=False)

    def internal_flows(self, first: Optional[date] = None, before: Optional[date] = None) -> List[ExternalFlow]:
        """The movements ``external_flows`` leaves out because the flow or its month is tagged ``internal_transfer``."""
        return self._moves(first, before, internal=True)

    def _moves(self, first: Optional[date], before: Optional[date], *, internal: bool) -> List[ExternalFlow]:
        out = [ExternalFlow(a, f.day, signed(f), f.currency) for a, t in self.tracking.items()
               for f in t.after_opening if (first is None or f.day >= first) and (before is None or f.day < before)
               and self.is_flow_internal(a, f) is internal]
        return sorted(out, key=lambda f: (f.day, f.asset_id))

    def contribution_reason(self, tracked: FlowTracking, flow: Flow) -> Optional[str]:
        """Why ``flow`` is no contribution or withdrawal; None when ``external_flows`` holds it."""
        if tracked.asset_id not in self.tracking:
            return OPENING_REQUIRED if tracked.opening is None else SUPERSEDED
        if flow.direction == "opening" or flow.day <= tracked.opening.day:
            return OPENING_BALANCE
        return INTERNAL_TRANSFER if self.is_flow_internal(tracked.asset_id, flow) else None

    def settle(self, asset_id: str, eff: dict, *, delta: float, prev_end: date, m_end: date, priced: bool,
               rates, rate_day: date) -> Optional[dict]:
        """One attribution asset-month from the dated flows, or None when they do not cover it.

        ``eff`` = the effects so far (``attribution_balance.settle``), ``delta`` = the month's value change, both in
        the currency of ``rates``. The flows are the transfer effect; what is left after currency is the return:
        a price move for a ``priced`` asset (a pension fund), else income. A rest too large to be a return stays in
        the residual, so an unlogged deposit never reads as profit."""
        if not self.replaces(asset_id, f"{m_end:%Y-%m}"):
            return None
        tracked = self.tracking[asset_id]
        start, end = latest_on_or_before(tracked.balances, prev_end), latest_on_or_before(tracked.balances, m_end)
        eff = {**eff, "price": 0.0, "transfer": 0.0, "income": 0.0, "absorb": None}
        since = start.effective if start else date.min
        if end is None or end.effective <= since:
            return eff                       # no new balance: its flows count in the month that has one
        opens_here = since < tracked.opening.day <= end.effective
        moves = [f for f in tracked.after_opening if since < f.day <= end.effective]
        if opens_here and not (start and start.stored):
            moves = [tracked.opening, *moves]                          # first seen: the opening is money put in
        amounts = [_converted(f, rates, rate_day) for f in moves]
        to_target = rates.get("CNY", rate_day)
        missing = amounts.count(None) + (to_target is None)
        if missing:
            return {**eff, "fx_rate_missing": missing}
        eff["transfer"] = sum(amounts)
        rest = delta - (eff["fx"] or 0.0) - eff["transfer"]
        opening = start.stored * to_target if start and start.stored else (amounts[0] if opens_here else 0.0)
        cut_short = opens_here and start is not None and start.stored > 0          # part of the month is not logged
        if (cut_short and abs(rest) > OPENING_MONTH_SHARE * opening) or is_anomaly(
                rest, opening, ANOMALY_MIN * to_target):
            return eff
        if priced:
            return {**eff, "price": rest}
        return {**eff, "absorb": "income"}

    def reason(self, asset_id: str, month: date, rates) -> Optional[Tuple[str, str]]:
        """Why a covered asset-month is still flagged: ``(kind, text)``; None when flows do not cover it."""
        label = f"{month:%Y-%m}"
        if not self.replaces(asset_id, label):
            return None
        tracked = self.tracking[asset_id]
        in_month = [f for f in (tracked.opening, *tracked.after_opening) if f"{f.day:%Y-%m}" == label]
        if any(rates.get(f.currency, f.day) is None for f in in_month):
            return RATE_MISSING, "汇率缺失 — 资金流水无当日汇率 (FX rate missing for a logged flow)"
        if label == f"{tracked.opening.day:%Y-%m}":
            return OPENING_MONTH, "期初当月 — 期初日之前的资金进出未录入，差额无法拆分"
        return UNRECONCILED, "资金流水未对平 — 余额变动与已录入的转入/转出不符，请补录资金流水"
