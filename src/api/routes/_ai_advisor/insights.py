"""Insight lifecycle, deduplication, merge, and insight-trade link CRUD endpoints."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException

from .helpers import _facade
from .schemas import ManualLinkRequest, MergeGroupRequest

router = APIRouter()


def _insight_promote_eligibility(confidence: Optional[float], validated_cases: Optional[int]):
    """Return (promote_eligible, promote_blocked_reason) for the F6 promote gate.

    Wraps insight_manager.check_promotion_gate — same gate logic actually
    enforced by promote_insight(), so the list view's disabled-button state
    always agrees with what a POST /promote call would do.
    """
    from src.services.ai_advisor.insight_manager import check_promotion_gate

    try:
        check_promotion_gate(confidence, validated_cases)
        return True, None
    except ValueError as e:
        return False, str(e)


def _insight_to_dict(insight) -> Dict[str, Any]:
    """vars(insight) + F6 additive promote-eligibility fields (Rule additive-only)."""
    payload = vars(insight)
    eligible, reason = _insight_promote_eligibility(insight.confidence, insight.validated_cases)
    payload["promote_eligible"] = eligible
    payload["promote_blocked_reason"] = reason
    return payload


@router.get("/insights")
async def list_insights(
    status: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 200,
):
    """List insights filtered by status and/or category.

    The default limit is 200: at 50 the library silently hid insights (2026-11-09).

    Additive F6 fields on every item: validated_cases, rule_layer,
    promote_eligible, promote_blocked_reason.
    """
    from src.services.ai_advisor.insight_manager import InsightManager

    f = _facade()
    insights = InsightManager(f._get_db_path()).list_insights(
        status=status, category=category, limit=limit
    )
    return [_insight_to_dict(i) for i in insights]


@router.post("/insights/deduplicate")
async def deduplicate_insights():
    """Remove duplicate insights, keeping oldest per title+category."""
    from src.services.ai_advisor.insight_manager import InsightManager

    f = _facade()
    db_path = f._get_db_path()
    conn = f.duckdb.connect(db_path)
    try:
        manager = InsightManager(db_path)
        result = manager.deduplicate_all(conn)
        f.mark_dirty()
    finally:
        conn.close()
    return result


@router.post("/insights/similar-groups")
async def similar_insight_groups():
    """Model-proposed groups of insights that state the same idea (read-only).

    Spec: docs/api-specs/insight-reinforcement.md A3. Nothing is merged here; the
    owner approves each group through merge-group.
    """
    from src.services.ai_advisor.insight_merge import similar_groups

    f = _facade()
    not_configured = f._llm_not_configured_response()
    if not_configured is not None:
        return not_configured
    try:
        db_path = f._get_db_path()
        return await asyncio.to_thread(
            similar_groups,
            lambda: f.connect_read_connection(db_path),
            f._resolved_request_language(None),
        )
    except Exception as e:
        f.logger.exception("insights/similar-groups failed")
        return f.api_error_response(e, context="insight_groups_llm", status_code=502)


@router.put("/insights/{insight_id}")
async def update_insight(insight_id: int, updates: Dict[str, Any]):
    """Update allowed fields (status, tags, confidence, body, title) on an insight."""
    from src.services.ai_advisor.insight_manager import InsightManager

    f = _facade()
    result = InsightManager(f._get_db_path()).update_insight(insight_id, updates)
    if result is None:
        raise HTTPException(status_code=404, detail="Insight not found")
    f.mark_dirty()
    return vars(result)


@router.post("/insights/{insight_id}/promote")
async def promote_insight(insight_id: int):
    """Advance insight status: raw → recurring → validated → principle.

    PRD 2026-07-07 F6: denied with 422 unless confidence >= 70% OR
    validated_cases >= 3 — see insight_manager.check_promotion_gate.
    """
    from src.services.ai_advisor.insight_manager import InsightManager

    f = _facade()
    try:
        result = InsightManager(f._get_db_path()).promote_insight(insight_id)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if result is None:
        raise HTTPException(status_code=404, detail="Insight not found")
    f.mark_dirty()
    return vars(result)


@router.post("/insights/{insight_id}/merge")
async def merge_insights(insight_id: int, duplicate_id: int):
    """Mark duplicate_id as deprecated and increment primary (insight_id) recurrence_count."""
    from src.services.ai_advisor.insight_manager import InsightManager

    f = _facade()
    result = InsightManager(f._get_db_path()).merge_insights(insight_id, duplicate_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Insight not found")
    f.mark_dirty()
    return vars(result)


@router.post("/insights/{primary_id}/merge-group")
async def merge_insight_group(primary_id: int, body: MergeGroupRequest):
    """Fold member_ids into primary_id; their reviews become validated cases (spec A4)."""
    from src.services.ai_advisor.insight_manager import InsightManager
    from src.services.ai_advisor.insight_merge import merge_group

    f = _facade()
    db_path = f._get_db_path()
    conn = f.duckdb.connect(db_path)
    try:
        cases_added = merge_group(conn, primary_id, body.member_ids, body.title)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    finally:
        conn.close()
    f.mark_dirty()
    insight = InsightManager(db_path).get_insight(primary_id)
    return {**_insight_to_dict(insight), "cases_added": cases_added}


# ── A1: Insight-trade link CRUD ───────────────────────────────────────────────

@router.get("/insights/{insight_id}/links")
async def get_insight_links(insight_id: int):
    """List all insight_trade_links rows for a given insight."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            rows = conn.execute(
                """
                SELECT itl.id, itl.insight_id, itl.trade_id, itl.link_type,
                       itl.confidence, itl.rationale, itl.created_at,
                       tl.log_date, tl.asset_id, tl.action
                FROM insight_trade_links itl
                LEFT JOIN trade_logs tl ON tl.id = itl.trade_id
                WHERE itl.insight_id = ?
                ORDER BY itl.created_at DESC
                """,
                [insight_id],
            ).fetchall()
        finally:
            conn.close()
    except Exception as e:
        f.logger.exception("insights/%d/links GET failed", insight_id)
        raise HTTPException(status_code=500, detail=str(e))

    links = []
    for (link_id, ins_id, trade_id, link_type, confidence, rationale, created_at,
         log_date, asset_id, action) in rows:
        links.append({
            "id": link_id,
            "insight_id": ins_id,
            "trade_id": trade_id,
            "link_type": link_type,
            "confidence": float(confidence) if confidence is not None else None,
            "rationale": rationale,
            "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at),
            "trade_log_date": log_date.isoformat() if hasattr(log_date, "isoformat") else (str(log_date)[:10] if log_date else None),
            "trade_asset_id": asset_id,
            "trade_action": action,
        })
    return {"links": links}


@router.post("/links", status_code=201)
async def post_manual_link(body: ManualLinkRequest):
    """Create a manual insight_trade_link. Idempotent on (insight_id, trade_id)."""
    from src.database.connector import DatabaseConnector as _DBConn
    from src.services.decision_links import add_manual_link

    f = _facade()
    db = _DBConn(f._get_db_path())
    try:
        link_id = add_manual_link(db, body.insight_id, body.trade_id, body.rationale or "")
    except Exception as exc:
        f.logger.exception("POST /links failed")
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        db.close()

    if link_id is None:
        raise HTTPException(status_code=409, detail="Link already exists for this insight-trade pair")
    f.mark_dirty()
    return {"id": link_id, "insight_id": body.insight_id, "trade_id": body.trade_id, "link_type": "manual"}


@router.delete("/links/{link_id}", status_code=204)
async def delete_link(link_id: int):
    """Remove an insight_trade_link by id."""
    from src.database.connector import DatabaseConnector as _DBConn
    from src.services.decision_links import remove_link

    f = _facade()
    db = _DBConn(f._get_db_path())
    try:
        remove_link(db, link_id)
    except Exception as exc:
        f.logger.exception("DELETE /links/%d failed", link_id)
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        db.close()

    f.mark_dirty()
