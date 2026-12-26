"""Behavioral metrics and position delta endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException

from .helpers import _facade

router = APIRouter()


@router.post("/behavioral-metrics/compute")
async def compute_behavioral_metrics(window_days: int = 90):
    """Compute and persist all 6 behavioral metric dimensions."""
    from src.services.ai_advisor.behavioral_metrics import BehavioralMetricsComputer

    f = _facade()
    computer = BehavioralMetricsComputer(f._get_db_path())
    results = computer.compute_all(window_days)
    computer.save_to_db(results)
    f.mark_dirty()
    return {
        "window_days": window_days,
        "metrics": [
            {
                "dimension": r.dimension,
                "score": r.score,
                "raw_value": r.raw_value,
                "label": r.label,
                "description": r.description,
                "metadata": r.metadata,
            }
            for r in results
        ],
    }


@router.get("/behavioral-metrics/latest")
async def get_latest_behavioral_metrics():
    """Return the most recently computed value for each behavioral metric dimension."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            rows = conn.execute(
                """SELECT dimension, score, raw_value, computation_window_days, metadata_json, computed_at
                   FROM ai_behavioral_log
                   WHERE (dimension, computed_at) IN (
                       SELECT dimension, MAX(computed_at) FROM ai_behavioral_log GROUP BY dimension
                   )
                   ORDER BY dimension"""
            ).fetchall()
        finally:
            conn.close()
        results = []
        for r in rows:
            meta = {}
            try:
                meta = json.loads(r[4]) if r[4] else {}
            except Exception:
                pass
            results.append({
                "dimension": r[0],
                "score": r[1],
                "raw_value": r[2],
                "window_days": r[3],
                "label": meta.get("label", ""),
                "description": meta.get("description", ""),
                "metadata": meta.get("metadata"),
                "computed_at": str(r[5]),
            })
        return results
    except Exception as e:
        f.logger.exception("behavioral_metrics failed")
        return f.api_error_response(e, context="behavioral-metrics")


@router.get("/position-deltas")
async def get_position_deltas():
    """Return unconfirmed position deltas detected between syncs."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            rows = conn.execute(
                """
                SELECT id, asset_id, old_qty, new_qty, delta_qty,
                       detected_at, source_system,
                       old_snapshot_date, new_snapshot_date, confirmed
                FROM position_deltas
                WHERE confirmed = FALSE
                ORDER BY detected_at DESC
                """
            ).fetchall()
        finally:
            conn.close()

        return [
            {
                "id": row[0],
                "asset_id": row[1],
                "old_qty": float(row[2]) if row[2] is not None else 0.0,
                "new_qty": float(row[3]) if row[3] is not None else 0.0,
                "delta_qty": float(row[4]),
                "detected_at": str(row[5]),
                "source_system": row[6],
                "old_snapshot_date": str(row[7]) if row[7] else None,
                "new_snapshot_date": str(row[8]) if row[8] else None,
                "confirmed": row[9],
            }
            for row in rows
        ]
    except Exception as e:
        f.logger.exception("position-deltas GET failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/position-deltas/{delta_id}/confirm")
async def confirm_position_delta(delta_id: int):
    """Mark a position delta as confirmed (reviewed). Does NOT create a trade log entry."""
    f = _facade()
    try:
        conn = f.duckdb.connect(f._get_db_path(), read_only=False)
        try:
            result = conn.execute(
                "UPDATE position_deltas SET confirmed = TRUE WHERE id = ? RETURNING id",
                [delta_id],
            ).fetchone()
            if result is not None:
                f.mark_dirty()
        finally:
            conn.close()

        if result is None:
            raise HTTPException(status_code=404, detail=f"Position delta {delta_id} not found")

        return {"id": delta_id, "confirmed": True}
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("position-deltas/%d/confirm failed", delta_id)
        raise HTTPException(status_code=500, detail=str(e))
