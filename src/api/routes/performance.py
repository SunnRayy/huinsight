import logging
from collections import defaultdict
from typing import Literal, Optional
from datetime import date, timedelta
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, model_validator
from src.api.dependencies import get_db, get_writable_db, reporting_context
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext, ensure_context, with_envelope
from src.services.money.holdings_value import RTotal, RValue, r_sums_sql, round2, sort_key
from src.services.movers_in_r import add_to_group, group_row, impact_sort_key, mover_row, mover_value
from src.storage.gcs_flush import mark_dirty
from src.api.routes._errors import api_error_response
from src.services.currency import (
    is_cash_equivalent_asset,
    is_balance_only_holding,
    # Re-exported for backward-compat: the engine now owns the FX + cost-basis
    # math, but external callers still import this name from this module.
    calculate_cost_basis_cny,  # noqa: F401
)
# Pass G 4c-followup: display/classification/PnL helpers extracted to services layer.
# fetch_included_asset_ids and calculate_realized_pnl are also re-exported here for
# backward-compat — external callers (analytics.py, data.py, tests) still import them
# from this module.
from src.services.portfolio_helpers import (
    get_display_name,
    resolve_top_class,
    is_non_balanceable_class,
    fetch_non_balanceable_asset_ids,
    fetch_included_asset_ids,
    calculate_realized_pnl,  # noqa: F401 — re-export for analytics.py/data.py/tests
)
from src.validation.reader_validator import extract_symbol
from src.services.taxonomy_display import get_class_name_cn_map
# The pure unrealized-P&L helper was relocated to the service layer
# (src/services/pnl/pnl_math.py) so the engine never imports up from this route.
# It is re-exported here unchanged for backward-compat: data.py, position_lots.py,
# value_trap.py and tests still import calculate_unrealized_pl_values from this module.
from src.services.pnl.pnl_math import calculate_unrealized_pl_values  # noqa: F401
from src.services.pnl import Scope, compute_portfolio_pnl
from src.services.pnl.in_r import (
    PnlInR, add_into, r_add, r_sub, ratio_pct, reasons, round_to, sum_known, summary_totals_in_r,
)
from src.services.pnl.return_measures import invested_measures, pct, xirr_pct
from src.services.fx_effect.pnl_fields import asset_effects, class_fields, summary_fields

router = APIRouter(tags=["Performance"])
logger = logging.getLogger(__name__)

# ===========================================================================
# P&L CALCULATION METHOD (read before modifying)
# ===========================================================================
# All P&L is computed in the native currency of each asset:
#   USD assets (Schwab_CSV, RSU_Excel): cost_price_unit and market_price_unit in USD
#   CNY assets (CN Fund, Gold, etc.):  all values in CNY
#
# FX conversion to CNY for display uses TODAY'S rate (constant-FX method).
# NOT the historical rate at each transaction date. This ensures:
#   1. A stable USD asset (e.g. SGOV) never shows a loss due to USD/CNY moves
#   2. XIRR reflects real investment return, not currency timing luck
#
# holdings.market_value is ALWAYS in CNY. Do NOT use
# (market_value - cost_price_unit * quantity) for USD assets — it mixes currencies.
# Use (market_price_unit - cost_price_unit) * quantity * today_fx for USD assets.
#
# Wire transfers (CNY->USD to fund Schwab) are not tracked as transactions.
# They appear only as USD cash balance changes in Schwab holdings.
# ===========================================================================

LATEST_SNAPSHOT_CTE = """
    WITH latest_per_asset AS (
        SELECT asset_id, MAX(snapshot_date) as latest_date
        FROM holdings WHERE is_shadow = FALSE
        GROUP BY asset_id
    )
"""

# SQL sub-class lists used in portfolio queries
CASH_CLASS_SQL_LIST = "'Cash', 'Cash Checking', 'Cash Deposit'"
# Bank Wealth behaves like a cash equivalent (~1% annualized return, no cost basis tracking).
CASH_EQUIV_SUBCLASS_SQL_LIST = "'Bank Wealth'"

PERIOD_ALL_TIME = "all_time"
PERIOD_LAST_36M = "last_36m"
PERIOD_LAST_12M = "last_12m"
PERIOD_LAST_1M = "last_1m"


def normalize_period(period: str) -> str:
    period_key = (period or PERIOD_ALL_TIME).strip().lower()
    aliases = {
        "all": PERIOD_ALL_TIME,
        "all_time": PERIOD_ALL_TIME,
        "36m": PERIOD_LAST_36M,
        "last_36m": PERIOD_LAST_36M,
        "12m": PERIOD_LAST_12M,
        "last_12m": PERIOD_LAST_12M,
        "1m": PERIOD_LAST_1M,
        "last_1m": PERIOD_LAST_1M,
        "30d": PERIOD_LAST_1M,
    }
    return aliases.get(period_key, PERIOD_ALL_TIME)


