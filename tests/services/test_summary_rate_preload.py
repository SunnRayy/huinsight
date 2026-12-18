"""BACKLOG B18: the summary path reads each ``fx_daily`` pair once per request.

``/wealthos/summary`` (and ``/performance/summary`` under it) runs the currency-effect engine,
which looked up every flow date and month end with its own ``fx.rate`` query (about 120 USDCNY
and 86 HKDCNY per request on the owner's data). The engine's ``Inputs`` now reads the request's
``ReportingContext.rate_series``: every row of a pair from one query, answered with the same
rules. These tests pin (1) the rules, day by day, against the one-query-per-day lookups, across
weekend gaps, a 0 row, a gap longer than the 5-day lookback and days before the first stored
row; and (2) the query count of the real route on a multi-asset, multi-date synthetic window.
"""
from __future__ import annotations

import collections
from datetime import date, timedelta

import duckdb
import pytest

from src.services.fx_effect.inputs import Inputs
from src.services.money import fx
from src.services.money.rate_series import RateSeries
from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from tests.api import _returns_fixture as rf

PAIRS = ("USDCNY", "HKDCNY")
FIRST_DAY, LAST_DAY = date(2025, 12, 20), date(2026, 2, 10)  # from before the first row to past the last

# (date, pair, rate): Fri/Mon/Tue gaps over weekends, a 0 row (never counts), a gap longer than
# the 5-day lookback (01-08 → 01-20), the pairs on different days.
ROWS = [
    ("2026-01-02", "USDCNY", 7.1), ("2026-01-05", "USDCNY", 7.2), ("2026-01-06", "USDCNY", 0),
    ("2026-01-07", "USDCNY", 7.25), ("2026-01-08", "USDCNY", 7.26), ("2026-01-20", "USDCNY", 7.3),
    ("2026-01-23", "USDCNY", 7.31), ("2026-01-26", "USDCNY", 7.29),
    ("2026-01-05", "HKDCNY", 0.91), ("2026-01-09", "HKDCNY", 0.92), ("2026-01-12", "HKDCNY", 0),
    ("2026-01-21", "HKDCNY", 0.93),
]


def _days():
    return [FIRST_DAY + timedelta(days=n) for n in range((LAST_DAY - FIRST_DAY).days + 1)]


class Counting:
    """A DuckDB connection that counts ``fx_daily`` queries per pair."""

    def __init__(self, conn):
        self.conn, self.counts = conn, collections.Counter()

    def execute(self, query, params=()):
        if "fx_daily" in query:
            self.counts[next((p for p in params or () if p in PAIRS), "?")] += 1
        return self.conn.execute(query, params)


@pytest.fixture
def db():
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE fx_daily (date DATE, pair VARCHAR, rate DECIMAL(20,10) NOT NULL, "
                 "source VARCHAR NOT NULL, PRIMARY KEY(date, pair))")
    for day, pair, rate in ROWS:
        conn.execute("INSERT INTO fx_daily VALUES (?, ?, ?, 'FRED:test')", [day, pair, rate])
    # Inputs.end_rate reads the current holdings rows; none carry a rate here.
    conn.execute("CREATE TABLE holdings (asset_id VARCHAR, asset_name VARCHAR, source_system VARCHAR, "
                 "currency VARCHAR, quantity DOUBLE, market_value DOUBLE, snapshot_date DATE, "
                 "is_shadow BOOLEAN, market_value_native DOUBLE, fx_rate DOUBLE, fx_date DATE)")
    yield conn
    conn.close()


# ── (1) the rules, day by day ────────────────────────────────────────────────

@pytest.mark.parametrize("pair", PAIRS)
def test_series_equals_the_per_day_lookups(db, pair):
    counting = Counting(db)
    series = RateSeries.load(counting, pair)
    assert counting.counts == {pair: 1}
    for day in _days():
        assert series.rate(day) == fx.rate(db, pair, day), day
        assert series.latest(day) == fx.latest(db, pair, day), day
    assert counting.counts == {pair: 1}  # every answer above came from the one read


def test_gaps_weekends_and_before_the_first_row(db):
    series = RateSeries.load(db, "USDCNY")
    assert series.rate(date(2026, 1, 1)) is None and series.latest(date(2026, 1, 1)) is None
    assert series.rate(date(2026, 1, 4)).date == date(2026, 1, 2)      # Sunday → Friday's row
    assert series.rate(date(2026, 1, 6)).date == date(2026, 1, 5)      # the 0 row never counts
    assert series.rate(date(2026, 1, 13)).rate == 7.26                 # 5 days back: still known
    assert series.rate(date(2026, 1, 14)) is None                      # 6 days: unknown, never 0
    assert series.latest(date(2026, 1, 14)).date == date(2026, 1, 8)   # latest is of any age
    assert series.rate(date(2026, 2, 1)) is None and series.latest(date(2026, 2, 1)).rate == 7.29


