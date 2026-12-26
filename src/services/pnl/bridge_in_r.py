"""The lifetime bridge's inputs in the reporting currency R (returns-in-usd.md A7.1, A7.2, A7.4).

``build_lifetime_bridge`` gathers per-group totals; this converter puts every one of them in R:

| Input | CNY view (unchanged) | R ≠ CNY |
|---|---|---|
| ``lifetime``, ``value_now`` | engine CNY (``lifetime_cny``, ``overview_value``) | the asset's R record (``PnlInR.asset``) |
| month-end values (``v_start``, ``v_end``, ``v_last``) | payload CNY columns | per column in R at that month end (A1.1) |
| dated flows | ``amount_cny`` | ``returns_in_r.flow_in_r`` (native first) |
| flows and ledger at today's rate | USD × u_today, the rest as stored | USD as it is, CNY ÷ u_today |
| thresholds (5,000, 1,000) | as is | ÷ u_today (§A9 item 6) |

**The opening value at today's rate** (A7.2, ``v_start_today``) is the new input of the one formula
both views use: ``fx_opening = v_start − v_start_today`` and ``before_window = v_start_today −
ledger_pre``. A column whose currency is R has the same value at both rates, so its ``fx_opening`` is
0; only a foreign column (by ``config/fx_exposure.yaml``, ``returns_in_r.foreign_columns``) moves.
In the CNY view a foreign column without its native sibling keeps its stored CNY at today's rate
(no split: the pre-A7.2 lines), so the CNY view never becomes unavailable.

The R view is **all or nothing** (A7.4): any unknown rate or native raises ``BridgeUnknown``, which
the bridge answers as ``{"available": false, "reason": "missing_rate" | "missing_native"}``.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Dict, Optional, Tuple

from src.services.money.holdings_value import MISSING_NATIVE
from src.services.returns_in_r import MISSING_RATE, column_in_r, flow_in_r, foreign_columns


class BridgeUnknown(Exception):
    """A figure the R bridge needs is unknown: the whole bridge is unavailable (A7.4)."""

    def __init__(self, reason: Optional[str]):
        super().__init__(reason or MISSING_NATIVE)
        self.reason = reason or MISSING_NATIVE


def _number(value) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class BridgeInR:
    """Per-request converter of the bridge's inputs into ``ctx``'s served currency."""

    def __init__(self, db, ctx, fx_today: float, *, start: date, cfg=None):
        from src.services.pnl.in_r import PnlInR

        self.ctx = ctx
        self.identity = ctx.currency == "CNY"
        self.u = float(fx_today)
        self.pnl = PnlInR(ctx)
        self._cfg = cfg
        if not self.identity:  # one fx_daily query for every month end and flow date (A5)
            ctx.preload_rates("USDCNY", start, ctx.today)

    # ── constants and today's-rate amounts ────────────────────────────────────

    def threshold(self, cny_amount: float) -> float:
        """A constant stated in CNY, in R at today's rate (§A9 item 6)."""
        return cny_amount if self.identity else cny_amount / self.u

    def at_today(self, amount, currency) -> float:
        """A native amount in R at today's rate (ledger rows): USD × u_today in CNY, any other
        currency as stored (today's rule); in USD, USD as it is and the rest ÷ u_today."""
        usd = str(currency or "").strip().upper() == "USD"
        if self.identity:
            return float(amount) * self.u if usd else float(amount)
        return float(amount) if usd else float(amount) / self.u

    def flow_today(self, amount_cny, original, currency) -> float:
        """One external flow at today's rate (``flows_today_all``, ``monthly_flows``)."""
        usd = str(currency or "").strip().upper() == "USD"
        if self.identity:
            return float(original) * self.u if usd else float(amount_cny)
        if usd:
            if _number(original) is None:
                raise BridgeUnknown(MISSING_NATIVE)
            return float(original)
        return float(amount_cny) / self.u

    def flow_dated(self, day: date, amount_cny, original, currency) -> float:
        """One external flow at its own date's rate: the CNY view's recorded ``amount_cny``."""
        if self.identity:
            return float(amount_cny)
        value = flow_in_r(self.ctx, min(day, self.ctx.today), amount_cny, original, currency)
        if not value.known:
            raise BridgeUnknown(value.reason)
        return float(value.value)

    # ── engine records ───────────────────────────────────────────────────────

    def lifetime(self, a) -> float:
        if self.identity:
            return a.lifetime_cny or 0.0
        # Dated flows that measure nothing yet (no opening, or no balance since it) add 0, as in the CNY view and
        # the headline total; ``missing_rate`` counts as measured there, so it still raises. Only flow assets: a
        # profit logged without a cost is a lifetime too.
        if a.flow_tracked is not None and not self.pnl.has_measured_return(a):
            return 0.0
        part = self.pnl.asset(a).lifetime
        if part.reason:
            raise BridgeUnknown(part.reason)
        return part.value or 0.0

    def unknown_cost_realized(self, a) -> float:
        """The realized gain of an asset without a lifetime figure (unknown cost): the Overview total
        counts it (``summary_totals``), the per-asset lifetime does not (BACKLOG C12, the owner 12-05). Asked in
        R: a USD flow asset can have its lifetime in USD while CNY lacks a rate."""
        if self.identity:
            return 0.0 if a.lifetime_cny is not None else float(a.realized_cny or 0.0)
        r = self.pnl.asset(a)
        if r.lifetime.value is not None:
            return 0.0
        part = r.realized
        if part.reason:
            raise BridgeUnknown(part.reason)
        return float(part.value or 0.0)

    def value_now(self, a) -> float:
        """``overview_value`` in R: cost + unrealized for a known-cost asset, else its value."""
        from src.services.pnl.bridge import overview_value

        if self.identity:
            return overview_value(a)
        r = self.pnl.asset(a)
        # A gain that is unknown for a reason stays in ``parts`` and raises: never the market value instead.
        has_gain = r.unrealized.value is not None or r.unrealized.reason is not None
        parts = (r.cost_basis, r.unrealized) if self.pnl.has_known_cost(a) and has_gain else (r.market_value,)
        for part in parts:
            if part.value is None:
                raise BridgeUnknown(part.reason or MISSING_NATIVE)
        return float(sum(part.value for part in parts))

    def overview_lifetime(self, totals: dict) -> float:
        """``summary_totals(_in_r)``'s lifetime; unknown in R → the bridge is unavailable."""
        value = totals["total_lifetime"]
        if value is None:
            reasons = totals.get("reasons") or {}
            raise BridgeUnknown(reasons.get("total_lifetime_pl_reason") or MISSING_RATE)
        return float(value)

    # ── month-end values ─────────────────────────────────────────────────────

    def _foreign(self, payload: dict):
        if self._cfg is None:
            from src.services.money import exposure

            try:
                self._cfg = exposure.load_exposure()
            except Exception:
                if not self.identity:
                    raise
                self._cfg = False  # CNY view: no config → no split (the pre-A7.2 lines)
        if self._cfg is False:
            return {}, ()
        fc = foreign_columns(self._cfg, {str(k) for k in payload})
        return fc.by_cny(), fc.unmapped

    def _column_today(self, payload: dict, name: str, cny: float, fmap) -> float:
        """One column at today's rate: a foreign column's native → R at u_today; else its CNY → R."""
        column = fmap.get(name)
        if column is None:
            return cny if self.identity else cny / self.u
        native = _number(payload.get(column.native_column))
        if column.currency == "USD" and native is not None:
            return native * self.u if self.identity else native
        if self.identity:
            return cny  # no native (or a non-USD column): kept as stored, no split
        if native is None:
            if cny:
                raise BridgeUnknown(MISSING_NATIVE)
            return 0.0
        converted = self.ctx.to_r(native, column.currency, self.ctx.today)
        if converted.reason:
            raise BridgeUnknown(converted.reason)
        return float(converted.amount)

    def group_values(self, payload: dict, day: date, groups: Dict[str, str]
                     ) -> Optional[Tuple[Dict[str, float], Dict[str, float]]]:
        """``(per group in R at month end day, per group at today's rate)``; None when a
        valuation column is absent or not a number (today's rule: the window is incomplete)."""
        fmap, unmapped = self._foreign(payload)
        if not self.identity and any(_number(payload.get(k)) for k in unmapped
                                     if k.rsplit("_", 1)[0] in groups):
            raise BridgeUnknown(MISSING_NATIVE)   # an unlisted foreign twin of a valuation column
        at_day: Dict[str, float] = defaultdict(float)
        at_today: Dict[str, float] = defaultdict(float)
        for column, group in groups.items():
            try:
                cny = float(payload[column])
            except (KeyError, TypeError, ValueError):
                return None
            if self.identity:
                at_day[group] += cny
            else:
                part = column_in_r(payload, column, fmap, min(day, self.ctx.today), self.ctx)
                if not part.known:
                    raise BridgeUnknown(part.reason)
                at_day[group] += float(part.value)
            at_today[group] += self._column_today(payload, column, cny, fmap)
        return at_day, at_today
