"""AI Advisor → Strategy page: the Alignment tab and per-memo decision counts (Program RVW WS-6b).

Contract: ``docs/api-specs/advisor-strategy.md``. Both endpoints are pure reads on the
request's read-only connection (``get_db``); the queries live in
:mod:`src.services.advisor_strategy`. Unlike the old ``GET /strategy/alignment``, nothing
here stores a report row.
"""
from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector
from src.services import advisor_strategy

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/advisor/strategy", tags=["AI Advisor pages"])


def get_today() -> date:
    """The clock the period windows read; overridden in tests."""
    return date.today()


@router.get("/alignment")
async def get_strategy_alignment(
    days: int = Query(default=90, ge=1, le=365),
    db: DatabaseConnector = Depends(get_db),
    today: date = Depends(get_today),
):
    """Allocation vs the active risk profile, memo-linked share of decisions, trading frequency."""
    try:
        return advisor_strategy.strategy_alignment(db, today=today, days=days)
    except Exception as e:
        logger.exception("advisor/strategy/alignment GET failed")
        return api_error_response(e, context="advisor_strategy_alignment")


@router.get("/memo-decision-counts")
async def get_memo_decision_counts(db: DatabaseConnector = Depends(get_db)):
    """Decisions made under each strategy memo: ``{memo_id: count}``."""
    try:
        return advisor_strategy.memo_decision_counts(db)
    except Exception as e:
        logger.exception("advisor/strategy/memo-decision-counts GET failed")
        return api_error_response(e, context="advisor_strategy_memo_counts")
