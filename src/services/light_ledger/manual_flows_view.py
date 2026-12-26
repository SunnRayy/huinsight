"""``GET /light-ledger/manual-flows``: the dated flows with the P&L they give, in the reporting currency
(light-web-ledger.md §2.2, §5). Reads only.

The P&L is ``manual_flows_pnl`` through ``pnl/flow_overlay.BoundFlows``, the same call the P&L engine makes, so the
dialog and the pages show one figure. Flow rows stay in the currency they were typed in.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Optional

from src.services.light_ledger.clock import app_today
from src.services.light_ledger.flow_assets import AssetCurrencies, eligible_assets
from src.services.light_ledger.flow_feed import INTERNAL_TRANSFER, SUPERSEDED, FlowFeed, is_anomaly, signed
from src.services.light_ledger.manual_flows import flow_rows, is_eligible, require_known_asset
from src.services.light_ledger.manual_flows_impact import before_after_impact
from src.services.light_ledger.manual_flows_pnl import FlowTracking, bridge_opening, load_flows, table_exists, track

NO_FLOWS = "no_flows"
UNLOGGED_IN, UNLOGGED_OUT = "likely_unlogged_in", "likely_unlogged_out"


@dataclass(frozen=True)
class Anomaly:
    """A month whose balance moved too far beyond the logged flows to be a return. ``gain`` is CNY."""

    month: str
    kind: str
    gain: float
    share: float
    day: date


def find_anomalies(tracked: FlowTracking, to_stored) -> List[Anomaly]:
    """Advisory only (§2.2 item 8). ``to_stored(amount, currency, day)`` -> CNY or None; a month with a flow that
    has no rate is not judged. Starts with the first balance after the opening month."""
    if tracked.opening is None:
        return []
    out = []
    for before, after in zip(tracked.balances, tracked.balances[1:]):
        if before.effective < tracked.opening.day or f"{after.effective:%Y-%m}" <= f"{tracked.opening.day:%Y-%m}":
            continue
        moved = [to_stored(signed(f), f.currency, f.day) for f in tracked.after_opening
                 if before.effective < f.day <= after.effective]
        if None in moved:
            continue
        gain = after.stored - before.stored - sum(moved)
        if is_anomaly(gain, before.stored):
            out.append(Anomaly(f"{after.effective:%Y-%m}", UNLOGGED_IN if gain > 0 else UNLOGGED_OUT, gain,
                               gain / max(before.stored, 1.0), after.effective))
    return out


class FlowsView:
    """One request: the tables are read once, whatever the number of assets."""

    def __init__(self, db, ctx) -> None:
        from src.services.money.reporting import ensure_context
        from src.services.pnl.manual import load_manual_overrides

        self.db, self.ctx, self.today = db, ensure_context(db, ctx), app_today()
        self.manual = load_manual_overrides(db)
        self.flows = load_flows(db)
        self.feed = FlowFeed(db)
        self.currencies = AssetCurrencies()
        self.rows: Dict[str, List[dict]] = {}
        for row in flow_rows(db) if table_exists(db, "manual_asset_flows") else []:
            self.rows.setdefault(row["asset_id"], []).append(row)

    def listed_assets(self) -> List[str]:
        """Assets with a dated flow, and those whose logged cost can serve as an opening."""
        return sorted(set(self.flows) | {a for a, m in self.manual.items() if bridge_opening(m) is not None})

    def in_view(self, amount: float, currency: str, day: date):
        return self.ctx.to_r(amount, currency, min(day, self.ctx.today))

    def _stored(self, amount: float, currency: str, day: date) -> Optional[float]:
        from src.services.money.convert import convert

        return convert(self.db, amount, currency, min(day, self.ctx.today), "CNY", ctx=self.ctx).amount

    def asset(self, asset_id: str) -> Dict[str, Any]:
        from src.services.light_ledger.balances import balance_history

        balances = balance_history(self.db, [asset_id]).get(asset_id, [])
        tracked = track(asset_id, self.flows.get(asset_id, []), self.manual.get(asset_id), balances)
        no_contribution = {f.id: self.feed.contribution_reason(tracked, f) for f in self.flows.get(asset_id, [])}
        tag_sources = {
            f.id: self.feed.internal_tag_source(asset_id, f) if no_contribution[f.id] == INTERNAL_TRANSFER else None
            for f in self.flows.get(asset_id, [])
        }
        pending_ids = {f.id for f in tracked.pending}
        counted_ids = {f.id for f in tracked.counted}
        opening_id = tracked.opening.id if tracked.opening and not tracked.implicit else None
        return {
            "asset_id": asset_id,
            "asset_name": self._name(asset_id, balances),
            "currency": self.currencies.of(asset_id, balances),        # the asset's own; None = not known
            "can_log_flows": is_eligible(self.db, asset_id),
            "opening": self._opening(tracked),
            "flows": [
                {
                    **row,
                    "pending": row["id"] in pending_ids,
                    "counted": (row["id"] == opening_id and tracked.measurable_from_opening)
                    or row["id"] in counted_ids,
                    # ``counted`` is the asset's return; this is the owner's contributions. An internal transfer
                    # is in the first and not in the second.
                    "contribution_counted": no_contribution[row["id"]] is None,
                    "contribution_reason": no_contribution[row["id"]],
                    "internal_tag_source": tag_sources[row["id"]],
                }
                for row in self.rows.get(asset_id, [])
            ],
            "latest_balance_date": tracked.latest.effective.isoformat() if tracked.latest else None,
            "pnl": self._pnl(asset_id, tracked),
            "pending_flows": self._pending(tracked),
            "anomalies": self._anomalies(tracked),
            "before_after_impact": before_after_impact(self.db, asset_id, self.ctx),
        }

    def _name(self, asset_id: str, balances) -> Optional[str]:
        row = self.db.execute("SELECT display_name FROM asset_registry WHERE canonical_id = ?",
                              [asset_id]).fetchone()
        return (row[0] if row else None) or (balances[-1].name if balances else None)

    @staticmethod
    def _opening(tracked: FlowTracking) -> Optional[Dict[str, Any]]:
        """The baseline: an ``opening`` row, or the cost logged under "Log P&L" (``source: logged_cost``)."""
        opening = tracked.opening
        if opening is None:
            return None
        return {"source": "logged_cost" if tracked.implicit else "opening_flow", "flow_id": opening.id,
                "date": opening.day.isoformat(), "amount": opening.amount, "currency": opening.currency,
                "realized_carried": tracked.opening_realized, "realized_carried_currency": "CNY"}

    def _pnl(self, asset_id: str, tracked: FlowTracking) -> Dict[str, Any]:
        from src.services.pnl.flow_overlay import BoundFlows
        from src.services.pnl.manual import is_cash_equivalent

        names = ("market_value", "opening", "inflow", "outflow", "net_in", "cost_basis", "unrealized", "realized",
                 "lifetime")
        if not tracked.flows and (tracked.opening is None or tracked.implicit):
            reason, figures = NO_FLOWS, None
        elif asset_id not in self.feed.tracking and tracked.opening is not None:
            reason, figures = SUPERSEDED, None
        else:
            cash = is_cash_equivalent(self.db, asset_id)
            figures = BoundFlows(tracked, self.db, self.ctx, cash, None, self.today).in_currency(self.ctx.currency)
            reason = figures.reason
        shown = {"lifetime": "lifetime_return", "opening": "opening_amount", "inflow": "total_in",
                 "outflow": "total_out"}
        return {"currency": self.ctx.currency, "reason": reason, **{
            shown.get(n, n): None if figures is None or getattr(figures, n) is None else round(getattr(figures, n), 2)
            for n in names}}

    def _pending(self, tracked: FlowTracking) -> Dict[str, Any]:
        """Flows newer than the last balance, in the reporting currency. An unknown rate leaves both sums None."""
        totals: Dict[str, Optional[float]] = {"in": 0.0, "out": 0.0}
        reason = None
        for flow in tracked.pending:
            converted = self.in_view(flow.amount, flow.currency, flow.day)
            if converted.amount is None:
                totals, reason = {"in": None, "out": None}, converted.reason
                break
            totals[flow.direction] += converted.amount
        return {"pending_flow_count": len(tracked.pending), "currency": self.ctx.currency, "reason": reason,
                **{f"pending_{'inflow' if k == 'in' else 'outflow'}": None if v is None else round(v, 2)
                   for k, v in totals.items()}}

    def _anomalies(self, tracked: FlowTracking) -> List[Dict[str, Any]]:
        out = []
        for found in find_anomalies(tracked, self._stored):
            shown = self.in_view(found.gain, "CNY", found.day)
            out.append({"month": found.month, "kind": found.kind, "currency": self.ctx.currency,
                        "unexplained_amount": None if shown.amount is None else round(shown.amount, 2),
                        "reason": shown.reason, "share_of_opening_balance_pct": round(found.share * 100, 1)})
        return out


def manual_flows_payload(db, ctx=None, asset_id: Optional[str] = None) -> Dict[str, Any]:
    """One asset (404 when unknown), or every asset with flows or a logged cost, with the list to choose from."""
    wanted = [require_known_asset(db, asset_id)] if asset_id is not None else None
    view = FlowsView(db, ctx)
    body = {"as_of": view.today.isoformat(), "assets": [view.asset(a) for a in wanted or view.listed_assets()]}
    return body if wanted else {**body, "eligible_assets": eligible_assets(db, view.currencies)}
