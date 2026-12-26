"""D1 valuation method: pure functions, no I/O (docs/api-specs/valuation-d1-engine.md, F2 and F3).

A D1 percentile is the share of days in the past 10 years with a P/E at or below today's, on the CSI 300
trading calendar. Every D1 figure in the product comes from here. ``percentile.compute_percentile`` is a
different method (mid-rank) for the other assets and is not used.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from src.services.valuation import d1_config as cfg
from src.services.valuation.d1_errors import D1FetchError


@dataclass(frozen=True)
class RawPoint:
    """One row as the source sent it. ``fingerprint`` is (close, volume), where the source has them."""

    day: date
    pe: Any
    fingerprint: Optional[Tuple[Any, Any]] = None


@dataclass(frozen=True)
class SeriesPoint:
    day: date
    pe: float                      # times, 2 decimals


@dataclass(frozen=True)
class TradingCalendar:
    days: FrozenSet[date]
    source: str                    # "csi300" | "csi300_stored" | "majority"


@dataclass(frozen=True)
class ReadingStats:
    as_of: date
    pe: float
    percentile: float              # 0–100, 2 decimals
    count_le: int
    sample_count: int
    first_date: date
    window_start: date
    window_end: date
    actual_years: float
    is_short_history: bool


@dataclass(frozen=True)
class SeriesDiff:
    changed: List[SeriesPoint]     # new dates and changed values
    removed: List[date]
    merged: List[SeriesPoint]      # what is stored once the two are applied


@dataclass(frozen=True)
class GapBand:
    low: Fraction                  # percent
    high: Fraction
    crosses_line: bool             # the band spans the veto line or the pause line


@dataclass(frozen=True)
class HsiGates:
    veto_gate: str
    dca_pause: Optional[bool]


# ── Cleaning and calendar ────────────────────────────────────────────────────

def years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:             # 29 February
        return day.replace(year=day.year - years, day=28)


def window_start(window_end: date) -> date:
    return years_before(window_end, cfg.WINDOW_YEARS)


def history_start(run_date: date) -> date:
    """First day requested and kept: one year before the window."""
    return years_before(run_date, cfg.HISTORY_KEEP_YEARS)


def drop_invented_first_row(raw: Sequence[RawPoint], requested_start: date) -> List[RawPoint]:
    """CSIndex answers a start on a holiday with a row for that date carrying the **next** trading day's
    values. Apply to each response, before responses are joined."""
    rows = sorted(raw, key=lambda p: p.day)
    if (len(rows) > 1 and rows[0].day == requested_start and rows[0].fingerprint is not None
            and rows[0].fingerprint == rows[1].fingerprint):
        return rows[1:]
    return rows


def _pe_value(raw: Any) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise D1FetchError("bad_payload", f"P/E is not a number: {raw!r}")
    if not math.isfinite(value) or value <= 0 or value > cfg.MAX_PE:
        raise D1FetchError("bad_payload", f"P/E out of range: {raw!r}")
    return round(value, 2)


def clean_points(raw: Sequence[RawPoint], start: date, end: date, *,
                 drop_weekends: bool = True) -> List[SeriesPoint]:
    """Clip, drop empty rows, weekends and holiday filler; a bad value inside the range fails the series."""
    by_day = {p.day: p for p in raw if start <= p.day <= end}   # clip first: bad old rows must not count
    points: List[SeriesPoint] = []
    previous: Optional[Tuple[Any, Any]] = None
    for day in sorted(by_day):
        point = by_day[day]
        if point.pe is None or point.pe in ("", "-"):
            continue
        value = _pe_value(point.pe)
        if drop_weekends and day.weekday() >= 5:
            continue
        if point.fingerprint is not None and point.fingerprint == previous:
            continue               # same close and volume as the previous trading day: holiday filler
        previous = point.fingerprint
        points.append(SeriesPoint(day, value))
    return points


def _majority(series: Mapping[str, Sequence[SeriesPoint]]) -> FrozenSet[date]:
    spans = {key: (pts[0].day, pts[-1].day) for key, pts in series.items() if pts}
    days = {key: {p.day for p in pts} for key, pts in series.items() if pts}
    every = set().union(*days.values()) if days else set()
    kept = set()
    for day in every:
        covering = [key for key, (first, last) in spans.items() if first <= day <= last]
        if 2 * sum(day in days[key] for key in covering) > len(covering):
            kept.add(day)
    return frozenset(kept)


def build_calendar(series: Mapping[str, Sequence[SeriesPoint]],
                   stored_csi300: Sequence[date] = ()) -> TradingCalendar:
    """CSI 300 dates of this run; else its stored dates, with a majority vote outside them; else majority."""
    anchor = series.get(cfg.CALENDAR_KEY)
    if anchor:
        return TradingCalendar(frozenset(p.day for p in anchor), "csi300")
    majority = _majority(series)
    if not stored_csi300:
        return TradingCalendar(majority, "majority")
    first, last = min(stored_csi300), max(stored_csi300)
    outside = {day for day in majority if day < first or day > last}
    return TradingCalendar(frozenset(stored_csi300) | outside, "csi300_stored")


def apply_calendar(points: Sequence[SeriesPoint],
                   calendar: TradingCalendar) -> Tuple[List[SeriesPoint], List[date], List[date]]:
    """(kept points, dropped dates, missing dates)."""
    if not points:
        return [], [], []
    own = {p.day for p in points}
    kept = [p for p in points if p.day in calendar.days]
    dropped = sorted(own - calendar.days)
    missing = sorted(d for d in calendar.days if points[0].day <= d <= points[-1].day and d not in own)
    return kept, dropped, missing


def in_window(points: Sequence[SeriesPoint], window_end: date) -> List[SeriesPoint]:
    start = window_start(window_end)
    return [p for p in points if start <= p.day <= window_end]


def largest_gap_days(points: Sequence[SeriesPoint]) -> int:
    return max(((b.day - a.day).days for a, b in zip(points, points[1:])), default=0)


def diff_series(stored: Mapping[date, float], new: Sequence[SeriesPoint]) -> SeriesDiff:
    """What a cleaned response changes. Dates outside the response's own range are never touched."""
    if not new:
        return SeriesDiff([], [], [SeriesPoint(d, v) for d, v in sorted(stored.items())])
    fresh = {p.day: p.pe for p in new}
    first, last = new[0].day, new[-1].day
    removed = sorted(d for d in stored if first <= d <= last and d not in fresh)
    changed = [p for p in new if stored.get(p.day) != p.pe]
    merged: Dict[date, float] = {**stored, **fresh}
    for day in removed:
        del merged[day]
    return SeriesDiff(changed, removed, [SeriesPoint(d, v) for d, v in sorted(merged.items())])


