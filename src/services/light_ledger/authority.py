"""Who writes the Gold and RSU ledgers: the workbook reader or the web ledger, never both
(light-web-ledger.md §3.2, AGENTS.md Rules 13 and 18). Reads only.

A source without a row, and every database from before V234, is in ``excel`` mode.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Dict, Optional

from src.services.light_ledger.manual_flows_pnl import table_exists

GOLD, RSU = "Gold_Excel", "RSU_Excel"
#: The reason the pipeline records for a reader it did not run.
WEB_LEDGER_AUTHORITATIVE = "web_ledger_authoritative"


@dataclass(frozen=True)
class LedgerSource:
    source_system: str
    reader_key: str
    currency: str
    types: tuple
    quantity_tolerance: Decimal        # a cut-over mismatch from this size on is refused
    unit: str


SOURCES: Dict[str, LedgerSource] = {
    GOLD: LedgerSource(GOLD, "gold", "CNY", ("buy", "sell", "interest"), Decimal("0.01"), "克"),
    RSU: LedgerSource(RSU, "rsu", "USD", ("vest", "sell"), Decimal("0.000001"), "share"),
}
READER_SOURCES = {s.reader_key: s.source_system for s in SOURCES.values()}


def web_cutovers(db) -> Dict[str, date]:
    """``{source_system: cutover_date}`` of the sources the web ledger writes."""
    if db is None or not table_exists(db, "ledger_source_authority"):
        return {}
    return dict(db.execute(
        "SELECT source_system, cutover_date FROM ledger_source_authority WHERE mode = 'web'").fetchall())


def cutover_date(db, source_system: str) -> Optional[date]:
    """The day the web ledger took ``source_system`` over; None while the workbook is the source."""
    return web_cutovers(db).get(source_system)


def web_readers(db) -> Dict[str, date]:
    """``{reader_key: cutover_date}``, for code that knows readers by key (``gold``, ``rsu``)."""
    return {SOURCES[s].reader_key: day for s, day in web_cutovers(db).items()}
