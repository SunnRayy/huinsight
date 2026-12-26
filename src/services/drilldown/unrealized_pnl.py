"""Unrealized P&L headline drill-down domain service (P2)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.services.currency import is_cash_equivalent_asset
from src.services.drilldown._common import (
    add_reasons,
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
from src.services.pnl.in_r import PnlInR, or_zero, ratio_pct, summary_totals_in_r
from src.services.pnl.models import Treatment
from src.services.taxonomy_display import get_class_name_cn_map

_FLAT_EPS = 0.005


def _pct_if_positive(numerator: Optional[float], denominator: Optional[float]) -> Optional[float]:
    if numerator is None or denominator is None or abs(denominator) <= 1e-9:
        return None
    return round(numerator / denominator * 100.0, 2)


def _new_bucket_acc() -> Dict[str, Any]:
    return {
        "unrealized": RTotal(),
        "cost_basis": RTotal(),
        "market_value": RTotal(),
        "assets": [],
    }


def _finalize_bucket(acc: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "count": len(acc["assets"]),
        "total_unrealized": round2(acc["unrealized"].value),
        "cost_basis": round2(acc["cost_basis"].value),
        "market_value": round2(acc["market_value"].value),
        "assets": acc["assets"],
    }
    return add_reasons(
        out,
        total_unrealized=acc["unrealized"],
        cost_basis=acc["cost_basis"],
        market_value=acc["market_value"],
    )


def build_unrealized_pnl_drilldown(
    db: Any,
    *,
    period: str = "all_time",
    include_non_rebalanceable: bool = False,
    ctx: Any = None,
) -> Dict[str, Any]:
    """Build Unrealized P&L drill-down matching /performance/summary to the penny."""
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

    losses_acc = _new_bucket_acc()
    gains_acc = _new_bucket_acc()
    flat_acc = _new_bucket_acc()
    unknown_acc = _new_bucket_acc()
    non_cash_cost = RTotal()
    measurable_total = RTotal()

    by_class_acc: Dict[str, Dict[str, Any]] = {}
    by_vintage_acc: Dict[str, Dict[str, Any]] = {}
    uncosted_out: List[Dict[str, Any]] = []
    excluded_out: List[Dict[str, Any]] = []

    for a in portfolio.assets:
        if not a.is_current:
            continue
        r = conv.asset(a)
        display_name = a.name or a.asset_id
        top_cn = cn_map.get(a.top_class)

        if is_excluded_value(a, excluded_ids, exclude_non_balanceable):
            ex_row = {
                "asset_id": a.asset_id,
                "name": display_name,
                "top_class": a.top_class,
                "top_class_cn": top_cn,
                "market_value": round2(r.market_value.value),
                "realized": round2(r.realized.value),
                "reason": "non_rebalanceable",
            }
            with_reason(ex_row, "market_value", r.market_value)
            excluded_out.append(ex_row)
            continue

        if not conv.has_known_cost(a):     # the served currency's view, as summary_totals_in_r asks
            uc_row = {
                "asset_id": a.asset_id,
                "name": display_name,
                "top_class": a.top_class,
                "top_class_cn": top_cn,
                "market_value": round2(r.market_value.value),
                "realized": round2(r.realized.value),
                "reason": uncosted_reason_code(a),
            }
            with_reason(uc_row, "market_value", r.market_value)
            uncosted_out.append(uc_row)
            continue

        u_rv: RValue = or_zero(r.unrealized)
        measurable_total.add(r.market_value)

        is_cash = (
            a.treatment == Treatment.cash
            or is_cash_equivalent_asset(a.top_class, a.sub_class)
        )
        if not is_cash:
            non_cash_cost.add(r.cost_basis)

        row = {
            "asset_id": a.asset_id,
            "name": display_name,
            "top_class": a.top_class,
            "top_class_cn": top_cn,
            "sub_class": a.sub_class,
            "treatment": a.treatment.value,
            "cost_basis": round2(r.cost_basis.value),
            "market_value": round2(r.market_value.value),
            "unrealized": round2(u_rv.value),
            "unrealized_pct": _pct_if_positive(u_rv.value, r.cost_basis.value),
            "native_currency": a.currency or None,
            "unrealized_native": round2(a.unrealized_native),
            "first_acquired": a.first_acquired.isoformat() if a.first_acquired else None,
        }
        with_reason(row, "unrealized", u_rv)
        with_reason(row, "cost_basis", r.cost_basis)
        with_reason(row, "market_value", r.market_value)

        if not u_rv.known or u_rv.value is None:
            bucket = unknown_acc
            is_loss, is_gain = False, False
        elif u_rv.value < -_FLAT_EPS:
            bucket = losses_acc
            is_loss, is_gain = True, False
        elif u_rv.value > _FLAT_EPS:
            bucket = gains_acc
            is_loss, is_gain = False, True
        else:
            bucket = flat_acc
            is_loss, is_gain = False, False

        bucket["unrealized"].add(u_rv)
        bucket["cost_basis"].add(r.cost_basis)
        bucket["market_value"].add(r.market_value)
        bucket["assets"].append(row)

        cls_entry = by_class_acc.setdefault(a.top_class, {
            "top_class": a.top_class,
            "top_class_cn": top_cn,
            "cost_basis": RTotal(),
            "market_value": RTotal(),
            "unrealized": RTotal(),
            "loss_count": 0,
            "gain_count": 0,
        })
        cls_entry["cost_basis"].add(r.cost_basis)
        cls_entry["market_value"].add(r.market_value)
        cls_entry["unrealized"].add(u_rv)
        if is_loss:
            cls_entry["loss_count"] += 1
        elif is_gain:
            cls_entry["gain_count"] += 1

        vintage_key = str(a.first_acquired.year) if a.first_acquired else "unknown"
        v_entry = by_vintage_acc.setdefault(vintage_key, {
            "year": vintage_key,
            "count": 0,
            "cost_basis": RTotal(),
            "market_value": RTotal(),
            "unrealized": RTotal(),
        })
        v_entry["count"] += 1
        v_entry["cost_basis"].add(r.cost_basis)
        v_entry["market_value"].add(r.market_value)
        v_entry["unrealized"].add(u_rv)

    losses_acc["assets"].sort(key=lambda item: float("inf") if item["unrealized"] is None else item["unrealized"])
    gains_acc["assets"].sort(key=lambda item: sort_key(item["unrealized"]), reverse=True)
    flat_acc["assets"].sort(key=lambda item: sort_key(item["market_value"]), reverse=True)
    unknown_acc["assets"].sort(key=lambda item: sort_key(item["market_value"]), reverse=True)
    uncosted_out.sort(key=lambda item: sort_key(item["market_value"]), reverse=True)
    excluded_out.sort(key=lambda item: sort_key(item["market_value"]), reverse=True)

    by_class = [
        add_reasons(
            {
                "top_class": entry["top_class"],
                "top_class_cn": entry["top_class_cn"],
                "cost_basis": round2(entry["cost_basis"].value),
                "market_value": round2(entry["market_value"].value),
                "unrealized": round2(entry["unrealized"].value),
                "unrealized_pct": _pct_if_positive(entry["unrealized"].value, entry["cost_basis"].value),
                "loss_count": entry["loss_count"],
                "gain_count": entry["gain_count"],
            },
            cost_basis=entry["cost_basis"],
            market_value=entry["market_value"],
            unrealized=entry["unrealized"],
        )
        for entry in by_class_acc.values()
    ]
    by_class.sort(
        key=lambda item: sort_key(None if item["unrealized"] is None else abs(item["unrealized"])),
        reverse=True,
    )

    by_vintage = [
        add_reasons(
            {
                "year": entry["year"],
                "count": entry["count"],
                "cost_basis": round2(entry["cost_basis"].value),
                "market_value": round2(entry["market_value"].value),
                "unrealized": round2(entry["unrealized"].value),
                "unrealized_pct": _pct_if_positive(entry["unrealized"].value, entry["cost_basis"].value),
            },
            cost_basis=entry["cost_basis"],
            market_value=entry["market_value"],
            unrealized=entry["unrealized"],
        )
        for entry in by_vintage_acc.values()
    ]
    by_vintage.sort(key=lambda item: (item["year"] == "unknown", item["year"]))

    buckets_out = {
        "losses": _finalize_bucket(losses_acc),
        "gains": _finalize_bucket(gains_acc),
        "flat_cash": _finalize_bucket(flat_acc),
        "unknown": _finalize_bucket(unknown_acc),
    }
    displayed_buckets_sum = sum_optional_rows(
        acc["unrealized"].value for acc in (losses_acc, gains_acc, flat_acc, unknown_acc)
    )

    headline_u = totals["total_unrealized"]
    headline_cost = totals["total_cost_basis"]
    headline_u_pct = round2(ratio_pct(headline_u, headline_cost))
    non_cash_u_pct = _pct_if_positive(headline_u, non_cash_cost.value)

    included_groups = ["active_costed", "cash_flat"]
    excluded_groups = ["closed_realized", "uncosted_balance_only", "fx_translation"]
    if exclude_non_balanceable:
        excluded_groups.insert(0, "non_rebalanceable")
    else:
        included_groups.append("non_rebalanceable")

    headline_out: Dict[str, Any] = {
        "unrealized_pl": round2(headline_u),
        "unrealized_pl_reason": total_reasons.get("total_unrealized_pl_reason"),
        "unrealized_pct": headline_u_pct,
        "non_cash_unrealized_pct": non_cash_u_pct,
        "cost_basis": round2(headline_cost),
        "cost_basis_reason": total_reasons.get("total_cost_basis_reason"),
        "non_cash_cost_basis": round2(non_cash_cost.value),
        "non_cash_cost_basis_reason": non_cash_cost.reason,
        "measurable_value": round2(totals["measurable_value"]),
        "measurable_value_reason": measurable_total.reason,
        "net_worth": round2(totals["net_worth"]),
        "net_worth_reason": total_reasons.get("net_worth_reason"),
    }

    return {
        "metric": "unrealized_pnl",
        "period": norm_period,
        "snapshot_date": portfolio.snapshot_date,
        "headline": headline_out,
        "scope": {
            "key": "full_portfolio" if include_non_rebalanceable else "rebalanceable_portfolio",
            "include_non_rebalanceable": bool(include_non_rebalanceable),
            "included_groups": included_groups,
            "excluded_groups": excluded_groups,
            "fx_basis": "constant_fx_price_only",
            "denominator_includes_cash": True,
        },
        "buckets": buckets_out,
        "uncosted_assets": uncosted_out,
        "excluded_assets": excluded_out,
        "by_class": by_class,
        "by_vintage": by_vintage,
        "reconciliation": reconciliation_block(
            displayed_buckets_sum,
            headline_u,
            parts_key="gains_plus_losses",
        ),
    }
