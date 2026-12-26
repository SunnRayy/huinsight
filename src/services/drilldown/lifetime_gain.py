"""Lifetime Gain headline drill-down domain service (P2)."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from src.services.currency import is_cash_equivalent_asset
from src.services.drilldown._common import (
    add_reasons,
    build_yearly_investment_periods,
    get_excluded_ids,
    period_start_date,
    reconciliation_block,
    sum_optional_rows,
    uncosted_reason_code,
    validate_period,
)
from src.services.money.holdings_value import RTotal, RValue, round2, sort_key, with_reason
from src.services.money.reporting import ensure_context
from src.services.pnl import Scope, compute_portfolio_pnl
from src.services.pnl.aggregate import is_excluded_value
from src.services.pnl.bridge import build_lifetime_bridge
from src.services.pnl.in_r import PnlInR, or_zero, r_add, summary_totals_in_r
from src.services.pnl.models import Treatment
from src.services.taxonomy_display import get_class_name_cn_map

logger = logging.getLogger(__name__)


def _safe_bridge(
    db: Any, include_non_rebalanceable: bool, ctx: Any
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Return ``(bridge_dict, unavailable_reason)`` for the all-time lifetime bridge."""
    try:
        bridge = build_lifetime_bridge(
            db,
            include_non_rebalanceable=include_non_rebalanceable,
            ctx=ctx,
        )
    except Exception:
        logger.exception("Lifetime bridge failed while building lifetime gain drill-down")
        return None, "computation_failed"
    if not isinstance(bridge, dict) or not bridge.get("available"):
        reason = bridge.get("reason") if isinstance(bridge, dict) else None
        return None, str(reason or "bridge_unavailable")
    return (
        {
            "period_start": bridge.get("period_start"),
            "as_of": bridge.get("as_of"),
            "last_month_end": bridge.get("last_month_end"),
            "today": bridge.get("today"),
            "returns_investment_gain": round2(bridge.get("returns_gain")),
            "overview_lifetime_pl": round2(bridge.get("overview_lifetime")),
            "lines": [
                {
                    "key": line.get("key"),
                    "label": line.get("label"),
                    "amount": round2(line.get("amount")),
                }
                for line in bridge.get("lines") or []
            ],
        },
        None,
    )


def _share_pct(value: Optional[float], total: Optional[float]) -> Optional[float]:
    if value is None or total is None or abs(total) <= 0.01:
        return None
    return round(value / total * 100.0, 2)


