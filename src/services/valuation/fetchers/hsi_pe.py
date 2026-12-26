"""Hang Seng Index P/E from three places (valuation-d1-engine.md F3). Unit: P/E in times, everywhere.

Eniu (daily) and the Hang Seng Indexes month-ends follow the official method and join into source 1. Danjuan
(weekly) is source 2: it uses its own method and reads lower. The two sources are never merged.
"""
from __future__ import annotations

import io
import logging
from datetime import date, datetime, timedelta, timezone
from typing import List

from src.services.valuation.d1_engine import RawPoint
from src.services.valuation.d1_errors import D1FetchError
from src.services.valuation.fetchers.d1_http import RunBudget, d1_get, json_body

logger = logging.getLogger(__name__)

# see docs/architecture/data-sources.md Change Log
ENIU_URL = "https://eniu.com/chart/peindex/hkhsi/t/all"
# The name says .xls, the content is xlsx.
HSI_MONTH_END_URL = "https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/monthly/pe/hsi.xls"
DANJUAN_URL = "https://danjuanfunds.com/djapi/index_eva/pe_history/HKHSI"

_HKT = timezone(timedelta(hours=8))
_HSI_COLUMN = "Hang Seng Index"


def fetch_eniu(budget: RunBudget) -> List[RawPoint]:
    """The whole file from 1973; the caller clips it."""
    payload = json_body(d1_get(ENIU_URL, source="eniu", budget=budget), "eniu")
    try:
        days, values = payload["date"], payload["pe"]
        if len(days) != len(values):
            raise ValueError("date and pe differ in length")
        return [RawPoint(date.fromisoformat(day), value) for day, value in zip(days, values)]
    except (KeyError, TypeError, ValueError) as exc:
        raise D1FetchError("bad_payload", f"eniu: {exc}") from exc


def fetch_hsi_month_end(budget: RunBudget) -> List[RawPoint]:
    """The latest 12 official month-ends. The column is found by its heading, not by its place."""
    from openpyxl import load_workbook

    response = d1_get(HSI_MONTH_END_URL, source="hsi", budget=budget)
    try:
        sheet = load_workbook(io.BytesIO(response.content), data_only=True, read_only=True)["HSI"]
        rows = [tuple(row) for row in sheet.iter_rows(values_only=True)]
    except Exception as exc:  # openpyxl raises zipfile, KeyError, XML and type errors for a bad file
        raise D1FetchError("bad_payload", f"hsi: {type(exc).__name__}") from exc
    column = next((i for row in rows for i, cell in enumerate(row)
                   if isinstance(cell, str) and cell.strip() == _HSI_COLUMN), None)
    if column is None:
        raise D1FetchError("bad_payload", "hsi: heading not found")
    points = [RawPoint(row[0].date(), row[column]) for row in rows if row and isinstance(row[0], datetime)]
    if not points:
        raise D1FetchError("no_pe_rows", "hsi: no month-end rows")
    return points


def fetch_danjuan(budget: RunBudget) -> List[RawPoint]:
    """Weekly points plus a floating latest day. ``day=10y`` is refused by the source, so ``all``."""
    response = d1_get(DANJUAN_URL, source="danjuan", budget=budget, params={"day": "all"},
                      headers={"Referer": "https://danjuanfunds.com/"})
    payload = json_body(response, "danjuan")
    try:
        # ts: milliseconds at midnight UTC+8 of the data day
        return [RawPoint(datetime.fromtimestamp(row["ts"] / 1000, _HKT).date(), row["pe"])
                for row in payload["data"]["index_eva_pe_growths"]]
    except (KeyError, TypeError, ValueError, OverflowError, OSError) as exc:
        raise D1FetchError("bad_payload", f"danjuan: {type(exc).__name__}") from exc
