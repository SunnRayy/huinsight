"""XIRR headline drill-down domain service (P2)."""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from src.services.asset_xirr import build_asset_xirr
from src.services.drilldown._common import (
    RECONCILIATION_TOLERANCE,
    build_yearly_investment_periods,
    validate_period,
    validate_surface,
)
from src.services.fixed_asset_returns import INSURANCE_PREFIX, WITH_FIXED, wealth_return
from src.services.investment_returns import build_investment_returns
from src.services.money.holdings_value import RTotal, RValue, round2, sort_key, with_reason
from src.services.money.reporting import ensure_context
from src.services.pnl import Scope, compute_portfolio_pnl
from src.services.pnl.in_r import PnlInR
from src.services.rebalanceable_filter import fetch_non_rebalanceable_asset_ids
from src.services.returns_in_r import CURRENCY_PAIRS, flow_in_r
from src.services.returns_latest import build_latest_point
from src.services.taxonomy_display import get_class_name_cn_map

logger = logging.getLogger(__name__)

_INCLUDED_ACCOUNTS = ["Schwab", "IBKR", "TTFund", "RSU", "Paper Gold"]
_BASE_EXCLUDED_GROUPS = [
    "Household Cash",
    "Bank Wealth",
    "Fixed Income",
    "Pension",
    "Insurance",
]


def _to_date(value: Any) -> date:
    if isinstance(value, date):
        return value.date() if hasattr(value, "date") else value
    return date.fromisoformat(str(value)[:10])


def _pct_from_decimal(val: Optional[float]) -> Optional[float]:
    return None if val is None else round(val * 100.0, 2)


