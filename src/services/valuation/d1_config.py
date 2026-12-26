"""Series, lines, limits and timeouts of the D1 valuation engine: the only place these numbers live.

The decision lines, the veto and pause lines and the multiplier ladder below are neutral placeholders:
quartiles and a flat 1.0 multiplier. They are not a recommendation. Set your own here before you use the
gates. The valuation lines of one security (an anchor) are user data and live only in the database.
Spec: docs/api-specs/valuation-d1-engine.md.
"""
from __future__ import annotations

import operator
import os
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Dict, Optional, Tuple

TIMEZONE = "Asia/Shanghai"

# ── Method ───────────────────────────────────────────────────────────────────
WINDOW_YEARS = 10
HISTORY_KEEP_YEARS = 11            # window + 1, so a requested start never falls inside the window (F2 step 1)
SHORT_HISTORY_YEARS = 9.9
DECISION_LINES: Tuple[int, ...] = (25, 50, 75)
NEAR_PP = Fraction(1, 10)          # percentage points; exactly 0.1 away is not near
MAX_PE = 500.0                     # times; at or below 0, or above this, is a broken payload

_COMPARE = {"gt": operator.gt, "gte": operator.ge}


@dataclass(frozen=True)
class LineRule:
    """``hit(p)`` is true when the percentile is over the line. ``sources_required``: how many must agree."""

    line: int
    compare: str                   # "gt" | "gte"
    sources_required: int

    def hit(self, percentile) -> bool:
        return _COMPARE[self.compare](percentile, self.line)


CSI_VETO = LineRule(75, "gt", 1)
HSI_VETO = LineRule(75, "gte", 2)
HSI_DCA_PAUSE = LineRule(75, "gt", 2)


@dataclass(frozen=True)
class LadderStep:
    min: Optional[int]
    min_inclusive: bool
    max: Optional[int]
    max_inclusive: bool
    multiplier: float

    def holds(self, percentile: float) -> bool:
        above = self.min is None or percentile > self.min or (self.min_inclusive and percentile == self.min)
        below = self.max is None or percentile < self.max or (self.max_inclusive and percentile == self.max)
        return above and below


DCA_LADDER: Tuple[LadderStep, ...] = (
    LadderStep(None, False, None, False, 1.0),
)


# ── Readings (rows of the API) and the series stored for them ────────────────
@dataclass(frozen=True)
class ReadingConfig:
    key: str
    code: str
    name: str
    name_cn: str
    frequency: str                 # "daily" | "weekly"
    pick_rule: str                 # "auto_first" | "latest" (F3, which value is in use)
    max_age_days: int = 14
    pe_history_start: Optional[date] = None   # first date with a P/E; set only for young indexes


CSI_READINGS: Tuple[ReadingConfig, ...] = (
    ReadingConfig("csi_000300", "000300", "CSI 300", "沪深300", "daily", "auto_first"),
    ReadingConfig("csi_000905", "000905", "CSI 500", "中证500", "daily", "auto_first"),
    ReadingConfig("csi_000016", "000016", "SSE 50", "上证50", "daily", "auto_first"),
    ReadingConfig("csi_931139", "931139", "CSI Consumer 50", "中证消费50", "daily", "auto_first",
                  pe_history_start=date(2019, 3, 7)),
    ReadingConfig("csi_000510", "000510", "CSI A500", "中证A500", "daily", "auto_first",
                  pe_history_start=date(2024, 9, 3)),
)
HSI_READINGS: Tuple[ReadingConfig, ...] = (
    ReadingConfig("hsi_official", "HSI", "Hang Seng Index", "恒生指数", "daily", "latest"),
    ReadingConfig("hsi_danjuan", "HSI", "Hang Seng Index", "恒生指数", "weekly", "latest"),
)
READINGS: Dict[str, ReadingConfig] = {r.key: r for r in CSI_READINGS + HSI_READINGS}

CALENDAR_KEY = "csi_000300"
HSI_ENIU = "hsi_eniu"                              # stored series; both join into hsi_official
HSI_MONTH_END = "hsi_official_month_end"
HSI_DANJUAN = "hsi_danjuan"

