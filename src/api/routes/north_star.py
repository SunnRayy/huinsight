"""North Star panel API routes (PRD 2026-07-07 F3, Batch B6).

Rule 12: every route body is wrapped in try/except -> api_error_response, so
an unhandled failure never degrades to a silent [] + 200.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from src.api.dependencies import get_db, reporting_context
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector
from src.services.mistakes_proposals import dismiss_proposal, list_proposals, restore_proposal
from src.services.north_star import (
    MistakeConflictError,
    classify_flows_heuristic,
    contributions_summary,
    create_unforced_error,
    list_classified_flows,
    list_unclassified_flows,
    list_unforced_errors,
    north_star_panel,
    restore_unforced_error,
    soft_delete_unforced_error,
    tag_flow_manual,
    tag_flows_bulk,
    untag_flows,
    update_unforced_error,
)
from src.services.money.reporting import ReportingContext, build_context, ensure_context, with_envelope
from src.storage.gcs_flush import mark_dirty

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/north-star", tags=["North Star"])

_VALID_CLASSIFICATIONS = ("external_contribution", "internal_transfer", "income_reinvested")
# 'fs_cash_delta' added 2026-07-25: tag_flow_manual had supported it since
# V7.6.0, but this allowlist omitted it, so the UI's per-row Tag action 422'd on
# every FS-cash row. Full story: test_flow_tag_accepts_fs_cash_delta_source_table.
_VALID_SOURCE_TABLES = ("transactions", "income_expense_monthly", "fs_cash_delta", "manual_asset_flows")

# "All Time" window for GET /contributions — deliberately larger than any
# realistic income_expense_monthly history (78 months live as of 2026-07).
# See _resolve_contributions_window() for why this is honest, not a hack.
_CONTRIBUTIONS_ALL_HISTORY_MONTHS = 100_000


def _writable_context(writable: DatabaseConnector, ctx):
    """The request's context rebuilt on the writable connection (the read-only one it read from is
    closed by ``_open_writable``); same choice, same day, so the same served currency and rate.
    None when the route is called from Python without one (the services then default to CNY)."""
    if not isinstance(ctx, ReportingContext):
        return None
    wctx = build_context(writable, ctx.choice, usd_ready=True, today=ctx.today)
    wctx.today_rate()  # the envelope reports the request's today rate
    return wctx


def _open_writable(db: DatabaseConnector) -> DatabaseConnector:
    """Return a writable DB connection, closing the read-only one if needed."""
    if getattr(db, "read_only", False):
        db_path = db.db_path
        db.close()
        return DatabaseConnector(db_path, read_only=False)
    return db


class FlowTagRequest(BaseModel):
    source_table: str
    source_row_key: str
    classification: str
    note: Optional[str] = None


class UnforcedErrorRequest(BaseModel):
    error_date: str
    description: str
    est_cost_cny: Optional[float] = None
    root_cause: Optional[str] = None
    linked_rule: Optional[str] = None
    # Origin of an accepted proposal (docs/api-specs/mistakes-log.md, D7).
    source_type: Optional[str] = None
    source_id: Optional[int] = None
    source_key: Optional[str] = None


class FlowTagBulkItem(BaseModel):
    source_table: str
    source_row_key: str


class FlowTagBulkRequest(BaseModel):
    items: list[FlowTagBulkItem]
    classification: str


class FlowUntagRequest(BaseModel):
    items: list[FlowTagBulkItem]


class RevertClassifyRequest(BaseModel):
    ids: list[int]


class UnforcedErrorPatch(BaseModel):
    """Partial edit: only the fields present in the body are changed (model_fields_set)."""
    error_date: Optional[str] = None
    description: Optional[str] = None
    est_cost_cny: Optional[float] = None
    root_cause: Optional[str] = None
    linked_rule: Optional[str] = None


class ProposalKeyRequest(BaseModel):
    """Names one mistake proposal (dismiss and restore)."""
    source_type: str
    source_key: str


@router.get("/panel")
async def get_north_star_panel(
    monthly_contribution: float = Query(default=0.0),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """F3.5 — the composed North Star block (contributions, time-in-market,
    unforced errors, glide path). Also the quarterly-report data source.
    In R (goals-target-currency.md G7); ``monthly_contribution`` is in R (G8)."""
    try:
        panel = north_star_panel(db, monthly_contribution=monthly_contribution, ctx=ensure_context(db, ctx))
        return with_envelope(panel, ctx)
    except Exception as e:
        logger.exception("get_north_star_panel failed")
        return api_error_response(e, context="north_star_panel")


@router.post("/flows/classify")
async def run_flow_classification(
    dry_run: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
):
    """Run the F3.1 heuristic classification pass now. dry_run=true returns
    would_tag count without writing."""
    if dry_run:
        try:
            summary = classify_flows_heuristic(db, dry_run=True)
            return summary
        except Exception as e:
            logger.exception("run_flow_classification dry_run failed")
            return api_error_response(e, context="north_star_classify_dry_run")
    writable = None
    try:
        writable = _open_writable(db)
        summary = classify_flows_heuristic(writable, dry_run=False)
        mark_dirty()
        return summary
    except Exception as e:
        logger.exception("run_flow_classification failed")
        return api_error_response(e, context="north_star_classify")
    finally:
        if writable and writable is not db:
            writable.close()


@router.post("/flows/classify/revert")
async def revert_flow_classification(body: RevertClassifyRequest, db: DatabaseConnector = Depends(get_db)):
    """Revert specific heuristic-tagged rows (for Undo after auto-classify)."""
    if not body.ids:
        return {"deleted": 0}
    writable = None
    try:
        writable = _open_writable(db)
        placeholders = ", ".join("?" for _ in body.ids)
        rows_to_delete = writable.execute(
            f"SELECT id FROM cash_flow_tags WHERE id IN ({placeholders}) AND tagged_by = 'heuristic'",
            body.ids,
        ).fetchall()
        count = len(rows_to_delete)
        if count > 0:
            writable.execute(
                f"DELETE FROM cash_flow_tags WHERE id IN ({placeholders}) AND tagged_by = 'heuristic'",
                body.ids,
            )
            mark_dirty()
        return {"deleted": count}
    except Exception as e:
        logger.exception("revert_flow_classification failed")
        return api_error_response(e, context="north_star_revert_classify")
    finally:
        if writable and writable is not db:
            writable.close()


@router.get("/flows/unclassified")
async def get_unclassified_flows(
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),  # array body: envelope in headers only
):
    """Candidate flow rows with no cash_flow_tags entry yet (tagging UI); ``amount`` in R (G5.3)."""
    try:
        return list_unclassified_flows(db, ctx=ensure_context(db, ctx))
    except Exception as e:
        logger.exception("get_unclassified_flows failed")
        return api_error_response(e, context="north_star_unclassified")


@router.get("/flows/classified")
async def get_classified_flows(
    classification: Optional[str] = Query(default=None),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),  # array body: envelope in headers only
):
    """Already-tagged cash_flow_tags rows, newest flow_date first; ``amount`` in R (G5.3).

    Optional ?classification= filter (external_contribution | internal_transfer |
    income_reinvested). Returns 422 for an unrecognised classification value.
    """
    if classification is not None and classification not in _VALID_CLASSIFICATIONS:
        raise HTTPException(
            status_code=422,
            detail=f"classification must be one of {_VALID_CLASSIFICATIONS}, got {classification!r}",
        )
    try:
        return list_classified_flows(db, classification=classification, ctx=ensure_context(db, ctx))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.exception("get_classified_flows failed")
        return api_error_response(e, context="north_star_classified")


@router.put("/flows/tag/bulk")
async def put_flow_tag_bulk(
    body: FlowTagBulkRequest, db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Bulk manual tag upsert. tagged_by='manual' for every item (D6).

    Body: {"items": [{"source_table": str, "source_row_key": str}], "classification": str}
    Returns: {"tagged": n, "not_found": m} — rows whose source is missing are
    counted in not_found (not a hard error, since the UI may race with deletions).
    """
    if body.classification not in _VALID_CLASSIFICATIONS:
        raise HTTPException(
            status_code=422,
            detail=f"classification must be one of {_VALID_CLASSIFICATIONS}, got {body.classification!r}",
        )
    if not body.items:
        return with_envelope({"tagged": 0, "not_found": 0}, ctx)

    items_dicts = [{"source_table": it.source_table, "source_row_key": it.source_row_key} for it in body.items]
    writable = None
    try:
        writable = _open_writable(db)
        wctx = _writable_context(writable, ctx)
        result = tag_flows_bulk(writable, items_dicts, body.classification, ctx=wctx)
        mark_dirty()
        return with_envelope(result, wctx)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.exception("put_flow_tag_bulk failed")
        return api_error_response(e, context="north_star_tag_bulk")
    finally:
        if writable and writable is not db:
            writable.close()


