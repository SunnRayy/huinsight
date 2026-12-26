"""The three steps of a D1 refresh: plan (read) → fetch (no database) → store (one short transaction).

A writable DuckDB connection blocks every reader, so none is open while the network is slow
(valuation-d1-engine.md F1, F5, F6).
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from src.database.connector import DatabaseConnector
from src.services.valuation import d1_config as cfg
from src.services.valuation import d1_engine as engine
from src.services.valuation import d1_store as store
from src.services.valuation.d1_errors import D1FetchError
from src.services.valuation.d1_panel import official_values
from src.services.valuation.d1_values import as_float, iso_day, shanghai_day
from src.services.valuation.fetchers import book_value, csindex_d1, hsi_pe
from src.services.valuation.fetchers.d1_http import RunBudget

logger = logging.getLogger(__name__)

CSINDEX_UNIT = "csindex"           # the five indexes are fetched together: they share one calendar
Fetched = Union[List[engine.RawPoint], D1FetchError]


@dataclass(frozen=True)
class D1Fetchers:
    """The network, as callables. Tests pass fakes."""

    csindex: Callable[..., Dict[str, Fetched]] = csindex_d1.fetch_csindex
    eniu: Callable[[RunBudget], List[engine.RawPoint]] = hsi_pe.fetch_eniu
    hsi_month_end: Callable[[RunBudget], List[engine.RawPoint]] = hsi_pe.fetch_hsi_month_end
    danjuan: Callable[[RunBudget], List[engine.RawPoint]] = hsi_pe.fetch_danjuan
    anchor_quote: Callable[[str, RunBudget], book_value.AnchorQuote] = book_value.fetch_anchor_quote


@dataclass(frozen=True)
class RefreshPlan:
    today: date
    units: Tuple[str, ...]                                   # what goes to the network
    anchors: Mapping[str, Tuple[str, str]] = field(default_factory=dict)   # unit → (ticker, metric)
    skipped: Tuple[Dict[str, Any], ...] = ()                 # result rows of what does not
    allow_shrink: bool = False


@dataclass(frozen=True)
class FetchOutcome:
    series: Dict[str, Fetched] = field(default_factory=dict)
    quotes: Dict[str, Union[book_value.AnchorQuote, D1FetchError]] = field(default_factory=dict)


def result_row(key: str, outcome: str, as_of: Optional[date] = None, error: Optional[str] = None) -> Dict[str, Any]:
    return {"key": key, "outcome": outcome, "as_of_date": iso_day(as_of), "error_code": error}


def unit_rows(unit: str, outcome: str, snapshots: Mapping[str, Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Result rows of a unit that is not fetched."""
    keys = [r.key for r in cfg.CSI_READINGS] if unit == CSINDEX_UNIT else [unit]
    return [result_row(key, outcome, snapshots.get(key, {}).get("as_of_date")) for key in keys]


# ── 1. Plan ──────────────────────────────────────────────────────────────────

def plan_refresh(db: DatabaseConnector, *, force_refresh: bool, targets: Sequence[str], today: date,
                 allow_shrink: bool = False) -> RefreshPlan:
    snapshots = store.load_snapshots(db)

    def done_today(row: Mapping[str, Any], status: str, fetched_at: str) -> bool:
        return row.get(status) == "ok" and shanghai_day(row.get(fetched_at)) == today

    units: List[str] = []
    skipped: List[Dict[str, Any]] = []
    candidates: List[Tuple[str, bool]] = []
    if "csindex" in targets:
        candidates.append((CSINDEX_UNIT, all(done_today(snapshots.get(r.key, {}), "status", "fetched_at")
                                             for r in cfg.CSI_READINGS)))
    if "hsi" in targets:
        candidates += [(r.key, done_today(snapshots.get(r.key, {}), "status", "fetched_at"))
                       for r in cfg.HSI_READINGS]
    anchors: Dict[str, Tuple[str, str]] = {}
    if "anchors" in targets:
        rows = store.load_anchors(db)
        if not rows:
            skipped.append(result_row("anchors", "skipped_not_configured"))
        for row in rows:
            unit = f"{row['ticker']}/{row['metric']}"
            anchors[unit] = (row["ticker"], row["metric"])
            candidates.append((unit, done_today(row, "auto_status", "auto_fetched_at")))
    for unit, done in candidates:
        if done and not force_refresh:
            skipped += unit_rows(unit, "skipped_today", snapshots)
        else:
            units.append(unit)
    return RefreshPlan(today, tuple(units), anchors, tuple(skipped), allow_shrink)


