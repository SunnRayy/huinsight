"""Emergency fund denominator and asset-group ratios (docs/api-specs/ratio-management.md, Section A). HTTP only."""
from __future__ import annotations

import logging
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.api.dependencies import get_db, reporting_context
from src.api.routes._db_write import write_in_thread
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector, is_transient_conflict
from src.services import ratio_management as service
from src.services.money.reporting import ReportingContext
from src.services.ratio_engine import RatioConflictError, RatioNotFoundError, RatioRequestError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ratio-management", tags=["Ratio Management"])

CONTEXT = "ratio_management"


# Untyped on purpose: the engine checks what the owner typed and answers with one of the spec's codes (A7), never
# with FastAPI's list of field errors, which the page cannot show.
class DenominatorRequest(BaseModel):
    mode: Any = None
    fixed_amount: Any = None
    fixed_currency: Any = None
    linked_asset_ids: Any = None
    notes: Any = None


class RatioGroupRequest(BaseModel):
    name: Any = None
    name_cn: Any = None
    match_asset_ids: Any = None
    match_classes: Any = None
    target_pct: Any = None
    buy_below_pct: Any = None
    sell_above_pct: Any = None
    exception_low_pct: Any = None
    exception_high_pct: Any = None
    rounding_step: Any = None
    funding_source_note: Any = None
    notes: Any = None


class NewRatioGroupRequest(RatioGroupRequest):
    group_key: Any = None


def _failed(exc: Exception):
    """Rule 12 body. The cause goes to the log only: it can hold the database path."""
    logger.exception("%s failed", CONTEXT)
    return api_error_response(exc, context=CONTEXT, status_code=503 if is_transient_conflict(exc) else 0)


async def _write(db: DatabaseConnector, work: Callable[[DatabaseConnector], Any]) -> Any:
    try:
        return await write_in_thread(db, work, refused=(RatioRequestError,))
    except RatioRequestError as exc:
        status = 404 if isinstance(exc, RatioNotFoundError) else 409 if isinstance(exc, RatioConflictError) else 422
        raise HTTPException(status_code=status, detail=exc.code) from exc
    except Exception as exc:
        return _failed(exc)


@router.get("/status")
async def get_status(db: DatabaseConnector = Depends(get_db),
                     ctx: ReportingContext = Depends(reporting_context(usd=True))):
    """The investable denominator and every ratio group, in the served currency."""
    try:
        return service.get_ratio_management_status(db, ctx=ctx)
    except Exception as exc:
        return _failed(exc)


@router.get("/settings")
async def get_settings(db: DatabaseConnector = Depends(get_db)):
    """The stored settings, and the assets and classes that can be chosen."""
    try:
        return service.get_ratio_settings(db)
    except Exception as exc:
        return _failed(exc)


@router.put("/denominator")
async def put_denominator(request: DenominatorRequest, db: DatabaseConnector = Depends(get_db)):
    """Replace the emergency fund settings."""
    return await _write(db, lambda writable: service.update_denominator_settings(writable, request.model_dump()))


@router.post("/groups", status_code=201)
async def post_group(request: NewRatioGroupRequest, db: DatabaseConnector = Depends(get_db)):
    """Create a group. 409 when its key exists."""
    return await _write(db, lambda writable: service.create_ratio_group(writable, request.model_dump()))


@router.put("/groups/{group_key}")
async def put_group(group_key: str, request: RatioGroupRequest, db: DatabaseConnector = Depends(get_db)):
    """Replace every setting of a group. 404 when there is none."""
    return await _write(db, lambda writable: service.update_ratio_group(writable, group_key, request.model_dump()))


@router.delete("/groups/{group_key}")
async def delete_group(group_key: str, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda writable: service.delete_ratio_group(writable, group_key))
