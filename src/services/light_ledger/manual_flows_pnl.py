"""P&L of a bank asset from its dated flows (light-web-ledger.md §2.2). Reads only, never writes.

``load_flow_tracking`` returns one ``FlowTracking`` per asset with rows in ``manual_asset_flows``: its flows, its
baseline (the explicit ``opening`` row, else the cost logged under "Log P&L", V86) and its balance history. The
engine asks it for CNY figures, ``pnl/in_r.py`` for the same figures in the reporting currency: both run the same
arithmetic with their own ``convert``, so a flow is converted once, at its own date, and never from a total.

Unknown is ``None`` with a reason, never 0:
- ``opening_required``: flows without a baseline (its V86 cost was cleared later).
- ``no_balance_since_opening``: no balance on or after the opening day yet.
- ``opened_within_period``: the asset was opened inside the window and no opening balance or later balance exists.
- ``no_balance_at_period_start`` / ``no_balance_in_period``: no balance before the window, or no new one inside it.
- ``missing_rate``: a flow or balance in another currency has no stored rate within 5 days of its date.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from src.services.light_ledger.balances import (
    Balance,
    balance_history,
    exactly_on,
    latest_on_or_before,
    month_end,
)

OPENING_REQUIRED = "opening_required"
NO_BALANCE_SINCE_OPENING = "no_balance_since_opening"
OPENED_WITHIN_PERIOD = "opened_within_period"
NO_BALANCE_AT_START = "no_balance_at_period_start"
NO_BALANCE_IN_PERIOD = "no_balance_in_period"

#: ``(amount, currency, day) -> (amount in the target currency | None, reason | None)``
Convert = Callable[[float, str, date], Tuple[Optional[float], Optional[str]]]


class _Unknown(Exception):
    """One needed conversion is unknown: the whole figure is."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Flow:
    id: Optional[int]
    day: date
    direction: str               # 'opening' | 'in' | 'out'
    amount: float
    currency: str
    memo: Optional[str] = None
    recorded_at: Optional[str] = None


@dataclass(frozen=True)
class FlowFigures:
    """P&L in one currency; every figure ``None`` with ``reason`` when it cannot be measured."""

    reason: Optional[str] = None
    market_value: Optional[float] = None
    opening: Optional[float] = None
    inflow: Optional[float] = None
    outflow: Optional[float] = None
    net_in: Optional[float] = None
    cost_basis: Optional[float] = None
    unrealized: Optional[float] = None
    realized: Optional[float] = None
    lifetime: Optional[float] = None


@dataclass
class FlowTracking:
    asset_id: str
    opening: Optional[Flow]
    flows: List[Flow]                               # 'in' and 'out', by date
    balances: List[Balance] = field(default_factory=list)
    implicit: bool = False                          # the baseline is the V86 cost, not an opening row
    opening_realized: float = 0.0                   # V86 realized profit, CNY; 0 with an explicit opening
    opening_value: Optional[float] = None           # V86 market value when the cost was logged, CNY

    # ── dates ────────────────────────────────────────────────────────────────

    @property
    def latest(self) -> Optional[Balance]:
        return self.balances[-1] if self.balances else None

    @property
    def measurable_from_opening(self) -> bool:
        return bool(self.opening and self.latest and self.latest.effective >= self.opening.day)

    @property
    def after_opening(self) -> List[Flow]:
        """The flows the baseline does not contain. A write refuses an earlier one; logging a V86 cost again moves
        that baseline forward, and the new cost already covers what came before it."""
        return [f for f in self.flows if self.opening is None or f.day > self.opening.day]

    @property
    def counted(self) -> List[Flow]:
        """Flows the newest balance already contains and the return equation includes."""
        latest = self.latest
        if self.opening is None or latest is None or latest.effective < self.opening.day:
            return []
        return [f for f in self.after_opening if f.day <= latest.effective]

    @property
    def pending(self) -> List[Flow]:
        """Flows newer than the newest balance: shown beside the P&L, never inside it."""
        latest = self.latest
        return [f for f in self.after_opening if latest is None or f.day > latest.effective]

    @property
    def flow_currency(self) -> Optional[str]:
        """The one currency of every row the owner entered; None when they differ. The V86 baseline has none."""
        rows = self.flows + ([self.opening] if self.opening and not self.implicit else [])
        codes = {f.currency for f in rows}
        return codes.pop() if len(codes) == 1 else None

    # ── figures ──────────────────────────────────────────────────────────────

    def figures(self, convert: Convert, code: str, today: date, *, cash: bool, start: Optional[date] = None,
                end: Optional[date] = None) -> FlowFigures:
        """Lifetime P&L, or the P&L of ``[start, end]`` when ``start`` is given, in ``code``."""
        if self.opening is None:
            return FlowFigures(OPENING_REQUIRED)
        money = _Money(convert, code, today)
        try:
            if start is None:
                return self._lifetime(money, cash)
            return self._period(money, start, end or today)
        except _Unknown as unknown:
            return FlowFigures(unknown.reason)

    def _lifetime(self, money: "_Money", cash: bool) -> FlowFigures:
        if not self.measurable_from_opening:
            return FlowFigures(NO_BALANCE_SINCE_OPENING)
        value = money.balance(self.latest)
        opening = money.flow(self.opening)
        inflow, outflow = money.sums(self.counted)
        carried = money.amount(self.opening_realized, "CNY", self.opening.day) if self.opening_realized else 0.0
        net_in = opening + inflow - outflow
        lifetime = value + outflow - inflow - opening + carried
        cost = max(0.0, net_in)
        unrealized = 0.0 if cash else value - cost
        return FlowFigures(None, value, opening, inflow, outflow, net_in, cost, unrealized,
                           lifetime - unrealized, lifetime)

    def _period(self, money: "_Money", start: date, end: date) -> FlowFigures:
        opened = self.opening.day
        last = latest_on_or_before(self.balances, end)
        first = latest_on_or_before(self.balances, start)
        # A balance from before the opening day predates history the owner never logged. So the window starts at
        # the opening when it lies inside the window, and also when the newest balance before the window is older
        # than the opening (opened mid-month, window starting later in that month).
        if opened > start or first is None or first.effective < opened:
            if opened <= start and month_end(opened) < start:
                return FlowFigures(NO_BALANCE_AT_START)
            if last is None or last.effective <= opened:
                return FlowFigures(OPENED_WITHIN_PERIOD)
            return self._gain(money, self._opening_balance(money), opened, last)
        if last is None or last.effective <= first.effective:
            return FlowFigures(NO_BALANCE_IN_PERIOD)
        return self._gain(money, money.balance(first), first.effective, last)

    def _opening_balance(self, money: "_Money") -> float:
        """What the asset was worth on its opening day: a balance of that very day, else what the owner entered."""
        measured = exactly_on(self.balances, self.opening.day)
        if measured is not None:
            return money.balance(measured)
        if not self.implicit:
            return money.flow(self.opening)
        if self.opening_value is not None:
            return money.amount(self.opening_value, "CNY", self.opening.day)
        raise _Unknown(OPENED_WITHIN_PERIOD)

    def _gain(self, money: "_Money", opening: float, after: date, last: Balance) -> FlowFigures:
        inflow, outflow = money.sums([f for f in self.after_opening if after < f.day <= last.effective])
        value = money.balance(last)
        gain = value - opening - inflow + outflow
        return FlowFigures(None, value, opening, inflow, outflow, inflow - outflow, None, 0.0, gain, gain)