# Largest accepted gap between two points inside the window, in days (F5).
MAX_GAP_DAYS: Dict[str, int] = {**{r.key: 15 for r in CSI_READINGS}, HSI_ENIU: 45, HSI_DANJUAN: 21}

# ── Hang Seng source 1 (F3) ──────────────────────────────────────────────────
HSI_OFFICIAL_TOLERANCE = Fraction(5, 100)          # P/E points between Eniu and the official month-end
HSI_OFFICIAL_LOOKBACK_DAYS = 5
HSI_MAX_MISSING_DAYS = 65                          # about three months of weekdays
HSI_MAX_MISSING_MONTHS = 0                         # monthly fallback requires continuous calendar months (B73)
HSI_MONTH_END_MAX_AGE_DAYS = 45                    # 31-day month + up to 14-day publication grace window
HSI_OFFICIAL_DAILY_SOURCE = "eniu+hsi_month_end"
HSI_OFFICIAL_MONTHLY_SOURCE = "hsi_month_end"


def auto_max_age_days(reading: ReadingConfig, latest_point_source: Optional[str]) -> int:
    """Freshness window for an automatic reading.

    Hang Seng source 1 falls back to the monthly official file when Eniu stops publishing;
    a month-end point stays fresh for ``HSI_MONTH_END_MAX_AGE_DAYS`` (45 days). Daily and
    weekly automatic readings, as well as all manual overrides, keep ``reading.max_age_days`` (14).
    """
    if reading.key == "hsi_official" and latest_point_source == HSI_OFFICIAL_MONTHLY_SOURCE:
        return HSI_MONTH_END_MAX_AGE_DAYS
    return reading.max_age_days


def auto_frequency(reading: ReadingConfig, data_source: Optional[str]) -> str:
    """Sampling frequency of an automatic reading.

    Hang Seng source 1 switches from daily (``eniu+hsi_month_end``) to pure monthly
    (``hsi_month_end``) once Eniu's daily gap exceeds ``HSI_MAX_MISSING_DAYS`` and continuous
    official month-ends cover the post-Eniu span (B73). All other readings keep ``reading.frequency``.
    """
    if reading.key == "hsi_official" and data_source == HSI_OFFICIAL_MONTHLY_SOURCE:
        return "monthly"
    return reading.frequency

# ── Storing (F6) ─────────────────────────────────────────────────────────────
MAX_REMOVALS = 5
WRITE_WAIT_SECONDS = 20.0

# ── Fetching (F5): seconds ───────────────────────────────────────────────────
RUN_BUDGET_SECONDS = 240.0
MIN_REQUEST_SECONDS = 5.0
CONNECT_TIMEOUT = 10.0
READ_TIMEOUT = {"csindex": 30.0, "eniu": 40.0, "danjuan": 20.0, "hsi": 20.0, "sec": 15.0}
RETRY_WAIT_SECONDS = 3.0
CSINDEX_LIMIT_WAITS: Tuple[float, ...] = (20.0, 60.0)
CSINDEX_TRUNCATED_DAYS = 30

# ── Refresh limits (A3) ──────────────────────────────────────────────────────
TARGETS: Tuple[str, ...] = ("csindex", "hsi", "anchors")
KEY_COOLDOWN_SECONDS = 60.0
END_DATE_MAX_DAYS = 365

# ── Anchors (F4) ─────────────────────────────────────────────────────────────
ANCHOR_METRICS: Tuple[str, ...] = ("pb_ratio",)
NEAR_INVALIDATION = Fraction(5, 100)
PRICE_STALE_DAYS = 7
REPORT_STALE_DAYS = 160
SEC_TOLERANCE = Fraction(2, 100)

# ── Text typed by the owner ──────────────────────────────────────────────────
MAX_LABEL_CHARS = 80
MAX_NOTES_CHARS = 500


def _env_number(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ[name]))
    except (KeyError, ValueError):
        return default


def throttle_seconds() -> float:
    """Pause between two CSIndex requests."""
    return _env_number("UIS_D1_THROTTLE_SECONDS", 3.0)


def forced_daily_limit() -> int:
    return int(_env_number("UIS_D1_FORCED_DAILY_LIMIT", 10))


def sec_user_agent() -> str:
    """Generic on purpose: never an owner's name or address."""
    return os.getenv("UIS_SEC_USER_AGENT") or "valuation-check/1.0"
