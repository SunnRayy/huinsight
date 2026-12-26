"""A temporary D1 database and a fake network for the service and route tests. Every figure is invented."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Dict, List

from src.database.connector import DatabaseConnector, connect_readonly_with_retry, connect_writable_with_retry
from src.services.valuation import d1_config as cfg
from src.services.valuation import d1_engine as engine
from src.services.valuation import d1_guard, d1_service
from src.services.valuation import d1_store as store
from src.services.valuation.d1_engine import RawPoint
from src.services.valuation.d1_errors import D1FetchError
from src.services.valuation.d1_refresh import D1Fetchers
from src.services.valuation.fetchers.book_value import AnchorQuote, BookValue

TODAY = date(2026, 12, 23)
YESTERDAY = TODAY - timedelta(days=1)
WINDOW_START = engine.window_start(TODAY)
FRIDAY = date(2026, 10, 30)                       # Eniu's last day in the "not publishing" case
CODES = [r.code for r in cfg.CSI_READINGS]


def build_db(path) -> str:
    with DatabaseConnector(str(path)) as db:
        db.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, label VARCHAR NOT NULL)")
        db.execute("CREATE TABLE market_daily (code VARCHAR, date DATE, close DECIMAL(20,4))")
        db._apply_sql_file(231, "231_valuation_d1.sql", "V231")
        assert db._migration_failures == []
    return str(path)


def weekdays(first: date, last: date, step: int = 1) -> List[date]:
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    return [d for d in days if d.weekday() < 5][::step]


def series(share: float, first: date = WINDOW_START, last: date = YESTERDAY, *, fingerprints: bool = True,
           step: int = 1) -> List[RawPoint]:
    """Weekday points whose last value has ``share`` percent of the days at or below it."""
    days = weekdays(first, last, step)
    if days[-1] != last and last.weekday() < 5:
        days.append(last)
    n = len(days)
    values = [round(10 + 0.01 * i, 2) for i in range(n - 1)]
    values.append(round(10 + 0.01 * (max(1, round(share / 100 * n)) - 2), 2))
    return [RawPoint(day, pe, (1000.0 + i, 7.0) if fingerprints else None)
            for i, (day, pe) in enumerate(zip(days, values))]


def quote(price=320.0, day=YESTERDAY, book=200.0, as_of=date(2026, 9, 30), ratio=1, sec="not_applicable",
          currency="USD", financial="USD") -> AnchorQuote:
    value = BookValue(book, as_of, ratio) if book else None
    return AnchorQuote(price, day, currency, financial, value, sec)


class FakeNet:
    """Answers of each source; put a ``D1FetchError`` in place of data to make it fail."""

    def __init__(self):
        self.csi: Dict[str, object] = {code: series(50) for code in CODES}
        self.eniu: object = series(58, fingerprints=False)
        self.month_end: object = []
        self.danjuan: object = series(40, fingerprints=False, step=5)
        self.quotes: Dict[str, object] = {"ACME": quote()}
        self.calls: List[str] = []
        self.on_call = lambda name: None

    def _answer(self, name, value):
        self.calls.append(name)
        self.on_call(name)
        if isinstance(value, Exception):
            raise value
        return value

    def fetchers(self) -> D1Fetchers:
        return D1Fetchers(
            csindex=lambda codes, start, end, budget: self._answer("csindex", dict(self.csi)),
            eniu=lambda budget: self._answer("eniu", self.eniu),
            hsi_month_end=lambda budget: self._answer("hsi_month_end", self.month_end or self._month_ends()),
            danjuan=lambda budget: self._answer("danjuan", self.danjuan),
            anchor_quote=lambda ticker, budget: self._answer(ticker, self.quotes[ticker]))

    def _month_ends(self):
        """The official file agrees with Eniu unless a test says otherwise."""
        if isinstance(self.eniu, Exception):
            return [RawPoint(date(2026, 11, 30), 12.0)]
        months = {}
        for point in self.eniu:
            months[(point.day.year, point.day.month)] = point
        return sorted(months.values(), key=lambda p: p.day)[-12:]

    def fail_all(self, code="network_error"):
        error = D1FetchError(code)
        self.csi = {c: error for c in CODES}
        self.eniu = self.month_end = self.danjuan = error
        self.quotes = {k: error for k in self.quotes}


# ── Service helpers ──────────────────────────────────────────────────────────

def refresher(path, net, monkeypatch):
    """Body of the ``refresh`` fixture: one refresh with the fake network, at 09:00 in Shanghai. The 60 seconds
    are reset before each run, so a test can do several."""
    monkeypatch.setattr(d1_service, "shanghai_today", lambda: TODAY)
    monkeypatch.setattr(store, "utc_now", lambda: datetime(2026, 12, 23, 1, 0, 0))
    d1_guard.reset_for_tests()

    def run(reset=True, today=TODAY, **kwargs):
        if reset:
            d1_guard.reset_for_tests()
        return d1_service.refresh_d1(path, today=today, fetchers=net.fetchers(), **kwargs)
    yield run
    d1_guard.reset_for_tests()


def panel(path, **kwargs):
    with connect_readonly_with_retry(path) as db:
        result = d1_service.get_d1_panel(db, today=kwargs.pop("today", TODAY), **kwargs)
    json.dumps(result)                                   # plain JSON types only, always
    return result


def source(result, key):
    return next(r for r in result["csi"] + result["hsi"]["sources"] if r["series_key"] == key)


def outcomes(result):
    return {r["key"]: (r["outcome"], r["error_code"]) for r in result["results"]}


def manual(path, key, percentile, as_of=YESTERDAY, today=TODAY, **kwargs):
    with connect_writable_with_retry(path) as db:
        return d1_service.set_manual_override(db, key, pe_ttm=12.4, percentile=percentile, as_of_date=as_of.isoformat(),
                                              source_label=" Synthetic screen ", today=today, **kwargs)
