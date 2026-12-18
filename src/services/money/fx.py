"""Dated FX rates: one store (``fx_daily``), one service. Spec: docs/api-specs/fx-rate.md A1-A4.

A rate is CNY per 1 unit of the base currency (pair ``USDCNY`` or ``HKDCNY``). Unknown is
``None``, never a constant: only ``resolve_run_rates`` falls back to the configured rate,
and says so (basis ``config_fallback``). Every function takes ``db`` (a DatabaseConnector or
a DuckDB connection) and never opens its own. Holdings writers convert through
``convert_row`` with one ``RunRates`` per sync (docs/api-specs/native-values.md A3;
``run_rates.py`` resolves and records it).
"""
from __future__ import annotations

import calendar
import logging
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Literal, Optional, Tuple

from src.services.money import fred

logger = logging.getLogger(__name__)

Pair = Literal["USDCNY", "HKDCNY"]
PAIRS: Tuple[str, ...] = ("USDCNY", "HKDCNY")
CURRENCY_PAIR = {"USD": "USDCNY", "HKD": "HKDCNY"}
LOOKBACK_DAYS = 5
FX_HISTORY_START = date(2019, 10, 25)
OFFICIAL_SOURCE = {"USDCNY": "FRED:DEXCHUS", "HKDCNY": "FRED:DEXCHUS/DEXHKUS"}
LIVE_PREFIX = "live:"
REFETCH_DAYS = 10  # incremental runs re-read this many days before the newest official row

# Series units: src/services/money/fred.py. USDCNY = DEXCHUS (CNY per USD);
# HKDCNY = DEXCHUS / DEXHKUS on the same date (CNY per HKD).
# see docs/architecture/data-sources.md Change Log
_SERIES_FOR_PAIR = {"USDCNY": ("DEXCHUS",), "HKDCNY": ("DEXCHUS", "DEXHKUS")}

_OFFICIAL_UPSERT = (
    "INSERT INTO fx_daily VALUES (?, ?, ?, ?) "
    "ON CONFLICT (date, pair) DO UPDATE SET rate = EXCLUDED.rate, source = EXCLUDED.source "
    "WHERE fx_daily.source LIKE 'live:%' OR fx_daily.source = EXCLUDED.source"
)
_LIVE_INSERT = "INSERT INTO fx_daily VALUES (?, ?, ?, ?) ON CONFLICT (date, pair) DO NOTHING"


@dataclass(frozen=True)
class FxRate:
    pair: str
    date: date
    rate: float
    source: str

    @property
    def is_live(self) -> bool:
        return self.source.startswith(LIVE_PREFIX)


@dataclass(frozen=True)
class FxChange:
    basis: Literal["1m", "ytd", "1y"]
    from_rate: FxRate
    change: float
    change_pct: float


@dataclass(frozen=True)
class RunRate:
    pair: str
    rate: float
    date: Optional[date]  # None only for basis "config_fallback"
    source: str
    basis: Literal["today", "stale", "config_fallback"]


@dataclass(frozen=True)
class RunRates:
    rates: Dict[str, RunRate]

    def for_currency(self, currency: Optional[str]) -> Optional[RunRate]:
        """RunRate for USD/HKD; None for CNY (no conversion) and for unknown currencies."""
        pair = CURRENCY_PAIR.get((currency or "").upper())
        return self.rates.get(pair) if pair else None


def _as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _today(today=None) -> date:
    return _as_date(today) if today is not None else date.today()


def _to_rate(pair: str, row) -> FxRate:
    return FxRate(pair, _as_date(row[0]), float(row[1]), str(row[2]))


# ── Lookups (read only) ──────────────────────────────────────────────────────

def rate(db, pair: str, on) -> Optional[FxRate]:
    """Newest row with ``rate > 0`` in ``[on - 5 days, on]``, any source; None = unknown."""
    day = _as_date(on)
    row = db.execute(
        "SELECT date, rate, source FROM fx_daily WHERE pair = ? AND date <= ? AND date >= ? "
        "AND rate > 0 ORDER BY date DESC LIMIT 1",
        [pair, day, day - timedelta(days=LOOKBACK_DAYS)],
    ).fetchone()
    return _to_rate(pair, row) if row else None