# ── The reading ──────────────────────────────────────────────────────────────

def compute_reading(points: Sequence[SeriesPoint], window_end: date) -> Optional[ReadingStats]:
    """The percentile of the last value in ``[window_end − 10 years, window_end]``, both ends included.

    The window hangs on the run date (or ``end_date``), not on the last data date (F2).
    """
    window = in_window(points, window_end)
    if not window:
        return None
    current, first = window[-1], window[0]
    count_le = sum(p.pe <= current.pe for p in window)
    years = round((current.day - first.day).days / 365.25, 1)
    return ReadingStats(
        as_of=current.day, pe=current.pe, percentile=round(count_le / len(window) * 100, 2),
        count_le=count_le, sample_count=len(window), first_date=first.day,
        window_start=window_start(window_end), window_end=window_end,
        actual_years=years, is_short_history=years < cfg.SHORT_HISTORY_YEARS)


def _near(share: Fraction) -> List[int]:
    return [line for line in cfg.DECISION_LINES if abs(share - line) < cfg.NEAR_PP]


def near_decision_lines(count_le: int, sample_count: int) -> List[int]:
    """Lines under 0.1 pp away, on the exact share, so a rounded percentile cannot hide one."""
    return _near(Fraction(100 * count_le, sample_count))


def near_lines_of_percentile(percentile: float) -> List[int]:
    """The same for a typed percentile (2 decimals)."""
    return _near(Fraction(str(percentile)))


