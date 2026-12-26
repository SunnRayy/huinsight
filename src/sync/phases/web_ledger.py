"""P2 for a ledger the owner keeps on the web (docs/api-specs/light-web-ledger.md §3.3 item 4).

The workbook is not read: it is no longer the source, and an old copy would write old figures back. The step is
recorded as skipped and the source never counts as "read and empty", which would zero its positions. The web
entries are compared with ``transactions``; without a difference nothing is written, so the newest holdings date
stays the day of the owner's last entry and a forgotten trade still shows as an open month.
"""
from __future__ import annotations

import logging
from typing import Optional, Tuple

from src.sync.phases._common import _record_step

logger = logging.getLogger(__name__)


def run_web_ledger_step(connector, result, reader_key: str) -> Optional[Tuple[int, int]]:
    """``(holdings, transactions)`` written, or None when the workbook is still the source."""
    from src.services.light_ledger.authority import READER_SOURCES, WEB_LEDGER_AUTHORITATIVE, web_readers
    from src.services.light_ledger.projection import project_source_to_pipeline

    if reader_key not in web_readers(connector):
        return None
    source = READER_SOURCES[reader_key]
    changed = 0
    try:
        changed = project_source_to_pipeline(connector, source, rates=result.run_rates)
    except Exception as e:
        logger.exception("web ledger projection failed for %s", source)
        result.warnings.append(f"{source} web ledger error: {str(e)}")
        _record_step(result, f"{reader_key}_web_ledger", critical=False, status="failed", error=type(e).__name__)
    _record_step(result, f"{reader_key}_reader", critical=False, status="skipped", error=WEB_LEDGER_AUTHORITATIVE)
    result.info_messages.append(
        f"{source}: kept on the web, workbook not read"
        + (f"; {changed} ledger rows brought in line with the web entries" if changed else ""))
    return 0, changed