def daily_rates(db, pair: str, start, end) -> List[Tuple[date, Optional[FxRate]]]:
    """``rate(db, pair, day)`` for each day of ``[start, end]`` from one query (a failure raises)."""
    first, last = _as_date(start), _as_date(end)
    rows = db.execute(
        "SELECT date, rate, source FROM fx_daily WHERE pair = ? AND date >= ? AND date <= ? "
        "AND rate > 0 ORDER BY date", [pair, first - timedelta(days=LOOKBACK_DAYS), last],
    ).fetchall() if first <= last else []
    observed, out, newest, i = [_to_rate(pair, row) for row in rows], [], None, 0
    for day in (first + timedelta(days=n) for n in range((last - first).days + 1)):
        while i < len(observed) and observed[i].date <= day:
            newest, i = observed[i], i + 1
        out.append((day, newest if newest and (day - newest.date).days <= LOOKBACK_DAYS else None))
    return out


def rate_for_currency(db, currency: Optional[str], on) -> Optional[FxRate]:
    code = (currency or "").upper()
    if code == "CNY":
        return FxRate("CNYCNY", _as_date(on), 1.0, "identity")
    pair = CURRENCY_PAIR.get(code)
    return rate(db, pair, on) if pair else None


def latest(db, pair: str, as_of=None) -> Optional[FxRate]:
    """Newest row on or before ``as_of`` (default today), of any age; None = no row at all."""
    row = db.execute(
        "SELECT date, rate, source FROM fx_daily WHERE pair = ? AND date <= ? AND rate > 0 "
        "ORDER BY date DESC LIMIT 1",
        [pair, _today(as_of)],
    ).fetchone()
    return _to_rate(pair, row) if row else None