def dca_multiplier(percentile: float) -> float:
    return next(step.multiplier for step in cfg.DCA_LADDER if step.holds(percentile))


def csi_veto_gate(percentile: Optional[float]) -> str:
    if percentile is None:
        return "incomplete"
    return "vetoed" if cfg.CSI_VETO.hit(percentile) else "pass"


def starts_short(pe_history_start: Optional[date], on: date) -> bool:
    """Short history judged from the index's first P/E date, for a row with no automatic value."""
    if pe_history_start is None:
        return False
    return round((on - pe_history_start).days / 365.25, 1) < cfg.SHORT_HISTORY_YEARS


# ── Hang Seng ────────────────────────────────────────────────────────────────

def hsi_gates(first: Optional[float], second: Optional[float]) -> HsiGates:
    """Both truth tables of F3. ``None`` = no usable value. ``pass`` needs two usable values."""
    values = [v for v in (first, second) if v is not None]
    if any(cfg.HSI_VETO.hit(v) for v in values):
        veto = "vetoed"
    else:
        veto = "pass" if len(values) == cfg.HSI_VETO.sources_required else "incomplete"
    if any(not cfg.HSI_DCA_PAUSE.hit(v) for v in values):
        pause: Optional[bool] = False
    else:
        pause = True if len(values) == cfg.HSI_DCA_PAUSE.sources_required else None
    return HsiGates(veto, pause)


def splits_lines(a, b) -> bool:
    """True when the two percentiles fall on different sides of the veto line or the pause line."""
    return any(rule.hit(a) != rule.hit(b) for rule in (cfg.HSI_VETO, cfg.HSI_DCA_PAUSE))


def month_end_tail(eniu: Sequence[SeriesPoint], official: Sequence[SeriesPoint]) -> List[SeriesPoint]:
    """Official month-ends later than Eniu's last date."""
    return [p for p in official if eniu and p.day > eniu[-1].day]


def missing_weekdays(last_daily: date, tail: Sequence[SeriesPoint]) -> int:
    """Weekdays after ``last_daily`` up to the last month-end, minus the month-ends there (F3, ``m``)."""
    if not tail:
        return 0
    span = (tail[-1].day - last_daily).days
    weekdays = sum((last_daily + timedelta(days=i)).weekday() < 5 for i in range(1, span + 1))
    return max(0, weekdays - len(tail))


def gap_band(count_le: int, sample_count: int, missing: int) -> Optional[GapBand]:
    """Range of the true percentile when ``missing`` days are absent: none, or all, at or below today's."""
    if missing <= 0:
        return None
    total = sample_count + missing
    low, high = Fraction(100 * count_le, total), Fraction(100 * (count_le + missing), total)
    return GapBand(low, high, splits_lines(low, high))


@dataclass(frozen=True)
class OfficialReading:
    stats: ReadingStats
    missing_days: int              # m (missing weekdays in daily mode; 0 in pure monthly mode)
    ends_on_month_end: bool        # the last point is an official month-end, not Eniu's
    frequency: str = "daily"       # "daily" | "monthly" (B73 official month-end fallback)


def _month_index(day: date) -> int:
    return day.year * 12 + (day.month - 1)


def missing_calendar_months(points: Sequence[SeriesPoint]) -> int:
    """Count calendar months absent between consecutive points of a monthly series."""
    return sum(max(0, _month_index(b.day) - _month_index(a.day) - 1) for a, b in zip(points, points[1:]))


def _latest_by_month(points: Sequence[SeriesPoint]) -> Dict[Tuple[int, int], SeriesPoint]:
    return {(p.day.year, p.day.month): p for p in sorted(points, key=lambda p: p.day)}


def monthly_official_series(eniu: Sequence[SeriesPoint], official: Sequence[SeriesPoint],
                            window_end: date) -> List[SeriesPoint]:
    """One official-method point per calendar month in the 10-year window (official wins per month)."""
    by_month = _latest_by_month(in_window(eniu, window_end))
    by_month.update(_latest_by_month(in_window(official, window_end)))
    return sorted(by_month.values(), key=lambda p: p.day)