def period_start_date(period: str) -> Optional[str]:
    normalized = normalize_period(period)
    today = date.today()
    if normalized == PERIOD_LAST_36M:
        return (today - timedelta(days=365 * 3)).isoformat()
    if normalized == PERIOD_LAST_12M:
        return (today - timedelta(days=365)).isoformat()
    if normalized == PERIOD_LAST_1M:
        return (today - timedelta(days=30)).isoformat()
    return None


def latest_snapshot_cte(start_date: Optional[str]) -> tuple[str, list]:
    if start_date:
        return (
            """
            WITH latest_per_asset AS (
                SELECT asset_id, MAX(snapshot_date) as latest_date
                FROM holdings
                WHERE is_shadow = FALSE
                  AND snapshot_date >= ?
                GROUP BY asset_id
            )
            """,
            [start_date],
        )
    return (LATEST_SNAPSHOT_CTE, [])


def _assets_with_transactions(db) -> set[str]:
    """asset_ids carrying at least one transaction — see is_balance_only_holding.

    A holding absent from this set AND without a cost basis is a reported balance
    (e.g. a Financial-Summary bond column) whose lifetime P&L is unknown. Every
    P&L surface must exclude such assets from its gain figures rather than book
    their whole market value as profit.
    """
    try:
        return {
            str(row[0])
            for row in db.execute(
                "SELECT DISTINCT asset_id FROM transactions WHERE asset_id IS NOT NULL"
            ).fetchall()
            if row and row[0]
        }
    except Exception:
        return set()


