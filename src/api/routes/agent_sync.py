"""Agent-started sync: start a full sync and read its status (docs/api-specs/agent-sync.md).

Authentication is the X-UIS-Agent-Token header, enforced by BearerTokenMiddleware for
exactly these paths and checked again here. The sync itself is the owner's pipeline:
``sync.begin_full_sync`` claims the shared running flag and queues
``run_sync_background`` with ``trigger="agent"``, which the sync writes into its
sync_metrics_log row. That row is how the cap survives a restart.

Every read here is read-only and the connection is closed before a sync is queued.
"""
import json
import logging
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from src.api.middleware.auth import agent_token_check
from src.api.routes import sync as sync_routes
from src.database.connector import connect_readonly_with_retry, resolve_db_path

logger = logging.getLogger(__name__)

AGENT_SYNC_CAP_PER_24H = 2  # a constant, not a setting: it cannot be raised through the app
_WINDOW = timedelta(hours=24)
_MIN_DB_BYTES = 1024 * 1024  # CLAUDE.md Database Safety rule 1: DB > 1 MB ...
_MIN_HOLDINGS_ROWS = 600     # ... and holdings has 600+ rows
_STARTED_BY = {"agent": "agent", "sync": "owner"}  # sync_metrics_log.trigger -> who

# Server local clock (same as GET /sync/status); tests replace it to move time.
_now: Callable[[], datetime] = datetime.now
# Agent starts accepted by this process (lost on restart; the persisted record covers that).
_agent_starts: List[datetime] = []
# Last successful persisted read. Served only while a sync runs in this process,
# because that sync holds the read-write connection and a read-only open is refused.
_persisted_cache: Optional[dict] = None


def _require_agent(request: Request) -> None:
    """Defence in depth: the middleware already decided; re-check in case it is absent."""
    verdict = agent_token_check(request.headers)
    if verdict == "disabled":
        raise HTTPException(status_code=404, detail="Not Found")
    if verdict != "ok":
        raise HTTPException(status_code=401, detail="Unauthorized")


router = APIRouter(prefix="/agent/sync", tags=["Agent sync"], dependencies=[Depends(_require_agent)])


def _to_utc_naive(local: datetime) -> datetime:
    """Server-local naive time -> naive UTC (sync_metrics_log.recorded_at is naive UTC)."""
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _utc_naive_to_local(utc: datetime) -> datetime:
    return utc.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def _last_run(conn) -> Optional[dict]:
    """Outcome of the latest recorded sync, from sync_audit_reports (what Sync History
    reads) plus the sync_metrics_log row the same sync wrote after it (the trigger)."""
    row = conn.execute(
        """SELECT created_at, warnings, integrity_passed, integrity_total,
                  net_worth_before, net_worth_after, net_worth_change_pct, steps
           FROM sync_audit_reports WHERE report_type = 'sync'
           ORDER BY created_at DESC LIMIT 1"""
    ).fetchone()
    if row is None:
        return None
    created_at, warnings, passed, total, nw_before, nw_after, nw_pct, steps = row
    trigger = None
    if created_at is not None:
        # The sync writes its metrics row last, after the audit row: the first sync row
        # recorded at or after this audit row belongs to the same run.
        hit = conn.execute(
            """SELECT trigger FROM sync_metrics_log
               WHERE trigger IN ('sync', 'agent') AND recorded_at >= ?
               ORDER BY recorded_at, id LIMIT 1""",
            [_to_utc_naive(created_at)],
        ).fetchone()
        trigger = hit[0] if hit else None
    warnings = _json(warnings)
    steps = _json(steps)
    steps_ok = isinstance(steps, list) and all(isinstance(s, dict) for s in steps)
    gate_ran = total is not None and int(total) > 0  # 0/0 means the gate never ran
    # Both sides 0 is the diff's fallback when it failed, not a measurement.
    nw_known = nw_pct is not None and bool(nw_before or nw_after)
    return {
        "started_by": _STARTED_BY.get(trigger, "unknown"),
        "finished_at": created_at.isoformat() if created_at is not None else None,
        # SyncResult.success is False exactly when a critical step failed.
        "success": (not any(s.get("status") == "failed" and s.get("critical") for s in steps))
        if steps_ok else None,
        "warning_count": len(warnings) if isinstance(warnings, list) else None,
        "error_count": sum(1 for s in steps if s.get("status") == "failed") if steps_ok else None,
        "integrity_passed": int(passed) if gate_ran and passed is not None else None,
        "integrity_total": int(total) if gate_ran else None,
        "net_worth_moved_over_5pct": abs(float(nw_pct)) > 5.0 if nw_known else None,
    }


