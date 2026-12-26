"""Review question generation, report generation, CRUD, and history endpoints."""

from __future__ import annotations

import dataclasses
import json
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from src.services.money.reporting import ReportingCurrencyError

from .helpers import _facade
from .schemas import ReviewGenerateRequest, ReviewQuestionsRequest, UpdateReviewRequest

router = APIRouter()

_V237_COLS = ", primary_model, fallback_used, attempted_models_json, context_sections_json, duration_ms"


def _run_meta(f, model_used, v237):
    return f.run_meta_from_row(
        model_used=model_used,
        primary_model=v237[0],
        fallback_used=v237[1],
        attempted_models_json=v237[2],
        context_sections_json=v237[3],
        duration_ms=v237[4],
    )


@router.post("/review/questions")
def generate_review_questions(request: ReviewQuestionsRequest):
    """Generate guided review questions grounded in actual trades for the period."""
    f = _facade()
    if (not_configured := f._llm_not_configured_response()) is not None:
        return not_configured
    try:
        from src.services.ai_advisor.review_generator import ReviewGenerator

        questions = ReviewGenerator().generate_questions(
            request.period_start,
            request.period_end,
            db_path=f._get_db_path(),
            language=f._resolved_request_language(request.language),
        )
        return {
            "questions": [
                {"id": q.id, "question": q.question, "context": q.context}
                for q in questions
            ]
        }
    except Exception as e:
        f.logger.exception("review/questions failed")
        return f._ai_advisor_error_response(e)


@router.post("/review/generate")
def generate_review(request: ReviewGenerateRequest, currency: Optional[str] = Query(default=None)):
    """Generate a structured review report from Q&A responses."""
    f = _facade()
    if (not_configured := f._llm_not_configured_response()) is not None:
        return not_configured
    try:
        from src.services.ai_advisor.review_generator import ReviewGenerator

        result = ReviewGenerator().generate_review(
            request.questions_answers,
            request.period_start,
            request.period_end,
            request.context_config,
            db_path=f._get_db_path(),
            reviewed_context_text=request.reviewed_context_text,
            language=f._resolved_request_language(request.language),
            currency=currency,
        )
        f.mark_dirty()
        body = dataclasses.asdict(result)
        written = f.written_fields(body.pop("context_config"))   # the stored config stays internal
        return {**body, **written}
    except ReportingCurrencyError:
        raise
    except Exception as e:
        f.logger.exception("review/generate failed")
        return f._ai_advisor_error_response(e)