# ── 2. Fetch ─────────────────────────────────────────────────────────────────

def _attempt(name: str, call: Callable[[], Any]) -> Any:
    """The result, or a ``D1FetchError`` as a value: one source's failure never stops another."""
    try:
        return call()
    except D1FetchError as exc:
        logger.warning("D1 fetch %s failed: %s", name, exc)
        return exc
    except Exception:
        logger.exception("D1 fetch %s failed unexpectedly", name)
        return D1FetchError("internal_error", name)


def fetch_d1(plan: RefreshPlan, fetchers: D1Fetchers, budget: Optional[RunBudget] = None) -> FetchOutcome:
    """The three targets in parallel, each one's requests in turn, all on one time budget."""
    clock = budget or RunBudget()

    def csindex() -> Dict[str, Fetched]:
        codes = [r.code for r in cfg.CSI_READINGS]
        got = _attempt("csindex", lambda: fetchers.csindex(codes, engine.history_start(plan.today), plan.today, clock))
        if isinstance(got, D1FetchError):
            return {r.key: got for r in cfg.CSI_READINGS}
        return {r.key: got.get(r.code, D1FetchError("internal_error", r.code)) for r in cfg.CSI_READINGS}

    def hsi() -> Dict[str, Fetched]:
        got: Dict[str, Fetched] = {}
        if "hsi_official" in plan.units:
            got[cfg.HSI_MONTH_END] = _attempt("hsi_month_end", lambda: fetchers.hsi_month_end(clock))
            got[cfg.HSI_ENIU] = _attempt("eniu", lambda: fetchers.eniu(clock))
        if "hsi_danjuan" in plan.units:
            got[cfg.HSI_DANJUAN] = _attempt("danjuan", lambda: fetchers.danjuan(clock))
        return got

    def quotes() -> Dict[str, Union[book_value.AnchorQuote, D1FetchError]]:
        return {unit: _attempt(unit, lambda ticker=ticker: fetchers.anchor_quote(ticker, clock))
                for unit, (ticker, _) in plan.anchors.items() if unit in plan.units}

    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="d1-fetch") as pool:
        jobs = [pool.submit(csindex)] if CSINDEX_UNIT in plan.units else []
        jobs.append(pool.submit(hsi))
        quote_job = pool.submit(quotes)
        series: Dict[str, Fetched] = {}
        for job in jobs:
            series.update(job.result())
        return FetchOutcome(series, quote_job.result())


# ── 3. Store ─────────────────────────────────────────────────────────────────