def _format_scope_reconciliation(scope_rec: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not scope_rec:
        return None
    outside_rows = scope_rec.get("outside") or []
    outside_total = RTotal()
    for row in outside_rows:
        outside_total.add(RValue(row.get("value"), row.get("value_reason")))

    formatted: Dict[str, Any] = {
        "investment_accounts": scope_rec.get("investment_accounts"),
        "net_worth": scope_rec.get("net_worth"),
        "outside_total": round2(outside_total.value),
        "outside": outside_rows,
        "excluded_from_net_worth": scope_rec.get("excluded_from_net_worth"),
    }
    for key in ("investment_accounts", "net_worth", "excluded_from_net_worth"):
        rk = f"{key}_reason"
        if rk in scope_rec:
            formatted[rk] = scope_rec[rk]
    with_reason(formatted, "outside_total", outside_total)
    return formatted


def _load_external_flows(
    db: Any,
    ctx: Any,
    start_date: Optional[str],
    end_date: Optional[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], int]:
    """Query investment_external_flows in [start_date, end_date] and convert via flow_in_r."""
    if not start_date or not end_date:
        return [], [], 0
    tables = {
        r[0]
        for r in db.execute("SELECT table_name FROM information_schema.tables").fetchall()
    }
    if "investment_external_flows" not in tables:
        return [], [], 0

    start_d = _to_date(start_date)
    end_d = _to_date(end_date)
    rows = db.execute(
        "SELECT event_date, source, kind, amount_cny, original_amount, original_currency, evidence_status "
        "FROM investment_external_flows "
        "WHERE event_date > ? AND event_date <= ? ORDER BY event_date, flow_id",
        [start_d, end_d],
    ).fetchall()
    if not rows:
        return [], [], 0

    if ctx.currency != "CNY":
        codes = {str(r[5] or "").strip().upper() for r in rows}
        for pair in {"USDCNY", *(CURRENCY_PAIRS[c] for c in codes & set(CURRENCY_PAIRS))}:
            ctx.preload_rates(pair, start_d, min(end_d, ctx.today))

    by_src: Dict[str, Dict[str, Any]] = {}
    flow_items: List[Dict[str, Any]] = []

    for ev_day, source, kind, raw_amt, orig_amt, orig_cur, ev_status in rows:
        day = _to_date(ev_day)
        raw_float = float(raw_amt) if raw_amt is not None else 0.0
        if ctx.currency == "CNY":
            amt_rv = RValue(raw_float)
        else:
            amt_rv = flow_in_r(ctx, min(day, ctx.today), raw_amt, orig_amt, orig_cur)

        src_key = str(source or "Other")
        bucket = by_src.setdefault(src_key, {
            "inflows": RTotal(),
            "outflows": RTotal(),
            "net_flow": RTotal(),
            "count": 0,
        })
        bucket["count"] += 1
        bucket["net_flow"].add(amt_rv)
        if amt_rv.known:
            if amt_rv.value >= 0:
                bucket["inflows"].add(amt_rv)
            else:
                bucket["outflows"].add(RValue(abs(amt_rv.value)))
        else:
            if raw_float >= 0:
                bucket["inflows"].add(amt_rv)
            else:
                bucket["outflows"].add(amt_rv)

        item: Dict[str, Any] = {
            "event_date": day.isoformat(),
            "source": src_key,
            "kind": str(kind or ""),
            "amount": round2(amt_rv.value),
            "original_amount": round2(float(orig_amt)) if orig_amt is not None else None,
            "original_currency": str(orig_cur) if orig_cur else None,
            "evidence_status": str(ev_status) if ev_status else None,
        }
        with_reason(item, "amount", amt_rv)
        flow_items.append(item)

    flows_by_source = []
    for src, b in by_src.items():
        row = {
            "source": src,
            "inflows": round2(b["inflows"].value),
            "outflows": round2(b["outflows"].value),
            "net_flow": round2(b["net_flow"].value),
            "count": b["count"],
        }
        with_reason(row, "inflows", b["inflows"])
        with_reason(row, "outflows", b["outflows"])
        with_reason(row, "net_flow", b["net_flow"])
        flows_by_source.append(row)

    flows_by_source.sort(
        key=lambda item: sort_key(None if item["net_flow"] is None else abs(item["net_flow"])),
        reverse=True,
    )
    flow_items.sort(
        key=lambda item: (
            sort_key(None if item["amount"] is None else abs(item["amount"])),
            item["event_date"],
        ),
        reverse=True,
    )
    return flows_by_source, flow_items[:20], len(rows)


def _build_by_account_xirr(
    db: Any, ctx: Any, *, portfolio: Any = None
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Wrap build_asset_xirr with display names, localized classes, and R market values."""
    today_rate = ctx.today_rate("USDCNY")
    fx_val = today_rate.rate if today_rate else None
    if not fx_val:
        return None, "missing_rate"
    try:
        raw = build_asset_xirr(db, float(fx_val))
    except Exception:
        logger.exception("Asset XIRR rollup failed while building XIRR drill-down")
        return None, "computation_failed"

    raw_assets = raw.get("assets") or []
    if not raw_assets:
        return None, "no_data"

    if portfolio is None:
        portfolio = compute_portfolio_pnl(db, scope=Scope(), ctx=ctx)
    conv = PnlInR.for_request(db, ctx)
    cn_map = get_class_name_cn_map(db)
    pnl_by_id = {a.asset_id: (a, conv.market_value(a)) for a in portfolio.assets}

    acct_counts: Dict[str, int] = defaultdict(int)
    class_counts: Dict[str, int] = defaultdict(int)
    total_invested_scaled = 0.0
    covered_invested_scaled = 0.0
    assets_out: List[Dict[str, Any]] = []

    for item in raw_assets:
        aid = item["asset_id"]
        acct_counts[item["account"]] += 1
        class_counts[item["top_class"]] += 1
        scale = float(fx_val) if item.get("currency") == "USD" else 1.0
        inv_scaled = float(item.get("invested_native") or 0.0) * scale
        total_invested_scaled += inv_scaled
        if item.get("measurable"):
            covered_invested_scaled += inv_scaled

        pnl_pair = pnl_by_id.get(aid)
        display_name = (pnl_pair[0].name or aid) if pnl_pair else aid
        mv_rv = pnl_pair[1] if pnl_pair else None
        row: Dict[str, Any] = {
            "asset_id": aid,
            "name": display_name,
            "top_class": item["top_class"],
            "top_class_cn": cn_map.get(item["top_class"]),
            "xirr_pct": _pct_from_decimal(item.get("xirr")),
            "market_value": round2(mv_rv.value) if mv_rv else None,
        }
        if mv_rv is not None:
            with_reason(row, "market_value", mv_rv)
        assets_out.append(row)

    assets_out.sort(key=lambda item: sort_key(item["market_value"]), reverse=True)

    accounts = [
        {"name": name, "xirr_pct": _pct_from_decimal(info.get("xirr")),
         "covered_pct": round2(info.get("covered_pct")), "asset_count": acct_counts.get(name, 0)}
        for name, info in sorted((raw.get("by_account") or {}).items())
    ]
    classes = [
        {"name": name, "xirr_pct": _pct_from_decimal(info.get("xirr")),
         "covered_pct": round2(info.get("covered_pct")), "asset_count": class_counts.get(name, 0)}
        for name, info in sorted((raw.get("by_class") or {}).items())
    ]
    covered_pct = (
        round(covered_invested_scaled / total_invested_scaled * 100.0, 2)
        if total_invested_scaled > 0 else None
    )
    return (
        {
            "basis": "transaction_constant_fx",
            "portfolio_xirr_pct": _pct_from_decimal(raw.get("portfolio")),
            "covered_pct": covered_pct,
            "accounts": accounts,
            "classes": classes,
            "assets": assets_out,
        },
        None,
    )


def build_xirr_drilldown(
    db: Any,
    *,
    period: str = "all_time",
    include_non_rebalanceable: bool = False,
    surface: str = "returns",
    ctx: Any = None,
) -> Dict[str, Any]:
    """Build XIRR drill-down reconciling scope, yearly periods, flows, and account XIRR."""
    norm_period = validate_period(period)
    norm_surface = validate_surface(surface)
    ctx = ensure_context(db, ctx)

    returns = build_investment_returns(db, period=norm_period, ctx=ctx)
    bridge = returns.get("investment_bridge")
    series = returns.get("account_series") or []
    last_invested = series[-1]["invested"] if series else None

    latest_info = build_latest_point(
        db,
        as_of=returns.get("twr_as_of"),
        last_invested=last_invested,
        include_non_rebalanceable=include_non_rebalanceable,
        ctx=ctx,
    )
    scope_rec = _format_scope_reconciliation(latest_info.get("scope_reconciliation"))

    accounts_only_xirr = returns.get("mwr_xirr")
    headline_xirr = accounts_only_xirr
    headline_xirr_reason = returns.get("mwr_unavailable_reason")
    scope_key = "investment_accounts"
    toggle_applies = norm_surface == "wealthos" and norm_period == "all_time"
    fixed_asset_adjustment: Optional[Dict[str, Any]] = None
    shared_portfolio = None

    if toggle_applies and include_non_rebalanceable and accounts_only_xirr is not None:
        wr = wealth_return(db, ctx, returns, include_fixed=True)
        if wr.scope == WITH_FIXED:
            shared_portfolio = compute_portfolio_pnl(db, scope=Scope(), ctx=ctx)
            non_reb_ids = fetch_non_rebalanceable_asset_ids(db)
            fixed_count = sum(
                1 for a in shared_portfolio.assets
                if a.is_current and a.asset_id in non_reb_ids and a.market_value_cny > 0
                and a.quantity > 0 and not a.asset_id.startswith(INSURANCE_PREFIX)
            )
            if fixed_count > 0:
                scope_key = wr.scope
                headline_xirr = wr.xirr_pct
                headline_xirr_reason = wr.reason
                fixed_asset_adjustment = {
                    "accounts_only_xirr_pct": accounts_only_xirr,
                    "with_fixed_xirr_pct": wr.xirr_pct,
                    "fixed_assets_count": fixed_count,
                }

    period_start = bridge["period_start"] if bridge else returns.get("mwr_period_start")
    period_end = bridge["period_end"] if bridge else returns.get("mwr_as_of")

    periods, period_reason = build_yearly_investment_periods(
        db,
        norm_period,
        ctx,
        period_start=bridge["period_start"] if bridge else None,
        period_end=bridge["period_end"] if bridge else None,
    )
    flows_by_source, top_flows, flow_count = _load_external_flows(db, ctx, period_start, period_end)
    by_account_xirr, by_account_xirr_reason = _build_by_account_xirr(db, ctx, portfolio=shared_portfolio)

    bridge_gain = round2(bridge["investment_gain"]) if bridge else None
    bridge_flow = round2(bridge["net_external_flow"]) if bridge else None
    periods_gain_sum = (
        round2(sum(p["investment_gain"] for p in periods))
        if periods and all(p["investment_gain"] is not None for p in periods) else None
    )
    periods_flow_sum = (
        round2(sum(p["net_external_flow"] for p in periods))
        if periods and all(p["net_external_flow"] is not None for p in periods) else None
    )
    gain_diff = round(periods_gain_sum - bridge_gain, 2) if periods_gain_sum is not None and bridge_gain is not None else None
    flow_diff = round(periods_flow_sum - bridge_flow, 2) if periods_flow_sum is not None and bridge_flow is not None else None
    reconciled = (
        gain_diff is not None and flow_diff is not None
        and abs(gain_diff) <= RECONCILIATION_TOLERANCE and abs(flow_diff) <= RECONCILIATION_TOLERANCE
    )

    excluded_groups = list(_BASE_EXCLUDED_GROUPS)
    if scope_key != "investment_accounts_and_fixed_assets":
        excluded_groups.append("Real Estate")

    return {
        "metric": "xirr",
        "surface": norm_surface,
        "period": norm_period,
        "start_date": period_start,
        "end_date": period_end,
        "headline": {
            "xirr_pct": headline_xirr,
            "xirr_reason": headline_xirr_reason,
            "twr_pct": returns.get("twr_cumulative"),
            "accounts_only_xirr_pct": accounts_only_xirr,
            "opening_value": round2(bridge["opening_value"]) if bridge else None,
            "net_external_flow": bridge_flow,
            "investment_gain": bridge_gain,
            "closing_value": round2(bridge["closing_value"]) if bridge else None,
            "flow_count": flow_count,
        },
        "scope": {
            "key": scope_key,
            "include_non_rebalanceable": bool(include_non_rebalanceable),
            "toggle_applies": toggle_applies,
            "included_accounts": list(_INCLUDED_ACCOUNTS),
            "excluded_groups": excluded_groups,
            "scope_reconciliation": scope_rec,
        },
        "periods": periods,
        "periods_unavailable_reason": period_reason,
        "flows_by_source": flows_by_source,
        "top_flows": top_flows,
        "by_account_xirr": by_account_xirr,
        "by_account_xirr_unavailable_reason": by_account_xirr_reason,
        "fixed_asset_adjustment": fixed_asset_adjustment,
        "reconciliation": {
            "periods_gain_sum": periods_gain_sum,
            "bridge_gain": bridge_gain,
            "gain_difference": gain_diff,
            "periods_flow_sum": periods_flow_sum,
            "bridge_flow": bridge_flow,
            "flow_difference": flow_diff,
            "reconciled": reconciled,
        },
    }
