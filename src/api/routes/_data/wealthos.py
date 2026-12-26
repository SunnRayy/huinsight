"""WealthOS summary and asset-list endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._data import facade
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext

router = APIRouter()


@router.get("/wealthos/summary")
async def get_wealthos_summary(
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get WealthOS summary statistics, in R (returns-in-usd.md A8)."""
    f = facade()
    try:
        from src.api.routes.performance import get_performance_summary, PERIOD_ALL_TIME

        # Keep WealthOS lifetime metrics aligned with Performance report semantics.
        # Must pass period/exclude_non_balanceable explicitly — Query() defaults are FieldInfo
        # objects (FastAPI injection only), not actual values when called directly from Python.
        perf_summary = await get_performance_summary(
            period=PERIOD_ALL_TIME,
            exclude_non_balanceable=False,
            include_non_rebalanceable=include_non_rebalanceable,
            db=db,
            ctx=ctx,
        )
        raw_cost = perf_summary.get("total_cost_basis")
        raw_gain = perf_summary.get("total_lifetime_pl")
        total_cost_basis = f.round2(float(raw_cost)) if raw_cost is not None else None
        total_lifetime_gain = f.round2(float(raw_gain)) if raw_gain is not None else None
        active_asset_count = int(perf_summary.get("asset_count") or 0)
        
        # Total asset count (all time)
        total_query = "SELECT COUNT(DISTINCT asset_id) FROM transactions"
        total_result = db.execute(total_query).fetchone()
        total_asset_count = total_result[0] if total_result else 0
        
        account_returns = f.build_investment_returns(db, ctx=ctx)
        from src.services.fixed_asset_returns import wealth_return
        wealth = wealth_return(db, ctx, account_returns, include_fixed=include_non_rebalanceable)

        payload = {
            "total_lifetime_gain": total_lifetime_gain,
            "remaining_cost_basis": total_cost_basis,
            "annualized_return": wealth.xirr_pct,
            "annualized_return_scope": wealth.scope,
            "annualized_return_reason": wealth.reason,
            "account_returns": account_returns,
            "active_asset_count": active_asset_count,
            "total_asset_count": total_asset_count,
        }
        if raw_gain is None and perf_summary.get("total_lifetime_pl_reason"):
            payload["total_lifetime_gain_reason"] = perf_summary["total_lifetime_pl_reason"]
        if raw_cost is None and perf_summary.get("total_cost_basis_reason"):
            payload["remaining_cost_basis_reason"] = perf_summary["total_cost_basis_reason"]

        return f.with_envelope(payload, ctx)
    except Exception as e:
        f.logger.exception("get_wealthos_summary failed")
        return f.api_error_response(e, context="get_wealthos_summary")


@router.get("/wealthos/assets")
async def get_wealthos_assets(
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get all assets ever held: active (current holdings) + closed (fully sold).
    Lifetime P&L = unrealized + realized (FIFO), same semantics as Performance ALL TIME.
    """
    f = facade()
    try:
        # Thin formatter over the single P&L engine. The engine owns the active
        # snapshot (positive-position filter + sold-after-snapshot removal), the
        # closed/transaction-only union, the co-authority-safe realized-P&L map,
        # and the transaction-ledger provenance; src/services/pnl/wealthos.py maps
        # those records into this endpoint's response shape, byte-for-byte with
        # the V7.8.3 loop (parity-gated by
        # tests/api/test_wealthos_assets_engine_parity.py).
        from src.services.pnl.wealthos import build_wealthos_assets

        return f.with_envelope(build_wealthos_assets(
            db, include_non_rebalanceable=include_non_rebalanceable, ctx=ctx
        ), ctx)

    except Exception as e:
        f.logger.exception("get_wealthos_assets failed")
        return f.api_error_response(e, context="get_wealthos_assets")
