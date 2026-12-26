"""Dataclasses returned by the review generator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class Question:
    id: int
    question: str
    context: str  # trade background


@dataclass
class ReviewResult:
    id: Optional[int]
    report_type: str  # always "review"
    content_json: dict
    content_markdown: str
    model_used: str
    created_at: str
    period_start: Optional[str]
    period_end: Optional[str]
    usage: dict
    prompt_text: Optional[str] = None
    raw_response_text: Optional[str] = None
    context_config: Optional[dict] = None   # as stored, with the T11 written keys
    run_meta: Optional[dict] = None