def _json(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def _read_persisted(conn, now: datetime) -> dict:
    rows = conn.execute(
        "SELECT recorded_at FROM sync_metrics_log WHERE trigger = 'agent' AND recorded_at > ?",
        [_to_utc_naive(now - _WINDOW)],
    ).fetchall()
    return {"agent_times": [_utc_naive_to_local(r[0]) for r in rows], "last_run": _last_run(conn)}


def _check_and_read(db_path: str, now: datetime) -> Optional[dict]:
    """Suspect-DB check, then the persisted record. None when the DB looks wrong."""
    try:
        if os.path.getsize(db_path) <= _MIN_DB_BYTES:
            return None
    except OSError:
        return None
    conn = connect_readonly_with_retry(db_path)
    try:
        if conn.execute("SELECT COUNT(*) FROM holdings").fetchone()[0] < _MIN_HOLDINGS_ROWS:
            return None
        return _read_persisted(conn, now)
    finally:
        conn.close()  # before any sync opens the database read-write


def _read_status(db_path: str, now: datetime) -> dict:
    conn = connect_readonly_with_retry(db_path)
    try:
        return _read_persisted(conn, now)
    finally:
        conn.close()


def _cap_state(now: datetime, persisted_times: List[datetime]):
    """(starts in the rolling window, when the next start is allowed or None).

    The count is the larger of this process's starts and the persisted agent runs."""
    since = now - _WINDOW
    _agent_starts[:] = [t for t in _agent_starts if t > since]
    sources = [sorted(_agent_starts), sorted(t for t in persisted_times if t > since)]
    count = max(len(s) for s in sources)
    cap = AGENT_SYNC_CAP_PER_24H
    nexts = [s[len(s) - cap] + _WINDOW for s in sources if len(s) >= cap]
    return count, (max(nexts) if nexts else None)


def _refuse(status: int, code: str, message: str, headers: Optional[dict] = None, **extra):
    logger.warning("AGENT_SYNC start refused reason=%s", code)
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, **extra}},
        headers=headers,
    )


@router.post("/start", status_code=202)
async def agent_sync_start(background_tasks: BackgroundTasks):
    """Start a full sync (all enabled sources), capped per rolling 24 hours."""
    global _persisted_cache
    current = sync_routes.current_sync()
    if current["running"]:
        return _refuse(409, "ERR_SYNC_RUNNING", "A sync is already running.",
                       started_at=current["started_at"], started_by=current["started_by"])

    now = _now()
    try:
        persisted = await run_in_threadpool(_check_and_read, resolve_db_path(), now)
    except Exception as exc:
        logger.warning("AGENT_SYNC database check failed: %s", type(exc).__name__)
        persisted = None
    if persisted is None:
        return _refuse(503, "ERR_DB_SUSPECT",
                       "The database looks wrong or could not be checked; nothing was started.")
    _persisted_cache = persisted

    # From here to the claim there is no await, so no other start can interleave.
    count, next_allowed = _cap_state(now, persisted["agent_times"])
    if count >= AGENT_SYNC_CAP_PER_24H:
        retry_after = max(1, math.ceil((next_allowed - now).total_seconds()))
        return _refuse(429, "ERR_AGENT_SYNC_CAP",
                       "Agent sync cap reached; wait or ask the owner to start a sync.",
                       headers={"Retry-After": str(retry_after)},
                       cap=AGENT_SYNC_CAP_PER_24H, next_allowed_at=next_allowed.isoformat())

    started_at = sync_routes.begin_full_sync(
        background_tasks, started_by="agent", trigger="agent", started_at=now
    )
    if started_at is None:
        current = sync_routes.current_sync()
        return _refuse(409, "ERR_SYNC_RUNNING", "A sync is already running.",
                       started_at=current["started_at"], started_by=current["started_by"])
    _agent_starts.append(now)
    count, _ = _cap_state(now, persisted["agent_times"])
    logger.warning("AGENT_SYNC start accepted reason=OK")
    return JSONResponse(status_code=202, content={
        "status": "started",
        "started_at": started_at,
        "agent_starts_last_24h": count,
        "cap": AGENT_SYNC_CAP_PER_24H,
    })


@router.get("/status")
async def agent_sync_status():
    """Running flag, how the last recorded sync ended, and how much of the cap is used."""
    global _persisted_cache
    now = _now()
    current = sync_routes.current_sync()
    if current["running"] and _persisted_cache is not None:
        persisted = _persisted_cache
    else:
        try:
            persisted = await run_in_threadpool(_read_status, resolve_db_path(), now)
        except Exception as exc:
            logger.warning("AGENT_SYNC status read failed: %s", type(exc).__name__)
            return JSONResponse(
                status_code=503,
                content={"error": {"code": "ERR_DB_BUSY",
                                   "message": "Sync status could not be read; retry later."}},
                headers={"Retry-After": "30"},
            )
        _persisted_cache = persisted
        current = sync_routes.current_sync()
    count, next_allowed = _cap_state(now, persisted["agent_times"])
    running = bool(current["running"])
    return {
        "running": running,
        "started_at": current["started_at"] if running else None,
        "started_by": current["started_by"] if running else None,
        "last_run": persisted["last_run"],
        "agent_starts_last_24h": count,
        "cap": AGENT_SYNC_CAP_PER_24H,
        "next_allowed_at": next_allowed.isoformat() if count >= AGENT_SYNC_CAP_PER_24H else None,
    }
