"""Rate service lookups, replacement rule and run rates (docs/api-specs/fx-rate.md C1, C2, C5, C6).

Temp in-memory DBs, synthetic rates, no network (see conftest.py).
"""
from __future__ import annotations

import logging
from datetime import date

import pytest

from src.services.money import fx
from tests.services.money._fx_helpers import csv_response, put, rows


def _live(monkeypatch, quotes):
    monkeypatch.setattr("src.market_data.fetchers.yfinance_fetcher.fetch_live_fx_quotes",
                        lambda: dict(quotes))


def _fred_csv(monkeypatch, by_series):
    def fake_get(url, params=None, timeout=None, **_):
        return csv_response(params["id"], by_series[params["id"]])
    monkeypatch.setattr("src.services.money.fred.http_get", fake_get)


# ── C1: lookup window ────────────────────────────────────────────────────────

def test_lookup_uses_the_newest_row_within_five_days_and_never_a_future_one(fx_db):
    put(fx_db, "2026-11-12", "USDCNY", 6.60, "FRED:DEXCHUS")
    put(fx_db, "2026-11-13", "USDCNY", 6.61, "FRED:DEXCHUS")  # Friday; nothing after it
    monday = fx.rate(fx_db, "USDCNY", date(2026, 11, 16))
    assert (monday.date, monday.rate, monday.source) == (date(2026, 11, 13), 6.61, "FRED:DEXCHUS")
    assert monday.is_live is False
    assert fx.rate(fx_db, "USDCNY", date(2026, 11, 18)).date == date(2026, 11, 13)
    assert fx.rate(fx_db, "USDCNY", date(2026, 11, 19)) is None
    assert fx.rate(fx_db, "USDCNY", date(2026, 11, 11)) is None
    assert fx.rate(fx_db, "HKDCNY", date(2026, 11, 13)) is None  # pairs do not mix


def test_rate_for_currency_and_convert_never_fall_back(fx_db):
    put(fx_db, "2026-11-13", "HKDCNY", 0.85, "FRED:DEXCHUS/DEXHKUS")
    cny = fx.rate_for_currency(fx_db, "cny", "2026-11-13")
    assert (cny.rate, cny.source) == (1.0, "identity")
    assert fx.rate_for_currency(fx_db, "HKD", "2026-11-14").rate == 0.85
    assert fx.rate_for_currency(fx_db, "USD", "2026-11-14") is None
    assert fx.rate_for_currency(fx_db, "EUR", "2026-11-14") is None
    assert fx.convert(fx_db, 100, "HKD", "2026-11-14") == pytest.approx(85.0)
    assert fx.convert(fx_db, 100, "CNY", "2026-11-14") == 100.0
    assert fx.convert(fx_db, 100, "USD", "2026-11-14") is None
    assert fx.convert(fx_db, None, "HKD", "2026-11-14") is None


def test_latest_returns_the_newest_row_of_any_age(fx_db):
    assert fx.latest(fx_db, "USDCNY", "2026-11-19") is None
    put(fx_db, "2026-01-02", "USDCNY", 7.01, "FRED:DEXCHUS")
    put(fx_db, "2026-12-01", "USDCNY", 7.50, "FRED:DEXCHUS")
    assert fx.latest(fx_db, "USDCNY", "2026-11-19").date == date(2026, 1, 2)


def test_coverage_gaps_report_uncovered_ranges(fx_db):
    assert fx.coverage_gaps(fx_db, "USDCNY", "2026-01-01", "2026-01-31") == [
        (date(2026, 1, 1), date(2026, 1, 31))]
    put(fx_db, "2025-12-31", "USDCNY", 7.0, "FRED:DEXCHUS")  # covers Jan 1-5
    put(fx_db, "2026-01-09", "USDCNY", 7.0, "FRED:DEXCHUS")  # covers Jan 9-14
    put(fx_db, "2026-01-14", "USDCNY", 7.0, "FRED:DEXCHUS")  # covers Jan 14-19
    assert fx.coverage_gaps(fx_db, "USDCNY", "2026-01-01", "2026-01-19") == [
        (date(2026, 1, 6), date(2026, 1, 8))]
    assert fx.coverage_gaps(fx_db, "USDCNY", "2026-01-01", "2026-01-21") == [
        (date(2026, 1, 6), date(2026, 1, 8)), (date(2026, 1, 20), date(2026, 1, 21))]


# ── C2: live then official ───────────────────────────────────────────────────

def test_official_replaces_live_and_nothing_overwrites_official(fx_db, monkeypatch):
    day = date(2026, 11, 13)
    _live(monkeypatch, {"USD": (6.70, "yfinance")})
    assert fx.capture_live(fx_db, day)["USDCNY"].source == "live:yfinance"

    _live(monkeypatch, {"USD": (6.80, "google")})  # a second live source the same day
    assert fx.capture_live(fx_db, day)["USDCNY"].rate == 6.70
    assert rows(fx_db, "USDCNY") == [("2026-11-13", "USDCNY", 6.70, "live:yfinance")]

    _fred_csv(monkeypatch, {"DEXCHUS": ["2026-11-13,6.6710"]})
    res = fx.fetch_official(fx_db, day, day, pairs=("USDCNY",))["USDCNY"]
    assert (res["written"], res["replaced_live"], res["endpoint"]) == (1, 1, "csv")
    assert rows(fx_db, "USDCNY") == [("2026-11-13", "USDCNY", 6.671, "FRED:DEXCHUS")]

    _live(monkeypatch, {"USD": (6.90, "yfinance")})
    fx.capture_live(fx_db, day)
    assert rows(fx_db, "USDCNY") == [("2026-11-13", "USDCNY", 6.671, "FRED:DEXCHUS")]


