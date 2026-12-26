"""How far a ledger kept on the web is known to be complete (light-web-ledger.md §3.3 item 4, "TWR Completeness").

A workbook proves a quiet month: it was read, and it showed no trade. A web ledger proves nothing by itself, since
a trade the owner forgot looks like a month without one. So a month that ends after the cut-over is complete only
with an entry in it or after it, or with the owner's own "no activity".
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from src.services.light_ledger.authority import web_cutovers


@dataclass(frozen=True)
class WebEvidence:
    latest: Optional[date]                 # last trade, or last workbook reading before the cut-over
    complete: bool


def web_evidence(db, source: str, end: date) -> Optional[WebEvidence]:
    """For the month ending ``end``; None while the workbook is the source.

    A web entry writes a holdings row dated the day it is typed, so holdings count only when they were stored
    before the cut-over: those the reader wrote.
    """
    cutover = web_cutovers(db).get(source)
    if cutover is None:
        return None
    latest = db.execute(
        """SELECT MAX(day) FROM (
               SELECT MAX(transaction_date) AS day FROM transactions WHERE source_system = ?
               UNION ALL
               SELECT MAX(h.snapshot_date) FROM holdings h JOIN ledger_source_authority a USING (source_system)
               WHERE h.source_system = ? AND h.created_at <= a.cutover_at)""", [source, source]).fetchone()[0]
    entered = db.execute("SELECT 1 FROM transactions WHERE source_system = ? AND transaction_date > ? "
                         "AND transaction_date >= ? LIMIT 1", [source, cutover, end.replace(day=1)]).fetchone()
    return WebEvidence(latest, bool(latest and latest >= end) or (end > cutover and entered is not None))