@router.delete("/flows/tag")
async def delete_flow_tags(body: FlowUntagRequest, db: DatabaseConnector = Depends(get_db)):
    """Remove cash_flow_tags rows for the given (source_table, source_row_key) pairs.

    Scoped delete on the overlay table only — never touches transactions or
    income_expense_monthly. Returns {"deleted": n}.
    """
    if not body.items:
        return {"deleted": 0}

    items_dicts = [{"source_table": it.source_table, "source_row_key": it.source_row_key} for it in body.items]
    writable = None
    try:
        writable = _open_writable(db)
        result = untag_flows(writable, items_dicts)
        mark_dirty()
        return result
    except Exception as e:
        logger.exception("delete_flow_tags failed")
        return api_error_response(e, context="north_star_untag")
    finally:
        if writable and writable is not db:
            writable.close()


_CONTRIBUTIONS_WINDOW_VALUES = {"12": 12, "36": 36, "all": _CONTRIBUTIONS_ALL_HISTORY_MONTHS}


def _resolve_contributions_window(window_months: str) -> int:
    """Map the query-param string to an actual trailing-window month count.

    'all' maps to a window (_CONTRIBUTIONS_ALL_HISTORY_MONTHS) deliberately
    larger than any realistic income_expense_monthly history — Python list
    slicing (`series[-window_months:]`) is a no-op past the list length, so
    this covers the FULL ledger without any special-casing in
    contributions_summary_v2(), and window_start_month/window_end_month in
    the response still reflect the true first/last data month (honest, never
    hardcoded). Raises ValueError for anything else, turned into a 400 by
    the caller — never silently falls back to a different window.
    """
    key = (window_months or "12").strip().lower()
    if key not in _CONTRIBUTIONS_WINDOW_VALUES:
        raise ValueError(f"window_months must be one of '12', '36', 'all' (got {window_months!r})")
    return _CONTRIBUTIONS_WINDOW_VALUES[key]


