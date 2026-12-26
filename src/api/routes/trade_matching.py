"""Manual trade-to-transaction matching and trade currency endpoints (P7).

Thin HTTP router mounted under ``/ai-advisor`` (both bare and ``/api`` via
``ALL_ROUTERS`` in ``src/api/main.py``). Domain logic lives in
:mod:`src.services.trade_matching`.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from src.api.dependencies import get_db
from src.api.routes._db_write import write_in_thread
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector, is_transient_conflict
from src.services import trade_matching as service
from src.services.trade_matching import TradeMatchError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai-advisor", tags=["ai-advisor"])
_CONTEXT = "trade_matching"


class MatchTradeRequest(BaseModel):
    transaction_id: int
    expected_updated_at: Optional[str] = None


class UpdateTradeRequest(BaseModel):
    currency: str


def _domain_error(exc: TradeMatchError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message, **exc.extra}},
    )


def _internal_error(exc: Exception) -> JSONResponse:
    logger.exception("%s failed", _CONTEXT)
    return api_error_response(
        exc,
        context=_CONTEXT,
        status_code=503 if is_transient_conflict(exc) else 0,
    )


async def _write(db: DatabaseConnector, work: Callable[[DatabaseConnector], Any]) -> Any:
    try:
        return await write_in_thread(db, work, refused=(TradeMatchError,))
    except TradeMatchError as exc:
        return _domain_error(exc)
    except Exception as exc:
        return _internal_error(exc)


@router.get("/trades/{trade_id}/match-candidates")
async def get_trade_match_candidates(
    trade_id: int,
    window_days: int = Query(default=30, ge=1, le=90),
    db: DatabaseConnector = Depends(get_db),
):
    """Return candidate broker transactions for manually matching a trade."""
    try:
        return service.get_match_candidates(db, trade_id, window_days=window_days)
    except TradeMatchError as exc:
        return _domain_error(exc)
    except Exception as exc:
        return _internal_error(exc)


@router.post("/trades/{trade_id}/match")
async def post_match_trade(
    trade_id: int,
    body: MatchTradeRequest,
    db: DatabaseConnector = Depends(get_db),
):
    """Manually link a trade to an authoritative non-provisional transaction."""
    return await _write(
        db,
        lambda writable: service.match_trade_to_transaction(
            writable,
            trade_id,
            body.transaction_id,
            expected_updated_at=body.expected_updated_at,
        ),
    )


@router.patch("/trades/{trade_id}")
async def patch_trade(
    trade_id: int,
    body: UpdateTradeRequest,
    db: DatabaseConnector = Depends(get_db),
):
    """Update mutable metadata on a trade log row (currently currency)."""
    return await _write(
        db,
        lambda writable: service.update_trade_currency(writable, trade_id, body.currency),
    )
