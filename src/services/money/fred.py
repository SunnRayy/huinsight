"""FRED H.10 transport for the rate service (docs/api-specs/fx-rate.md A2).

Endpoint order: the JSON API when ``FRED_API_KEY`` is set; otherwise, or when the API
call fails, the keyless CSV endpoint (same provider, same series). Both go through
``http_get``. A series both endpoints fail on returns an error type and no data;
nothing is ever derived from a constant or a peg.
"""
from __future__ import annotations

import csv
import io
import logging
import math
import os
from datetime import date
from typing import Dict, Optional, Tuple

from src.utils.http_client import http_get

logger = logging.getLogger(__name__)

# FRED H.10 daily series (units verified 2026-11-19 on the series pages; keyless CSV
# answered from 2019-10-25 to 2026-11-13, largest gap between published values 5 days):
#   DEXCHUS — "Chinese Yuan Renminbi to One U.S. Dollar" -> CNY per USD, used as is
#   DEXHKUS — "Hong Kong Dollars to One U.S. Dollar"      -> HKD per USD
# A '.' or empty value is an unpublished day (holiday), skipped, never stored as 0.
# see docs/architecture/data-sources.md Change Log
API_URL = "https://api.stlouisfed.org/fred/series/observations"
CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
TIMEOUT = 15
# fred.stlouisfed.org stalls requests that carry http_get's default browser User-Agent
# (read timeout on every retry, 2026-11-19) and answers a plain client UA in ~1 s.
CSV_HEADERS = {"User-Agent": "huinsight-fx/1.0"}

Observations = Dict[date, float]


def _as_date(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _keep(day: date, raw: Optional[str], start: date, end: date) -> Optional[float]:
    """A published positive finite value inside the range; anything else is None."""
    text = (raw or "").strip()
    if text in ("", "."):
        return None
    value = float(text)
    return value if math.isfinite(value) and value > 0 and start <= day <= end else None


def _fetch_api(series_id: str, start: date, end: date, key: str) -> Observations:
    response = http_get(API_URL, params={
        "series_id": series_id, "api_key": key, "file_type": "json",
        "observation_start": str(start), "observation_end": str(end),
    }, timeout=TIMEOUT)
    response.raise_for_status()
    out: Observations = {}
    for item in response.json()["observations"]:
        day = _as_date(item["date"])
        value = _keep(day, item.get("value"), start, end)
        if value is not None:
            out[day] = value
    return out


def _fetch_csv(series_id: str, start: date, end: date) -> Observations:
    response = http_get(CSV_URL, params={"id": series_id, "cosd": str(start), "coed": str(end)},
                        timeout=TIMEOUT, headers=CSV_HEADERS)
    response.raise_for_status()
    reader = csv.reader(io.StringIO(response.text))
    header = next(reader, None)
    if not header or [h.strip() for h in header] != ["observation_date", series_id]:
        raise ValueError("unexpected FRED CSV header")
    out: Observations = {}
    for line in reader:
        if len(line) < 2:
            continue
        day = _as_date(line[0])
        value = _keep(day, line[1], start, end)
        if value is not None:
            out[day] = value
    return out


def fetch_series(series_id: str, start: date, end: date
                 ) -> Tuple[Optional[Observations], Optional[str], Optional[str]]:
    """``(observations, endpoint 'api'|'csv', error type)``; observations None on failure.

    Errors are reported by exception type only: a request error's text can carry the
    API key inside the URL, so it is never logged or returned.
    """
    key = os.environ.get("FRED_API_KEY")
    if key:
        try:
            return _fetch_api(series_id, start, end, key), "api", None
        except Exception as exc:
            logger.warning("FRED API fetch of %s failed (%s); trying the keyless CSV endpoint",
                           series_id, type(exc).__name__)
    try:
        return _fetch_csv(series_id, start, end), "csv", None
    except Exception as exc:
        logger.warning("FRED fetch of %s failed on every endpoint (%s); nothing written",
                       series_id, type(exc).__name__)
        return None, None, type(exc).__name__
