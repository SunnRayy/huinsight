"""Top Movers endpoint: price-ratio method (GitHub #27)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._performance import facade
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext

router = APIRouter()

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
    f = facade()
    # 1 — Validate params (Rule 12 — 422 for bad inputs)
    if window not in f._WINDOW_DAYS:
        return f.api_error_response(
            ValueError(f"invalid window: {window!r}"),
            context="movers",
            status_code=422,
        )
    if level not in f._VALID_LEVELS:
        return f.api_error_response(
            ValueError(f"invalid level: {level!r}"),
            context="movers",
            status_code=422,
        )

    try:
        today = date.today()
        window_days = f._WINDOW_DAYS[window]
        window_start = today - timedelta(days=window_days)

        # 2 — Latest non-shadow holdings per asset (per-asset MAX — never global), value in R
        rctx = f.ensure_context(db, ctx)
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
                {f.r_sums_sql(rctx)}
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
            return f.with_envelope({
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
                code = f.extract_symbol(asset_id)
            except Exception:
                continue
            asset_info.append({
                "asset_id": asset_id,
                "name": name or asset_id,
                "market_value": f.mover_value(rctx, mv, sums),
                "top_class": f.resolve_top_class(top_class_raw or ""),
                "sub_class": f.get_display_name(sub_class_raw or ""),
                "code": code,
            })

        if not asset_info:
            return f.with_envelope({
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
            priced_assets.append(f.mover_row(a, pct_change, p_then / p_now, window_covered))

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
                f.add_to_group(agg[grp_key], asset)
                agg[grp_key]["window_covered"] = (
                    agg[grp_key]["window_covered"] and asset["window_covered"]
                )
                agg[grp_key]["asset_count"] += 1

            movers = []
            for g in agg.values():
                # pct_change = Σ impact / Σ(mv_now × p_then/p_now) × 100
                row: dict = f.group_row(g)
                if level == "sub_class":
                    row["top_class"] = g["top_class"]
                    row["sub_class"] = g["sub_class"]
                movers.append(row)

        # 7 — Sort by |pl_impact| DESC, apply limit
        movers.sort(key=lambda x: f.impact_sort_key(x["pl_impact"]), reverse=True)
        movers = movers[:limit]

        return f.with_envelope({
            "window": window,
            "window_start": window_start.isoformat(),
            "level": level,
            "movers": movers,
            "excluded_unpriced_count": excluded_unpriced_count,
        }, ctx)

    except Exception as e:
        f.logger.exception("movers endpoint failed")
        return f.api_error_response(e, context="movers")