def build_lifetime_gain_drilldown(
    db: Any,
    *,
    period: str = "all_time",
    include_non_rebalanceable: bool = False,
    ctx: Any = None,
) -> Dict[str, Any]:
    """Build Lifetime Gain drill-down matching /performance/summary to the penny."""
    norm_period = validate_period(period)
    ctx = ensure_context(db, ctx)
    start_date = period_start_date(norm_period, today=ctx.today)
    exclude_non_balanceable = not include_non_rebalanceable
    excluded_ids = get_excluded_ids(db, include_non_rebalanceable)

    portfolio = compute_portfolio_pnl(
        db,
        scope=Scope(start_date=start_date, with_transaction_provenance=True),
        ctx=ctx,
    )
    conv = PnlInR.for_request(db, ctx)
    totals = summary_totals_in_r(
        portfolio.assets,
        conv,
        excluded_ids=excluded_ids,
        apply_name_filter=exclude_non_balanceable,
    )
    cn_map = get_class_name_cn_map(db)
    total_reasons = totals.get("reasons") or {}
    headline_lifetime = totals["total_lifetime"]

    # Status accumulators (using RTotal so unknown propagates without coercing to 0)
    ac_u, ac_r, ac_l = RTotal(), RTotal(), RTotal()
    cl_r, cl_l = RTotal(), RTotal()
    cf_mv, cf_r = RTotal(), RTotal()
    uc_mv, uc_r = RTotal(), RTotal()
    ex_mv, ex_r = RTotal(), RTotal()
    ac_cnt = cl_cnt = cf_cnt = uc_cnt = ex_cnt = 0

    displayed_unrounded: List[Optional[float]] = []
    assets_out: List[Dict[str, Any]] = []
    uncosted_out: List[Dict[str, Any]] = []
    excluded_out: List[Dict[str, Any]] = []

    for a in portfolio.assets:
        r = conv.asset(a)
        display_name = a.name or a.asset_id
        top_cn = cn_map.get(a.top_class)

        if a.is_current:
            if is_excluded_value(a, excluded_ids, exclude_non_balanceable):
                ex_cnt += 1
                ex_mv.add(r.market_value)
                ex_r.add(r.realized)
                # Mirror summary_totals_in_r asymmetric realized rule:
                # assets excluded only by class-name filter still contribute realized.
                if a.asset_id not in excluded_ids:
                    displayed_unrounded.append(r.realized.value)
                excluded_row = {
                    "asset_id": a.asset_id,
                    "name": display_name,
                    "top_class": a.top_class,
                    "top_class_cn": top_cn,
                    "market_value": round2(r.market_value.value),
                    "realized": round2(r.realized.value),
                    "reason": "non_rebalanceable",
                }
                with_reason(excluded_row, "market_value", r.market_value)
                with_reason(excluded_row, "realized", r.realized)
                excluded_out.append(excluded_row)
                continue

            if not conv.has_measured_return(a):     # the served currency's view, as summary_totals_in_r asks
                uc_cnt += 1
                uc_mv.add(r.market_value)
                uc_r.add(r.realized)
                displayed_unrounded.append(r.realized.value)
                uncosted_row = {
                    "asset_id": a.asset_id,
                    "name": display_name,
                    "top_class": a.top_class,
                    "top_class_cn": top_cn,
                    "market_value": round2(r.market_value.value),
                    "realized": round2(r.realized.value),
                    "reason": uncosted_reason_code(a),
                }
                with_reason(uncosted_row, "market_value", r.market_value)
                with_reason(uncosted_row, "realized", r.realized)
                uncosted_out.append(uncosted_row)
                continue

            u_val = or_zero(r.unrealized)
            life_val = r_add(u_val, r.realized)
            displayed_unrounded.append(life_val.value)

            is_cash = (
                a.treatment == Treatment.cash
                or is_cash_equivalent_asset(a.top_class, a.sub_class)
            )
            if is_cash:
                cf_cnt += 1
                cf_mv.add(r.market_value)
                cf_r.add(r.realized)
            else:
                ac_cnt += 1
                ac_u.add(u_val)
                ac_r.add(r.realized)
                ac_l.add(life_val)

            asset_row: Dict[str, Any] = {
                "asset_id": a.asset_id,
                "name": display_name,
                "top_class": a.top_class,
                "top_class_cn": top_cn,
                "sub_class": a.sub_class,
                "status": "ACTIVE",
                "treatment": a.treatment.value,
                "market_value": round2(r.market_value.value),
                "cost_basis": round2(r.cost_basis.value),
                "unrealized": round2(u_val.value),
                "realized": round2(r.realized.value),
                "lifetime": round2(life_val.value),
                "native_currency": a.currency or None,
                "realized_currency": ("CNY" if "realized" in a.manual_applied else (a.realized_currency or a.currency or None)),
                "unrealized_native": round2(a.unrealized_native),
                "realized_native": round2(a.realized_native),
                "share_of_lifetime_pct": _share_pct(life_val.value, headline_lifetime),
                "first_acquired": a.first_acquired.isoformat() if a.first_acquired else None,
                "has_manual_data": bool(a.has_manual_data),
            }
            add_reasons(
                asset_row,
                market_value=r.market_value,
                cost_basis=r.cost_basis,
                unrealized=u_val,
                realized=r.realized,
                lifetime=life_val,
            )
            assets_out.append(asset_row)
        else:
            if a.asset_id in excluded_ids:
                ex_cnt += 1
                ex_mv.add(RValue(0.0))
                ex_r.add(r.realized)
                closed_ex_row: Dict[str, Any] = {
                    "asset_id": a.asset_id,
                    "name": display_name,
                    "top_class": a.top_class,
                    "top_class_cn": top_cn,
                    "market_value": 0.0,
                    "realized": round2(r.realized.value),
                    "reason": "non_rebalanceable",
                }
                with_reason(closed_ex_row, "realized", r.realized)
                excluded_out.append(closed_ex_row)
                continue

            cl_cnt += 1
            cl_r.add(r.realized)
            cl_l.add(r.realized)
            displayed_unrounded.append(r.realized.value)

            closed_row: Dict[str, Any] = {
                "asset_id": a.asset_id,
                "name": display_name,
                "top_class": a.top_class,
                "top_class_cn": top_cn,
                "sub_class": a.sub_class,
                "status": "CLOSED",
                "treatment": a.treatment.value,
                "market_value": 0.0,
                "cost_basis": 0.0,
                "unrealized": 0.0,
                "realized": round2(r.realized.value),
                "lifetime": round2(r.realized.value),
                "native_currency": a.currency or a.realized_currency or None,
                "realized_currency": ("CNY" if "realized" in a.manual_applied else (a.realized_currency or a.currency or None)),
                "unrealized_native": None,
                "realized_native": round2(a.realized_native),
                "share_of_lifetime_pct": _share_pct(r.realized.value, headline_lifetime),
                "first_acquired": a.first_acquired.isoformat() if a.first_acquired else None,
                "has_manual_data": bool(a.has_manual_data),
            }
            add_reasons(closed_row, realized=r.realized, lifetime=r.realized)
            assets_out.append(closed_row)

    assets_out.sort(
        key=lambda item: sort_key(None if item["lifetime"] is None else abs(item["lifetime"])),
        reverse=True,
    )
    uncosted_out.sort(key=lambda item: sort_key(item["market_value"]), reverse=True)
    excluded_out.sort(key=lambda item: sort_key(item["market_value"]), reverse=True)

    full_years, period_reason = build_yearly_investment_periods(db, norm_period, ctx)
    years_compact = [
        {
            "year": y["year"],
            "start_date": y["start_date"],
            "end_date": y["end_date"],
            "opening_value": y["opening_value"],
            "net_external_flow": y["net_external_flow"],
            "investment_gain": y["investment_gain"],
            "closing_value": y["closing_value"],
            "month_count": y["month_count"],
        }
        for y in full_years
    ]
    bridge, bridge_reason = (
        _safe_bridge(db, include_non_rebalanceable, ctx)
        if norm_period == "all_time"
        else (None, None)
    )

    displayed_sum = sum_optional_rows(displayed_unrounded)

    included_groups = ["active_costed", "closed_realized", "cash_flat"]
    excluded_groups = ["uncosted_balance_only", "fx_translation"]
    if exclude_non_balanceable:
        excluded_groups.insert(0, "non_rebalanceable")
    else:
        included_groups.append("non_rebalanceable")

    return {
        "metric": "lifetime_gain",
        "period": norm_period,
        "start_date": start_date,
        "snapshot_date": portfolio.snapshot_date,
        "headline": {
            "lifetime_pl": round2(headline_lifetime),
            "lifetime_pl_reason": total_reasons.get("total_lifetime_pl_reason"),
            "unrealized_pl": round2(totals["total_unrealized"]),
            "unrealized_pl_reason": total_reasons.get("total_unrealized_pl_reason"),
            "realized_pl": round2(totals["total_realized"]),
            "realized_pl_reason": total_reasons.get("total_realized_pl_reason"),
            "cost_basis": round2(totals["total_cost_basis"]),
            "cost_basis_reason": total_reasons.get("total_cost_basis_reason"),
            "net_worth": round2(totals["net_worth"]),
            "net_worth_reason": total_reasons.get("net_worth_reason"),
        },
        "scope": {
            "key": "full_portfolio" if include_non_rebalanceable else "rebalanceable_portfolio",
            "include_non_rebalanceable": bool(include_non_rebalanceable),
            "included_groups": included_groups,
            "excluded_groups": excluded_groups,
            "fx_basis": "constant_fx_price_only",
            "period_note": (
                "all_time_cumulative"
                if norm_period == "all_time"
                else "period_realized_plus_open_unrealized"
            ),
        },
        "by_status": {
            "active_costed": add_reasons(
                {"count": ac_cnt, "unrealized": round2(ac_u.value), "realized": round2(ac_r.value), "lifetime": round2(ac_l.value)},
                unrealized=ac_u, realized=ac_r, lifetime=ac_l,
            ),
            "closed": add_reasons(
                {"count": cl_cnt, "realized": round2(cl_r.value), "lifetime": round2(cl_l.value)},
                realized=cl_r, lifetime=cl_l,
            ),
            "cash_flat": add_reasons(
                {"count": cf_cnt, "market_value": round2(cf_mv.value), "realized": round2(cf_r.value)},
                market_value=cf_mv, realized=cf_r,
            ),
            "uncosted": add_reasons(
                {"count": uc_cnt, "market_value": round2(uc_mv.value), "realized": round2(uc_r.value)},
                market_value=uc_mv, realized=uc_r,
            ),
            "excluded_by_toggle": add_reasons(
                {"count": ex_cnt, "market_value": round2(ex_mv.value), "realized": round2(ex_r.value)},
                market_value=ex_mv, realized=ex_r,
            ),
        },
        "assets": assets_out,
        "uncosted_assets": uncosted_out,
        "excluded_assets": excluded_out,
        "periods": {
            "basis": "investment_accounts_monthly",
            "years": years_compact,
            "unavailable_reason": period_reason,
            "bridge_to_headline": bridge,
            "bridge_unavailable_reason": bridge_reason,
        },
        "reconciliation": reconciliation_block(
            displayed_sum,
            headline_lifetime,
            parts_key="assets_sum",
        ),
    }
