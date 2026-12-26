"""LLM-proposed strategy memo edits grounded in the latest cross-check audit."""

from __future__ import annotations

from datetime import timezone
from typing import Optional, TYPE_CHECKING

from src.services.ai_advisor._review_generator import facade

if TYPE_CHECKING:
    from src.database.connector import DatabaseConnector


def propose_memo_updates(
    db: "DatabaseConnector",
    memo_id: int,
    audit_report_id: Optional[int] = None,
    currency: Optional[str] = None,
) -> dict:
    """Generate LLM-proposed edits to a strategy memo grounded in the latest cross-check audit.

    Returns a dict with:
      proposals: list of {section, current_text, proposed_text, rationale}
      report_id: id of the persisted ai_reports row
      model_used: LLM model that generated the proposals
      memo_id: the memo that was targeted
    Returns {"error": "..."} on recoverable failures (memo not found, no audit available).
    Raises HTTPException(502) if all LLM models fail.
    """
    f = facade()
    import json as _json

    written = f.written_keys(f.context_on(db, currency))  # stored beside the proposal (T11); the prompt has no amounts

    # 1. Load the target memo
    memo_row = db.execute(
        "SELECT id, title, content FROM strategy_memos WHERE id = ? LIMIT 1",
        [memo_id],
    ).fetchone()
    if not memo_row:
        return {"error": f"memo {memo_id} not found"}

    memo_content = memo_row[2] or ""
    if not memo_content.strip():
        return {"error": f"memo {memo_id} has no content to propose updates for"}

    # 2. Load the audit (specified id, or most recent cross_check_audit)
    if audit_report_id is not None:
        audit_row = db.execute(
            "SELECT id, content_markdown FROM ai_reports WHERE id = ? AND report_type = 'cross_check_audit' LIMIT 1",
            [audit_report_id],
        ).fetchone()
    else:
        audit_row = db.execute(
            """SELECT id, content_markdown FROM ai_reports
               WHERE report_type = 'cross_check_audit'
               ORDER BY created_at DESC LIMIT 1"""
        ).fetchone()

    if not audit_row:
        return {"error": "no cross_check_audit found — run a cross-check audit first"}

    audit_lessons = audit_row[1] or ""

    # 3. Render prompt and call LLM
    prompt = f.MEMO_UPDATE_PROPOSAL_PROMPT.format(
        memo_content=memo_content,
        audit_lessons=audit_lessons,
    )

    try:
        client = f.LLMClient()
        response = client.complete(
            system_prompt="You are a precise strategy memo editor.",
            user_prompt=prompt,
            expect_json=True,
            report_type="memo_update_proposal",
        )
    except f.LLMAllModelsFailedError as exc:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=502,
            detail={"detail": "llm_unavailable", "error": str(exc)},
        )

    model_used = response.model_used
    now_str = f.datetime.now(timezone.utc).isoformat()  # tz-aware: the browser shows local time

    # 4. Parse proposals (LLM returns a JSON array). Prefer content_json: with
    # expect_json=True the client has already stripped ```json fences and repaired
    # the JSON, which a bare json.loads on the raw content would reject.
    proposals: list[dict] = []
    try:
        parsed = response.content_json
        raw = parsed if isinstance(parsed, (list, dict)) else response.content
        if isinstance(raw, list):
            proposals = raw
        elif isinstance(raw, str):
            proposals = _json.loads(raw)
        elif isinstance(raw, dict) and "proposals" in raw:
            proposals = raw["proposals"]
    except Exception as parse_err:
        f.logger.warning("propose_memo_updates: failed to parse LLM response: %s", parse_err)
        proposals = []

    # 5. Persist to ai_reports (does NOT write strategy_memos)
    report_id: Optional[int] = None
    try:
        db.execute(
            """INSERT INTO ai_reports (
                report_type, title, context_config_json, content_json,
                content_markdown, model_used
            ) VALUES (?, ?, ?, ?, ?, ?)""",
            [
                "memo_update_proposal",
                f"Memo Update Proposal — {memo_row[1] or f'Memo {memo_id}'}",
                _json.dumps({"memo_id": memo_id, "audit_report_id": audit_row[0], **written}, ensure_ascii=False),
                _json.dumps({"proposals": proposals}, ensure_ascii=False),
                _json.dumps(proposals, ensure_ascii=False, indent=2),
                model_used,
            ],
        )
        row = db.execute("SELECT id FROM ai_reports ORDER BY created_at DESC LIMIT 1").fetchone()
        report_id = row[0] if row else None
    except Exception as e:
        f.logger.error("propose_memo_updates: failed to persist to ai_reports: %s", e)

    return {
        "proposals": proposals,
        "report_id": report_id,
        "model_used": model_used,
        "memo_id": memo_id,
        "generated_at": now_str,
    }