@pytest.mark.parametrize("view", ["CNY", "USD"])
def test_context_and_inputs_answer_as_before_from_one_query_per_pair(db, view):
    counting = Counting(db)
    ctx = build_context(counting, CurrencyChoice(view, "query"), usd_ready=True, today=LAST_DAY)
    ctx.today_rate("USDCNY")                       # the dependency's envelope read
    before = sum(counting.counts.values())
    old = Inputs(db, None, LAST_DAY, r=ctx.currency)            # one query per day, as before
    new = Inputs(counting, None, LAST_DAY, r=ctx.currency, ctx=ctx)
    for pair in PAIRS:
        for day in _days():
            assert new.rate(pair, day) == old.rate(pair, day) == fx.rate(db, pair, day), (pair, day)
            assert ctx.rate(pair, day) == fx.rate(db, pair, day), (pair, day)
        assert new.end_rate(pair) == old.end_rate(pair)
        assert ctx.preload_rates(pair, FIRST_DAY, LAST_DAY) == 0   # the series covers it
    assert sum(counting.counts.values()) - before == len(PAIRS)    # one read per pair, all days


def test_without_a_context_inputs_keep_the_per_day_lookups(db):
    counting = Counting(db)
    inputs = Inputs(counting, None, LAST_DAY)
    for day in _days()[:3]:
        inputs.rate("USDCNY", day)
    assert counting.counts == {"USDCNY": 3}


def test_no_fx_table_is_unknown_never_zero():
    conn = duckdb.connect(":memory:")
    ctx = cny_context(conn, today=LAST_DAY)
    assert ctx.rate_series("USDCNY") is None
    assert Inputs(conn, None, LAST_DAY, ctx=ctx).rate("USDCNY", LAST_DAY) is None
    assert ctx.rate("USDCNY", LAST_DAY) is None
    conn.close()


# ── (2) the route: one or two queries per pair per request ──────────────────

PATHS = ["/wealthos/summary", "/performance/summary"]


def _exposure():
    """The window's USD groups plus CNY groups (fx-effect.md A10.3), so the USD view also looks
    up dated rates: the CNY fund (exact, with its two CNY flows) and the CNY deposit (estimate,
    every month end)."""
    import json

    from src.services.money.exposure import parse_exposure

    raw = json.loads(json.dumps(rf.EXPOSURE))
    raw["cny_accounts"] = {
        "cn_funds": {"holdings_sources": ["CN_Fund_Excel"], "flow_sources": ["TTFund"],
                     "month_end_native_columns": [rf.CNY_FUND]},
        "cny_balances": {"assets": [{"asset_id": "CASH_CNY_BankA", "cny_column": rf.CNY_DEPOSIT}]},
    }
    return parse_exposure(raw)


@pytest.fixture(scope="module")
def returns_db(tmp_path_factory):
    """Synthetic multi-asset window: 13 month ends, USD and CNY flows, a stored rate every day."""
    return rf.build_db(tmp_path_factory.mktemp("b18_summary"))


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("currency", ["CNY", "USD"])
def test_summary_reads_each_pair_at_most_twice(returns_db, monkeypatch, path, currency):
    from src.database.connector import DatabaseConnector

    client = rf.client_for(monkeypatch, returns_db, paths=PATHS)
    counts, asked = collections.Counter(), set()
    real_execute, real_rate = DatabaseConnector.execute, Inputs.rate

    def execute(self, query, params=()):
        if "fx_daily" in query:
            counts[next((p for p in params or () if p in PAIRS), "?")] += 1
        return real_execute(self, query, params)

    def rate(self, pair, day):
        asked.add((pair, day))
        return real_rate(self, pair, day)

    monkeypatch.setattr("src.services.money.exposure.load_exposure", lambda *a, **k: _exposure())
    monkeypatch.setattr(DatabaseConnector, "execute", execute)
    monkeypatch.setattr(Inputs, "rate", rate)
    resp = client.get(path, params={"currency": currency})
    assert resp.status_code == 200, resp.text[:300]
    assert resp.json()["reporting_currency"] == currency
    assert len({d for p, d in asked if p == "USDCNY"}) > 2   # a multi-date request, not a trivial one
    assert counts and all(n <= 2 for n in counts.values()), dict(counts)
