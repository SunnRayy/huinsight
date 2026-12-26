"""Portfolio summary and per-asset gains endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._performance import facade
from src.api.routes._performance.helpers import PERIOD_ALL_TIME
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext

router = APIRouter()


@router.get("/performance/summary")
async def get_performance_summary(
    period: str = Query(default=PERIOD_ALL_TIME),
    exclude_non_balanceable: bool = Query(default=False),
    include_non_rebalanceable: Optional[bool] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get Key Performance Indicators for the portfolio (in R: sums of per-asset R figures, pnl/in_r.py).

    Thin formatter over the single P&L engine (``compute_portfolio_pnl``): the
    engine owns the snapshot query, the cash/traded/balance-only treatment and
    the cost/unrealized/realized leaf math; this endpoint only applies the
    non-balanceable display filter and names the response fields. The result is
    byte-identical to the pre-engine V7.8.3 implementation (parity-gated by
    tests/api/test_performance_summary_engine_parity.py).
    """
    f = facade()
    if isinstance(include_non_rebalanceable, bool):
        exclude_non_balanceable = not include_non_rebalanceable
    try:
        start_date = f.period_start_date(period)
        portfolio = f.compute_portfolio_pnl(db, scope=f.Scope(start_date=start_date), ctx=ctx)

        excluded_asset_ids = (
            f.fetch_non_balanceable_asset_ids(db) if exclude_non_balanceable else frozenset()
        )
        conv = f.PnlInR.for_request(db, ctx)
        totals = f.summary_totals_in_r(
            portfolio.assets, conv,
            excluded_ids=excluded_asset_ids,
            apply_name_filter=exclude_non_balanceable,
        )

        return f.with_envelope({
            "net_worth": totals["net_worth"],
            "total_cost_basis": totals["total_cost_basis"],
            "total_unrealized_pl": totals["total_unrealized"],
            "unrealized_pl_pct": f.round2(totals["return_pct"]),
            "total_realized_pl": totals["total_realized"],
            "total_lifetime_pl": totals["total_lifetime"],
            "asset_count": totals["asset_count"],
            "snapshot_date": portfolio.snapshot_date,
            # Program DCY (fx-effect.md A6): fx_effect, fx_effect_reason, total_including_fx.
            **f.summary_fields(db, lifetime=totals["total_lifetime"], all_time=start_date is None,
                             ctx=conv.ctx),
            **totals.get("reasons", {}),
        }, ctx)
    except Exception as e:
        # A failure is an error, never a zeroed payload that reads as a real ¥0 / $0 (BACKLOG B21).
        f.logger.exception("Performance summary failed")
        return f.api_error_response(e, context="performance_summary")


