"""Dashboard KPI endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._data import facade
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext

router = APIRouter()

_KPI_CASH_SQL = (
    "r.asset_class LIKE '%Cash%' OR r.asset_class LIKE '%现金%' OR r.asset_class LIKE '%货币%' "
    "OR r.asset_class LIKE '%Money Market%' OR r.asset_class LIKE '%Deposit%' "
    "OR r.asset_class LIKE '%活期%' OR r.asset_class LIKE '%货基%'"
)


@router.get("/dashboard/kpi")
async def get_dashboard_kpi(
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get Key Performance Indicators for the dashboard."""
    f = facade()
    try:
        from src.services.rebalanceable_filter import fetch_non_rebalanceable_asset_ids
        excluded_ids = set()
        if not include_non_rebalanceable:
            excluded_ids = fetch_non_rebalanceable_asset_ids(db)

        # Net Worth via latest-per-asset CTE (handles mixed snapshot_dates across sources)
        # pnl_24h set to None — "previous" is ambiguous with mixed-date snapshots
        rctx = f.ensure_context(db, ctx)
        # In R (money-conversion-layer.md §A9 item 2): R rows native, others CNY → R.
        nw_query = f"""
            WITH latest_per_asset AS (
                SELECT asset_id, MAX(snapshot_date) as latest_date
                FROM holdings WHERE is_shadow = FALSE
                GROUP BY asset_id
            )
            SELECT
                SUM(h.market_value) as total_val,
                SUM(CASE WHEN {f._KPI_CASH_SQL} THEN h.market_value ELSE 0 END) as cash_val,
                strftime(MAX(lpa.latest_date), '%Y-%m-%d') as snapshot_date
                {f.r_sums_sql(rctx)}{f.r_sums_sql(rctx, when=f._KPI_CASH_SQL)}
            FROM holdings h
            JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
            LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
            WHERE h.is_shadow = FALSE
        """
        if excluded_ids:
            placeholders = ", ".join(["?"] * len(excluded_ids))
            nw_query += f" AND h.asset_id NOT IN ({placeholders})"
            nw_row = db.execute(nw_query, list(excluded_ids)).fetchone()
        else:
            nw_row = db.execute(nw_query).fetchone()

        nw_r = f.value_in_r(rctx, nw_row[0] if nw_row else None, nw_row[3:6] if nw_row and len(nw_row) > 3 else ())
        net_worth = float(nw_r.value or 0.0) if nw_r.known else None
        snapshot_date = str(nw_row[2])[:10] if nw_row and len(nw_row) > 2 and nw_row[2] else None

        # How much of that number rests on live prices (Rule 22 staleness).
        try:
            from src.services.price_freshness import compute_price_freshness
            price_freshness = compute_price_freshness(db)
        except Exception:
            f.logger.exception("dashboard/kpi: price freshness unavailable")
            price_freshness = None
        cash_total = nw_row[1] if nw_row and len(nw_row) > 1 else None
        cash_r = f.value_in_r(rctx, cash_total, nw_row[6:9] if nw_row and len(nw_row) > 6 else ())
        cash_available = float(cash_r.value or 0.0) if cash_r.known else None
        pnl_24h = None  # Ambiguous with mixed snapshot dates — known limitation

        # Market Pulse from DSA
        market_pulse = None
        market_pulse_sentiment = None
        market_pulse_source = "unavailable"
        
        try:
            config = f.load_config()
            dsa_path = config.get('subsystems', {}).get('daily_stock_analysis', {}).get('path')
            market_db = config.get('subsystems', {}).get('daily_stock_analysis', {}).get('data_sources', {}).get('market_db')
            
            if dsa_path and market_db:
                full_path = f"{dsa_path}/{market_db}"
                if f._db_exists(full_path):
                    conn = f.sqlite3.connect(full_path)
                    try:
                        # Query for benchmark (000300 CSI 300)
                        cursor = conn.execute("""
                            SELECT date, close FROM stock_daily
                            WHERE code = '000300'
                            ORDER BY date DESC LIMIT 2
                        """)
                        rows = cursor.fetchall()
                        if len(rows) >= 2:
                            latest_close = rows[0][1]
                            prev_close = rows[1][1]
                            change_pct = (latest_close - prev_close) / prev_close * 100
                            
                            market_pulse = round(change_pct, 2)
                            market_pulse_source = "DSA (CSI 300)"
                            
                            if change_pct > 1.0:
                                market_pulse_sentiment = "Bullish"
                            elif change_pct < -1.0:
                                market_pulse_sentiment = "Bearish"
                            else:
                                market_pulse_sentiment = "Neutral"
                    finally:
                        conn.close()
        except Exception as e:
            print(f"DSA Pulse Error: {e}")

        # Fallback: use Fear & Greed from market_sentiment_cache if DSA unavailable
        if market_pulse is None:
            try:
                fg_result = db.execute("""
                    SELECT value, zone FROM market_sentiment_cache
                    WHERE indicator_key = 'fear_greed'
                """).fetchone()
                if fg_result and fg_result[0] is not None:
                    market_pulse = round(float(fg_result[0]), 1)
                    market_pulse_source = "Fear & Greed"
                    zone = fg_result[1] or ''
                    market_pulse_sentiment = zone if zone else "N/A"
            except Exception:
                pass

        # Macro indicators from sentiment cache (for Dashboard cards)
        macro_indicators = {}
        for key in ("vix", "brent_crude", "us10y"):
            try:
                row = db.execute(
                    """
                    SELECT value, display_value, zone, zone_color
                    FROM market_sentiment_cache
                    WHERE indicator_key = ?
                    """,
                    [key]
                ).fetchone()
                if row:
                    macro_indicators[key] = {
                        "value": float(row[0]) if row[0] is not None else None,
                        "display_value": row[1],
                        "zone": row[2],
                        "zone_color": row[3]
                    }
                else:
                    macro_indicators[key] = None
            except Exception:
                macro_indicators[key] = None

        kpi = {
            "net_worth": net_worth,
            "cash_available": cash_available,
            "snapshot_date": snapshot_date,
            "pnl_24h": pnl_24h,
            "market_pulse": market_pulse,
            "market_pulse_source": market_pulse_source,
            "market_pulse_sentiment": market_pulse_sentiment,
            "vix": macro_indicators.get("vix"),
            "brent_crude": macro_indicators.get("brent_crude"),
            "us10y": macro_indicators.get("us10y"),
            "price_freshness": price_freshness,
        }
        f.with_reason(f.with_reason(kpi, "net_worth", nw_r), "cash_available", cash_r)
        return f.with_envelope(kpi, ctx)
    except Exception as e:
        # Never a fabricated net_worth=0 with 200: the headline card cannot tell
        # "portfolio is empty" from "query failed" (AGENTS.md Rule 12).
        f.logger.exception("dashboard/kpi failed")
        return f.api_error_response(e, context="dashboard_kpi")
