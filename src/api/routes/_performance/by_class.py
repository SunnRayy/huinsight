"""P&L by top-level class and sub-class endpoint."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._performance import facade
from src.api.routes._performance.helpers import PERIOD_ALL_TIME
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext

router = APIRouter()


@router.get("/performance/by-class")
async def get_performance_by_class(
    period: str = Query(default=PERIOD_ALL_TIME),
    exclude_non_balanceable: bool = Query(default=False),
    include_non_rebalanceable: Optional[bool] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get P&L aggregated by top-level class and sub-class, including Realized P&L (in R).

    Thin formatter over the single P&L engine (``compute_portfolio_pnl``): the
    engine owns the snapshot query, the cash/traded/balance-only treatment, the
    cost basis, the co-authority-safe realized-P&L map AND the closed / sold-only
    asset union (with each closed asset's class resolved via the transaction-
    ledger provenance join). This endpoint only aggregates the per-asset records
    into top/sub classes, applies the non-balanceable display filter, recomputes
    filtered weights and names the response fields. Byte-identical to the
    pre-engine V7.8.3 loop (parity-gated by
    tests/api/test_by_class_engine_parity.py).
    """
    f = facade()
    if isinstance(include_non_rebalanceable, bool):
        exclude_non_balanceable = not include_non_rebalanceable
    try:
        start_date = f.period_start_date(period)
        # with_transaction_provenance=True so closed/sold-only assets carry their
        # resolved top/sub class (realized P&L must land in the right class).
        portfolio = f.compute_portfolio_pnl(
            db,
            scope=f.Scope(start_date=start_date, with_transaction_provenance=True),
            ctx=ctx,
        )
        today_fx = portfolio.today_fx

        # Aggregation Structures (money in R, pnl/in_r.py; a sum with an unknown part is None)
        top_agg = {} # name -> {mv, cost, unrealized, realized, count}
        sub_agg = {} # (top, sub) -> {mv, cost, unrealized, realized, count}

        total_mv = f.RTotal()

        def _bucket(agg, key):
            if key not in agg:
                agg[key] = {"mv": 0.0, "cost": 0.0, "unrealized": 0.0, "realized": 0.0, "count": 0,
                            "uncosted_mv": 0.0, "uncosted": [], "invested": 0.0, "fx": [], "reasons": {}}
            return agg[key]

        measures, natives = f.invested_measures(db, today_fx) if start_date is None else ({}, {})
        conv = f.PnlInR.for_request(db, ctx, invested_native=natives)
        effects = f.asset_effects(db, all_time=start_date is None, ctx=conv.ctx)  # fx-effect.md A6

        def _add_fx(a):
            effect = effects.effect(a.asset_id, a.currency)
            _bucket(top_agg, a.top_class)["fx"].append(effect)
            _bucket(sub_agg, (a.top_class, a.sub_class))["fx"].append(effect)

        def _add_invested(aid, *buckets):
            invested = conv.invested(aid, measures.get(aid, (None, None))[0])
            for bucket in buckets:
                f.add_into(bucket, "invested", f.RValue(invested.value or 0.0, invested.reason))

        for a in portfolio.assets:
            top = a.top_class
            sub = a.sub_class
            realized = conv.realized(a, a.realized_cny)
            _add_fx(a)

            if not a.is_current:
                # Closed / sold-only asset: contributes realized P&L only (no
                # market value, no cost, no unrealized, and NOT counted as an
                # active holding) — booked into its resolved class.
                f.add_into(_bucket(top_agg, top), "realized", realized)
                f.add_into(_bucket(sub_agg, (top, sub)), "realized", realized)
                _add_invested(a.asset_id, _bucket(top_agg, top), _bucket(sub_agg, (top, sub)))
                continue

            mv = conv.market_value(a)

            # Unknown-cost assets: their market value belongs to the class
            # value/weight, but they contribute NO cost and NO unrealized P&L —
            # otherwise the missing cost books the whole balance as class profit
            # (the Fixed-Income phantom). Keyed on has_known_cost, not the
            # treatment enum (see AssetPnL), so a #7 manual-realized-only override
            # cannot re-open that phantom here.
            # A flow-tracked asset in a period lands here too: its gain is all in ``realized`` above.
            has_cost = conv.has_known_cost(a)
            if not has_cost:
                cost = unrealized = f.RValue(0.0)
            else:
                # Cost basis (cash == value; traded == FIFO) straight from the engine.
                cost = conv.cost(a, a.cost_basis_cny)
                # Price-based unrealized (the by-class/gains convention — NOT the
                # summary's value-based method), recomputed from the raw inputs.
                unrealized = conv.price(a, *f.calculate_unrealized_pl_values(
                    market_value=a.market_value_cny,
                    quantity=a.quantity,
                    cost_price_unit=float(a.cost_price_unit or 0.0),
                    market_price_unit=a.market_price_unit,
                    currency=a.currency,
                    top_class=top,
                    sub_class=sub,
                    today_fx=today_fx,
                ))
                if "cost" in a.manual_applied:
                    # An entered cost has no unit cost: the engine's value − cost, not value − 0 (B17).
                    unrealized = conv.asset(a).unrealized

            top_bucket = _bucket(top_agg, top)
            sub_bucket = _bucket(sub_agg, (top, sub))
            if not has_cost and (mv.value is None or abs(mv.value) >= 1):
                # Audit 2026-11-08 issue 2: keep the value of no-cost positions
                # separate so a row's value and cost cover the same positions.
                flow_why = conv.asset(a).cost_basis.reason if a.flow_tracked is not None else a.flow_reason
                for bucket in (top_bucket, sub_bucket):
                    f.add_into(bucket, "uncosted_mv", mv)
                    bucket["uncosted"].append({
                        "asset_id": a.asset_id, "name": a.name, "market_value": mv.value,
                        "reason": (a.cost_unavailable_reason or flow_why
                                   or ("flow_tracked_period" if a.flow_tracked_period else "no_cost_basis")),
                        **f.reasons(market_value=mv),
                    })
            if has_cost:
                _add_invested(a.asset_id, top_bucket, sub_bucket)
            for bucket in (top_bucket, sub_bucket):
                for key, part in (("mv", mv), ("cost", cost), ("unrealized", unrealized),
                                  ("realized", realized)):
                    f.add_into(bucket, key, part)
                bucket["count"] += 1

            total_mv.add(mv)

        # Format Output
        # Additive _cn companions (Program BIL / WS-9) — top/sub class names here
        # are taxonomy_classes.name values (or 'Unclassified', which has no cn).
        name_cn_map = f.get_class_name_cn_map(db)
        total_mv_value = total_mv.value

        def _class_row(data, **names):
            cost, unrealized, realized = data["cost"], data["unrealized"], data["realized"]
            lifetime = f.r_add(f.RValue(unrealized), f.RValue(realized)).value
            why = data["reasons"]
            return {
                **names,
                "market_value": data["mv"],
                "cost_basis": cost,
                "unrealized_pl": unrealized,
                "realized_pl": realized,
                "lifetime_pl": lifetime,
                "return_pct": f.round2(f.ratio_pct(lifetime, cost)),
                "weight_pct": f.round_to(f.ratio_pct(data["mv"], total_mv_value), 1),
                "asset_count": data["count"],
                # Value with a known cost (pairs with cost_basis) and the rest.
                "costed_market_value": f.r_sub(f.RValue(data["mv"]), f.RValue(data["uncosted_mv"])).value,
                "uncosted_market_value": data["uncosted_mv"],
                "uncosted_count": len(data["uncosted"]),
                "uncosted_assets": sorted(data["uncosted"], key=lambda u: -f.sort_key(u["market_value"])),
                # Audit 2026-11-08 issue 5 (return_pct above is the retired legacy figure).
                "unrealized_pct": f.pct(unrealized, cost),
                "invested": data["invested"] or None,
                "lifetime_return_pct": f.pct(lifetime, data["invested"]),
                **f.class_fields(data["fx"], lifetime),  # fx-effect.md A6
                **{f"{out}_reason": why[key] for key, out in (
                    ("mv", "market_value"), ("cost", "cost_basis"), ("unrealized", "unrealized_pl"),
                    ("realized", "realized_pl"), ("invested", "invested")) if key in why},
            }

        top_classes = [_class_row(data, class_name=top, class_name_cn=name_cn_map.get(top))
                       for top, data in top_agg.items()]

        # Filter out empty Unclassified entries (zero assets, zero value)
        top_classes = [c for c in top_classes if not (c["class_name"] == "Unclassified" and c["asset_count"] == 0)]

        # Sort by Market Value DESC
        top_classes.sort(key=lambda x: f.sort_key(x["market_value"]), reverse=True)

        sub_classes = [
            _class_row(data, top_class=top, sub_class=sub, top_class_cn=name_cn_map.get(top),
                       sub_class_cn=name_cn_map.get(sub))
            for (top, sub), data in sub_agg.items()
        ]

        sub_classes.sort(key=lambda x: f.sort_key(x["market_value"]), reverse=True)

        if exclude_non_balanceable:
            top_classes = [
                item for item in top_classes
                if not f.is_non_balanceable_class(item["class_name"])
            ]
            kept_top_classes = {item["class_name"] for item in top_classes}
            sub_classes = [
                item for item in sub_classes
                if item["top_class"] in kept_top_classes
                and not f.is_non_balanceable_class(item["top_class"])
            ]

            filtered_total_mv = f.sum_known(item["market_value"] for item in top_classes)
            for item in top_classes + sub_classes:
                item["weight_pct"] = f.round_to(f.ratio_pct(item["market_value"], filtered_total_mv), 1)
            total_mv_value = filtered_total_mv

        # Calculate Total Cost Basis (sum of displayed classes)
        total_cost_basis = f.sum_known(c["cost_basis"] for c in top_classes)
        first_reason = {f: next((c[f"{f}_reason"] for c in top_classes if f"{f}_reason" in c), None)
                        for f in ("market_value", "cost_basis")}

        return f.with_envelope({
            "total_market_value": total_mv_value,
            "total_cost_basis": total_cost_basis,
            "top_classes": top_classes,
            "sub_classes": sub_classes,
            **f.reasons(total_market_value=f.RValue(total_mv_value, first_reason["market_value"]),
                      total_cost_basis=f.RValue(total_cost_basis, first_reason["cost_basis"])),
        }, ctx)
    except Exception as e:
        # A failure is an error, never a zeroed payload that reads as a real ¥0 / $0 (BACKLOG B21).
        f.logger.exception("Performance by class failed")
        return f.api_error_response(e, context="performance_by_class")