class _Money:
    """``convert`` bound to one currency; an unknown conversion ends the calculation with its reason."""

    def __init__(self, convert: Convert, code: str, today: date) -> None:
        self._convert, self._code, self._today = convert, code, today

    def amount(self, value: float, currency: str, day: date) -> float:
        if currency == self._code:
            return float(value)
        # A month-end label of the running month lies ahead of today; its rate is today's.
        converted, reason = self._convert(float(value), currency, min(day, self._today))
        if converted is None:
            raise _Unknown(reason or "missing_rate")
        return float(converted)

    def flow(self, flow: Flow) -> float:
        return self.amount(flow.amount, flow.currency, flow.day)

    def sums(self, flows: Sequence[Flow]) -> Tuple[float, float]:
        return (sum(self.flow(f) for f in flows if f.direction == "in"),
                sum(self.flow(f) for f in flows if f.direction == "out"))

    def balance(self, balance: Balance) -> float:
        """Native first: the recorded amount when it is in this currency, else the CNY value at its own date."""
        if self._code != "CNY" and balance.currency == self._code and balance.native is not None:
            return balance.native
        return self.amount(balance.stored, "CNY", balance.effective)


# ── loading ──────────────────────────────────────────────────────────────────

def table_exists(db, name: str) -> bool:
    return db.execute("SELECT 1 FROM information_schema.tables WHERE table_name = ?", [name]).fetchone() is not None


def load_flows(db, asset_id: Optional[str] = None) -> Dict[str, List[Flow]]:
    """Every row of ``manual_asset_flows`` per asset, by date. ``{}`` on a database from before V234."""
    if not table_exists(db, "manual_asset_flows"):
        return {}
    where, params = ("WHERE asset_id = ? ", [asset_id]) if asset_id else ("", [])
    out: Dict[str, List[Flow]] = {}
    for key, flow_id, day, direction, amount, currency, memo, created in db.execute(
            "SELECT asset_id, id, flow_date, direction, amount, currency, memo, created_at FROM manual_asset_flows "
            f"{where}ORDER BY asset_id, flow_date, id", params).fetchall():
        out.setdefault(key, []).append(Flow(flow_id, day, direction, float(amount), str(currency), memo,
                                            None if created is None else str(created)))
    return out


def bridge_opening(manual) -> Optional[Flow]:
    """The V86 cost as a baseline (``ManualPnL`` or None). A profit logged without a cost is none: treating its
    missing cost as 0 would turn the whole balance into profit."""
    if manual is None or manual.cost_basis_cny is None or manual.cost_basis_cny <= 0 or manual.entry_date is None:
        return None
    return Flow(None, manual.entry_date, "opening", float(manual.cost_basis_cny), "CNY", manual.memo)


def track(asset_id: str, rows: Sequence[Flow], manual, balances: Sequence[Balance]) -> FlowTracking:
    explicit = next((f for f in rows if f.direction == "opening"), None)
    moves = [f for f in rows if f.direction != "opening"]
    if explicit is not None:
        return FlowTracking(asset_id, explicit, moves, list(balances))
    bridge = bridge_opening(manual)
    return FlowTracking(
        asset_id, bridge, moves, list(balances), implicit=bridge is not None,
        opening_realized=float(manual.realized_pnl_cny or 0.0) if bridge else 0.0,
        opening_value=manual.market_value_at_log if bridge else None)


def load_flow_tracking(db, overrides: Optional[Dict[str, object]] = None,
                       asset_id: Optional[str] = None) -> Dict[str, FlowTracking]:
    """``{asset_id: FlowTracking}`` for the assets with flow rows. ``overrides`` = ``load_manual_overrides(db)``."""
    flows = load_flows(db, asset_id)
    if not flows:
        return {}
    balances = balance_history(db, flows)
    return {aid: track(aid, rows, (overrides or {}).get(aid), balances.get(aid, ())) for aid, rows in flows.items()}
