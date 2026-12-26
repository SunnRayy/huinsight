"""Prompt configuration, preview, and reset endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from src.api.routes._settings import facade
from src.api.routes._settings.schemas import (
    PromptBlock,
    PromptPreviewRequest,
    PromptPreviewResponse,
    PromptResetRequest,
    PromptsResponse,
    PromptUpdateRequest,
)

router = APIRouter()


def _load_prompt_defaults() -> dict:
    from src.services.ai_advisor.prompts import (  # noqa: PLC0415
        _DEFAULT_BRIEF_INSTRUCTIONS,
        _DEFAULT_REVIEW_INSTRUCTIONS,
        _DEFAULT_REVIEW_QUESTIONS,
        _DEFAULT_SHARED_PERSONA_EDITABLE,
    )
    return {
        "shared_persona": _DEFAULT_SHARED_PERSONA_EDITABLE,
        "brief_instructions": _DEFAULT_BRIEF_INSTRUCTIONS,
        "review_instructions": _DEFAULT_REVIEW_INSTRUCTIONS,
        "review_questions": _DEFAULT_REVIEW_QUESTIONS,
    }


def _build_prompts_response(prompts_cfg: dict, using_defaults: bool) -> PromptsResponse:
    defaults = facade()._load_prompt_defaults()

    def _block(key: str) -> PromptBlock:
        cfg = prompts_cfg.get(key, {})
        return PromptBlock(
            text=cfg.get("text", defaults[key]),
            version=cfg.get("version", 0) or 0,
            updated_at=cfg.get("updated_at"),
        )

    return PromptsResponse(
        shared_persona=_block("shared_persona"),
        brief_instructions=_block("brief_instructions"),
        review_instructions=_block("review_instructions"),
        review_questions=_block("review_questions"),
        using_defaults=using_defaults,
    )


@router.get("/prompts", response_model=PromptsResponse)
def get_prompts():
    """Return current prompt blocks from settings.yaml (or defaults if not configured)."""
    f = facade()
    settings = f.settings_manager.load_settings()
    prompts_cfg = settings.get("prompts", {})
    if not prompts_cfg:
        using_defaults = True
    else:
        # using_defaults only if all 4 blocks are at version 0 (never customized)
        using_defaults = all(
            prompts_cfg.get(key, {}).get("version", 0) == 0
            for key in ("shared_persona", "brief_instructions", "review_instructions", "review_questions")
        )
    return f._build_prompts_response(prompts_cfg, using_defaults)


@router.put("/prompts", response_model=PromptsResponse)
def update_prompts(req: PromptUpdateRequest):
    """Save prompt block updates. Only keys present (and non-null) are updated."""
    f = facade()
    updates = {
        k: v for k, v in req.model_dump().items() if v is not None
    }
    try:
        saved = f.settings_manager.save_prompts(updates)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    using_defaults = all(
        saved.get(key, {}).get("version", 0) == 0
        for key in ("shared_persona", "brief_instructions", "review_instructions", "review_questions")
    )
    f.mark_dirty()
    return f._build_prompts_response(saved, using_defaults=using_defaults)


@router.post("/prompts/preview", response_model=PromptPreviewResponse)
def preview_prompt(req: PromptPreviewRequest):
    """Compose the full system prompt from draft edits, for preview/diff."""
    MAX_CHARS = 10_000
    for field_name, value in [("shared_persona", req.shared_persona), ("instructions", req.instructions)]:
        if value is not None and len(value) > MAX_CHARS:
            raise HTTPException(
                status_code=422,
                detail=f"Field '{field_name}' exceeds maximum length of {MAX_CHARS} characters",
            )

    import hashlib  # noqa: PLC0415
    from src.services.ai_advisor.prompts import (  # noqa: PLC0415
        compose_brief_prompt,
        compose_review_prompt,
        compose_review_questions_prompt,
        get_brief_system_prompt,
        get_review_questions_system_prompt,
        get_review_system_prompt,
    )

    f = facade()
    settings = f.settings_manager.load_settings()
    prompts_cfg = settings.get("prompts", {})
    defaults = f._load_prompt_defaults()

    def _current_text(key: str) -> str:
        return prompts_cfg.get(key, {}).get("text", defaults[key])

    if req.prompt_type == "brief":
        persona = req.shared_persona if req.shared_persona is not None else _current_text("shared_persona")
        instructions = req.instructions if req.instructions is not None else _current_text("brief_instructions")
        composed = compose_brief_prompt(persona, instructions)
        current = get_brief_system_prompt()
    elif req.prompt_type == "review":
        persona = req.shared_persona if req.shared_persona is not None else _current_text("shared_persona")
        instructions = req.instructions if req.instructions is not None else _current_text("review_instructions")
        composed = compose_review_prompt(persona, instructions)
        current = get_review_system_prompt()
    elif req.prompt_type == "review_questions":
        text = req.instructions if req.instructions is not None else _current_text("review_questions")
        composed = compose_review_questions_prompt(text)
        current = get_review_questions_system_prompt()
    else:
        raise HTTPException(status_code=422, detail=f"Unknown prompt_type: {req.prompt_type!r}")

    prompt_hash = hashlib.sha256(composed.encode()).hexdigest()
    return PromptPreviewResponse(
        composed_prompt=composed,
        current_prompt=current,
        prompt_hash=prompt_hash,
    )


@router.post("/prompts/reset", response_model=PromptsResponse)
def reset_prompts(req: PromptResetRequest):
    """Reset specified prompt blocks to hardcoded defaults (version increments)."""
    f = facade()
    try:
        saved = f.settings_manager.save_prompts({}, reset_keys=req.keys)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    using_defaults = all(
        saved.get(key, {}).get("version", 0) == 0
        for key in ("shared_persona", "brief_instructions", "review_instructions", "review_questions")
    )
    f.mark_dirty()
    return f._build_prompts_response(saved, using_defaults=using_defaults)
