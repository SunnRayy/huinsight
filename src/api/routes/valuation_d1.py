"""D1 valuation percentiles and valuation anchors (docs/api-specs/valuation-d1-engine.md, Section A).

HTTP only: parse, call the domain functions, translate their errors. Every write runs in a worker thread and
marks the database dirty there, so a dropped request cannot skip it (``_db_write.write_in_thread``; the
refresh opens its own connections).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.api.dependencies import get_db
from src.api.routes._db_write import write_in_thread
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector, is_transient_conflict
from src.services.valuation import anchors, d1_service
from src.services.valuation.d1_errors import D1RateLimited, D1RefreshInProgress, D1ValidationError
from src.storage.gcs_flush import mark_dirty

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/valuation", tags=["Valuation"])

D1, ANCHORS = "valuation_d1", "valuation_anchors"
IN_PROGRESS_RETRY_SECONDS = 5


# Values the owner types are untyped here: the service checks them and answers with one of the spec's codes,
# never with FastAPI's list of field errors, which the page cannot show.
class D1RefreshRequest(BaseModel):
    force_refresh: Optional[bool] = False
    targets: Optional[List[Any]] = None
    allow_shrink: Optional[bool] = False


class D1ManualOverrideRequest(BaseModel):
    pe_ttm: Any = None
    percentile: Any = None
    as_of_date: Any = None
    source_label: Any = None
    notes: Any = None


class AnchorSettingsRequest(BaseModel):
    invalidation_threshold: Any = None
    recovery_threshold: Any = None
    historical_median: Any = None
    manual_denominator: Any = None
    denominator_as_of: Any = None
    notes: Any = None


def _rejected(exc: D1ValidationError) -> HTTPException:
    return HTTPException(status_code=404 if exc.code == "unknown_source" else 422, detail=exc.code)


def _failed(exc: Exception, context: str):
    """Rule 12 body. The cause goes to the log only: it can hold the database path."""
    logger.exception("%s failed", context)
    return api_error_response(exc, context=context, status_code=503 if is_transient_conflict(exc) else 0)


async def _write(db: DatabaseConnector, work: Callable[[DatabaseConnector], Any]) -> Any:
    return await write_in_thread(db, work, refused=(D1ValidationError,))


# ── Percentiles ──────────────────────────────────────────────────────────────

@router.get("/d1")
async def get_d1(end_date: Optional[str] = None, db: DatabaseConnector = Depends(get_db)):
    """The panel: five CSI rows, the Hang Seng block, freshness and last attempts."""
    try:
        return d1_service.get_d1_panel(db, end_date=end_date)
    except D1ValidationError as exc:
        raise _rejected(exc) from exc
    except Exception as exc:
        return _failed(exc, D1)


@router.post("/d1/refresh")
async def refresh_d1(request: Optional[D1RefreshRequest] = None, db: DatabaseConnector = Depends(get_db)):
    """Fetch, recompute and store. Answers when done (under a minute, at most about four)."""
    wanted = request or D1RefreshRequest()
    path = db.db_path
    db.close()

    def run() -> Dict[str, Any]:
        try:
            result = d1_service.refresh_d1(path, force_refresh=bool(wanted.force_refresh), targets=wanted.targets,
                                           allow_shrink=bool(wanted.allow_shrink))
        except (D1ValidationError, D1RefreshInProgress, D1RateLimited):
            raise                                       # refused before anything was written
        except Exception:
            mark_dirty()
            raise
        if result["status"] != "skipped":
            mark_dirty()                                # also when all failed: the failures are stored
        return result

    try:
        result = await asyncio.to_thread(run)
    except D1ValidationError as exc:
        raise _rejected(exc) from exc
    except D1RefreshInProgress as exc:
        raise HTTPException(status_code=409, detail="d1_refresh_in_progress",
                            headers={"Retry-After": str(IN_PROGRESS_RETRY_SECONDS)}) from exc
    except D1RateLimited as exc:
        raise HTTPException(status_code=429, detail="d1_refresh_rate_limited",
                            headers={"Retry-After": str(exc.retry_after)}) from exc
    except Exception as exc:
        return _failed(exc, D1)
    if result["status"] == "failed":
        codes = {row["key"]: row["error_code"] for row in result["results"] if row["outcome"] == "failed"}
        logger.warning("D1 refresh: every source failed: %s", codes)
        return api_error_response(RuntimeError("every source failed"), context="valuation_d1_refresh", status_code=503)
    return result


@router.put("/d1/manual-override/{source_key}")
async def put_manual_override(source_key: str, request: D1ManualOverrideRequest,
                              db: DatabaseConnector = Depends(get_db)):
    """Store the value typed for one source and data date. Returns the source's row."""
    try:
        return await _write(db, lambda writable: d1_service.set_manual_override(
            writable, source_key, pe_ttm=request.pe_ttm, percentile=request.percentile, as_of_date=request.as_of_date,
            source_label=request.source_label, notes=request.notes))
    except D1ValidationError as exc:
        raise _rejected(exc) from exc
    except Exception as exc:
        return _failed(exc, D1)


@router.delete("/d1/manual-override/{source_key}")
async def delete_manual_override(source_key: str, scope: str = "latest", db: DatabaseConnector = Depends(get_db)):
    """Clear the latest manual value of a source, or all of them with ``?scope=all``."""
    try:
        return await _write(db, lambda writable: d1_service.clear_manual_override(writable, source_key, scope=scope))
    except D1ValidationError as exc:
        raise _rejected(exc) from exc
    except Exception as exc:
        return _failed(exc, D1)


# ── Anchors ──────────────────────────────────────────────────────────────────
# ``{ticker:path}`` lets BRK/B through; the service stores it as BRK-B.

@router.get("/anchors")
async def get_anchors(db: DatabaseConnector = Depends(get_db)):
    """Every anchor with its live evaluation."""
    try:
        return anchors.get_anchors(db)
    except Exception as exc:
        return _failed(exc, ANCHORS)


@router.put("/anchors/{ticker:path}/{metric}")
async def put_anchor(ticker: str, metric: str, request: AnchorSettingsRequest, db: DatabaseConnector = Depends(get_db)):
    """Create an anchor or replace all six settings. Fetches nothing."""
    settings = {name: getattr(request, name) for name in (
        "invalidation_threshold", "recovery_threshold", "historical_median", "manual_denominator",
        "denominator_as_of", "notes")}
    try:
        return await _write(db, lambda writable: anchors.upsert_anchor(writable, ticker, metric, settings))
    except D1ValidationError as exc:
        raise _rejected(exc) from exc
    except Exception as exc:
        return _failed(exc, ANCHORS)


@router.delete("/anchors/{ticker:path}/{metric}")
async def delete_anchor(ticker: str, metric: str, db: DatabaseConnector = Depends(get_db)):
    try:
        symbol, name = anchors.check_key(ticker, metric)
        deleted = await _write(db, lambda writable: anchors.delete_anchor(writable, symbol, name))
    except D1ValidationError as exc:
        raise _rejected(exc) from exc
    except Exception as exc:
        return _failed(exc, ANCHORS)
    if not deleted:
        raise HTTPException(status_code=404, detail="anchor_not_found")
    return {"ticker": symbol, "metric": name, "deleted": True}
