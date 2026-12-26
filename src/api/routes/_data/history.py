"""Gross-asset history endpoint for the performance chart."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, Response

from src.api.dependencies import get_db, reporting_context
from src.api.routes._data import facade
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext

router = APIRouter()


@router.get("/performance/history")
async def get_performance_history(
    period: str = Query(default="all_time"),
    exclude_non_balanceable: bool = Query(default=False),
    include_non_rebalanceable: Optional[bool] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),  # array body: envelope in headers only
    response: Response = None,
):
    """Get historical gross assets for the performance chart.

    Combines balance_sheet_monthly (historical monthly, 合计总资产) with
    holdings snapshots (recent daily) for full coverage. In R ≠ CNY (returns-in-usd.md A3) each
    month is at its own month end's rate, native first; an unknown point is left out and counted
    in ``X-History-Points-Unknown`` / ``X-History-Unknown-Reason``.

    A failed part fails the answer (AGENTS.md Rule 12): the scope lookup would otherwise put every
    asset in a "rebalanceable" point, and a series without its month ends or without today's point
    reads as a different history (the Dashboard measures the monthly change from its last points).
    """
    f = facade()
    try:
        return f._performance_history(period, exclude_non_balanceable, include_non_rebalanceable, db, ctx, response)
    except Exception as e:
        f.logger.exception("performance/history failed")
        return f.api_error_response(e, context="performance_history")


def _performance_history(period, exclude_non_balanceable, include_non_rebalanceable, db, ctx, response) -> list:
    f = facade()
    from src.services.returns_in_r import UnknownPoints, history_points_in_r
    rctx, unknown = f.ensure_context(db, ctx), UnknownPoints()
    in_r = rctx.currency != "CNY"
    if isinstance(include_non_rebalanceable, bool):
        exclude_non_balanceable = not include_non_rebalanceable
    import json as _json
    start_date = f._period_start_date(period)
    included_asset_ids = None
    if exclude_non_balanceable:
        from src.api.routes.performance import fetch_included_asset_ids
        included_asset_ids = fetch_included_asset_ids(db, start_date=start_date)

    history = []

    # Step A: Balance-sheet history.
    # No longer capped at first_holdings — balance_sheet covers pre-Huinsight months cleanly.
    bs_clauses = []
    bs_params = []
    if start_date:
        bs_clauses.append("snapshot_date >= ?")
        bs_params.append(start_date)
    bs_filter = f"WHERE {' AND '.join(bs_clauses)}" if bs_clauses else ""
    bs_rows = db.execute(
        f"SELECT snapshot_date, payload FROM balance_sheet_monthly {bs_filter} ORDER BY snapshot_date ASC",
        bs_params or None,
    ).fetchall()
    if in_r:
        history.extend(history_points_in_r(bs_rows, rctx, adjust=exclude_non_balanceable, unknown=unknown))

    for row in ([] if in_r else bs_rows):
        date_str = str(row[0])[:10]
        payload = _json.loads(row[1]) if isinstance(row[1], str) else row[1]
        if not isinstance(payload, dict):
            raise ValueError(f"Corrupt balance_sheet_monthly payload for {date_str}")
        value = payload.get("合计总资产")
        if exclude_non_balanceable and value is not None:
            adjustment = f._balance_sheet_non_balanceable_adjustment(payload)
            value = max(float(value) - adjustment, 0.0)
        if value and float(value) > 0:
            history.append({"name": date_str, "value": float(value)})

    # Step B: Current point from holdings.
    # Latest-per-asset CTE gives one accurate current total. With mixed snapshot_dates
    # across readers, GROUP BY snapshot_date produces partial-portfolio rows.
    current_clauses = ["h.is_shadow = FALSE"]
    current_params: list = []
    if start_date:
        current_clauses.append("lpa.latest_date >= ?")
        current_params.append(start_date)
    if included_asset_ids is not None:
        if included_asset_ids:
            placeholders = ", ".join(["?"] * len(included_asset_ids))
            current_clauses.append(f"h.asset_id IN ({placeholders})")
            current_params.extend(included_asset_ids)
        else:
            current_clauses.append("1=0")

    current_row = db.execute(f"""
        WITH latest_per_asset AS (
            SELECT asset_id, MAX(snapshot_date) as latest_date
            FROM holdings WHERE is_shadow = FALSE
            GROUP BY asset_id
        )
        SELECT
            strftime(MAX(lpa.latest_date), '%Y-%m-%d') as name,
            SUM(h.market_value) as value{f.r_sums_sql(rctx)}
        FROM holdings h
        JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
        WHERE {' AND '.join(current_clauses)}
    """, current_params or None).fetchone()

    if current_row and current_row[0] and current_row[1]:
        part = f.value_in_r(rctx, current_row[1], current_row[2:])
        if part.known:
            history.append({"name": str(current_row[0]), "value": float(part.value)})
        else:
            unknown.add(part.reason)

    if in_r and response is not None:
        response.headers.update(unknown.headers())
    return history