class _Writer:
    """One store step: everything goes through ``db`` inside the caller's transaction."""

    def __init__(self, db: DatabaseConnector, plan: RefreshPlan, now: datetime):
        self.db, self.plan, self.now = db, plan, now
        self.start = engine.history_start(plan.today)
        self.snapshots = store.load_snapshots(db)
        self.rows: List[Dict[str, Any]] = []

    # a series ---------------------------------------------------------------
    def clean(self, fetched: Fetched, *, drop_weekends: bool = True) -> List[engine.SeriesPoint]:
        if isinstance(fetched, D1FetchError):
            raise fetched
        points = engine.clean_points(fetched, self.start, self.plan.today, drop_weekends=drop_weekends)
        if not points:
            raise D1FetchError("no_pe_rows")
        return points

    def checked_diff(self, key: str, stored: Mapping[date, float],
                     points: Sequence[engine.SeriesPoint]) -> engine.SeriesDiff:
        """What the response changes, or the reason it must not be stored."""
        diff = engine.diff_series(stored, points)
        if len(diff.removed) > cfg.MAX_REMOVALS:
            logger.warning("D1 %s: %d stored days are missing from the response (accepted: %s): %s", key,
                           len(diff.removed), self.plan.allow_shrink, [d.isoformat() for d in diff.removed[:40]])
            if not self.plan.allow_shrink:
                raise D1FetchError("series_shrunk", key)
        limit = cfg.MAX_GAP_DAYS.get(key)
        if limit and engine.largest_gap_days(engine.in_window(diff.merged, self.plan.today)) > limit:
            raise D1FetchError("series_gap", key)
        return diff

    def save(self, key: str, diff: engine.SeriesDiff) -> None:
        store.write_series(self.db, key, diff.changed, diff.removed, self.now)

    # a reading ----------------------------------------------------------------
    def done(self, key: str, values: Dict[str, Any], error: Optional[str] = None) -> None:
        store.write_snapshot(self.db, key, values, status="partial" if error else "ok", error_code=error,
                             attempted_at=self.now)
        self.rows.append(result_row(key, "refreshed", values["as_of_date"], error))

    def failed(self, key: str, code: str, values: Optional[Dict[str, Any]] = None) -> None:
        """Only the attempt changes. The last good value stays, with its date."""
        store.write_snapshot(self.db, key, values or {}, status="failed", error_code=code, attempted_at=self.now)
        self.rows.append(result_row(key, "failed", self.snapshots.get(key, {}).get("as_of_date"), code))

    # targets --------------------------------------------------------------------
    def csi(self, fetched: Mapping[str, Fetched]) -> None:
        stored = {r.key: store.load_series(self.db, r.key) for r in cfg.CSI_READINGS}
        cleaned: Dict[str, List[engine.SeriesPoint]] = {}
        errors: Dict[str, str] = {}
        for reading in cfg.CSI_READINGS:
            try:
                points = self.clean(fetched[reading.key])
                if reading.pe_history_start is None and not stored[reading.key]:
                    initial = engine.compute_reading(points, self.plan.today)
                    if initial is None or initial.actual_years < cfg.SHORT_HISTORY_YEARS:
                        raise D1FetchError("bad_payload", f"{reading.key}: truncated initial history")
                if reading.key == cfg.CALENDAR_KEY:      # must be sound before the others depend on it
                    self.checked_diff(reading.key, stored[reading.key], points)
                cleaned[reading.key] = points
            except D1FetchError as exc:
                errors[reading.key] = exc.code
        calendar = engine.build_calendar(cleaned, sorted(stored[cfg.CALENDAR_KEY]))
        first_day = engine.window_start(self.plan.today)
        for reading in cfg.CSI_READINGS:
            try:
                if reading.key in errors:
                    raise D1FetchError(errors[reading.key])
                kept, dropped, missing = engine.apply_calendar(cleaned[reading.key], calendar)
                diff = self.checked_diff(reading.key, stored[reading.key], kept)
                stats = engine.compute_reading(diff.merged, self.plan.today)
                if not kept or stats is None:
                    raise D1FetchError("no_pe_rows")
            except D1FetchError as exc:
                self.failed(reading.key, exc.code)
                continue
            self.save(reading.key, diff)
            self.done(reading.key, store.snapshot_values(
                stats, data_source="csindex", latest_point_source="csindex", fetched_at=self.now,
                calendar={"calendar_source": calendar.source,
                          "dropped_dates": [d.isoformat() for d in dropped if d >= first_day],
                          "missing_dates": [d.isoformat() for d in missing if d >= first_day]}))

    def danjuan(self, fetched: Fetched) -> None:
        key = cfg.HSI_DANJUAN
        try:
            points = self.clean(fetched, drop_weekends=False)      # it has a few make-up Saturdays
            diff = self.checked_diff(key, store.load_series(self.db, key), points)
            stats = engine.compute_reading(diff.merged, self.plan.today)
            if stats is None:
                raise D1FetchError("no_pe_rows")
        except D1FetchError as exc:
            return self.failed(key, exc.code)
        self.save(key, diff)
        self.done(key, store.snapshot_values(stats, data_source="danjuan", latest_point_source="danjuan",
                                             fetched_at=self.now))

    def _component(self, key: str, fetched: Fetched) -> Tuple[engine.SeriesDiff, Optional[str]]:
        """A component of source 1. A failure falls back to what is stored: it does not stop the other one."""
        stored = store.load_series(self.db, key)
        try:
            return self.checked_diff(key, stored, self.clean(fetched)), None
        except D1FetchError as exc:
            return engine.diff_series(stored, []), exc.code

    def hsi_official(self, eniu_raw: Fetched, official_raw: Fetched) -> None:
        key = "hsi_official"
        eniu, eniu_error = self._component(cfg.HSI_ENIU, eniu_raw)
        official, official_error = self._component(cfg.HSI_MONTH_END, official_raw)
        if eniu_error and official_error:
            return self.failed(key, eniu_error)
        compared, wrong = engine.official_mismatches(eniu.merged, official.merged)
        if wrong:
            logger.warning("Hang Seng source 1 disabled: Eniu differs from the official month-end on %s",
                           [d.isoformat() for d in wrong])
            return self.failed(key, "official_mismatch", {"unusable_reason": "official_mismatch"})
        disputed = self.snapshots.get(key, {}).get("unusable_reason") == "official_mismatch"
        if compared and not eniu_error and not official_error:
            disputed = False                                       # both fresh, and they agree
        reading = engine.official_reading(eniu.merged, official.merged, self.plan.today)
        self.save(cfg.HSI_ENIU, eniu)
        self.save(cfg.HSI_MONTH_END, official)
        if reading is None:                                        # month-ends alone are not a history
            return self.failed(key, eniu_error or "no_pe_rows")
        values = official_values(reading, disputed=disputed, fetched_at=self.now)
        self.done(key, values, eniu_error or official_error or values["unusable_reason"])

    def anchor(self, unit: str, quote: Union[book_value.AnchorQuote, D1FetchError]) -> None:
        ticker, metric = self.plan.anchors[unit]
        values: Dict[str, Any] = {}
        error = quote.code if isinstance(quote, D1FetchError) else None
        if not isinstance(quote, D1FetchError):
            book = quote.book
            values = {
                "auto_price": round(quote.price, 4), "auto_price_date": quote.price_date,
                "auto_currency": quote.currency, "auto_financial_currency": quote.financial_currency,
                "auto_denominator": round(book.value, 4) if book else None,
                "auto_denominator_as_of": book.as_of if book else None,
                "auto_share_class_ratio": book.share_class_ratio if book else None,
                "auto_sec_check": self._sec_verdict(ticker, metric, quote), "auto_fetched_at": self.now,
            }
        store.write_anchor_observation(self.db, ticker, metric, values, status="failed" if error else "ok",
                                       error_code=error, attempted_at=self.now)
        self.rows.append(result_row(unit, "failed" if error else "refreshed",
                                    None if error else values["auto_price_date"], error))

    def _sec_verdict(self, ticker: str, metric: str, quote: book_value.AnchorQuote) -> str:
        """An unanswered check keeps the verdict on the same figure, so a failed book value stays out."""
        before = store.load_anchors(self.db, ticker, metric)
        if quote.sec_check == "unavailable" and quote.book and before:
            row = before[0]
            same = (row["auto_denominator_as_of"] == quote.book.as_of
                    and as_float(row["auto_denominator"], 4) == round(quote.book.value, 4))
            if same and row["auto_sec_check"] in ("verified", "mismatch"):
                return row["auto_sec_check"]
        return quote.sec_check


def store_d1(db: DatabaseConnector, plan: RefreshPlan, outcome: FetchOutcome,
             now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Clean, check, compute and write everything in one transaction. Returns the ``results`` rows."""
    with store.transaction(db):
        writer = _Writer(db, plan, now or store.utc_now())
        if CSINDEX_UNIT in plan.units:
            writer.csi(outcome.series)
        if "hsi_official" in plan.units:
            writer.hsi_official(outcome.series[cfg.HSI_ENIU], outcome.series[cfg.HSI_MONTH_END])
        if cfg.HSI_DANJUAN in plan.units:
            writer.danjuan(outcome.series[cfg.HSI_DANJUAN])
        for unit, quote in outcome.quotes.items():
            writer.anchor(unit, quote)
    return writer.rows
