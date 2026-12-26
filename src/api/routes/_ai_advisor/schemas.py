"""Pydantic request and response schemas for AI Advisor routes."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class LLMConfig(BaseModel):
    primary_model: str
    fallback_models: List[str]
    temperature: float
    max_output_tokens: int


class CreateTradeRequest(BaseModel):
    log_date: str           # YYYY-MM-DD
    asset_id: str
    asset_name: Optional[str] = None
    action: str             # "Buy" or "Sell"
    price: Optional[float] = None
    quantity: Optional[float] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    decision_reason: Optional[str] = None
    memo_id: Optional[int] = None


class BriefGenerateRequest(BaseModel):
    context_config: Dict[str, Any]
    reviewed_context_text: Optional[str] = None
    #: Narrative output language for THIS generation (the frontend's current
    #: locale). None means resolve it — see language_resolver's precedence.
    #: Scheduled generation sends nothing, which is why a persisted value exists.
    language: Optional[str] = None


class AnalyzeRequest(BaseModel):
    asset_code: str
    analysis_type: Literal["full"] = "full"  # validated, not silent


class AnalysisHistoryItem(BaseModel):
    id: int
    asset_code: str
    asset_name: Optional[str] = None
    timing_signal: Optional[str] = None
    confidence: Optional[float] = None
    created_at: str
    model_used: Optional[str] = None
    data_source: Optional[str] = None
    written_currency: str = "CNY"
    written_fx_rate: Optional[float] = None
    written_fx_as_of: Optional[str] = None


class AnalyzableAssetSearchResult(BaseModel):
    code: str
    name: Optional[str] = None
    in_portfolio: bool
    position_pct: Optional[float] = None


class ContextRenderRequest(BaseModel):
    report_type: str
    context_config: Dict[str, Any]
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    questions_answers: List[Dict[str, Any]] = Field(default_factory=list)
    #: Per-request narrative/scaffold language override (the UI's current
    #: locale). None resolves via the same precedence a real generation call
    #: uses (see `_resolved_request_language`), so this preview matches what
    #: brief/review generation would actually send the LLM.
    language: Optional[str] = None


# V5.8.0 Decision Feedback Loop — request models

class VerifyTradeRequest(BaseModel):
    verification_result: str
    verification_date: Optional[str] = None   # YYYY-MM-DD; default today
    verdict: Optional[str] = None              # explicit override; must be in VALID_VERDICTS
    expected_updated_at: Optional[str] = None  # ISO 8601 microseconds for optimistic concurrency
    # F1.2 process checks (PRD 2026-07-07) — optional, additive, accepted regardless
    # of the process_verification flag so data entry can start before the flag flips.
    authorized: Optional[bool] = None
    params_ok: Optional[bool] = None
    data_verified: Optional[bool] = None
    notes: Optional[str] = None


class ReopenVerificationRequest(BaseModel):
    expected_updated_at: Optional[str] = None  # ISO 8601 microseconds for optimistic concurrency


class ProcessChecksRequest(BaseModel):
    """F1.2 process-check toggle payload — independent of verification_status/verdict."""

    authorized: Optional[bool] = None
    params_ok: Optional[bool] = None
    data_verified: Optional[bool] = None
    notes: Optional[str] = None


class ReviewQuestionsRequest(BaseModel):
    period_start: str  # YYYY-MM-DD
    period_end: str    # YYYY-MM-DD
    language: Optional[str] = None


class ReviewGenerateRequest(BaseModel):
    questions_answers: List[Dict[str, Any]]
    period_start: str
    period_end: str
    context_config: Dict[str, Any]
    reviewed_context_text: Optional[str] = None
    language: Optional[str] = None


class UpdateReviewRequest(BaseModel):
    title: Optional[str] = None
    content_json: Optional[Dict[str, Any]] = None


class MergeGroupRequest(BaseModel):
    """Body for POST /insights/{primary_id}/merge-group (insight-reinforcement A4)."""

    member_ids: List[int]
    title: Optional[str] = Field(default=None, max_length=500)  # combined wording, may be edited


class ValidatedCaseRequest(BaseModel):
    """Body for POST /insights/{id}/validated-cases (PRD 2026-07-07 F6)."""

    link: str
    note: Optional[str] = None


class RuleLayerRequest(BaseModel):
    """Body for PUT /insights/{id}/rule-layer (PRD 2026-07-07 F6)."""

    rule_layer: str


class CitationRequest(BaseModel):
    """Body for POST /insights/{id}/citations (PRD 2026-07-07 F6)."""

    memo_id: str
    note: Optional[str] = None


class CrossCheckRequest(BaseModel):
    """Request body for the cross-check audit endpoint."""

    period_start: str   # YYYY-MM-DD
    period_end: str     # YYYY-MM-DD
    model: Optional[str] = None


class MemoProposalRequest(BaseModel):
    audit_report_id: Optional[int] = None  # omit to use most recent cross_check_audit


class ManualLinkRequest(BaseModel):
    insight_id: int
    trade_id: int
    rationale: Optional[str] = None
