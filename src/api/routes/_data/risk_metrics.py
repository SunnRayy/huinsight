"""Portfolio risk metrics endpoint."""

from __future__ import annotations

import math

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._data import facade
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext

router = APIRouter()


@router.get("/risk/metrics")
async def get_risk_metrics(
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get portfolio risk metrics based on current allocation.

    In R (returns-in-usd.md A4.2): class weights from holdings values in R (native first), the
    historical overlay over the household series in R; model volatilities unchanged.
    """
    f = facade()
    try:
        from src.api.routes.performance import fetch_included_asset_ids
        rctx = f.ensure_context(db, ctx)
        exclude = not include_non_rebalanceable
        include_asset_ids = fetch_included_asset_ids(db) if exclude else None

        if include_asset_ids is not None and not include_asset_ids:
            return f.with_envelope(f._with_risk_meta(f.calculate_portfolio_risk({}), measured=False, data_points=0), ctx)
        
        # 1. Get Current Allocation (latest snapshot only)
        # Also get asset IDs to fetch price history
        
        tx_filter = ""
        if include_asset_ids is not None:
            placeholders = ", ".join(["?" for _ in include_asset_ids])
            tx_filter = f" AND h.asset_id IN ({placeholders})"
            
        query_holdings = f"""
            WITH latest_per_asset AS (
                SELECT asset_id, MAX(snapshot_date) as latest_date
                FROM holdings WHERE is_shadow = FALSE
                GROUP BY asset_id
            )
            SELECT
                r.asset_class,
                SUM(h.market_value) as val,
                h.asset_id{f.r_sums_sql(rctx)}
            FROM holdings h
            JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
            LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
            WHERE h.is_shadow = FALSE{tx_filter}
            GROUP BY 1, 3
        """
        raw_rows = db.execute(query_holdings, list(include_asset_ids) if include_asset_ids is not None else None).fetchall()
        
        alloc = {"股票": 0.0, "固定收益": 0.0, "现金": 0.0, "另类投资": 0.0, "商品": 0.0, "房地产": 0.0}
        total_val = 0.0
        asset_class_holdings = {} # class -> list of (asset_id, value)
        
        for row in raw_rows:
            cat = f.map_class(row[0])
            part = f.value_in_r(rctx, row[1], row[3:])
            if not part.known:  # weights unknown in R: no figure rather than a guessed one
                return f.with_envelope(
                    f._with_risk_meta(
                        {**{k: None for k in f.calculate_portfolio_risk({})}, "reason": part.reason},
                        measured=False,
                        data_points=0,
                    ),
                    ctx,
                )
            val = float(part.value) if part.value else 0.0
            asset_id = row[2]
            
            alloc[cat] = alloc.get(cat, 0.0) + val
            total_val += val
            
            if cat not in asset_class_holdings:
                asset_class_holdings[cat] = []
            asset_class_holdings[cat].append((asset_id, val))
            
        if total_val == 0:
            return f.with_envelope(f._with_risk_meta(f.calculate_portfolio_risk({}), measured=False, data_points=0), ctx)
            
        # 2. Calculate Class Weights
        weights = {k: v / total_val for k, v in alloc.items()}
        
        # 3. Calculate Actual Volatilities from DSA (Hybrid Model)
        custom_vols = {}
        conn_dsa = None
        try:
            config = f.load_config()
            dsa_path = config.get('subsystems', {}).get('daily_stock_analysis', {}).get('path')
            market_db = config.get('subsystems', {}).get('daily_stock_analysis', {}).get('data_sources', {}).get('market_db')
            
            if dsa_path and market_db:
                full_path = f"{dsa_path}/{market_db}"
                if f._db_exists(full_path):
                    conn_dsa = f.sqlite3.connect(full_path)
                    
                    # Calculate volatility for each class
                    import pandas as pd
                    import numpy as np
                    
                    for cat, assets in asset_class_holdings.items():
                        class_accumulated_vol = 0.0
                        class_total_val = sum(a[1] for a in assets)
                        
                        if class_total_val == 0:
                            continue
                        
                        has_data = False
                        
                        for asset_id, val in assets:
                            # Extract code (simple heuristic for CN funds/stocks)
                            code = None
                            if "CN_FUND_" in asset_id or "CN_STOCK_" in asset_id:
                                parts = asset_id.split('_')
                                if len(parts) >= 3:
                                    code = parts[2]
                            elif "00" in asset_id and len(asset_id) == 6:
                                code = asset_id
                                
                            asset_vol = 0.1 # Default fallback if no code
                            
                            if code:
                                try:
                                    # Get last 90 days price
                                    # Note: market_daily table structure depends on DSA
                                    df = pd.read_sql_query(f"SELECT close FROM stock_daily WHERE code='{code}' ORDER BY date DESC LIMIT 60", conn_dsa)
                                    if len(df) > 30:
                                        # Calculate 60-day annualized vol
                                        df['ret'] = df['close'].pct_change()
                                        std = df['ret'].std()
                                        if not np.isnan(std):
                                            asset_vol = std * np.sqrt(252)
                                            has_data = True
                                        else:
                                            asset_vol = 0.1 # Fallback
                                except Exception:
                                    pass
                            
                            # Weighted sum of volatilities (Assuming perfect correlation within class for conservatism)
                            # Or simplified: sum(w * vol) 
                            weight_in_class = val / class_total_val
                            class_accumulated_vol += weight_in_class * asset_vol
                            
                        # If we found actual data for this class, use it
                        # If we didn't search or find any (e.g. Cash), custom_vols won't be set, allowing model fallback
                        if has_data:
                            # Sanity check limits
                            class_accumulated_vol = max(0.01, min(1.5, class_accumulated_vol))
                            custom_vols[cat] = class_accumulated_vol
                            
        except Exception as e:
            print(f"DSA Volatility Error: {e}")
        finally:
            if conn_dsa:
                conn_dsa.close()

        # 4. Base model metrics (also used as fallback when history is insufficient)
        model_metrics = f.calculate_portfolio_risk(weights, custom_volatilities=custom_vols)

        # 5. Overlay historical volatility/sharpe when available to align with
        # /performance/risk-metrics. Keep API field names for frontend contract.
        hist = f.calculate_portfolio_metrics(
            db,
            include_asset_ids=include_asset_ids,
            exclude_non_balanceable=exclude,
            ctx=rctx,
        )
        hist_vol = hist.get("volatility_annual") if isinstance(hist, dict) else None
        hist_sharpe = hist.get("sharpe_ratio") if isinstance(hist, dict) else None
        hist_points = int(hist.get("data_points") or 0) if isinstance(hist, dict) else 0
        if hist_vol is None or hist_sharpe is None:
            return f.with_envelope(f._with_risk_meta(model_metrics, measured=False, data_points=hist_points), ctx)

        hist_vol = float(hist_vol)
        hist_sharpe = float(hist_sharpe)
        if not math.isfinite(hist_vol) or not math.isfinite(hist_sharpe):
            return f.with_envelope(f._with_risk_meta(model_metrics, measured=False, data_points=hist_points), ctx)

        # Daily 95% VaR (%) from annualized volatility (%):
        # VaR_95 = 1.65 * sigma_daily, sigma_daily = sigma_annual / sqrt(252)
        var_95 = 1.65 * (hist_vol / 100.0) / math.sqrt(252) * 100.0
        volatility_status = "LOW" if hist_vol < 10 else "MED" if hist_vol < 20 else "HIGH"
        sharpe_status = (
            "POOR" if hist_sharpe < 0.5
            else "AVG" if hist_sharpe < 1.0
            else "GOOD" if hist_sharpe < 1.5
            else "EXCELLENT"
        )
        var_status = "LOW" if var_95 < 1.5 else "MED" if var_95 < 3 else "HIGH"

        return f.with_envelope(
            f._with_risk_meta(
                {
                    "volatility": round(hist_vol, 2),
                    "volatility_status": volatility_status,
                    "sharpe": round(hist_sharpe, 2),
                    "sharpe_status": sharpe_status,
                    "var_95": round(var_95, 2),
                    "var_95_status": var_status,
                    # Keep these as model-derived estimates for Risk Matrix only.
                    "beta": model_metrics.get("beta", 0),
                    "div_score": model_metrics.get("div_score", 0),
                },
                measured=True,
                data_points=hist_points,
            ),
            ctx,
        )
        
    except Exception as e:
        # Rule 12. This handler used to swallow the failure and return
        # `{volatility: 0, sharpe: 0, var_95: 0, beta: 0, div_score: 0}` with
        # HTTP 200 — a fabricated payload indistinguishable from a real
        # measurement. That is how Risk Matrix came to show five hard zeros on
        # a fully-synced portfolio and nobody could tell it had failed: beta 0
        # and div_score 0 are not producible by calculate_portfolio_risk() at
        # all (an empty portfolio yields beta 0.8, div_score 2), so the zeros
        # were only ever reachable through this line.
        #
        # The page renders "--" whenever it has no metrics, so a real error
        # status is both honest and better-looking than the lie was.
        f.logger.exception("risk metrics failed")
        return f.api_error_response(e, context="risk_metrics")
