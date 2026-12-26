"""The WealthOS XIRR with the fixed assets (house, insurance) in it: returns-in-usd.md A8.

The investment-account XIRR has a fixed, approved boundary (``twr.INVESTMENT_VALUE_COLUMNS``) that
never holds a non-rebalanceable asset. With the WealthOS toggle on, each current fixed asset is added
to a **copy** of that window on the basis of the lifetime-gain card beside it:

- money in: the entered cost, at the month end of the first holdings row with a value (the purchase
  month, as far as the data knows). Held before the window starts: its value there opens the window.
- value out: its newest holdings value on or before the window's last day.
- insurance is held at cost = value, so it has no gain and no loss on the card: left out (neutral).
- no mortgage, no interest, no premiums, no rent saved. The card says so.

Nothing here changes the loader, its fingerprints, the review state, TWR or the checks. Read-only.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from src.financial_analysis.twr import load_investment_return_inputs
from src.financial_analysis.xirr import xirr_from_inputs
from src.services.money.reporting import ensure_context
from src.services.returns_in_r import inputs_in_r, month_end

ACCOUNTS = "investment_accounts"
WITH_FIXED = "investment_accounts_and_fixed_assets"
COST_UNKNOWN = "fixed_asset_cost_unknown"
VALUE_UNKNOWN = "fixed_asset_value_unknown"
INSURANCE_PREFIX = "INS_"


@dataclass(frozen=True)
class WealthReturn:
    xirr_pct: Optional[float]
    scope: str
    reason: Optional[str] = None      # set when ``xirr_pct`` is None


def _day(value):
    return value.date() if hasattr(value, "date") else value


def _in_r(ctx, amount, currency, day) -> Tuple[Optional[float], Optional[str]]:
    converted = ctx.to_r(amount, currency, min(day, ctx.today))
    return converted.amount, converted.reason


def _value_on(db, asset_id, day):
    """``(native value, currency)`` of the asset's newest holdings row on or before ``day`` (a reader
    row before a PIS copy of the same day). ``is_shadow`` only orders: an older reader row is a
    superseded snapshot, still history."""
    row = db.execute(
        "SELECT COALESCE(market_value_native, CASE WHEN COALESCE(currency, 'CNY') = 'CNY' THEN market_value END), "
        "COALESCE(currency, 'CNY') FROM holdings WHERE asset_id = ? AND snapshot_date <= ? "
        "ORDER BY snapshot_date DESC, is_shadow, CASE WHEN source_system LIKE 'PIS%' THEN 1 ELSE 0 END LIMIT 1",
        [asset_id, day]).fetchone()
    return (None, None) if row is None or row[0] is None else (float(row[0]), str(row[1]))


def _add(db, ctx, asset, inputs) -> Tuple[Optional[dict], Optional[str]]:
    """``inputs`` with one fixed asset added, or ``(None, reason)`` when a needed figure is unknown."""
    if not asset.has_known_cost or not asset.cost_basis_cny:
        return None, COST_UNKNOWN
    first = _day(db.execute("SELECT MIN(snapshot_date) FROM holdings WHERE asset_id = ? AND market_value > 0",
                            [asset.asset_id]).fetchone()[0])
    snapshots = [dict(point) for point in inputs["snapshots"]]
    start, end = snapshots[0]["date"], snapshots[-1]["date"]
    bought = month_end(first)
    if bought > end:
        return inputs, None           # bought after the window: not in it yet
    if "cost" in asset.manual_applied:
        cost, currency = asset.cost_basis_cny, "CNY"
    else:
        cost, currency = float(asset.cost_price_unit or 0.0) * float(asset.quantity or 0.0), asset.currency or "CNY"
        if not cost:
            cost, currency = asset.cost_basis_cny, "CNY"
    flows = list(inputs["cashflows"])
    points = [(end, snapshots[-1])] + ([(start, snapshots[0])] if bought <= start else [])
    for day, point in points:
        native, native_currency = _value_on(db, asset.asset_id, day)
        if native is None:
            return None, VALUE_UNKNOWN
        value, reason = _in_r(ctx, native, native_currency, day)
        if reason:
            return None, reason
        point["value"] += value
    if bought > start:
        amount, reason = _in_r(ctx, cost, currency, bought)
        if reason:
            return None, reason
        flows.append({"date": bought, "amount": amount})
    return {**inputs, "snapshots": snapshots, "cashflows": flows}, None


def _fixed_assets(db, ctx) -> List:
    from src.services.pnl.engine import compute_portfolio_pnl
    from src.services.pnl.models import Scope
    from src.services.rebalanceable_filter import fetch_non_rebalanceable_asset_ids

    ids = fetch_non_rebalanceable_asset_ids(db)
    if not ids:
        return []
    portfolio = compute_portfolio_pnl(db, scope=Scope(positive_positions_only=True), ctx=ctx)
    return [a for a in portfolio.assets if a.is_current and a.asset_id in ids and a.market_value_cny > 0
            and not a.asset_id.startswith(INSURANCE_PREFIX)]


def wealth_return(db, ctx, account_returns: dict, *, include_fixed: bool) -> WealthReturn:
    """The WealthOS XIRR for one toggle position, in R. Off, or no house held: the account figure
    itself (``mwr_xirr``), unchanged."""
    ctx = ensure_context(db, ctx)
    accounts = WealthReturn(account_returns["mwr_xirr"], ACCOUNTS, account_returns.get("mwr_unavailable_reason"))
    if not include_fixed or accounts.xirr_pct is None:
        return accounts
    held = _fixed_assets(db, ctx)
    if not held:
        return accounts
    inputs = inputs_in_r(db, load_investment_return_inputs(db, require_monthly_values=False), ctx).inputs
    for asset in held:
        inputs, reason = _add(db, ctx, asset, inputs)
        if reason:
            return WealthReturn(None, WITH_FIXED, reason)
    result = xirr_from_inputs(inputs)
    if result["annualized"] is None:
        return WealthReturn(None, WITH_FIXED, result["solver_status"])
    return WealthReturn(round(result["annualized"] * 100, 2), WITH_FIXED)
