"""Dashboard allocation and Compass allocation-versus-target endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db, reporting_context
from src.api.routes._data import facade
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext

router = APIRouter()


@router.get("/dashboard/allocation")
async def get_dashboard_allocation(
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),  # array body: envelope in headers only
):
    """Current allocation per registry asset class, from live holdings at request time.

    The same rows as ``/dashboard/kpi``, so the card adds up to the net worth shown (BACKLOG C10,
    The owner 12-05): the KPI's non-rebalanceable asset ids are left out (not class names), and a holding
    without a registry row counts as ``'Unclassified'``. In the served currency R
    (money-conversion-layer.md §A9 item 8, owner ruling 2026-11-22: both views read live holdings).
    """
    f = facade()
    try:
        from src.services.rebalanceable_filter import fetch_non_rebalanceable_asset_ids
        excluded_ids = sorted(fetch_non_rebalanceable_asset_ids(db)) if not include_non_rebalanceable else []
        exclude_sql = f" AND h.asset_id NOT IN ({', '.join('?' for _ in excluded_ids)})" if excluded_ids else ""
        rctx = f.ensure_context(db, ctx)
        rows = db.execute(f"""
            WITH latest_per_asset AS (
                SELECT asset_id, MAX(snapshot_date) as latest_date
                FROM holdings WHERE is_shadow = FALSE
                GROUP BY asset_id
            )
            SELECT COALESCE(ar.asset_class, 'Unclassified') AS asset_class,
                   SUM(h.market_value) AS value{f.r_sums_sql(rctx)}
            FROM holdings h
            JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
            LEFT JOIN asset_registry ar ON h.asset_id = ar.canonical_id
            WHERE h.is_shadow = FALSE{exclude_sql}
            GROUP BY 1
            ORDER BY 1
        """, excluded_ids).fetchall()
        allocs = []
        for row in rows:
            part = f.value_in_r(rctx, row[1], row[2:])
            allocs.append(f.with_reason(
                {"name": row[0], "value": float(part.value or 0.0) if part.known else None},
                "value", part))
        return allocs
    except Exception as e:
        f.logger.exception("get_dashboard_allocation failed")
        return f.api_error_response(e, context="get_dashboard_allocation")


@router.get("/compass/report")
async def get_compass_report(
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),  # array body: envelope in headers only
):
    """Get Compass report data: Allocation vs Target, Drift."""
    f = facade()
    try:
        # 1. Get Targets (Chinese classes)
        targets_df = db.execute("SELECT asset_class, target_pct, tolerance_pct FROM target_allocations WHERE effective_date <= CURRENT_DATE ORDER BY effective_date DESC").df()
        targets = {}
        if not targets_df.empty:
            for _, row in targets_df.iterrows():
                if row['asset_class'] not in targets:
                    targets[row['asset_class']] = {"target": float(row['target_pct']), "tolerance": float(row['tolerance_pct'])}
        
        # 2. Get Current Market Value per Class (Map to Chinese), in R (§A9 item 2)
        rctx = f.ensure_context(db, ctx)
        current_data = db.execute(f"""
            WITH latest_per_asset AS (
                SELECT asset_id, MAX(snapshot_date) as latest_date
                FROM holdings WHERE is_shadow = FALSE
                GROUP BY asset_id
            )
            SELECT
                r.asset_class,
                SUM(h.market_value) as val{f.r_sums_sql(rctx)}
            FROM holdings h
            JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
            LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
            WHERE h.is_shadow = FALSE
            GROUP BY 1
        """).fetchall()

        mapped_current = {}
        total = f.RTotal()
        for row in current_data:
            cat = f.map_class(row[0])
            part = f.value_in_r(rctx, row[1], row[2:])
            val = (float(part.value) if part.value else 0.0) if part.known else part
            mapped_current[cat] = mapped_current.setdefault(cat, f.RTotal()).add(val)
            total.add(val)
        total_mv = total.value

        report = []
        all_classes = set(targets.keys()) | set(mapped_current.keys())
        
        for cls in all_classes:
            target_info = targets.get(cls, {"target": 0.0, "tolerance": 5.0})
            current = mapped_current.get(cls, f.RTotal())
            current_val = current.value
            current_pct = f.share_pct(current_val, total_mv)
            drift_pct = None if current_pct is None else current_pct - target_info['target']

            status = "Within Range" if drift_pct is not None else "Unknown"
            if drift_pct is not None and abs(drift_pct) > target_info['tolerance']:
                status = f"Drift > {target_info['tolerance']}%"

            row = f.with_reason({
                "asset_class": cls,
                "current_value": current_val,
                "current_pct": f.round2(current_pct),
                "target_pct": float(target_info['target']),
                "drift_pct": f.round2(drift_pct),
                "status": status,
                "tolerance": float(target_info['tolerance'])
            }, "current_value", current)
            report.append(f.with_reason(row, "current_pct", total))  # shares need the total

        return report
    except Exception as e:
        f.logger.exception("get_compass_report failed")
        return f.api_error_response(e, context="get_compass_report")
