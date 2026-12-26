"""The cross-check LLM audit and the lessons it adds to ``insights``."""

from __future__ import annotations

from datetime import date as date_type, timezone
from typing import Optional, TYPE_CHECKING

from src.services.ai_advisor._review_generator import facade

if TYPE_CHECKING:
    from src.database.connector import DatabaseConnector


def _extract_lessons_to_insights(
    db: "DatabaseConnector",
    audit_markdown: str,
    period_end: str,
    model_used: str,
    report_id: Optional[int],
) -> int:
    """Parse 'Top 3 lessons' section from audit markdown and upsert into insights(category='lesson').

    Returns the number of rows inserted.
    """
    f = facade()
    import re as _re

    # Match "## 5. Top 3 lessons" with or without bold, then grab until next ## section
    section_match = _re.search(
        r"##\s*\d*\.?\s*\*{0,2}Top 3 lessons\*{0,2}[^\n]*\n(.*?)(?=\n##\s|\Z)",
        audit_markdown,
        _re.DOTALL | _re.IGNORECASE,
    )
    if not section_match:
        return 0

    section_text = section_match.group(1)
    # Accept bullet lines ("- text", "* text") and numbered lines ("1. text", "1.  **Title:** rest")
    bullets = _re.findall(r"^[\-\*]\s+(.+)$", section_text, _re.MULTILINE)
    if not bullets:
        bullets = _re.findall(r"^\d+\.\s+(.+)$", section_text, _re.MULTILINE)
    if not bullets:
        return 0

    inserted = 0
    for lesson_text in bullets:
        lesson_text = lesson_text.strip()
        if not lesson_text:
            continue
        # Extract short title from "短标题 — 详细叙述" format (matches historical entry style)
        if " — " in lesson_text:
            title = lesson_text.split(" — ")[0].strip()[:60]
        else:
            title = lesson_text[:60]
        try:
            existing = db.execute(
                "SELECT id FROM insights WHERE title = ? AND category = 'lesson' AND insight_date = ?",
                [title, period_end],
            ).fetchone()
            if existing:
                continue
            db.execute(
                """INSERT INTO insights
                       (insight_date, insight_type, category, title, content,
                        observation_source, ai_model, verified, confidence_score)
                   VALUES (?, 'lesson', 'lesson', ?, ?, 'cross_check_audit', ?, TRUE, 0.9)""",
                [period_end, title, lesson_text, model_used],
            )
            inserted += 1
        except Exception as e:
            f.logger.warning("Failed to insert lesson into insights: %s", e)

    if inserted:
        f.logger.info("Inserted %d lesson(s) into insights from cross-check audit (period_end=%s)", inserted, period_end)
    return inserted


def generate_cross_check_audit(
    db: "DatabaseConnector",
    period_start: "date_type",
    period_end: "date_type",
    model: Optional[str] = None,
    currency: Optional[str] = None,
) -> dict:
    """Generate a cross-check LLM audit for the given period.

    ``currency`` names the reporting currency stored beside the audit (T11); the prompt holds no amounts.

    Calls build_cross_check_context(), renders CROSS_CHECK_AUDIT_PROMPT,
    calls LLMClient (primary → fallback), persists to ai_reports, and returns
    {audit_markdown, summary, model_used, generated_at, report_id}.

    Raises HTTPException(422) if context caps are exceeded.
    Raises HTTPException(502) if all LLM models fail.
    """
    f = facade()
    from fastapi import HTTPException
    import json as _json

    # 1. Build context
    written = f.written_keys(f.context_on(db, currency))
    context = f.build_cross_check_context(db, period_start, period_end)
    if "error" in context:
        err = context.get("error", "unknown")
        if err == "period_too_large":
            detail = f"Period exceeds caps: {context.get('current_days')} days > {context.get('max_days')} max — narrow the date range"
        elif err == "too_many_insights":
            detail = f"Too many insights in period: {context.get('current')} > {context.get('max_insights')} max — narrow the date range"
        elif err == "too_many_trades":
            detail = f"Too many linked trades in period: {context.get('current')} > {context.get('max_trades')} max — narrow the date range"
        else:
            detail = f"Context cap exceeded ({err}) — narrow the date range"
        raise HTTPException(status_code=422, detail=detail)

    period_start_str = str(period_start)
    period_end_str = str(period_end)

    # 2. Serialize context and render prompt, injecting past lesson style examples
    context_json_str = _json.dumps(context, ensure_ascii=False, default=str)
    try:
        style_rows = db.execute(
            """SELECT title FROM insights
               WHERE category = 'lesson'
               AND (observation_source IS NULL OR observation_source <> 'cross_check_audit')
               ORDER BY insight_date DESC, id DESC
               LIMIT 3"""
        ).fetchall()
    except Exception:
        style_rows = []
    if style_rows:
        examples = "、".join(f"「{r[0][:25]}」" for r in style_rows)
        style_hint = f"\n   参照风格示例: {examples}"
    else:
        style_hint = ""
    prompt = f.CROSS_CHECK_AUDIT_PROMPT.format(
        period_start=period_start_str,
        period_end=period_end_str,
        context_json=context_json_str,
        style_hint=style_hint,
    )

    # 3. Call LLM
    try:
        client = f.LLMClient()
        response = client.complete(
            system_prompt="You are a precise investment decision auditor.",
            user_prompt=prompt,
            expect_json=False,
            report_type="cross_check_audit",
        )
    except f.LLMAllModelsFailedError as exc:
        raise HTTPException(
            status_code=502,
            detail={"detail": "llm_unavailable", "error": str(exc)},
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail={"detail": "llm_unavailable", "error": str(exc)},
        )

    audit_markdown = response.content
    model_used = response.model_used
    now_str = f.datetime.now(timezone.utc).isoformat()  # tz-aware: the browser shows local time

    # 4. Persist to ai_reports
    context_summary = context.get("summary", {})
    report_id = f._save_cross_check_to_db(
        db=db,
        period_start=period_start_str,
        period_end=period_end_str,
        context_summary={**context_summary, **written},
        audit_markdown=audit_markdown,
        model_used=model_used,
        prompt_text=prompt,
    )

    # Auto-populate Growth Timeline from this audit's lessons
    lessons_added = f._extract_lessons_to_insights(
        db=db,
        audit_markdown=audit_markdown,
        period_end=period_end_str,
        model_used=model_used,
        report_id=report_id,
    )

    return {
        "audit_markdown": audit_markdown,
        "summary": context_summary,
        "model_used": model_used,
        "generated_at": now_str,
        "report_id": report_id,
        "lessons_added": lessons_added,
        **f.written_fields(written),
    }
