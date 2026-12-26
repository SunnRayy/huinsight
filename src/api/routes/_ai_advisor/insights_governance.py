"""Insight governance endpoints: validated cases, rule layers, citations, quarterly report, checklist export."""

from __future__ import annotations

import io
import json
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from .helpers import _facade
from .schemas import CitationRequest, RuleLayerRequest, ValidatedCaseRequest

router = APIRouter()


def _quarter_bounds(year: int, quarter: int) -> tuple[str, str]:
    """Return (start_iso, end_iso) half-open date range for a calendar quarter."""
    start_month = (quarter - 1) * 3 + 1
    start = date(year, start_month, 1)
    end = date(year + 1, 1, 1) if quarter == 4 else date(year, start_month + 3, 1)
    return start.isoformat(), end.isoformat()


@router.get("/insights/governance-report")
async def insights_governance_report(year: Optional[int] = None, quarter: Optional[int] = None):
    """Quarterly one-in-one-out governance report (PRD 2026-07-07 F6).

    LIMITATION (see 'basis' field in the response): ai_insights has no
    status-transition timestamp log — updated_at is overwritten by ANY field
    edit (title/tags/etc.), not just a status change. 'promoted_this_quarter'
    therefore uses status='principle' AND updated_at within the quarter as the
    best available proxy; it is an upper-bound estimate, not an exact
    promotion-transition count.
    """
    f = _facade()
    now = datetime.now()
    year = year or now.year
    quarter = quarter or ((now.month - 1) // 3 + 1)
    if quarter not in (1, 2, 3, 4):
        raise HTTPException(status_code=422, detail="quarter must be 1-4")

    quarter_str = f"{year}-Q{quarter}"
    start_iso, end_iso = _quarter_bounds(year, quarter)

    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            promoted_row = conn.execute(
                """SELECT COUNT(*) FROM ai_insights
                   WHERE status = 'principle' AND updated_at >= ? AND updated_at < ?""",
                [start_iso, end_iso],
            ).fetchone()
            promoted_this_quarter = promoted_row[0] if promoted_row else 0

            zero_citation_rows = conn.execute(
                """SELECT id, title FROM ai_insights ai
                   WHERE status = 'principle'
                     AND NOT EXISTS (
                         SELECT 1 FROM rule_citations rc
                         WHERE rc.insight_id = ai.id AND rc.quarter = ?
                     )
                   ORDER BY id""",
                [quarter_str],
            ).fetchall()
        finally:
            conn.close()
    except Exception as e:
        f.logger.exception("insights_governance_report failed")
        return f.api_error_response(e, context="insights_governance_report")

    zero_citation_rules = [{"id": r[0], "title": r[1]} for r in zero_citation_rows]
    return {
        "year": year,
        "quarter": quarter,
        "quarter_label": quarter_str,
        "promoted_this_quarter": promoted_this_quarter,
        "zero_citation_rules": zero_citation_rules,
        "pairing_warning": promoted_this_quarter > 0 and len(zero_citation_rules) > 0,
        "basis": (
            "promoted_this_quarter is approximated from status='principle' AND "
            "updated_at within the quarter — ai_insights has no dedicated "
            "status-transition log, and updated_at is also refreshed by "
            "unrelated field edits, so this is an upper-bound estimate"
        ),
    }


@router.get("/insights/checklist-export")
async def checklist_export():
    """Markdown checklist export grouping rule_layer='checklist_item' insights by category.

    PRD 2026-07-07 F6: "grouped by operation type (order placement, FX,
    redemption, etc.)" — category is the closest existing field to
    "operation type" on ai_insights (there is no dedicated operation-type
    field), so grouping uses category as-is.
    """
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            rows = conn.execute(
                """SELECT COALESCE(category, 'Uncategorized') AS category, title, body
                   FROM ai_insights
                   WHERE rule_layer = 'checklist_item' AND status != 'deprecated'
                   ORDER BY category, title"""
            ).fetchall()
        finally:
            conn.close()
    except Exception as e:
        f.logger.exception("checklist_export failed")
        return f.api_error_response(e, context="checklist_export")

    lines = ["# Insight Checklist Export", ""]
    current_category = None
    for category, title, body in rows:
        if category != current_category:
            lines.append(f"## {category}")
            lines.append("")
            current_category = category
        detail = f": {body}" if body and body != title else ""
        lines.append(f"- [ ] {title}{detail}")
    if len(lines) == 2:
        lines.append("_No checklist_item insights found._")
    markdown = "\n".join(lines) + "\n"

    return StreamingResponse(io.BytesIO(markdown.encode("utf-8")), media_type="text/markdown")


@router.post("/insights/{insight_id}/validated-cases")
async def add_validated_case(insight_id: int, body: ValidatedCaseRequest):
    """Increment validated_cases and append {link, note, added_at} to validated_case_links.

    PRD 2026-07-07 F6: validated_cases is one of the two promote-gate paths
    (confidence >= 70% OR validated_cases >= 3) — each call records a link to
    the case being cited as evidence.
    """
    f = _facade()
    conn = f.duckdb.connect(f._get_db_path())
    try:
        row = conn.execute(
            "SELECT validated_case_links FROM ai_insights WHERE id = ?", [insight_id]
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Insight not found")
        try:
            existing_links = json.loads(row[0]) if row[0] else []
            if not isinstance(existing_links, list):
                existing_links = []
        except (TypeError, ValueError):
            existing_links = []
        existing_links.append({
            "link": body.link,
            "note": body.note,
            "added_at": datetime.now().isoformat(),
        })
        conn.execute(
            """UPDATE ai_insights
               SET validated_cases = COALESCE(validated_cases, 0) + 1,
                   validated_case_links = ?,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ?""",
            [json.dumps(existing_links), insight_id],
        )
        result_row = conn.execute(
            "SELECT validated_cases, validated_case_links FROM ai_insights WHERE id = ?",
            [insight_id],
        ).fetchone()
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("add_validated_case failed for insight_id=%s", insight_id)
        return f.api_error_response(e, context="add_validated_case")
    finally:
        conn.close()
    f.mark_dirty()
    return {
        "insight_id": insight_id,
        "validated_cases": result_row[0],
        "validated_case_links": json.loads(result_row[1]) if result_row[1] else [],
    }


@router.put("/insights/{insight_id}/rule-layer")
async def set_rule_layer(insight_id: int, body: RuleLayerRequest):
    """Set rule_layer to 'principle' or 'checklist_item'. 422 on any other value."""
    from src.services.ai_advisor.insight_manager import RULE_LAYER_VALUES

    f = _facade()
    if body.rule_layer not in RULE_LAYER_VALUES:
        raise HTTPException(
            status_code=422,
            detail=f"rule_layer must be one of {list(RULE_LAYER_VALUES)}, got {body.rule_layer!r}",
        )
    conn = f.duckdb.connect(f._get_db_path())
    try:
        exists = conn.execute("SELECT 1 FROM ai_insights WHERE id = ?", [insight_id]).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Insight not found")
        conn.execute(
            "UPDATE ai_insights SET rule_layer = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            [body.rule_layer, insight_id],
        )
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("set_rule_layer failed for insight_id=%s", insight_id)
        return f.api_error_response(e, context="set_rule_layer")
    finally:
        conn.close()
    f.mark_dirty()
    return {"insight_id": insight_id, "rule_layer": body.rule_layer}


@router.post("/insights/{insight_id}/citations")
async def add_citation(insight_id: int, body: CitationRequest):
    """Record a rule citation (v1 manual tick UI — PRD 2026-07-07 F6).

    quarter is derived from cited_at (now) at insert time, e.g. '2026-Q3', so
    the governance report can count citations per rule per quarter without
    re-deriving from a timestamp range on every read.
    """
    f = _facade()
    conn = f.duckdb.connect(f._get_db_path())
    try:
        exists = conn.execute("SELECT 1 FROM ai_insights WHERE id = ?", [insight_id]).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Insight not found")
        now = datetime.now()
        quarter = f"{now.year}-Q{(now.month - 1) // 3 + 1}"
        conn.execute(
            """INSERT INTO rule_citations (insight_id, memo_id, cited_at, quarter, note)
               VALUES (?, ?, ?, ?, ?)""",
            [insight_id, body.memo_id, now, quarter, body.note],
        )
        citation_id = conn.execute(
            "SELECT id FROM rule_citations WHERE insight_id = ? ORDER BY id DESC LIMIT 1",
            [insight_id],
        ).fetchone()[0]
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("add_citation failed for insight_id=%s", insight_id)
        return f.api_error_response(e, context="add_citation")
    finally:
        conn.close()
    f.mark_dirty()
    return {
        "id": citation_id,
        "insight_id": insight_id,
        "memo_id": body.memo_id,
        "quarter": quarter,
        "note": body.note,
    }


@router.get("/insights/{insight_id}/citations")
async def list_citations(insight_id: int):
    """List all rule_citations rows for a given insight."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            rows = conn.execute(
                """SELECT id, insight_id, memo_id, cited_at, quarter, note
                   FROM rule_citations WHERE insight_id = ? ORDER BY cited_at DESC""",
                [insight_id],
            ).fetchall()
        finally:
            conn.close()
    except Exception as e:
        f.logger.exception("list_citations failed for insight_id=%s", insight_id)
        return f.api_error_response(e, context="list_citations")
    return [
        {
            "id": r[0], "insight_id": r[1], "memo_id": r[2],
            "cited_at": str(r[3]), "quarter": r[4], "note": r[5],
        }
        for r in rows
    ]