@router.get("/review/latest")
async def get_latest_review():
    """Return the most recent review, or null if none exists."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            has_v237 = f._table_has_column(conn, "ai_reports", "primary_model")
            v237_cols = _V237_COLS if has_v237 else ""
            row = conn.execute(
                f"""
                SELECT id, title, model_used, created_at, content_json,
                       period_start, period_end, prompt_text, raw_response_text, context_config_json{v237_cols}
                FROM ai_reports
                WHERE report_type = 'review'
                ORDER BY created_at DESC
                LIMIT 1
                """
            ).fetchone()
        finally:
            conn.close()

        if row is None:
            return None

        v237 = row[10:] if has_v237 else (None, None, None, None, None)
        return {
            "id": row[0],
            "title": row[1],
            "model_used": row[2],
            "created_at": str(row[3]),
            # Read-time adapter — see section_ids.py.
            "content_json": f.adapt_stored_content_json(json.loads(row[4])) if row[4] else {},
            "period_start": str(row[5]) if row[5] else None,
            "period_end": str(row[6]) if row[6] else None,
            "prompt_text": row[7],
            "raw_response_text": row[8],
            "run_meta": _run_meta(f, row[2], v237),
            **f.written_fields(f._json_or_none(row[9])),
        }
    except Exception as e:
        f.logger.exception("review/latest failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/review/history")
async def get_review_history(limit: int = 20):
    """Return review history metadata (no content_json)."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            has_v237 = f._table_has_column(conn, "ai_reports", "primary_model")
            v237_cols = ", primary_model, fallback_used, duration_ms" if has_v237 else ""
            rows = conn.execute(
                f"""
                SELECT id, title, model_used, created_at, period_start, period_end, context_config_json{v237_cols}
                FROM ai_reports
                WHERE report_type = 'review'
                ORDER BY created_at DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
        finally:
            conn.close()

        return [
            {
                "id": r[0],
                "title": r[1],
                "model_used": r[2],
                "created_at": str(r[3]),
                "period_start": str(r[4]) if r[4] else None,
                "period_end": str(r[5]) if r[5] else None,
                "primary_model": r[7] if has_v237 else None,
                "fallback_used": (bool(r[8]) if r[8] is not None else None) if has_v237 else None,
                "duration_ms": (int(r[9]) if r[9] is not None else None) if has_v237 else None,
                **f.written_fields(f._json_or_none(r[6])),
            }
            for r in rows
        ]
    except Exception as e:
        f.logger.exception("review/history failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/review/{review_id}")
async def update_review(review_id: int, request: UpdateReviewRequest):
    """Update a saved review title and/or structured content."""
    from src.services.ai_advisor.review_generator import _build_content_markdown

    f = _facade()
    try:
        conn = f.duckdb.connect(f._get_db_path())
        try:
            has_v237 = f._table_has_column(conn, "ai_reports", "primary_model")
            v237_cols = _V237_COLS if has_v237 else ""
            row = conn.execute(
                f"""
                SELECT id, title, model_used, created_at, content_json, content_markdown,
                       period_start, period_end, prompt_text, raw_response_text, context_config_json{v237_cols}
                FROM ai_reports
                WHERE id = ? AND report_type = 'review'
                """,
                [review_id],
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail=f"Review {review_id} not found")

            current_title = row[1]
            stored_content_json = json.loads(row[4]) if row[4] else {}
            next_title = request.title.strip() if request.title is not None else current_title
            if not next_title:
                raise HTTPException(status_code=422, detail="title cannot be empty")

            if request.content_json is not None and not isinstance(request.content_json, dict):
                raise HTTPException(status_code=422, detail="content_json must be an object")

            # Read-time adapter, applied to BOTH directions of this endpoint:
            # an edited payload arriving from the JSON editor may still carry
            # legacy Chinese keys, and the stored row certainly may.
            #
            # What we WRITE stays faithful: a title-only edit must not silently
            # rewrite a legacy row's keys (that would be the destructive
            # migration this design explicitly avoids). Only an explicit
            # content edit writes normalized keys.
            edited_content_json = (
                f.adapt_stored_content_json(request.content_json)
                if request.content_json is not None
                else None
            )
            content_json_to_store = (
                edited_content_json if edited_content_json is not None else stored_content_json
            )
            next_content_json = (
                edited_content_json
                if edited_content_json is not None
                else f.adapt_stored_content_json(stored_content_json)
            )

            next_content_markdown = (
                # Resolved off the connection this endpoint already holds, not a
                # fresh one — the row's own database is the authority, and it
                # keeps this path from reaching for the production DB.
                _build_content_markdown(next_content_json, f._resolved_db_language(conn))
                if request.content_json is not None
                else row[5]
            )
            next_raw_response_text = (
                json.dumps(content_json_to_store, ensure_ascii=False, indent=2)
                if request.content_json is not None
                else row[9]
            )

            conn.execute(
                """
                UPDATE ai_reports
                SET title = ?, content_json = ?, content_markdown = ?, raw_response_text = ?
                WHERE id = ? AND report_type = 'review'
                """,
                [
                    next_title,
                    json.dumps(content_json_to_store, ensure_ascii=False),
                    next_content_markdown,
                    next_raw_response_text,
                    review_id,
                ],
            )
            f.mark_dirty()
        finally:
            conn.close()

        v237 = row[11:] if has_v237 else (None, None, None, None, None)
        return {
            "id": row[0],
            "title": next_title,
            "model_used": row[2],
            "created_at": str(row[3]),
            "content_json": next_content_json,
            "content_markdown": next_content_markdown,
            "period_start": str(row[6]) if row[6] else None,
            "period_end": str(row[7]) if row[7] else None,
            "prompt_text": row[8],
            "raw_response_text": next_raw_response_text,
            "run_meta": _run_meta(f, row[2], v237),
            **f.written_fields(f._json_or_none(row[10])),  # never changed by an edit (T11)
        }
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("review/%d update failed", review_id)
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/review/{review_id}", status_code=204)
async def delete_review(review_id: int):
    """Delete a saved review report and the raw insights it created.

    The review's extracted ai_insights (source_report_id = review_id) go with it
    while still 'raw'. Insights the owner promoted, or that were bridged into the
    Decision Hub (insights.observation_source = 'ai_insights:<id>'), are kept:
    they are curated knowledge, not just the deleted report's output.
    The validated cases this review added to other insights are removed, and so are
    its ai_report_trades rows (which trades it discussed).
    """
    from src.services.ai_advisor.insight_reinforcement import reverse_review

    f = _facade()
    try:
        conn = f.duckdb.connect(f._get_db_path())
        try:
            row = conn.execute(
                "SELECT id FROM ai_reports WHERE id = ? AND report_type = 'review'",
                [review_id],
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail=f"Review {review_id} not found")

            conn.execute("BEGIN TRANSACTION")
            try:
                removed = conn.execute(
                    """
                    DELETE FROM ai_insights ai
                    WHERE ai.source_report_id = ?
                      AND ai.status = 'raw'
                      AND NOT EXISTS (
                          SELECT 1 FROM insights i
                          WHERE i.observation_source = 'ai_insights:' || CAST(ai.id AS VARCHAR)
                      )
                    RETURNING ai.id
                    """,
                    [review_id],
                ).fetchall()
                # Its reinforcements were evidence from this review: take them back.
                reverse_review(conn, review_id)
                # The trades it discussed (V211) go with it (Rule 25 retention).
                conn.execute("DELETE FROM ai_report_trades WHERE report_id = ?", [review_id])
                conn.execute(
                    "DELETE FROM ai_reports WHERE id = ? AND report_type = 'review'",
                    [review_id],
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            f.logger.info("review/%d deleted with %d raw insight(s)", review_id, len(removed))
            f.mark_dirty()
        finally:
            conn.close()
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("review/%d delete failed", review_id)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/review/{review_id}")
async def get_review(review_id: int):
    """Return a specific review with debug text and period metadata."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            has_v237 = f._table_has_column(conn, "ai_reports", "primary_model")
            v237_cols = _V237_COLS if has_v237 else ""
            row = conn.execute(
                f"""
                SELECT id, title, model_used, created_at, content_json, content_markdown,
                       period_start, period_end, prompt_text, raw_response_text, context_config_json{v237_cols}
                FROM ai_reports
                WHERE id = ? AND report_type = 'review'
                """,
                [review_id],
            ).fetchone()
        finally:
            conn.close()

        if row is None:
            raise HTTPException(status_code=404, detail=f"Review {review_id} not found")

        v237 = row[11:] if has_v237 else (None, None, None, None, None)
        return {
            "id": row[0],
            "title": row[1],
            "model_used": row[2],
            "created_at": str(row[3]),
            # Read-time adapter — see section_ids.py.
            "content_json": f.adapt_stored_content_json(json.loads(row[4])) if row[4] else {},
            "content_markdown": row[5],
            "period_start": str(row[6]) if row[6] else None,
            "period_end": str(row[7]) if row[7] else None,
            "prompt_text": row[8],
            "raw_response_text": row[9],
            "run_meta": _run_meta(f, row[2], v237),
            **f.written_fields(f._json_or_none(row[10])),
        }
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("review/%d failed", review_id)
        raise HTTPException(status_code=500, detail=str(e))
