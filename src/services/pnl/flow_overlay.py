"""Owner-entered figures laid over one asset's base P&L: the V86 cost and profit, and dated flows (V234).

Called by ``engine.compute_portfolio_pnl`` after the base cash / traded / balance-only treatment. Dated flows win
over the V86 figures of the same asset: an explicit opening replaces them, and without one the V86 cost is the
baseline the flows build on, so nothing the owner logged is lost (light-web-ledger.md §2.2 item 2). The arithmetic
is ``light_ledger/manual_flows_pnl.py``; ``flow_figures`` runs it again in the reporting currency for ``in_r.py``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from src.services.light_ledger.manual_flows_pnl import FlowFigures, FlowTracking
from src.services.money.convert import convert
from src.services.pnl.models import ManualPnL, Treatment


@dataclass
class Figures:
    """One asset's P&L while the engine builds it (CNY unless the name says native)."""

    treatment: Treatment
    market_value: float
    cost_basis: Optional[float]
    unrealized: Optional[float]
    unrealized_native: Optional[float]
    return_pct: Optional[float]
    lots_pct: Optional[float]
    realized: float
    realized_native: float
    realized_currency: str
    applied: tuple = ()
    entry_date: Optional[date] = None
    flow_tracked: Optional["BoundFlows"] = None
    flow_reason: Optional[str] = None
    flow_tracked_period: bool = False

    @property
    def has_manual(self) -> bool:
        return bool(self.applied)

    def lifetime(self, cost_unavailable: bool) -> Optional[float]:
        """Measurable when the cost is known, otherwise the realized amount alone carries it. That is what makes
        a profit logged without a cost still show, while an unmeasured one stays None."""
        if self.flow_reason is not None:
            return None
        if self.flow_tracked_period:
            return self.realized
        if cost_unavailable and not self.has_manual:
            return None
        if self.cost_basis is not None:
            return (self.unrealized or 0.0) + self.realized
        return self.realized if self.realized else None


def apply_manual(f: Figures, manual: ManualPnL, mode: str) -> None:
    """The V86 figures over the base treatment (#7, plan §C.1)."""
    # Rule 2 — a logged COST makes an unknown-cost asset measurable.
    # Rule 1 — but a cash-equivalent keeps unrealized = 0 regardless: a cash balance has no price basis, so
    # "cost" cannot mean market−cost there. The base cash classification survives the overlay.
    if manual.cost_basis_cny is not None and f.treatment is not Treatment.cash:
        f.cost_basis = float(manual.cost_basis_cny)
        # A logged cost is CNY with no native unit cost, so value − cost is the only definable gain here
        # (no price-based form exists).
        f.unrealized = f.market_value - f.cost_basis
        f.unrealized_native = None
        f.return_pct = (f.unrealized / f.cost_basis * 100.0) if f.cost_basis else None
        f.applied += ("cost",)
    # Rule 3 — a logged REALIZED figure is overlaid AFTER the base suppression, so it survives both the cash
    # realized=0 path and the balance-only exclusion.
    # ALL-TIME only: the table holds ONE cumulative figure, which cannot yield a month/quarter delta, so a
    # period scope ignores it rather than leak a lifetime number into a 1m view.
    if manual.realized_pnl_cny is not None and mode == "current":
        f.realized = float(manual.realized_pnl_cny)
        f.realized_native = f.realized      # CNY by definition (no currency column)
        f.realized_currency = "CNY"
        f.applied += ("realized",)
    if f.applied:
        f.treatment = Treatment.manual
        f.entry_date = manual.entry_date


@dataclass(frozen=True)
class BoundFlows:
    """One asset's flows with the scope the engine used, so every view measures the same window."""

    tracking: FlowTracking
    db: Any
    ctx: Any
    cash: bool
    start: Optional[date]
    end: date

    def in_currency(self, code: str) -> FlowFigures:
        def to_code(amount, currency, day):
            converted = convert(self.db, amount, currency, day, code, ctx=self.ctx)
            return converted.amount, converted.reason

        return self.tracking.figures(to_code, code, self.end, cash=self.cash, start=self.start, end=self.end)

    @property
    def native_currency(self) -> str:
        """The currency the owner's rows are in; the holding's own when they differ."""
        latest = self.tracking.latest
        return self.tracking.flow_currency or (latest.currency if latest else "CNY")


def apply_flows(f: Figures, bound: BoundFlows) -> None:
    """Dated flows over the base treatment, in CNY. In a period the whole gain is realized and there is no cost."""
    cny = bound.in_currency("CNY")
    f.treatment = Treatment.manual
    f.flow_tracked, f.flow_reason = bound, cny.reason
    f.flow_tracked_period = bound.start is not None
    f.applied, f.entry_date = ("cost", "realized", "flows"), None
    f.cost_basis, f.unrealized = cny.cost_basis, cny.unrealized
    f.unrealized_native = f.lots_pct = None
    f.realized = f.realized_native = cny.realized or 0.0
    f.realized_currency = "CNY"
    f.return_pct = (f.unrealized / f.cost_basis * 100.0) if f.cost_basis else None


def matured_asset_meta(db, asset_id: str, tracked: FlowTracking, *, resolve_taxonomy: bool) -> dict:
    """Registry name/type and taxonomy class for a matured flow-tracked asset with no rows in ``transactions``."""
    if resolve_taxonomy:
        row = db.execute(
            """SELECT r.display_name, r.asset_class,
                      COALESCE(parent_tc.name, tc.name, r.asset_class, 'Unclassified'),
                      COALESCE(r.asset_class, 'Unclassified')
               FROM asset_registry r
               LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
               LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
               WHERE r.canonical_id = ? LIMIT 1""",
            [asset_id],
        ).fetchone()
    else:
        row = db.execute(
            "SELECT display_name, asset_class, asset_class, asset_class "
            "FROM asset_registry WHERE canonical_id = ? LIMIT 1",
            [asset_id],
        ).fetchone()
    name = (row[0] if row and row[0] else None) or (tracked.latest.name if tracked.latest else None)
    return {
        "name": name,
        "type": row[1] if row and row[1] else None,
        "top_class": (row[2] if row and row[2] else None) or "Unclassified",
        "sub_class": (row[3] if row and row[3] else None) or "Unclassified",
    }
