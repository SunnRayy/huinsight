"""Which two syncs "since last sync" compares (docs/api-specs/since-last-sync.md A1, D2).

Candidates: ``sync_metrics_log`` rows of full syncs (``trigger`` sync or agent) whose
``metrics.fx_snapshot.as_of`` is set, newest ``id`` first. End = the newest. Start = the newest
earlier candidate whose run day (``as_of``) is before the end's (``previous_day``), else the one
just before the end (``previous_run``). Dates are the snapshot's ``as_of``, never
``metrics.snapshot_date`` (guardrail 1).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import List, Optional, Tuple

TRIGGERS = ("sync", "agent")
STARTED_BY = {"sync": "owner", "agent": "agent"}
_SCAN_LIMIT = 400


@dataclass
class SyncRow:
    id: int
    recorded_at: Optional[datetime]
    trigger: str
    metrics: dict
    snapshot: dict
    as_of: date

    def point(self) -> dict:
        rates = (self.snapshot.get("rates") or {}).get("USDCNY") or {}
        recorded = (self.recorded_at.replace(tzinfo=timezone.utc).isoformat()
                    if self.recorded_at else None)
        return {"sync_id": self.id, "recorded_at": recorded, "as_of": self.as_of.isoformat(),
                "snapshot_date": self.metrics.get("snapshot_date"),
                "started_by": STARTED_BY.get(self.trigger, "unknown"),
                "sync_audit_id": self.metrics.get("sync_audit_id"),
                "usd_cny": rates.get("rate")}


def candidates(db, limit: int = _SCAN_LIMIT) -> List[SyncRow]:
    """Full-sync rows that carry a snapshot, newest first."""
    rows = db.execute(
        "SELECT id, recorded_at, trigger, metrics FROM sync_metrics_log "
        "WHERE trigger IN (?, ?) ORDER BY id DESC LIMIT ?", [*TRIGGERS, int(limit)]).fetchall()
    out: List[SyncRow] = []
    for rid, recorded_at, trigger, metrics in rows:
        data = json.loads(metrics) if isinstance(metrics, str) else (metrics or {})
        snap = data.get("fx_snapshot") if isinstance(data, dict) else None
        if not isinstance(snap, dict) or not snap.get("as_of"):
            continue
        try:
            as_of = date.fromisoformat(str(snap["as_of"])[:10])
        except ValueError:
            continue
        out.append(SyncRow(int(rid), recorded_at, str(trigger), data, snap, as_of))
    return out


def choose_pair(rows: List[SyncRow]) -> Optional[Tuple[SyncRow, SyncRow, str]]:
    """``(start, end, start_rule)`` from newest-first candidates; None with fewer than two."""
    if len(rows) < 2:
        return None
    end = rows[0]
    for row in rows[1:]:
        if row.as_of < end.as_of:
            return row, end, "previous_day"
    return rows[1], end, "previous_run"
