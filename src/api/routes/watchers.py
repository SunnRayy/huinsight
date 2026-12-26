"""Thin HTTP router for Phase 2A Rules, Deadlines, Earmarks, Theses & Watchers (rules-and-watchers.md A1)."""
from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel

from src.api.dependencies import get_db, reporting_context
from src.api.routes._db_write import write_in_thread
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector, is_transient_conflict
from src.services.money.reporting import ReportingContext
from src.services.watchers import (
    WatcherConflictError,
    WatcherError,
    WatcherNotFoundError,
    WatcherValidationError,
    earmarks,
    exemptions,
    obligations,
    theses,
    valuation_reviews,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/watchers", tags=["Watchers"])

CONTEXT = "watchers"


# Untyped user fields so domain validation emits stable Section A8 error codes.
class ObligationRequest(BaseModel):
    title: Any = None
    category: Any = None
    due_date: Any = None
    remind_days_before: Any = None
    recurrence_months: Any = None
    asset_id: Any = None
    group_key: Any = None
    rule_bucket: Any = None
    target_quantity: Any = None
    notes: Any = None


class ObligationTransitionRequest(BaseModel):
    action: Any = None
    snoozed_until: Any = None
    advance_next: Any = None
    notes: Any = None


class CashEarmarkRequest(BaseModel):
    name: Any = None
    purpose: Any = None
    category: Any = None
    allocation_mode: Any = None
    asset_id: Any = None
    account_label: Any = None
    amount: Any = None
    currency: Any = None
    shares: Any = None
    status: Any = None
    deadline_date: Any = None
    obligation_id: Any = None
    notes: Any = None


class AssetThesisRequest(BaseModel):
    thesis_summary: Any = None
    invalidation_criteria: Any = None
    exit_plan: Any = None
    rule_bucket: Any = None
    next_review_date: Any = None
    review_cadence_days: Any = None
    anchor_ticker: Any = None
    source_memo_id: Any = None
    status: Any = None


class AssetThesisReviewRequest(BaseModel):
    next_review_date: Any = None


class DeviationExemptionRequest(BaseModel):
    asset_class: Any = None
    direction: Any = None
    max_exempt_drift_pp: Any = None
    reason_code: Any = None
    reason_note: Any = None
    expires_on: Any = None
    earmark_id: Any = None
    obligation_id: Any = None
    is_active: Any = None


class ValuationRulingRequest(BaseModel):
    review_id: Any = None
    asset_id: Any = None
    ruling: Any = None
    rationale: Any = None
    next_review_date: Any = None
    recheck_percentile_step: Any = None


def _failed(exc: Exception):
    logger.exception("%s failed", CONTEXT)
    return api_error_response(exc, context=CONTEXT, status_code=503 if is_transient_conflict(exc) else 0)


def _http_status(exc: WatcherError) -> int:
    if isinstance(exc, WatcherNotFoundError):
        return 404
    if isinstance(exc, WatcherConflictError):
        return 409
    return 422


def _read(work: Callable[[], Any]) -> Any:
    try:
        return work()
    except WatcherValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.code) from exc
    except Exception as exc:
        return _failed(exc)


async def _write(db: DatabaseConnector, work: Callable[[DatabaseConnector], Any]) -> Any:
    try:
        return await write_in_thread(db, work, refused=(WatcherError,))
    except WatcherError as exc:
        raise HTTPException(status_code=_http_status(exc), detail=exc.code) from exc
    except Exception as exc:
        return _failed(exc)


# ── Obligations ──────────────────────────────────────────────────────────────

@router.get("/obligations")
async def get_obligations(
    status: str = "active",
    category: Optional[str] = None,
    db: DatabaseConnector = Depends(get_db),
):
    return _read(lambda: obligations.list_obligations(db, status=status, category=category))


@router.post("/obligations", status_code=201)
async def post_obligation(request: ObligationRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: obligations.create_obligation(w, request.model_dump()))