def test_official_revision_replaces_same_source_but_not_another_source(fx_db, monkeypatch):
    put(fx_db, "2026-11-12", "USDCNY", 6.60, "FRED:DEXCHUS")
    put(fx_db, "2026-11-13", "USDCNY", 6.61, "manual")
    _fred_csv(monkeypatch, {"DEXCHUS": ["2026-11-12,6.6500", "2026-11-13,6.6600"]})
    res = fx.fetch_official(fx_db, "2026-11-12", "2026-11-13", pairs=("USDCNY",))["USDCNY"]
    assert (res["fetched"], res["written"], res["replaced_live"]) == (2, 1, 0)
    assert rows(fx_db, "USDCNY") == [("2026-11-12", "USDCNY", 6.65, "FRED:DEXCHUS"),
                                     ("2026-11-13", "USDCNY", 6.61, "manual")]
    # Same values again: nothing to write.
    again = fx.fetch_official(fx_db, "2026-11-12", "2026-11-13", pairs=("USDCNY",))["USDCNY"]
    assert again["written"] == 0


def test_capture_live_ignores_missing_and_non_positive_quotes(fx_db, monkeypatch):
    _live(monkeypatch, {"USD": (0.0, "yfinance"), "HKD": (None, "google")})
    assert fx.capture_live(fx_db, "2026-11-19") == {"USDCNY": None, "HKDCNY": None}
    assert rows(fx_db) == []


# ── C5: run rates ────────────────────────────────────────────────────────────

def test_resolve_run_rates_today_stale_and_config_fallback(fx_db, monkeypatch, caplog):
    today = date(2026, 11, 19)
    _live(monkeypatch, {"USD": (6.70, "yfinance")})
    put(fx_db, "2026-11-13", "HKDCNY", 0.85, "FRED:DEXCHUS/DEXHKUS")
    monkeypatch.setattr("src.data_manager.currency_converter.get_default_rate",
                        lambda pair: {"USDCNY": 7.25, "HKDCNY": 0.93}[pair])
    run = fx.resolve_run_rates(fx_db, today)
    usd, hkd = run.rates["USDCNY"], run.rates["HKDCNY"]
    assert (usd.basis, usd.date, usd.rate, usd.source) == ("today", today, 6.70, "live:yfinance")
    assert (hkd.basis, hkd.date, hkd.rate) == ("stale", date(2026, 11, 13), 0.85)
    assert run.for_currency("usd") is usd and run.for_currency("HKD") is hkd
    assert run.for_currency("CNY") is None and run.for_currency(None) is None

    fx_db.execute("DELETE FROM fx_daily")
    _live(monkeypatch, {})
    with caplog.at_level(logging.WARNING, logger="src.services.money.fx"):
        empty = fx.resolve_run_rates(fx_db, today)
    for pair, value in (("USDCNY", 7.25), ("HKDCNY", 0.93)):
        rr = empty.rates[pair]
        assert (rr.basis, rr.date, rr.rate) == ("config_fallback", None, value)
    assert sum("configured fallback" in r.getMessage() for r in caplog.records) == 2


# ── C6: change bases ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("year,feb_end", [(2026, 28), (2028, 29)])
def test_change_one_month_back_from_31_march_clamps_to_february_end(fx_db, year, feb_end):
    put(fx_db, f"{year}-02-{feb_end}", "USDCNY", 7.00, "FRED:DEXCHUS")
    put(fx_db, f"{year}-03-31", "USDCNY", 7.07, "FRED:DEXCHUS")
    ch = fx.change(fx_db, "USDCNY", "1m", f"{year}-03-31")
    assert ch.from_rate.date == date(year, 2, feb_end)
    assert ch.change == pytest.approx(0.07)
    assert ch.change_pct == pytest.approx(1.0)


def test_change_ytd_uses_31_december_or_the_row_up_to_five_days_before(fx_db):
    put(fx_db, "2025-12-29", "USDCNY", 7.20, "FRED:DEXCHUS")
    put(fx_db, "2026-11-13", "USDCNY", 6.48, "FRED:DEXCHUS")
    ytd = fx.change(fx_db, "USDCNY", "ytd", "2026-11-19")
    assert ytd.from_rate.date == date(2025, 12, 29)
    assert ytd.change_pct == pytest.approx(-10.0)
    put(fx_db, "2025-12-31", "USDCNY", 7.18, "FRED:DEXCHUS")
    assert fx.change(fx_db, "USDCNY", "ytd", "2026-11-19").from_rate.date == date(2025, 12, 31)


def test_change_is_none_when_an_end_is_unknown(fx_db):
    assert fx.change(fx_db, "USDCNY", "1y", "2026-11-19") is None
    put(fx_db, "2026-11-13", "USDCNY", 6.67, "FRED:DEXCHUS")
    assert fx.change(fx_db, "USDCNY", "1y", "2026-11-19") is None  # no row near 2025-11-13
    put(fx_db, "2025-11-10", "USDCNY", 7.12, "FRED:DEXCHUS")
    assert fx.change(fx_db, "USDCNY", "1y", "2026-11-19").from_rate.date == date(2025, 11, 10)
    with pytest.raises(ValueError):
        fx.change(fx_db, "USDCNY", "2y", "2026-11-19")
