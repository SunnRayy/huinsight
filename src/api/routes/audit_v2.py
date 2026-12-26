from src.database.connector import connect_readonly_with_retry
from fastapi import APIRouter, HTTPException, Query, Response
from datetime import datetime
from typing import Optional

from src.api.dependencies import cny_by_design_context
from src.services.money.reporting import with_envelope

from src.validation.run_reader_validation import load_config
from src.validation.sync_audit import (
    get_latest_sync_audits,
    get_sync_audit_detail,
    run_on_demand_audit,
)
from src.validation.data_integrity_gate import run_integrity_checks
from dataclasses import asdict

router = APIRouter(prefix="/audit/v2", tags=["audit_v2"])

@router.get("/reports")
async def get_audit_history(response: Response = None, limit: int = 20, currency: Optional[str] = Query(None)):
    connector = connect_readonly_with_retry()
    try:
        ctx = cny_by_design_context(connector, currency, response)
        reports = get_latest_sync_audits(connector, limit)
        count_row = connector.execute("SELECT COUNT(*) FROM sync_audit_reports WHERE report_type = 'sync'").fetchone()
        total = count_row[0] if count_row else 0
        return with_envelope({"reports": reports, "total": total}, ctx)
    finally:
        connector.close()

@router.get("/latest")
async def get_latest_audit(response: Response = None, currency: Optional[str] = Query(None)):
    connector = connect_readonly_with_retry()
    try:
        ctx = cny_by_design_context(connector, currency)
        reports = get_latest_sync_audits(connector, 1)
        if reports:
            if isinstance(response, Response):  # a null body carries nothing (T9.3)
                response.headers.update(ctx.headers())
            return with_envelope(reports[0], ctx)
        return None
    finally:
        connector.close()

@router.get("/integrity")
async def get_integrity_status(response: Response = None, currency: Optional[str] = Query(None)):
    connector = connect_readonly_with_retry()
    try:
        ctx = cny_by_design_context(connector, currency, response)
        integrity_report = run_integrity_checks(connector)
        return with_envelope({
            "all_passed": integrity_report.all_passed,
            "passed_count": integrity_report.passed_count,   # verified only
            "skipped_count": integrity_report.skipped_count,
            "total_count": len(integrity_report.checks),
            "run_at": datetime.now().isoformat(),
            "checks": [
                {
                    "name": c.name,
                    "passed": c.passed,
                    "actual_value": str(c.actual_value),
                    "threshold": str(c.threshold) if c.threshold else "",
                    "details": c.details
                } for c in integrity_report.checks
            ]
        }, ctx)
    finally:
        connector.close()

@router.get("/reports/{report_id}")
async def get_audit_report(report_id: str, response: Response = None, currency: Optional[str] = Query(None)):
    connector = connect_readonly_with_retry()
    try:
        ctx = cny_by_design_context(connector, currency, response)
        report = get_sync_audit_detail(connector, report_id)
        if not report:
            raise HTTPException(status_code=404, detail="Audit report not found")
        return with_envelope(report, ctx)
    finally:
        connector.close()

@router.post("/on-demand")
async def create_on_demand_audit(response: Response = None, currency: Optional[str] = Query(None)):
    connector = connect_readonly_with_retry()
    try:
        ctx = cny_by_design_context(connector, currency, response)
        config = load_config()
        report = run_on_demand_audit(connector, config)
        return with_envelope(asdict(report), ctx)
    finally:
        connector.close()
