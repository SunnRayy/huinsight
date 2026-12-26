"""Light web ledger: bank cash flows, gold and RSU entries, cut-over, archive (docs/api-specs/light-web-ledger.md §5).
HTTP only; the rules live in ``src/services/light_ledger``."""
from __future__ import annotations

import io
import logging
from typing import Any, Callable, Dict, Optional
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from src.api.dependencies import get_db, reporting_context
from src.api.routes._db_write import write_in_thread
from src.api.routes._errors import api_error_response
from src.api.routes.sync import current_sync
from src.database.connector import DatabaseConnector, is_transient_conflict
from src.services.light_ledger import archive_export, cutover, manual_flows, web_ledger
from src.services.light_ledger.errors import LedgerError
from src.services.light_ledger.manual_flows_view import manual_flows_payload
from src.services.money.reporting import ReportingContext, with_envelope

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/light-ledger", tags=["Light Ledger"])

CONTEXT = "light_ledger"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# Untyped on purpose: the services check what the owner typed and answer with one of the spec's codes, never with
# FastAPI's list of field errors, which the page cannot show.
class FlowRequest(BaseModel):
    asset_id: Any = None
    flow_date: Any = None
    direction: Any = None
    amount: Any = None
    currency: Any = None
    memo: Any = None


class EntryRequest(BaseModel):
    source_system: Any = None
    asset_id: Any = None
    transaction_date: Any = None
    transaction_type: Any = None
    quantity: Any = None
    unit_price: Any = None
    gross_amount: Any = None
    commission_fee: Any = None
    currency: Any = None
    account: Any = None
    tax_withheld_shares: Any = None
    bank_receipt: Any = None
    memo: Any = None


class CutoverRequest(BaseModel):
    cutover_date: Any = None
    note: Any = None
    acknowledge_mismatch: Any = None


class RevertRequest(BaseModel):
    confirm_drop_web_projection: Any = None
    note: Any = None


def _refused(exc: LedgerError) -> JSONResponse:
    return JSONResponse(status_code=exc.status,
                        content={"error": {"code": exc.code, "message": exc.message, **exc.detail}})


def _failed(exc: Exception):
    """Rule 12 body. The cause goes to the log only: it can hold the database path."""
    logger.exception("%s failed", CONTEXT)
    return api_error_response(exc, context=CONTEXT, status_code=503 if is_transient_conflict(exc) else 0)


def _read(work: Callable[[], Any]) -> Any:
    try:
        return work()
    except LedgerError as exc:
        return _refused(exc)
    except Exception as exc:
        return _failed(exc)


async def _write(db: DatabaseConnector, work: Callable[[DatabaseConnector], Dict[str, Any]]) -> Any:
    try:
        return await write_in_thread(db, work, refused=(LedgerError,))
    except LedgerError as exc:
        return _refused(exc)
    except Exception as exc:
        return _failed(exc)


def _sync_running() -> bool:
    return bool(current_sync().get("running"))


# ── bank products ────────────────────────────────────────────────────────────

@router.get("/manual-flows")
async def get_manual_flows(asset_id: Optional[str] = Query(None), db: DatabaseConnector = Depends(get_db),
                           ctx: ReportingContext = Depends(reporting_context(usd=True))):
    """Dated flows with the P&L they give, in the served currency; the flows stay in their own."""
    return _read(lambda: with_envelope(manual_flows_payload(db, ctx, asset_id), ctx))


@router.post("/manual-flows", status_code=201)
async def post_manual_flow(request: FlowRequest, db: DatabaseConnector = Depends(get_db)):
    """Record a flow. The first one of an asset also returns what it changes in the contributions."""
    return await _write(db, lambda w: manual_flows.create_flow(w, request.model_dump()))


@router.put("/manual-flows/{flow_id}")
async def put_manual_flow(flow_id: int, request: FlowRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: manual_flows.update_flow(w, flow_id, request.model_dump()))


@router.delete("/manual-flows/{flow_id}")
async def delete_manual_flow(flow_id: int, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: manual_flows.delete_flow(w, flow_id))


# ── who writes gold and RSU ──────────────────────────────────────────────────

@router.get("/authority")
async def get_authority(db: DatabaseConnector = Depends(get_db)):
    """Per ledger: workbook or web, and whether a cut-over would find the figures in agreement."""
    return _read(lambda: cutover.authority_status(db))


@router.post("/authority/{source_system}/cutover")
async def post_cutover(source_system: str, request: CutoverRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: cutover.cut_over(w, source_system, request.model_dump(), _sync_running))


@router.post("/authority/{source_system}/revert")
async def post_revert(source_system: str, request: RevertRequest = Body(default_factory=RevertRequest),
                      db: DatabaseConnector = Depends(get_db)):
    """Back to the workbook. Web entries are archived and leave the ledger."""
    return await _write(db, lambda w: cutover.revert(w, source_system, request.model_dump(), _sync_running))


# ── gold and RSU entries ─────────────────────────────────────────────────────

@router.get("/entries")
async def get_entries(source_system: Optional[str] = Query(None), asset_id: Optional[str] = Query(None),
                      db: DatabaseConnector = Depends(get_db)):
    """Entries in force, newest first, each in its own currency."""
    return _read(lambda: {"entries": web_ledger.list_entries(db, source_system, asset_id)})


@router.post("/entries", status_code=201)
async def post_entry(request: EntryRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: web_ledger.create_entry(w, request.model_dump(), _sync_running))


@router.put("/entries/{entry_id}")
async def put_entry(entry_id: int, request: EntryRequest, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: web_ledger.update_entry(w, entry_id, request.model_dump(), _sync_running))


@router.delete("/entries/{entry_id}")
async def delete_entry(entry_id: int, db: DatabaseConnector = Depends(get_db)):
    return await _write(db, lambda w: web_ledger.delete_entry(w, entry_id, _sync_running))


# ── archive ──────────────────────────────────────────────────────────────────

@router.get("/export")
async def get_export(scope: str = Query("all"), db: DatabaseConnector = Depends(get_db)):
    """The ledgers as an .xlsx file with values only."""
    def build() -> StreamingResponse:
        content, name = archive_export.build_archive_workbook(db, scope=scope)
        return StreamingResponse(io.BytesIO(content), media_type=XLSX, headers={
            "Content-Disposition": f"attachment; filename={quote(name)}", "Content-Length": str(len(content))})

    return _read(build)