def official_monthly_reading(eniu: Sequence[SeriesPoint], official: Sequence[SeriesPoint],
                             window_end: date) -> Optional[OfficialReading]:
    """Pure monthly official-method reading (B73): one point per calendar month, <= HSI_MAX_MISSING_MONTHS gaps."""
    # see docs/architecture/data-sources.md Change Log
    official_win = in_window(official, window_end)
    if not official_win:
        return None
    daily_win = in_window(eniu, window_end)
    if daily_win and max(_month_index(p.day) for p in official_win) <= max(_month_index(p.day) for p in daily_win):
        return None
    monthly = monthly_official_series(daily_win, official_win, window_end)
    if not monthly or missing_calendar_months(monthly) > cfg.HSI_MAX_MISSING_MONTHS:
        return None
    if not daily_win and len(monthly) < (cfg.WINDOW_YEARS - 1) * 12:
        return None
    stats = compute_reading(monthly, window_end)
    return OfficialReading(stats, 0, True, "monthly") if stats else None


def official_reading(eniu: Sequence[SeriesPoint], official: Sequence[SeriesPoint],
                     window_end: date) -> Optional[OfficialReading]:
    """Source 1: Eniu daily plus later official month-ends, or pure monthly fallback when gap > 65 weekdays."""
    daily = in_window(eniu, window_end)
    if not daily:
        return official_monthly_reading(eniu, official, window_end)
    tail = month_end_tail(daily, in_window(official, window_end))
    missing = missing_weekdays(daily[-1].day, tail)
    if missing > cfg.HSI_MAX_MISSING_DAYS:
        monthly = official_monthly_reading(daily, official, window_end)
        if monthly is not None:
            return monthly
    stats = compute_reading(daily + tail, window_end)
    return OfficialReading(stats, missing, bool(tail), "daily") if stats else None


def official_mismatches(eniu: Sequence[SeriesPoint],
                        official: Sequence[SeriesPoint]) -> Tuple[int, List[date]]:
    """(month-ends compared, month-ends that differ by more than the tolerance)."""
    compared, wrong = 0, []
    for point in official:
        if not eniu or point.day > eniu[-1].day:
            continue
        earliest = point.day - timedelta(days=cfg.HSI_OFFICIAL_LOOKBACK_DAYS)
        near = [p for p in eniu if earliest <= p.day <= point.day]
        if not near:
            continue
        compared += 1
        if abs(Fraction(str(point.pe)) - Fraction(str(near[-1].pe))) > cfg.HSI_OFFICIAL_TOLERANCE:
            wrong.append(point.day)
    return compared, wrong


def pick_value(rule: str, auto_as_of: Optional[date], manual_as_of: Optional[date]) -> Optional[str]:
    """Which value is in use. Pass ``None`` for one that is missing, expired or unusable."""
    if auto_as_of is None or manual_as_of is None:
        return "auto" if auto_as_of is not None else "manual" if manual_as_of is not None else None
    if rule == "latest" and manual_as_of > auto_as_of:
        return "manual"
    return "auto"


# ── Published rules ──────────────────────────────────────────────────────────

def method_metadata() -> Dict[str, Any]:
    """``D1Method`` of A2, built from the constants the functions above use."""
    return {
        "window_years": cfg.WINDOW_YEARS,
        "percentile_rule": "le",
        "decision_lines": list(cfg.DECISION_LINES),
        "near_pp": float(cfg.NEAR_PP),
        "short_history_years": cfg.SHORT_HISTORY_YEARS,
        "dca_ladder": [{"min": s.min, "min_inclusive": s.min_inclusive, "max": s.max,
                        "max_inclusive": s.max_inclusive, "multiplier": s.multiplier}
                       for s in cfg.DCA_LADDER],
        "veto_rules": {name: {"line": r.line, "vetoed_when": r.compare, "sources_required": r.sources_required}
                       for name, r in (("csi", cfg.CSI_VETO), ("hsi", cfg.HSI_VETO))},
        "dca_pause_rule": {"line": cfg.HSI_DCA_PAUSE.line, "paused_when": cfg.HSI_DCA_PAUSE.compare,
                           "sources_required": cfg.HSI_DCA_PAUSE.sources_required},
    }