def _months_back(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 - months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def change(db, pair: str, basis: str, as_of=None) -> Optional[FxChange]:
    """Change from an earlier rate to ``latest``; None when either end is unknown.

    1m = same day one month before the latest row's date (clamped to month length),
    ytd = 31 Dec of the previous year, 1y = same day one year earlier.
    """
    end = latest(db, pair, as_of)
    if end is None:
        return None
    if basis == "1m":
        target = _months_back(end.date, 1)
    elif basis == "ytd":
        target = date(end.date.year - 1, 12, 31)
    elif basis == "1y":
        target = _months_back(end.date, 12)
    else:
        raise ValueError(f"unknown change basis {basis!r}")
    start = rate(db, pair, target)
    if start is None:
        return None
    return FxChange(basis, start, end.rate - start.rate, (end.rate / start.rate - 1.0) * 100.0)


def convert(db, amount, currency: Optional[str], on) -> Optional[float]:
    """``amount × rate``; None when the amount or the rate is unknown (never a fallback)."""
    if amount is None:
        return None
    fx = rate_for_currency(db, currency, on)
    return None if fx is None else float(amount) * fx.rate


def coverage_gaps(db, pair: str, start, end) -> List[Tuple[date, date]]:
    """Days in ``[start, end]`` with no row in the 5-day lookup window, as inclusive ranges."""
    start, end = _as_date(start), _as_date(end)
    if end < start:
        return []
    rows = db.execute(
        "SELECT date FROM fx_daily WHERE pair = ? AND rate > 0 AND date >= ? AND date <= ? "
        "ORDER BY date",
        [pair, start - timedelta(days=LOOKBACK_DAYS), end],
    ).fetchall()
    gaps: List[Tuple[date, date]] = []
    first_uncovered = start
    for (raw,) in rows:
        day = _as_date(raw)
        if day > first_uncovered:
            gaps.append((first_uncovered, day - timedelta(days=1)))
        first_uncovered = max(first_uncovered, day + timedelta(days=LOOKBACK_DAYS + 1))
        if first_uncovered > end:
            return gaps
    gaps.append((first_uncovered, end))
    return gaps


# ── FRED official rows ───────────────────────────────────────────────────────

def _write_official(db, pair: str, rows: Dict[date, float]) -> Tuple[int, int]:
    """Apply the A1 official upsert; returns (rows written, of which replaced a live row)."""
    if not rows:
        return 0, 0
    source = OFFICIAL_SOURCE[pair]
    existing = {
        _as_date(d): (float(r), str(s)) for d, r, s in db.execute(
            "SELECT date, rate, source FROM fx_daily WHERE pair = ? AND date >= ? AND date <= ?",
            [pair, min(rows), max(rows)],
        ).fetchall()
    }
    params, replaced = [], 0
    for day in sorted(rows):
        value = round(rows[day], 10)
        prior = existing.get(day)
        if prior is None:
            params.append((day, pair, value, source))
        elif prior[1].startswith(LIVE_PREFIX):
            replaced += 1
            params.append((day, pair, value, source))
        elif prior[1] == source and abs(prior[0] - value) > 5e-11:  # FRED revision
            params.append((day, pair, value, source))
    if params:
        db.executemany(_OFFICIAL_UPSERT, params)
    return len(params), replaced


def fetch_official(db, start, end, pairs: Iterable[str] = PAIRS) -> Dict[str, dict]:
    """Fetch FRED observations for ``[start, end]`` and upsert official rows (A1 rule).

    Returns ``{pair: {"fetched", "written", "replaced_live", "endpoint", "error"}}``.
    A failed series writes nothing for the pairs that need it; nothing is derived from a constant.
    """
    start, end = _as_date(start), _as_date(end)
    pairs = tuple(pairs)
    series: Dict[str, Dict[date, float]] = {}
    endpoints: Dict[str, str] = {}
    errors: Dict[str, str] = {}
    for sid in sorted({s for p in pairs for s in _SERIES_FOR_PAIR[p]}):
        observations, endpoint, error = fred.fetch_series(sid, start, end)
        if error:
            errors[sid] = error
        else:
            series[sid], endpoints[sid] = observations, endpoint
    result: Dict[str, dict] = {}
    for pair in pairs:
        sids = _SERIES_FOR_PAIR[pair]
        failed = [sid for sid in sids if sid in errors]
        if failed:
            result[pair] = {"fetched": 0, "written": 0, "replaced_live": 0, "endpoint": None,
                            "error": f"{failed[0]}: {errors[failed[0]]}"}
            continue
        if pair == "USDCNY":
            rows = dict(series["DEXCHUS"])
        else:  # CNY per HKD: only dates where both series published
            hkd = series["DEXHKUS"]
            rows = {d: round(v / hkd[d], 10) for d, v in series["DEXCHUS"].items() if d in hkd}
        written, replaced = _write_official(db, pair, rows)
        result[pair] = {"fetched": len(rows), "written": written, "replaced_live": replaced,
                        "endpoint": "csv" if any(endpoints[s] == "csv" for s in sids) else "api",
                        "error": None}
    return result


# ── Live rows, run rates and the sync step ───────────────────────────────────

def _live_quotes() -> dict:
    try:
        from src.market_data.fetchers import yfinance_fetcher
        return yfinance_fetcher.fetch_live_fx_quotes() or {}
    except Exception as exc:
        logger.warning("Live FX quotes unavailable (%s)", type(exc).__name__)
        return {}


def _capture_live(db, day: date) -> Tuple[Dict[str, Optional[FxRate]], int]:
    quotes, written = _live_quotes(), 0
    for currency, pair in CURRENCY_PAIR.items():
        quote = quotes.get(currency)
        if not quote or quote[0] is None or not math.isfinite(float(quote[0])) or float(quote[0]) <= 0:
            continue
        if db.execute("SELECT 1 FROM fx_daily WHERE date = ? AND pair = ?", [day, pair]).fetchone():
            continue  # first capture of the day stands; official rows are never overwritten
        db.execute(_LIVE_INSERT, [day, pair, round(float(quote[0]), 10), f"{LIVE_PREFIX}{quote[1]}"])
        written += 1
    rows = {}
    for pair in PAIRS:
        row = db.execute("SELECT date, rate, source FROM fx_daily WHERE date = ? AND pair = ? "
                         "AND rate > 0", [day, pair]).fetchone()
        rows[pair] = _to_rate(pair, row) if row else None
    return rows, written


def capture_live(db, today=None) -> Dict[str, Optional[FxRate]]:
    """Insert today's live quotes where no row exists; return today's row per pair (or None)."""
    return _capture_live(db, _today(today))[0]


def resolve_run_rates(db, today=None) -> RunRates:
    """One rate per pair for a sync: today's row → latest (stale) → config fallback. Never None."""
    from src.data_manager.currency_converter import get_default_rate

    day = _today(today)
    todays = capture_live(db, day)
    rates: Dict[str, RunRate] = {}
    for pair in PAIRS:
        row = todays.get(pair)
        if row is not None:
            rates[pair] = RunRate(pair, row.rate, row.date, row.source, "today")
            continue
        last = latest(db, pair, day)
        if last is not None:
            rates[pair] = RunRate(pair, last.rate, last.date, last.source, "stale")
            continue
        fallback = get_default_rate(pair)
        logger.warning("No stored %s rate on or before %s; using the configured fallback %s",
                       pair, day, fallback)
        rates[pair] = RunRate(pair, fallback, None, "config", "config_fallback")
    return RunRates(rates)


def convert_row(native, currency: Optional[str], rates: Optional[RunRates]
                ) -> Tuple[Optional[float], Optional[float], Optional[date]]:
    """``(market_value, fx_rate, fx_date)`` for one holdings row (docs/api-specs/native-values.md A3).

    CNY (or no currency): value = native, rate 1, date None. USD/HKD with a run rate:
    value = ROUND(native × rate, 2), the run rate, its date (None for a configured fallback).
    An unknown native amount, or a currency with no run rate, gives an unknown value.
    The only place in the pipeline that multiplies by a rate.
    """
    code = (currency or "CNY").upper()
    amount = None if native is None else float(native)
    if amount is not None and not math.isfinite(amount):
        amount = None
    if code == "CNY":
        return amount, 1.0, None
    run = rates.for_currency(code) if rates is not None else None
    if run is None:
        return None, None, None
    rate_value = round(float(run.rate), 10)
    if amount is None:
        return None, rate_value, run.date
    return round(amount * rate_value, 2), rate_value, run.date


def _newest_official(db) -> Optional[date]:
    newest = []
    for pair in PAIRS:
        row = db.execute("SELECT MAX(date) FROM fx_daily WHERE pair = ? AND source NOT LIKE 'live:%'",
                         [pair]).fetchone()
        if not row or row[0] is None:
            return None
        newest.append(_as_date(row[0]))
    return min(newest)


def update_rates(db, today=None) -> dict:
    """The sync step P3.b (A3): capture live rows, then fetch official rows.

    Full backfill from FX_HISTORY_START when either pair has a coverage gap in
    ``[FX_HISTORY_START, today - 5]``; otherwise from the newest official date - 10 days.
    Returns a summary with ``message`` (one info line), ``warnings`` and ``error`` (first
    error type, None when every series answered).
    """
    day = _today(today)
    live_written = _capture_live(db, day)[1]
    gap_end = day - timedelta(days=LOOKBACK_DAYS)
    gaps_before = {p: coverage_gaps(db, p, FX_HISTORY_START, gap_end) for p in PAIRS}
    newest = _newest_official(db)
    full = newest is None or any(gaps_before.values())
    start = FX_HISTORY_START if full else max(FX_HISTORY_START, newest - timedelta(days=REFETCH_DAYS))
    official = fetch_official(db, start, day)
    gaps_after = {p: coverage_gaps(db, p, FX_HISTORY_START, gap_end) for p in PAIRS}

    warnings = [f"FX rates: official fetch for {pair} failed ({res['error']}); rows kept as they were"
                for pair, res in official.items() if res["error"]]
    error = next((res["error"].split(": ", 1)[-1] for res in official.values() if res["error"]), None)
    parts = []
    for pair in PAIRS:
        row = latest(db, pair, day)
        parts.append(f"{pair} {row.rate:.4f} ({row.date}, {row.source})" if row else f"{pair} none")
    written = sum(r["written"] for r in official.values())
    replaced = sum(r["replaced_live"] for r in official.values())
    gap_count = sum(len(g) for g in gaps_after.values())
    message = (f"FX rates: {'; '.join(parts)}; official written {written} ({replaced} replaced live); "
               f"live written {live_written}; coverage gaps {gap_count}")
    return {
        "start": start, "end": day, "full_backfill": full, "live_written": live_written,
        "official": official, "gaps_before": gaps_before, "gaps_after": gaps_after,
        "message": message, "warnings": warnings, "error": error,
    }