@router.put("/obligations/{obligation_id}")
async def put_obligation(obligation_id: int, request: ObligationRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: obligations.update_obligation(w, obligation_id, request.model_dump()))


@router.post("/obligations/{obligation_id}/transition")
async def post_obligation_transition(
    obligation_id: int,
    request: ObligationTransitionRequest,
    db: DatabaseConnector = Depends(get_db),
):
    payload = request.model_dump(exclude_unset=True)
    return await _write(db, lambda w: obligations.transition_obligation(w, obligation_id, payload))


@router.delete("/obligations/{obligation_id}")
async def delete_obligation(obligation_id: int, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: obligations.delete_obligation(w, obligation_id))


# ── Cash Earmarks (Tier A Money Endpoint on GET) ─────────────────────────────

@router.get("/earmarks")
async def get_earmarks(
    status: str = "active",
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    return _read(lambda: earmarks.list_cash_earmarks(db, status=status, ctx=ctx))


@router.post("/earmarks", status_code=201)
async def post_earmark(request: CashEarmarkRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: earmarks.create_cash_earmark(w, request.model_dump()))


@router.put("/earmarks/{earmark_id}")
async def put_earmark(earmark_id: int, request: CashEarmarkRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: earmarks.update_cash_earmark(w, earmark_id, request.model_dump()))


@router.delete("/earmarks/{earmark_id}")
async def delete_earmark(earmark_id: int, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: earmarks.delete_cash_earmark(w, earmark_id))


# ── Asset Theses ─────────────────────────────────────────────────────────────

@router.get("/theses")
async def get_theses(status: str = "active", db: DatabaseConnector = Depends(get_db)):
    return _read(lambda: theses.list_asset_theses(db, status=status))


@router.post("/theses/{asset_id:path}/review")
async def post_thesis_review(
    asset_id: str,
    request: Optional[AssetThesisReviewRequest] = Body(default=None),
    db: DatabaseConnector = Depends(get_db),
):
    payload = request.model_dump() if request is not None else {}
    return await _write(db, lambda w: theses.mark_thesis_reviewed(w, asset_id, payload))


@router.put("/theses/{asset_id:path}")
async def put_thesis(asset_id: str, request: AssetThesisRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: theses.upsert_asset_thesis(w, asset_id, request.model_dump()))


@router.delete("/theses/{asset_id:path}")
async def delete_thesis(asset_id: str, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: theses.delete_asset_thesis(w, asset_id))


# ── By-Design Deviation Exemptions ───────────────────────────────────────────

@router.get("/exemptions")
async def get_exemptions(active_only: bool = False, db: DatabaseConnector = Depends(get_db)):
    return _read(lambda: exemptions.list_deviation_exemptions(db, active_only=active_only))


@router.post("/exemptions", status_code=201)
async def post_exemption(request: DeviationExemptionRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: exemptions.create_deviation_exemption(w, request.model_dump()))


@router.put("/exemptions/{exemption_id}")
async def put_exemption(exemption_id: int, request: DeviationExemptionRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: exemptions.update_deviation_exemption(w, exemption_id, request.model_dump()))


@router.delete("/exemptions/{exemption_id}")
async def delete_exemption(exemption_id: int, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: exemptions.delete_deviation_exemption(w, exemption_id))


# ── Symmetric High-Valuation Required Decisions ──────────────────────────────

@router.get("/valuation-reviews")
async def get_valuation_reviews(db: DatabaseConnector = Depends(get_db)):
    return _read(lambda: valuation_reviews.list_valuation_reviews(db))


@router.post("/valuation-reviews/scan")
async def post_valuation_reviews_scan(db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: valuation_reviews.scan_valuation_reviews(w))


@router.post("/valuation-reviews/ruling")
async def post_valuation_reviews_ruling(request: ValuationRulingRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: valuation_reviews.record_valuation_ruling(w, request.model_dump()))
