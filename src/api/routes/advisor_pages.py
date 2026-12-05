"""AI Advisor pages: the Decisions log and the Reviews scoreboard (Program RVW WS-3/4).

Contract: ``docs/api-specs/advisor-decisions-reviews.md``. Both endpoints are pure
reads on the request's read-only connection (``get_db``); the queries live in
:mod:`src.services.advisor_pages`.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector
from src.services import advisor_pages

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/advisor", tags=["AI Advisor pages"])


def get_today() -> date:
    """The clock the verdict-window rule reads; overridden in tests."""
    return date.today()


@router.get("/decisions")
async def get_advisor_decisions(
    status: Literal["all", "awaiting", "judged"] = Query(default="all"),
    memo_id: Optional[int] = Query(default=None),
    asset_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: DatabaseConnector = Depends(get_db),
    today: date = Depends(get_today),
):
    """Every trade that is a decision, newest first, with why, verdict and links."""
    try:
        return advisor_pages.list_decisions(
            db, today=today, status=status, memo_id=memo_id,
            asset_id=asset_id, limit=limit, offset=offset,
        )
    except Exception as e:
        logger.exception("advisor/decisions GET failed")
        return api_error_response(e, context="advisor_decisions")


@router.get("/reviews/scoreboard")
async def get_advisor_reviews_scoreboard(
    months: int = Query(default=12, ge=1, le=36),
    db: DatabaseConnector = Depends(get_db),
    today: date = Depends(get_today),
):
    """Verdict scoreboard over the last ``months`` months, one hit rate."""
    try:
        return advisor_pages.scoreboard(db, today=today, months=months)
    except Exception as e:
        logger.exception("advisor/reviews/scoreboard GET failed")
        return api_error_response(e, context="advisor_reviews_scoreboard")
