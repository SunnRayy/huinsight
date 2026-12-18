"""CN Funds ledger corrections (BACKLOG D1, docs/api-specs/cn-ledger-corrections.md).

A sync lists the CN ledger rows the workbook corrected; the owner archives them from Data Sources.
"""
import logging
from typing import Dict, List

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from src.api.dependencies import get_db, get_writable_db
from src.api.routes._errors import api_error_response
from src.config import load_config
from src.database.connector import DatabaseConnector
from src.storage.gcs_flush import mark_dirty
from src.sync.phases.cn_ledger_corrections import ArchiveRefused, archive, pending

logger = logging.getLogger(__name__)
router = APIRouter(tags=["cn-ledger"])


class ArchiveRequest(BaseModel):
    transaction_ids: List[int] = Field(min_length=1, max_length=500)
    # Old row id → the candidate the owner chose; required for each "needs_choice" row (B32).
    replacements: Dict[int, int] = Field(default_factory=dict, max_length=500)


@router.get("/data-sources/cn-ledger-corrections")
async def list_corrections(db: DatabaseConnector = Depends(get_db)):
    """Rows the CN Funds workbook corrected: what changed, or the candidates to choose from (read-only)."""
    try:
        items = pending(db)
        return {"items": items, "count": len(items)}
    except Exception as exc:
        logger.exception("cn ledger corrections list failed")
        return api_error_response(exc, context="cn_ledger_corrections")


@router.post("/data-sources/cn-ledger-corrections/archive")
async def archive_corrections(body: ArchiveRequest, db: DatabaseConnector = Depends(get_writable_db)):
    """Archive listed rows; refuses (422, nothing changed) if any id is not in the list, or an unclear
    row has no replacement chosen from its candidates."""
    try:
        count = archive(db, body.transaction_ids, body.replacements)
    except ArchiveRefused as exc:
        return JSONResponse(status_code=422, content={"error": {
            "code": "ERR_CN_LEDGER_ARCHIVE_REFUSED", "message": str(exc)[:300]}})
    except Exception as exc:
        logger.exception("cn ledger archive failed")
        return api_error_response(exc, context="cn_ledger_archive")
    try:
        from src.services.sync_metrics_log import record_sync_metrics
        record_sync_metrics(db, load_config(), trigger="cn_ledger_archive",
                            note=f"archived {count} corrected CN Funds ledger row(s)")
    except Exception:  # noqa: BLE001 — the archive is done; the log row is a record only
        logger.warning("sync log row for the CN ledger archive not written", exc_info=True)
    mark_dirty()
    return {"archived": count}
