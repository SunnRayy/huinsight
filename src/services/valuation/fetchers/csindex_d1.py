"""CSIndex daily rolling P/E for the D1 engine (valuation-d1-engine.md F2 steps 1–3, F5).

Unit: ``peg`` in the response is the **rolling P/E in times**, not a PEG ratio.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Sequence, Union

from src.services.valuation import d1_config as cfg
from src.services.valuation.d1_engine import RawPoint, drop_invented_first_row
from src.services.valuation.d1_errors import D1FetchError
from src.services.valuation.fetchers.d1_http import RunBudget, d1_get, json_body

logger = logging.getLogger(__name__)

# see docs/architecture/data-sources.md Change Log
CSINDEX_URL = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
_HEADERS = {"Accept": "application/json", "Referer": "https://www.csindex.com.cn/"}


def parse_rows(payload: Any) -> List[RawPoint]:
    if not isinstance(payload, dict):
        raise D1FetchError("bad_payload", "csindex: not an object")
    if payload.get("success") is False:
        raise D1FetchError("bad_payload", "csindex: success=false")
    code = payload.get("code")
    if code is not None and str(code) != "200":
        raise D1FetchError("bad_payload", f"csindex: code={code}")
    rows = payload.get("data")
    if rows is None and "data" in payload:
        return []                                  # an empty range on a successful response
    if not isinstance(rows, list):
        raise D1FetchError("bad_payload", "csindex: no data list")
    try:
        return [RawPoint(datetime.strptime(str(row["tradeDate"]), "%Y%m%d").date(), row["peg"],
                         (row["close"], row["tradingVol"])) for row in rows]
    except (KeyError, TypeError, ValueError) as exc:
        raise D1FetchError("bad_payload", f"csindex row: {type(exc).__name__}") from exc


class _Session:
    """Spaces the requests of one run: the site answers 403 when they come too fast."""

    def __init__(self, budget: RunBudget):
        self._budget = budget
        self._used = False

    def rows(self, code: str, start: date, end: date) -> List[RawPoint]:
        if self._used:
            self._budget.sleep(cfg.throttle_seconds())
        self._used = True
        response = d1_get(CSINDEX_URL, source="csindex", budget=self._budget, headers=_HEADERS,
                          params={"indexCode": code, "startDate": f"{start:%Y%m%d}", "endDate": f"{end:%Y%m%d}"},
                          limit_statuses=(403, 429), limit_waits=cfg.CSINDEX_LIMIT_WAITS)
        return drop_invented_first_row(parse_rows(json_body(response, "csindex")), start)

    def series(self, code: str, start: date, end: date) -> List[RawPoint]:
        rows = self.rows(code, start, end)
        first = rows[0].day if rows else end + timedelta(days=1)
        if first <= start + timedelta(days=cfg.CSINDEX_TRUNCATED_DAYS):
            return rows
        # A long answer can be cut at the old end. Ask for the missing years one by one; an index that is
        # simply younger returns nothing earlier, and that is its real start.
        logger.info("CSIndex %s starts %s, asked from %s: fetching the years before", code, first, start)
        earlier: List[RawPoint] = []
        segment = start
        while segment < first:
            last = min(date(segment.year, 12, 31), first - timedelta(days=1))
            earlier.extend(self.rows(code, segment, last))
            segment = last + timedelta(days=1)
        return earlier + rows


def fetch_csindex(codes: Sequence[str], start: date, end: date,
                  budget: RunBudget) -> Dict[str, Union[List[RawPoint], D1FetchError]]:
    """Every code's rows or its failure. Once the site limits us, the remaining codes are not asked."""
    session = _Session(budget)
    results: Dict[str, Union[List[RawPoint], D1FetchError]] = {}
    limited = None
    for code in codes:
        if limited is not None:
            results[code] = limited
            continue
        try:
            results[code] = session.series(code, start, end)
        except D1FetchError as exc:
            logger.warning("CSIndex %s failed: %s", code, exc)
            results[code] = exc
            if exc.code == "rate_limited":
                limited = exc
    return results