def _is_balance_only(*, top_class: str, sub_class: str, cost_price_unit, aid: str, txn_ids: set) -> bool:
    """A NON-cash holding with unknown cost (no cost basis, no transactions).

    Cash is excluded because a cash balance is its own principal (a real zero
    gain, handled by calculate_cost_basis_cny). Only balances like the FS bond
    columns land here — cost genuinely unknown, must not report a gain.
    """
    if is_cash_equivalent_asset(top_class, sub_class):
        return False
    return is_balance_only_holding(
        cost_price_unit=cost_price_unit,
        has_transactions=str(aid) in txn_ids,
    )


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
    if isinstance(include_non_rebalanceable, bool):
        exclude_non_balanceable = not include_non_rebalanceable
    try:
        start_date = period_start_date(period)
        portfolio = compute_portfolio_pnl(db, scope=Scope(start_date=start_date), ctx=ctx)

        excluded_asset_ids = (
            fetch_non_balanceable_asset_ids(db) if exclude_non_balanceable else frozenset()
        )
        conv = PnlInR.for_request(db, ctx)
        totals = summary_totals_in_r(
            portfolio.assets, conv,
            excluded_ids=excluded_asset_ids,
            apply_name_filter=exclude_non_balanceable,
        )

        return with_envelope({
            "net_worth": totals["net_worth"],
            "total_cost_basis": totals["total_cost_basis"],
            "total_unrealized_pl": totals["total_unrealized"],
            "unrealized_pl_pct": round2(totals["return_pct"]),
            "total_realized_pl": totals["total_realized"],
            "total_lifetime_pl": totals["total_lifetime"],
            "asset_count": totals["asset_count"],
            "snapshot_date": portfolio.snapshot_date,
            # Program DCY (fx-effect.md A6): fx_effect, fx_effect_reason, total_including_fx.
            **summary_fields(db, lifetime=totals["total_lifetime"], all_time=start_date is None,
                             ctx=conv.ctx),
            **totals.get("reasons", {}),
        }, ctx)
    except Exception as e:
        # A failure is an error, never a zeroed payload that reads as a real ¥0 / $0 (BACKLOG B21).
        logger.exception("Performance summary failed")
        return api_error_response(e, context="performance_summary")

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
    if isinstance(include_non_rebalanceable, bool):
        exclude_non_balanceable = not include_non_rebalanceable
    try:
        start_date = period_start_date(period)
        portfolio = compute_portfolio_pnl(db, scope=Scope(start_date=start_date), ctx=ctx)
        today_fx = portfolio.today_fx
        excluded_asset_ids = (
            fetch_non_balanceable_asset_ids(db) if exclude_non_balanceable else set()
        )
        # Additive _cn companion (Program BIL / WS-9) for a.top_class below.
        name_cn_map = get_class_name_cn_map(db)
        # Audit 2026-11-08 issue 5: lifetime return is on total invested, an
        # all-time quantity, so it is only stated for the all-time view.
        measures, natives = invested_measures(db, today_fx) if start_date is None else ({}, {})
        conv = PnlInR.for_request(db, ctx, invested_native=natives)
        effects = asset_effects(db, all_time=start_date is None, ctx=conv.ctx)  # fx-effect.md A6

        assets = []
        total_unrealized, total_realized, total_cost, total_mv = (RTotal() for _ in range(4))

        for a in portfolio.assets:
            if not a.is_current:
                continue  # gains ranks current holdings only (no closed/sold-only)
            aid = a.asset_id
            if exclude_non_balanceable and aid in excluded_asset_ids:
                continue
            # Gains applies the name-based non-balanceable filter on the TOP class
            # only (a documented divergence from the summary, which checks sub too).
            if exclude_non_balanceable and is_non_balanceable_class(a.top_class):
                continue

            mv = conv.market_value(a)

            # Assets with an unknown cost have no measurable return — omit them
            # from the ranking rather than let them show up as top "performers"
            # on a fabricated 100% gain. Their market value still counts in the total.
            # Keyed on has_known_cost, not the treatment enum (see AssetPnL).
            if not a.has_known_cost:
                total_mv.add(mv)
                continue

            cost = conv.cost(a, a.cost_basis_cny)  # cash (== value) or traded (FIFO), from the engine
            # Price-based unrealized (+ native) — the gains/value-trap convention
            # (differs from the summary's value-based method for USD assets).
            unrealized_cny, unrealized_native = calculate_unrealized_pl_values(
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
                # An entered cost has no unit cost: the engine's value − cost, not value − 0 (B17).
                unrealized, unrealized_native = conv.asset(a).unrealized, None
            realized = conv.realized(a, a.realized_cny)
            realized_native = a.realized_native
            pnl_currency = a.realized_currency
            period_profit = r_add(unrealized, realized)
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
                "return_pct": round2(ratio_pct(period_profit.value, cost.value)),
                "unrealized_pct": pct(unrealized.value, cost.value),
                "invested": invested.value,
                "lifetime_return_pct": pct(period_profit.value, invested.value),
                "xirr_pct": xirr_pct(measures.get(aid, (None, None))[1]),
                "xirr_under_one_year": measures.get(aid, (None, None, False))[2],
                **effects.fields(aid, a.currency, period_profit.value),
                **reasons(cost_basis=cost, market_value=mv, unrealized_pl=unrealized,
                          realized_pl=realized, period_pl=period_profit, invested=invested),
            })

            total_unrealized.add(unrealized)
            total_realized.add(realized)
            total_cost.add(cost)
            total_mv.add(mv)

        # Sort by return_pct DESC (an unknown one last)
        assets.sort(key=lambda x: sort_key(x["return_pct"]), reverse=True)

        # Portfolio totals
        total_lifetime = r_add(total_unrealized, total_realized)
        return with_envelope({
            "total_unrealized_pl": total_unrealized.value,
            "total_realized_pl": total_realized.value,
            "total_lifetime_pl": total_lifetime.value,
            "total_cost_basis": total_cost.value,
            "total_market_value": total_mv.value,
            "unrealized_pl_pct": round2(ratio_pct(total_lifetime.value, total_cost.value)),
            "assets": assets,
            **reasons(total_unrealized_pl=total_unrealized, total_realized_pl=total_realized,
                      total_lifetime_pl=total_lifetime, total_cost_basis=total_cost,
                      total_market_value=total_mv),
        }, ctx)
    except Exception as e:
        # A failure is an error, never a zeroed payload that reads as a real ¥0 / $0 (BACKLOG B21).
        logger.exception("Gains analysis failed")
        return api_error_response(e, context="performance_gains")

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
    if isinstance(include_non_rebalanceable, bool):
        exclude_non_balanceable = not include_non_rebalanceable
    try:
        start_date = period_start_date(period)
        # with_transaction_provenance=True so closed/sold-only assets carry their
        # resolved top/sub class (realized P&L must land in the right class).
        portfolio = compute_portfolio_pnl(
            db,
            scope=Scope(start_date=start_date, with_transaction_provenance=True),
            ctx=ctx,
        )
        today_fx = portfolio.today_fx

        # Aggregation Structures (money in R, pnl/in_r.py; a sum with an unknown part is None)
        top_agg = {} # name -> {mv, cost, unrealized, realized, count}
        sub_agg = {} # (top, sub) -> {mv, cost, unrealized, realized, count}

        total_mv = RTotal()

        def _bucket(agg, key):
            if key not in agg:
                agg[key] = {"mv": 0.0, "cost": 0.0, "unrealized": 0.0, "realized": 0.0, "count": 0,
                            "uncosted_mv": 0.0, "uncosted": [], "invested": 0.0, "fx": [], "reasons": {}}
            return agg[key]

        measures, natives = invested_measures(db, today_fx) if start_date is None else ({}, {})
        conv = PnlInR.for_request(db, ctx, invested_native=natives)
        effects = asset_effects(db, all_time=start_date is None, ctx=conv.ctx)  # fx-effect.md A6

        def _add_fx(a):
            effect = effects.effect(a.asset_id, a.currency)
            _bucket(top_agg, a.top_class)["fx"].append(effect)
            _bucket(sub_agg, (a.top_class, a.sub_class))["fx"].append(effect)

        def _add_invested(aid, *buckets):
            invested = conv.invested(aid, measures.get(aid, (None, None))[0])
            for bucket in buckets:
                add_into(bucket, "invested", RValue(invested.value or 0.0, invested.reason))

        for a in portfolio.assets:
            top = a.top_class
            sub = a.sub_class
            realized = conv.realized(a, a.realized_cny)
            _add_fx(a)

            if not a.is_current:
                # Closed / sold-only asset: contributes realized P&L only (no
                # market value, no cost, no unrealized, and NOT counted as an
                # active holding) — booked into its resolved class.
                add_into(_bucket(top_agg, top), "realized", realized)
                add_into(_bucket(sub_agg, (top, sub)), "realized", realized)
                _add_invested(a.asset_id, _bucket(top_agg, top), _bucket(sub_agg, (top, sub)))
                continue

            mv = conv.market_value(a)

            # Unknown-cost assets: their market value belongs to the class
            # value/weight, but they contribute NO cost and NO unrealized P&L —
            # otherwise the missing cost books the whole balance as class profit
            # (the Fixed-Income phantom). Keyed on has_known_cost, not the
            # treatment enum (see AssetPnL), so a #7 manual-realized-only override
            # cannot re-open that phantom here.
            if not a.has_known_cost:
                cost = unrealized = RValue(0.0)
            else:
                # Cost basis (cash == value; traded == FIFO) straight from the engine.
                cost = conv.cost(a, a.cost_basis_cny)
                # Price-based unrealized (the by-class/gains convention — NOT the
                # summary's value-based method), recomputed from the raw inputs.
                unrealized = conv.price(a, *calculate_unrealized_pl_values(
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
            if not a.has_known_cost and (mv.value is None or abs(mv.value) >= 1):
                # Audit 2026-11-08 issue 2: keep the value of no-cost positions
                # separate so a row's value and cost cover the same positions.
                for bucket in (top_bucket, sub_bucket):
                    add_into(bucket, "uncosted_mv", mv)
                    bucket["uncosted"].append({
                        "asset_id": a.asset_id, "name": a.name, "market_value": mv.value,
                        "reason": a.cost_unavailable_reason or "no_cost_basis",
                        **reasons(market_value=mv),
                    })
            if a.has_known_cost:
                _add_invested(a.asset_id, top_bucket, sub_bucket)
            for bucket in (top_bucket, sub_bucket):
                for key, part in (("mv", mv), ("cost", cost), ("unrealized", unrealized),
                                  ("realized", realized)):
                    add_into(bucket, key, part)
                bucket["count"] += 1

            total_mv.add(mv)

        # Format Output
        # Additive _cn companions (Program BIL / WS-9) — top/sub class names here
        # are taxonomy_classes.name values (or 'Unclassified', which has no cn).
        name_cn_map = get_class_name_cn_map(db)
        total_mv_value = total_mv.value

        def _class_row(data, **names):
            cost, unrealized, realized = data["cost"], data["unrealized"], data["realized"]
            lifetime = r_add(RValue(unrealized), RValue(realized)).value
            why = data["reasons"]
            return {
                **names,
                "market_value": data["mv"],
                "cost_basis": cost,
                "unrealized_pl": unrealized,
                "realized_pl": realized,
                "lifetime_pl": lifetime,
                "return_pct": round2(ratio_pct(lifetime, cost)),
                "weight_pct": round_to(ratio_pct(data["mv"], total_mv_value), 1),
                "asset_count": data["count"],
                # Value with a known cost (pairs with cost_basis) and the rest.
                "costed_market_value": r_sub(RValue(data["mv"]), RValue(data["uncosted_mv"])).value,
                "uncosted_market_value": data["uncosted_mv"],
                "uncosted_count": len(data["uncosted"]),
                "uncosted_assets": sorted(data["uncosted"], key=lambda u: -sort_key(u["market_value"])),
                # Audit 2026-11-08 issue 5 (return_pct above is the retired legacy figure).
                "unrealized_pct": pct(unrealized, cost),
                "invested": data["invested"] or None,
                "lifetime_return_pct": pct(lifetime, data["invested"]),
                **class_fields(data["fx"], lifetime),  # fx-effect.md A6
                **{f"{out}_reason": why[key] for key, out in (
                    ("mv", "market_value"), ("cost", "cost_basis"), ("unrealized", "unrealized_pl"),
                    ("realized", "realized_pl"), ("invested", "invested")) if key in why},
            }

        top_classes = [_class_row(data, class_name=top, class_name_cn=name_cn_map.get(top))
                       for top, data in top_agg.items()]

        # Filter out empty Unclassified entries (zero assets, zero value)
        top_classes = [c for c in top_classes if not (c["class_name"] == "Unclassified" and c["asset_count"] == 0)]

        # Sort by Market Value DESC
        top_classes.sort(key=lambda x: sort_key(x["market_value"]), reverse=True)

        sub_classes = [
            _class_row(data, top_class=top, sub_class=sub, top_class_cn=name_cn_map.get(top),
                       sub_class_cn=name_cn_map.get(sub))
            for (top, sub), data in sub_agg.items()
        ]

        sub_classes.sort(key=lambda x: sort_key(x["market_value"]), reverse=True)

        if exclude_non_balanceable:
            top_classes = [
                item for item in top_classes
                if not is_non_balanceable_class(item["class_name"])
            ]
            kept_top_classes = {item["class_name"] for item in top_classes}
            sub_classes = [
                item for item in sub_classes
                if item["top_class"] in kept_top_classes
                and not is_non_balanceable_class(item["top_class"])
            ]

            filtered_total_mv = sum_known(item["market_value"] for item in top_classes)
            for item in top_classes + sub_classes:
                item["weight_pct"] = round_to(ratio_pct(item["market_value"], filtered_total_mv), 1)
            total_mv_value = filtered_total_mv

        # Calculate Total Cost Basis (sum of displayed classes)
        total_cost_basis = sum_known(c["cost_basis"] for c in top_classes)
        first_reason = {f: next((c[f"{f}_reason"] for c in top_classes if f"{f}_reason" in c), None)
                        for f in ("market_value", "cost_basis")}

        return with_envelope({
            "total_market_value": total_mv_value,
            "total_cost_basis": total_cost_basis,
            "top_classes": top_classes,
            "sub_classes": sub_classes,
            **reasons(total_market_value=RValue(total_mv_value, first_reason["market_value"]),
                      total_cost_basis=RValue(total_cost_basis, first_reason["cost_basis"])),
        }, ctx)
    except Exception as e:
        # A failure is an error, never a zeroed payload that reads as a real ¥0 / $0 (BACKLOG B21).
        logger.exception("Performance by class failed")
        return api_error_response(e, context="performance_by_class")


from src.services.investment_returns import build_investment_returns
from src.financial_analysis.attribution import calculate_portfolio_attribution

@router.get("/performance/returns")
async def get_performance_returns(
    period: str = Query(default=PERIOD_ALL_TIME),
    exclude_non_balanceable: bool = Query(default=False),
    include_non_rebalanceable: Optional[bool] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get portfolio return metrics: TWR, MWR (XIRR), and period returns, in R (returns-in-usd.md A1)."""
    try:
        from src.financial_analysis.flow_coverage import coverage_status
        result = build_investment_returns(db, period=normalize_period(period), ctx=ctx)
        result['coverage_status'] = coverage_status(db)
        # The chart's point after the last confirmed month-end, and how its figure adds up to the
        # Dashboard's net worth (returns-latest-point.md); never part of TWR or XIRR.
        # Drawn only, so a failure here leaves the returns intact (logged, both keys null).
        from src.services.returns_latest import build_latest_point
        series = result.get('account_series') or []
        result['latest_point'] = result['scope_reconciliation'] = None
        try:
            result.update(build_latest_point(
                db, as_of=result.get('twr_as_of'), last_invested=series[-1]['invested'] if series else None,
                include_non_rebalanceable=bool(include_non_rebalanceable), ctx=ctx))
        except Exception:
            logger.exception("performance/returns: latest point unavailable")
        # Corrections to locked months waiting in the uploaded funding workbook
        # (confirmed on the Data Sources page; the Returns tab only links there).
        from src.config import load_config
        from src.financial_analysis.twr_rereview import pending_corrections
        result['locked_history_corrections'] = pending_corrections(db, load_config())
        return with_envelope(result, ctx)
    except Exception as e:
        logger.exception("Performance returns failed")
        return api_error_response(e, context="performance_returns")


@router.get("/performance/attribution")
async def get_performance_attribution(
    period: str = Query(default=PERIOD_ALL_TIME),
    include_non_rebalanceable: Optional[bool] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
):
    """Get Brinson performance attribution by asset class."""
    try:
        exclude = False
        if isinstance(include_non_rebalanceable, bool):
            exclude = not include_non_rebalanceable
        include_asset_ids = (
            fetch_included_asset_ids(db) if exclude else None
        )
        # TODO: Period-aware attribution is not implemented yet; this endpoint is all-time.
        result = calculate_portfolio_attribution(db, include_asset_ids=include_asset_ids)
        if result is None:
            return {"error": "Insufficient data for attribution analysis"}

        # Convert decimal returns/effects to percentage points for frontend contract.
        # Weights remain in 0-1 range (frontend handles weight percentage formatting).
        pctpt_fields_top = (
            "portfolio_return",
            "benchmark_return",
            "excess_return",
            "total_allocation_effect",
            "total_selection_effect",
            "total_interaction_effect",
        )
        pctpt_fields_class = (
            "portfolio_return",
            "benchmark_return",
            "allocation_effect",
            "selection_effect",
            "interaction_effect",
            "total_effect",
        )
        for field in pctpt_fields_top:
            if field in result and result[field] is not None:
                result[field] = round(float(result[field]) * 100, 4)
        for cls in result.get("classes", []):
            for field in pctpt_fields_class:
                if field in cls and cls[field] is not None:
                    cls[field] = round(float(cls[field]) * 100, 4)
        return result
    except Exception as e:
        logger.exception("attribution failed")
        return api_error_response(e, context="attribution")


@router.get("/performance/risk-metrics")
async def get_risk_metrics(
    period: str = Query(default=PERIOD_ALL_TIME),
    exclude_non_balanceable: bool = Query(default=False),
    include_non_rebalanceable: Optional[bool] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Fixed investment-account risk in R; household filters do not change scope."""
    from src.services.investment_risk import build_investment_risk
    try:
        return with_envelope(build_investment_risk(
            db, period=normalize_period(period), ctx=ctx), ctx)
    except Exception as e:
        logger.exception("Investment-account risk failed")
        return api_error_response(e, context="investment_risk")


# ---------------------------------------------------------------------------
# Top Movers — price-ratio method (GitHub #27)
# ---------------------------------------------------------------------------

_WINDOW_DAYS: dict[str, int] = {
    "7d": 7,
    "30d": 30,
    "3m": 91,
    "6m": 182,
    "12m": 365,
}
_VALID_LEVELS = frozenset({"asset", "sub_class", "top_class"})


@router.get("/performance/movers")
async def get_movers(
    window: str = Query(..., description="Lookback window: 7d|30d|3m|6m|12m"),
    level: str = Query(default="asset", description="Aggregation level: asset|sub_class|top_class"),
    limit: int = Query(default=10, ge=1, le=50),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get top movers by price-driven P&L impact over a selectable time window.

    Uses price-ratio method (FX-free): mv_now × (1 − p_then/p_now), with mv_now in the served
    currency R (native first, money-conversion-layer.md §A9 items 2, 4).
    Unpriced assets (no market_daily rows) are excluded and counted.
    """
    # 1 — Validate params (Rule 12 — 422 for bad inputs)
    if window not in _WINDOW_DAYS:
        return api_error_response(
            ValueError(f"invalid window: {window!r}"),
            context="movers",
            status_code=422,
        )
    if level not in _VALID_LEVELS:
        return api_error_response(
            ValueError(f"invalid level: {level!r}"),
            context="movers",
            status_code=422,
        )

    try:
        today = date.today()
        window_days = _WINDOW_DAYS[window]
        window_start = today - timedelta(days=window_days)

        # 2 — Latest non-shadow holdings per asset (per-asset MAX — never global), value in R
        rctx = ensure_context(db, ctx)
        holdings_rows = db.execute(
            f"""
            WITH latest_per_asset AS (
                SELECT asset_id, MAX(snapshot_date) AS latest_date
                FROM holdings
                WHERE is_shadow = FALSE
                GROUP BY asset_id
            )
            SELECT
                h.asset_id,
                MAX(h.asset_name)                                                     AS name,
                SUM(h.market_value)                                                   AS market_value,
                COALESCE(MAX(parent_tc.name), MAX(tc.name), MAX(r.asset_class), 'Unclassified') AS top_class,
                COALESCE(MAX(r.asset_class), 'Unclassified')                          AS sub_class
                {r_sums_sql(rctx)}
            FROM holdings h
            JOIN latest_per_asset lpa
                ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
            LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
            LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
            LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
            WHERE h.is_shadow = FALSE
            GROUP BY h.asset_id
            """
        ).fetchall()

        if not holdings_rows:
            return with_envelope({
                "window": window,
                "window_start": window_start.isoformat(),
                "level": level,
                "movers": [],
                "excluded_unpriced_count": 0,
            }, ctx)

        # 3 — Map asset_id → market_daily code via extract_symbol (same helper as price-refresh)
        asset_info = []
        for asset_id, name, mv, top_class_raw, sub_class_raw, *sums in holdings_rows:
            if not asset_id:
                continue
            try:
                code = extract_symbol(asset_id)
            except Exception:
                continue
            asset_info.append({
                "asset_id": asset_id,
                "name": name or asset_id,
                "market_value": mover_value(rctx, mv, sums),
                "top_class": resolve_top_class(top_class_raw or ""),
                "sub_class": get_display_name(sub_class_raw or ""),
                "code": code,
            })

        if not asset_info:
            return with_envelope({
                "window": window,
                "window_start": window_start.isoformat(),
                "level": level,
                "movers": [],
                "excluded_unpriced_count": 0,
            }, ctx)

        # 4 — Batch-query market_daily for all codes in one round-trip
        all_codes = list({a["code"] for a in asset_info})
        placeholders = ", ".join(["?"] * len(all_codes))
        price_rows = db.execute(
            f"""
            SELECT code, date, close
            FROM market_daily
            WHERE code IN ({placeholders})
              AND close IS NOT NULL
            ORDER BY code, date
            """,
            all_codes,
        ).fetchall()

        # Build per-code sorted close list: code → [(date, close), ...]
        prices_by_code: dict[str, list] = defaultdict(list)
        for code, dt_val, close_price in price_rows:
            prices_by_code[code].append((dt_val, float(close_price)))
        # Already ordered by (code, date) from SQL ORDER BY

        # 5 — Compute per-asset price-ratio metrics
        priced_assets: list[dict] = []
        excluded_unpriced_count = 0

        for a in asset_info:
            closes = prices_by_code.get(a["code"], [])

            if len(closes) < 2:
                excluded_unpriced_count += 1
                continue

            # p_now = latest close (last element, list is sorted by date asc)
            _, p_now = closes[-1]

            # p_then = latest close on or before window_start
            then_candidates = [(d, p) for d, p in closes if d <= window_start]
            if then_candidates:
                _, p_then = then_candidates[-1]
                window_covered = True
            else:
                # Partial coverage: use earliest available close
                _, p_then = closes[0]
                window_covered = False

            if p_now == 0 or p_then == 0:
                excluded_unpriced_count += 1
                continue

            pct_change = (p_now / p_then - 1.0) * 100.0
            priced_assets.append(mover_row(a, pct_change, p_then / p_now, window_covered))

        # 6 — Aggregate by level (sub_class or top_class)
        if level == "asset":
            movers: list[dict] = priced_assets
        else:
            agg: dict[str, dict] = {}
            for asset in priced_assets:
                grp_key = asset["top_class"] if level == "top_class" else asset["sub_class"]
                if grp_key not in agg:
                    agg[grp_key] = {
                        "key": grp_key,
                        "name": grp_key,
                        "top_class": asset["top_class"],
                        "sub_class": grp_key if level == "sub_class" else None,
                        "sum_pl_impact": 0.0,
                        # Σ(mv_now × p_then/p_now) = mv_now − pl_impact for each asset
                        "sum_mv_then": 0.0,
                        "sum_mv_now": 0.0,
                        "window_covered": True,
                        "asset_count": 0,
                    }
                add_to_group(agg[grp_key], asset)
                agg[grp_key]["window_covered"] = (
                    agg[grp_key]["window_covered"] and asset["window_covered"]
                )
                agg[grp_key]["asset_count"] += 1

            movers = []
            for g in agg.values():
                # pct_change = Σ impact / Σ(mv_now × p_then/p_now) × 100
                row: dict = group_row(g)
                if level == "sub_class":
                    row["top_class"] = g["top_class"]
                    row["sub_class"] = g["sub_class"]
                movers.append(row)

        # 7 — Sort by |pl_impact| DESC, apply limit
        movers.sort(key=lambda x: impact_sort_key(x["pl_impact"]), reverse=True)
        movers = movers[:limit]

        return with_envelope({
            "window": window,
            "window_start": window_start.isoformat(),
            "level": level,
            "movers": movers,
            "excluded_unpriced_count": excluded_unpriced_count,
        }, ctx)

    except Exception as e:
        logger.exception("movers endpoint failed")
        return api_error_response(e, context="movers")


class FlowReviewDecision(BaseModel):
    decision: Literal['external_in', 'external_out', 'internal', 'manual']
    amount_cny: Optional[float] = Field(default=None, allow_inf_nan=False)
    note: str = Field(default='', max_length=2000)

    @model_validator(mode='after')
    def validate_amount(self):
        action, amount = self.decision, self.amount_cny
        if action == 'manual' and (amount is None or amount == 0):
            raise ValueError('Manual flows require a nonzero CNY amount')
        if action == 'internal' and amount is not None:
            raise ValueError('Internal decisions have no amount')
        if action in {'external_in', 'external_out'} and amount is not None and amount <= 0:
            raise ValueError('External overrides use positive magnitudes')
        return self


@router.get("/performance/lifetime-bridge")
async def get_lifetime_bridge(
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Overview lifetime P&L reconciled to the Returns investment gain, line by line, in R
    (returns-in-usd.md A7; all or nothing in USD)."""
    from src.services.pnl.bridge import build_lifetime_bridge
    try:
        return with_envelope(build_lifetime_bridge(
            db, include_non_rebalanceable=include_non_rebalanceable, ctx=ctx), ctx)
    except Exception:
        logger.exception("lifetime bridge failed")  # the detail stays in the log, never the body
        return with_envelope({"available": False, "reason": "computation_failed"}, ctx)


@router.get("/performance/sync-log")
async def get_sync_log(limit: int = Query(default=20, ge=1, le=200), db: DatabaseConnector = Depends(get_db)):
    """Append-only sync log, newest first, with the ledger files changed since the previous row."""
    from src.services.sync_metrics_log import list_sync_metrics
    try:
        return {"items": list_sync_metrics(db, limit)}
    except Exception as e:  # table absent before V204
        logger.warning("sync-log unavailable: %s", e)
        return {"items": []}


@router.get('/performance/flow-review')
async def get_flow_review(db: DatabaseConnector = Depends(get_db)):
    from src.financial_analysis.flow_coverage import coverage_review_items, frozen_end
    try:
        after = frozen_end(db)
        return {'items': coverage_review_items(db) if after else [], 'frozen_coverage_end': after}
    except Exception as exc:
        logger.exception('Flow review failed')
        return api_error_response(exc, context='flow_review')


@router.put('/performance/flow-review/{key}')
async def put_flow_review(key: str, body: FlowReviewDecision, db: DatabaseConnector = Depends(get_writable_db)):
    from src.financial_analysis.flow_coverage import coverage_review_items, frozen_end
    try:
        after = frozen_end(db)
        if key.startswith(('no-activity:', 'fs-ok:')) and body.decision != 'internal':
            return api_error_response(ValueError('no-activity requires internal'), context='flow_review', status_code=422)
        existing = db.execute('SELECT 1 FROM external_flow_decisions WHERE event_key = ?', [key]).fetchone()
        if existing:
            stored = db.execute('SELECT decision, amount_cny, note FROM external_flow_decisions WHERE event_key = ?', [key]).fetchone()
            if (stored[0], float(stored[1]) if stored[1] is not None else None, stored[2]) != (body.decision, body.amount_cny, body.note):
                return api_error_response(ValueError('decision already recorded'), context='flow_review', status_code=422)
            return {'event_key': key, 'decision': stored[0]}
        review_keys = {r['event_key'] for r in coverage_review_items(db)} if after else set()
        if body.decision == 'manual' and key not in review_keys:
            try:
                manual_day = date.fromisoformat(key.split(':')[1]) if key.startswith('manual:') else None
            except (ValueError, IndexError):
                manual_day = None
            if manual_day is None or after is None or manual_day <= after or len(key.split(':')) < 3:
                return api_error_response(ValueError('invalid manual key'), context='flow_review', status_code=422)
        elif not existing and (after is None or key not in review_keys):
            return api_error_response(ValueError('unknown review key'), context='flow_review', status_code=422)
        inserted = db.execute('''INSERT INTO external_flow_decisions (event_key, decision, amount_cny, note)
                      VALUES (?, ?, ?, ?) ON CONFLICT(event_key) DO NOTHING RETURNING event_key''',
                   [key, body.decision, body.amount_cny, body.note]).fetchone()
        if not inserted:
            return api_error_response(ValueError('decision already recorded'), context='flow_review', status_code=422)
        mark_dirty()
        return {'event_key': key, 'decision': body.decision}
    except Exception as exc:
        logger.exception('Flow review decision failed')
        return api_error_response(exc, context='flow_review')
