"""Audit log, audit summary and insights endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from src.api.dependencies import get_db
from src.api.routes._data import facade
from src.database.connector import DatabaseConnector

router = APIRouter()


@router.get("/audit/logs")
async def get_audit_logs(limit: int = 50, db: DatabaseConnector = Depends(get_db)):
    """Get recent audit logs."""
    f = facade()
    try:
        # .df() rather than fetchall(): it carries column names, so no separate
        # cursor-description pass is needed to build the dicts below.
        df = db.execute(f"SELECT * FROM sync_audit_logs ORDER BY sync_timestamp DESC LIMIT {limit}").df()
        # Replace NaN with None so JSON serialization works
        # DataFrames containing missing values in int columns convert to float with NaN
        import numpy as np
        return df.replace({np.nan: None}).to_dict(orient='records')
    except Exception as e:
        f.logger.exception("get_audit_logs failed")
        return f.api_error_response(e, context="get_audit_logs")


@router.get("/audit/summary")
async def get_audit_summary(db: DatabaseConnector = Depends(get_db)):
    """Get audit summary statistics."""
    f = facade()
    try:
        # Total logs
        total_result = db.execute("SELECT COUNT(*) FROM sync_audit_logs").fetchone()
        total_logs = total_result[0] if total_result else 0
        
        # Last sync timestamp
        last_sync_result = db.execute(
            "SELECT MAX(sync_timestamp) FROM sync_audit_logs"
        ).fetchone()
        ts = last_sync_result[0] if last_sync_result else None
        last_sync_timestamp = ts.isoformat() if hasattr(ts, 'isoformat') else str(ts) if ts else None
        
        # Unresolved conflicts
        unresolved_result = db.execute(
            "SELECT COUNT(*) FROM sync_audit_logs WHERE is_resolved = FALSE"
        ).fetchone()
        unresolved_conflicts = unresolved_result[0] if unresolved_result else 0

        return {
            "total_logs": total_logs,
            "last_sync_timestamp": last_sync_timestamp,
            "unresolved_conflicts": unresolved_conflicts,
        }
    except Exception as e:
        # Never zeros: the page would read them as "never synced" (AGENTS.md Rule 12).
        f.logger.exception("audit/summary failed")
        return f.api_error_response(e, context="audit_summary")


@router.get("/insights")
async def get_insights(db: DatabaseConnector = Depends(get_db)):
    """Get latest insights."""
    f = facade()
    try:
        insights = db.execute("""
            SELECT i.title, i.content, i.created_at as generated_at, i.insight_type as type 
            FROM insights i
            ORDER BY i.created_at DESC 
            LIMIT 5
        """).df()
        
        # Fix for timestamps not being JSON serializable
        # Convert timestamp columns to ISO format string
        if 'generated_at' in insights.columns:
            insights['generated_at'] = insights['generated_at'].apply(lambda x: x.isoformat() if hasattr(x, 'isoformat') else str(x))
            
        return insights.to_dict(orient='records')
    except Exception as e:
        f.logger.exception("get_insights failed")
        return f.api_error_response(e, context="get_insights")