@router.get("/contributions")
async def get_contributions(
    window_months: str = Query("12", description="Trailing window for investment.*/rsu.*: '12', '36', or 'all'"),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Cash-flow contribution metrics for the Cash Flow tab.

    Returns ytd_sum, trailing_12m_sum, unclassified_count, and a
    by_classification breakdown (trailing-12M sums, consistent with
    trailing_12m_sum) — these are the legacy tag-based figures and are NOT
    affected by window_months (ADR-025 §4a: retired from display, fixed
    trailing-12M/YTD always). window_months controls only investment.* and
    rsu.* (which reads its window off investment.*, see
    north_star_flows.contributions_summary docstring) — the Cash Flow tab's
    Last 12m / 36m / All Time toggle. Reuses contribution_metrics() +
    per-classification SQL.
    """
    try:
        window = _resolve_contributions_window(window_months)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        return with_envelope(contributions_summary(db, window_months=window, ctx=ensure_context(db, ctx)), ctx)
    except Exception as e:
        logger.exception("get_contributions failed")
        return api_error_response(e, context="north_star_contributions")


@router.put("/flows/tag")
async def put_flow_tag(
    body: FlowTagRequest, db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Manual tag upsert. Always tagged_by='manual' — never overwritten by
    a later heuristic run (D6)."""
    if body.classification not in _VALID_CLASSIFICATIONS:
        raise HTTPException(
            status_code=422,
            detail=f"classification must be one of {_VALID_CLASSIFICATIONS}, got {body.classification!r}",
        )
    if body.source_table not in _VALID_SOURCE_TABLES:
        raise HTTPException(
            status_code=422,
            detail=f"source_table must be one of {_VALID_SOURCE_TABLES}, got {body.source_table!r}",
        )

    writable = None
    try:
        writable = _open_writable(db)
        wctx = _writable_context(writable, ctx)
        result = tag_flow_manual(
            writable, body.source_table, body.source_row_key, body.classification, body.note, ctx=wctx,
        )
        mark_dirty()
        return with_envelope(result, wctx)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("put_flow_tag failed")
        return api_error_response(e, context="north_star_tag")
    finally:
        if writable and writable is not db:
            writable.close()


def _close_if_opened(writable: Optional[DatabaseConnector], db: DatabaseConnector) -> None:
    if writable and writable is not db:
        writable.close()


@router.patch("/unforced-errors/{error_id}")
async def patch_unforced_error(
    error_id: int,
    body: UnforcedErrorPatch,
    db: DatabaseConnector = Depends(get_db),
):
    """Edit any subset of the entry's fields (mistakes-log spec). A cost change appends to
    cost_edit_history (R2-7.5); an unchanged cost appends nothing."""
    fields = {name: getattr(body, name) for name in body.model_fields_set}
    writable = None
    try:
        writable = _open_writable(db)
        result = update_unforced_error(writable, error_id, fields)
        mark_dirty()
        return result
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("patch_unforced_error failed")
        return api_error_response(e, context="north_star_patch_unforced_error")
    finally:
        _close_if_opened(writable, db)


@router.delete("/unforced-errors/{error_id}")
async def delete_unforced_error(error_id: int, db: DatabaseConnector = Depends(get_db)):
    """Soft delete (sets deleted_at; nothing is removed). Undo: POST .../{id}/restore."""
    writable = None
    try:
        writable = _open_writable(db)
        result = soft_delete_unforced_error(writable, error_id)
        mark_dirty()
        return result
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.exception("delete_unforced_error failed")
        return api_error_response(e, context="north_star_delete_unforced_error")
    finally:
        _close_if_opened(writable, db)


# Declared before /unforced-errors/{error_id}/restore, which would otherwise take this path
# ("proposals" is not an integer id → 422).
@router.post("/unforced-errors/proposals/restore")
async def post_restore_unforced_error_proposal(
    body: ProposalKeyRequest, db: DatabaseConnector = Depends(get_db),
):
    """Undo a dismissal, so the proposal is offered again while its rule still holds (idempotent)."""
    writable = None
    try:
        writable = _open_writable(db)
        result = restore_proposal(writable, body.source_type, body.source_key)
        mark_dirty()
        return result
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.exception("restore_unforced_error_proposal failed")
        return api_error_response(e, context="north_star_restore_unforced_error_proposal")
    finally:
        _close_if_opened(writable, db)


@router.post("/unforced-errors/{error_id}/restore")
async def post_restore_unforced_error(error_id: int, db: DatabaseConnector = Depends(get_db)):
    """Undo a soft delete."""
    writable = None
    try:
        writable = _open_writable(db)
        result = restore_unforced_error(writable, error_id)
        mark_dirty()
        return result
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except MistakeConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.exception("restore_unforced_error failed")
        return api_error_response(e, context="north_star_restore_unforced_error")
    finally:
        _close_if_opened(writable, db)


@router.get("/unforced-errors/proposals")
async def get_unforced_error_proposals(db: DatabaseConnector = Depends(get_db)):
    """D7 — candidate entries derived read-only from ruled loss reviews and AI reviews, plus the
    dismissed ones; nothing is logged until the owner accepts one."""
    try:
        return list_proposals(db)
    except Exception as e:
        logger.exception("get_unforced_error_proposals failed")
        return api_error_response(e, context="north_star_unforced_error_proposals")


@router.post("/unforced-errors/proposals/dismiss")
async def post_dismiss_unforced_error_proposal(
    body: ProposalKeyRequest, db: DatabaseConnector = Depends(get_db),
):
    """Record a dismissal so the proposal is not offered again (idempotent)."""
    writable = None
    try:
        writable = _open_writable(db)
        result = dismiss_proposal(writable, body.source_type, body.source_key)
        mark_dirty()
        return result
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.exception("dismiss_unforced_error_proposal failed")
        return api_error_response(e, context="north_star_dismiss_unforced_error_proposal")
    finally:
        _close_if_opened(writable, db)


@router.get("/unforced-errors")
async def get_unforced_errors(
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),  # array body: envelope in headers only
):
    """F3.3 — the mistakes log, newest first; deleted entries excluded. ``est_cost_cny`` is as typed;
    ``est_cost_in_view`` is it in R at the mistake's date (text-outputs-currency.md T6)."""
    try:
        return list_unforced_errors(db, ctx=ensure_context(db, ctx))
    except Exception as e:
        logger.exception("get_unforced_errors failed")
        return api_error_response(e, context="north_star_unforced_errors")


@router.post("/unforced-errors")
async def post_unforced_error(body: UnforcedErrorRequest, db: DatabaseConnector = Depends(get_db)):
    """F3.3 — log a mistake, typed by hand or from an accepted proposal (source fields)."""
    writable = None
    try:
        writable = _open_writable(db)
        result = create_unforced_error(
            writable,
            error_date=body.error_date,
            description=body.description,
            est_cost_cny=body.est_cost_cny,
            root_cause=body.root_cause,
            linked_rule=body.linked_rule,
            source_type=body.source_type,
            source_id=body.source_id,
            source_key=body.source_key,
        )
        mark_dirty()
        return result
    except MistakeConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.exception("post_unforced_error failed")
        return api_error_response(e, context="north_star_unforced_error_create")
    finally:
        _close_if_opened(writable, db)
