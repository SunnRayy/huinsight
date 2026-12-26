"""Balance Sheet API endpoints — reads from balance_sheet_monthly table.

Data is persisted by the sync orchestrator via _persist_financial_summary().
Each row has a record_key, snapshot_date, and JSON payload blob.
"""
import json
import logging
from datetime import date
from fastapi import APIRouter, Depends, Query
from src.api.dependencies import get_db, reporting_context
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext, with_envelope
from src.services.workbook_in_r import balance_snapshots_in_r

router = APIRouter(prefix="/balance-sheet", tags=["Balance Sheet"])
logger = logging.getLogger(__name__)


def _parse_payload(payload_str) -> dict:
    """Parse JSON payload from balance_sheet_monthly row."""
    if isinstance(payload_str, dict):
        return payload_str
    try:
        return json.loads(payload_str)
    except (json.JSONDecodeError, TypeError):
        return {}


@router.get("/summary")
async def get_balance_sheet_summary(
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get the latest balance sheet snapshot with all line items (money leaves in R, T3)."""
    try:
        # Find all available snapshot dates
        date_rows = db.execute(
            "SELECT DISTINCT snapshot_date FROM balance_sheet_monthly WHERE snapshot_date IS NOT NULL ORDER BY snapshot_date DESC"
        ).fetchall()
        snapshot_dates = [str(r[0]) for r in date_rows if r[0]]

        # Get latest snapshot rows
        latest_date = snapshot_dates[0] if snapshot_dates else None
        rows = []
        if latest_date:
            result = db.execute(
                "SELECT record_key, snapshot_date, payload FROM balance_sheet_monthly WHERE snapshot_date = ? ORDER BY record_key",
                (latest_date,),
            ).fetchall()
            rows = [
                {"record_key": r[0], "snapshot_date": str(r[1]), **_parse_payload(r[2])}
                for r in result
            ]

        # Also get all rows if no dated rows exist (some rows may have NULL snapshot_date)
        if not rows:
            result = db.execute(
                "SELECT record_key, snapshot_date, payload FROM balance_sheet_monthly ORDER BY record_key"
            ).fetchall()
            rows = [
                {"record_key": r[0], "snapshot_date": str(r[1]) if r[1] else None, **_parse_payload(r[2])}
                for r in result
            ]

        count_result = db.execute("SELECT COUNT(*) FROM balance_sheet_monthly").fetchone()
        total_rows = count_result[0] if count_result else 0

        label = date.fromisoformat(latest_date) if latest_date else None
        [(rows, reason)], unconverted = balance_snapshots_in_r(
            [(label if rows and rows[0].get("snapshot_date") else None, rows)], ctx)
        return with_envelope({
            "latest_snapshot": latest_date,
            "snapshot_count": len(snapshot_dates),
            "total_rows": total_rows,
            "rows": rows,
            "currency_reason": reason,
            "columns_not_converted": unconverted,
        }, ctx)
    except Exception as e:
        logger.exception("balance-sheet/summary failed")
        return api_error_response(e, context="balance_sheet_summary")


@router.get("/history")
async def get_balance_sheet_history(
    limit: int = Query(default=72, ge=1, le=120),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get balance sheet snapshots over time for trend charts.

    Returns one row per snapshot_date with all line items for that month.
    """
    try:
        result = db.execute(
            """
            SELECT record_key, snapshot_date, payload
            FROM balance_sheet_monthly
            WHERE snapshot_date IS NOT NULL
            ORDER BY snapshot_date DESC, record_key
            """,
        ).fetchall()

        # Group by snapshot_date
        snapshots: dict = {}
        for r in result:
            dt = str(r[1])
            if dt not in snapshots:
                snapshots[dt] = []
            snapshots[dt].append({"record_key": r[0], **_parse_payload(r[2])})

        # Convert to list sorted by date desc, apply limit
        picked = sorted(snapshots.items(), reverse=True)[:limit]
        served, unconverted = balance_snapshots_in_r(
            [(date.fromisoformat(dt), items) for dt, items in picked], ctx)
        history = [{"snapshot_date": dt, "items": items, "currency_reason": reason}
                   for (dt, _), (items, reason) in zip(picked, served)]

        return with_envelope({"snapshots": history, "columns_not_converted": unconverted}, ctx)
    except Exception as e:
        logger.exception("balance-sheet/history failed")
        return api_error_response(e, context="balance_sheet_history")


@router.get("/dates")
async def get_balance_sheet_dates(db: DatabaseConnector = Depends(get_db)):
    """List all available balance sheet snapshot dates."""
    try:
        result = db.execute(
            "SELECT DISTINCT snapshot_date FROM balance_sheet_monthly WHERE snapshot_date IS NOT NULL ORDER BY snapshot_date DESC"
        ).fetchall()
        return {"dates": [str(r[0]) for r in result if r[0]]}
    except Exception as e:
        logger.exception("balance-sheet/dates failed")
        return api_error_response(e, context="balance_sheet_dates")