@router.get("/performance/gains")
async def get_gains_analysis(
    period: str = Query(default=PERIOD_ALL_TIME),
    exclude_non_balanceable: bool = Query(default=False),
    include_non_rebalanceable: Optional[bool] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get gains analysis (P&L breakdown) per asset (money fields in R, pnl/in_r.py).

    Thin formatter over the single P&L engine (``compute_portfolio_pnl``, period
    mode): the engine owns the snapshot, the cash/traded/balance-only treatment,
    the cost basis and the co-authority-safe realized-P&L map; this endpoint only
    ranks the CURRENT holdings, applies the non-balanceable display filter and
    names the response fields. Byte-identical to the pre-engine V7.8.3 loop
    (parity-gated by tests/api/test_gains_analysis_engine_parity.py).
    """
    f = facade()
    if isinstance(include_non_rebalanceable, bool):
        exclude_non_balanceable = not include_non_rebalanceable
    try:
        start_date = f.period_start_date(period)
        portfolio = f.compute_portfolio_pnl(db, scope=f.Scope(start_date=start_date), ctx=ctx)
        today_fx = portfolio.today_fx
        excluded_asset_ids = (
            f.fetch_non_balanceable_asset_ids(db) if exclude_non_balanceable else set()
        )
        # Additive _cn companion (Program BIL / WS-9) for a.top_class below.
        name_cn_map = f.get_class_name_cn_map(db)
        # Audit 2026-11-08 issue 5: lifetime return is on total invested, an
        # all-time quantity, so it is only stated for the all-time view.
        measures, natives = f.invested_measures(db, today_fx) if start_date is None else ({}, {})
        conv = f.PnlInR.for_request(db, ctx, invested_native=natives)
        effects = f.asset_effects(db, all_time=start_date is None, ctx=conv.ctx)  # fx-effect.md A6

        assets = []
        total_unrealized, total_realized, total_cost, total_mv = (f.RTotal() for _ in range(4))

        for a in portfolio.assets:
            if not a.is_current:
                continue  # gains ranks current holdings only (no closed/sold-only)
            aid = a.asset_id
            if exclude_non_balanceable and aid in excluded_asset_ids:
                continue
            # Gains applies the name-based non-balanceable filter on the TOP class
            # only (a documented divergence from the summary, which checks sub too).
            if exclude_non_balanceable and f.is_non_balanceable_class(a.top_class):
                continue

            mv = conv.market_value(a)

            # Assets with an unknown cost have no measurable return — omit them
            # from the ranking rather than let them show up as top "performers"
            # on a fabricated 100% gain. Their market value still counts in the total.
            # Keyed on the cost, not the treatment enum (see AssetPnL). A bank asset with dated flows has no
            # cost in a period but a measured gain, so it stays in (light-web-ledger.md §2.2 item 5).
            if not conv.has_measured_return(a):
                total_mv.add(mv)
                continue

            cost = conv.cost(a, a.cost_basis_cny)  # cash (== value) or traded (FIFO), from the engine
            # Price-based unrealized (+ native) — the gains/value-trap convention
            # (differs from the summary's value-based method for USD assets).
            unrealized_cny, unrealized_native = f.calculate_unrealized_pl_values(
                market_value=a.market_value_cny,
                quantity=a.quantity,
                cost_price_unit=float(a.cost_price_unit or 0.0),
                market_price_unit=a.market_price_unit,
                currency=a.currency,
                top_class=a.top_class,
                sub_class=a.sub_class,
                today_fx=today_fx,
            )
            unrealized = conv.price(a, unrealized_cny, unrealized_native)
            if "cost" in a.manual_applied:
                # An entered cost has no unit cost: the engine's value − cost, not value − 0 (B17). For dated
                # flows in a period it is 0: the whole gain is realized, and value − cost would count it twice.
                unrealized, unrealized_native = conv.asset(a).unrealized, None
            realized = conv.realized(a, a.realized_cny)
            realized_native = a.realized_native
            pnl_currency = a.realized_currency
            period_profit = f.r_add(unrealized, realized)
            invested = conv.invested(aid, measures.get(aid, (None, None))[0])

            assets.append({
                "asset_id": aid,
                "name": a.name,
                "top_class": a.top_class,
                "top_class_cn": name_cn_map.get(a.top_class),
                "currency": a.currency,
                "cost_basis": cost.value,
                "market_value": mv.value,
                "unrealized_pl": unrealized.value,
                "realized_pl": realized.value,
                "pnl_currency": pnl_currency,
                "unrealized_pl_native": unrealized_native,
                "realized_pl_native": realized_native,
                "period_pl": period_profit.value,
                # Legacy (P&L ÷ remaining cost, retired from the UI 2026-11-08); kept
                # for the engine parity gate. Use the two measures below.
                "return_pct": f.round2(f.ratio_pct(period_profit.value, cost.value)),
                "unrealized_pct": f.pct(unrealized.value, cost.value),
                "invested": invested.value,
                "lifetime_return_pct": f.pct(period_profit.value, invested.value),
                "xirr_pct": f.xirr_pct(measures.get(aid, (None, None))[1]),
                "xirr_under_one_year": measures.get(aid, (None, None, False))[2],
                **effects.fields(aid, a.currency, period_profit.value),
                **f.reasons(cost_basis=cost, market_value=mv, unrealized_pl=unrealized,
                          realized_pl=realized, period_pl=period_profit, invested=invested),
            })

            total_unrealized.add(unrealized)
            total_realized.add(realized)
            if not a.flow_tracked_period:
                total_cost.add(cost)
            total_mv.add(mv)

        # Sort by return_pct DESC (an unknown one last)
        assets.sort(key=lambda x: f.sort_key(x["return_pct"]), reverse=True)

        # Portfolio totals
        total_lifetime = f.r_add(total_unrealized, total_realized)
        return f.with_envelope({
            "total_unrealized_pl": total_unrealized.value,
            "total_realized_pl": total_realized.value,
            "total_lifetime_pl": total_lifetime.value,
            "total_cost_basis": total_cost.value,
            "total_market_value": total_mv.value,
            "unrealized_pl_pct": f.round2(f.ratio_pct(total_lifetime.value, total_cost.value)),
            "assets": assets,
            **f.reasons(total_unrealized_pl=total_unrealized, total_realized_pl=total_realized,
                      total_lifetime_pl=total_lifetime, total_cost_basis=total_cost,
                      total_market_value=total_mv),
        }, ctx)
    except Exception as e:
        # A failure is an error, never a zeroed payload that reads as a real ¥0 / $0 (BACKLOG B21).
        f.logger.exception("Gains analysis failed")
        return f.api_error_response(e, context="performance_gains")
