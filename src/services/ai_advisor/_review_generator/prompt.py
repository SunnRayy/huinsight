"""The review prompt text and its context config and insight library inputs."""

from __future__ import annotations

import copy
from typing import Optional

from src.services.ai_advisor._review_generator import facade


def build_review_prompt_text(
    context_section: str,
    period_start: str,
    period_end: str,
    questions_answers: list[dict],
    trades_text: Optional[str],
    language: Optional[str] = None,
    memos_text: Optional[str] = None,
    insights_text: Optional[str] = None,
) -> str:
    """Build the final review prompt draft from the reviewed context inputs.

    ``insights_text`` is the active insight library (``load_insight_library_text``):
    the model names the ids its lessons reinforce instead of re-inventing them.

    ``memos_text`` is the strategy memos in force during the period
    (``format_review_memos``); it precedes the trades so the review reads each
    trade against the plan it executed.

    ``language`` is optional so the context-render endpoint keeps working
    unchanged; None means the default language.
    """
    f = facade()
    scaffold = f._REVIEW_SCAFFOLD.get(language or f.DEFAULT_LANGUAGE, f._REVIEW_SCAFFOLD[f.DEFAULT_LANGUAGE])

    qa_lines: list[str] = []
    for qa in questions_answers:
        q = qa.get("question", "")
        a = qa.get("answer", "")
        qa_lines.append(f"Q: {q}\nA: {a}")
    qa_block = "\n\n".join(qa_lines)

    trades_section = (
        scaffold["trades_section"].format(
            period_start=period_start, period_end=period_end, trades_text=trades_text
        )
        if trades_text
        else scaffold["no_trades_section"].format(
            period_start=period_start, period_end=period_end
        )
    )

    memos_block = f"---\n\n{memos_text}\n\n" if memos_text else ""
    insights_block = f"---\n\n{insights_text}\n\n" if insights_text else ""
    return (
        f"{context_section}\n\n"
        f"{memos_block}"
        f"{insights_block}"
        f"---\n\n{trades_section}\n\n"
        f"---\n\n{scaffold['qa_heading']}\n\n{qa_block}\n\n"
        f"{scaffold['closing']}"
    )


def load_insight_library_text(db_path: str, language: Optional[str] = None) -> str:
    """The insight library block for the review prompt; '' when unavailable."""
    f = facade()
    try:
        conn = f.connect_read_connection(db_path)
        try:
            return f.format_insight_library(conn, language)
        finally:
            conn.close()
    except Exception as e:
        f.logger.warning("Could not load the insight library (%s): %s", db_path, e)
        return ""


def review_context_config(context_config: dict) -> dict:
    """Context config for a Review: the strategy tier is replaced by the
    period-scoped memo block (``format_review_memos``), which is always sent.
    The tier's window counts back from today, not from the review period, and
    would send the same memos twice. Rule-exceptions remain Brief-only."""
    cfg = copy.deepcopy(context_config or {})
    cfg["include_rule_exceptions"] = False
    tiers = cfg.setdefault("tiers", {})
    strategy = dict(tiers.get("strategy") or {})
    strategy["enabled"] = False
    tiers["strategy"] = strategy
    return cfg
