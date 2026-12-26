"""Book value per share, the vendor's P/B and the SEC check (valuation-d1-engine.md F4). Invented figures."""
import re
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.services.valuation import d1_config as cfg
from src.services.valuation.d1_errors import D1FetchError
from src.services.valuation.fetchers import book_value as bv
from src.services.valuation.fetchers.d1_http import RunBudget
from src.services.valuation.fetchers.yfinance_fetcher import fetch_yfinance_us_stock


def _stock(ticker, info):
    with patch("yfinance.Ticker", return_value=MagicMock(info=info)):
        return fetch_yfinance_us_stock(ticker)


# ── written before the BRK-B change: every other ticker keeps the vendor's figure ────────────────────

@pytest.mark.parametrize("ticker,info,expected", [
    ("ACME", {"priceToBook": 4.2, "bookValue": 50.0, "currentPrice": 210.0}, 4.2),
    ("ACME", {"priceToBook": 4.2, "bookValue": 999.0, "currentPrice": 210.0}, 4.2),          # never recomputed
    ("SPY", {"priceToBook": 1.6, "bookValue": 300.0, "currentPrice": 600.0, "quoteType": "ETF"}, 1.6),
    ("QQQ", {"priceToBook": 1.9}, 1.9),
    ("SYNADR", {"priceToBook": 2.5, "currency": "USD", "financialCurrency": "TWD", "bookValue": 170.0}, 2.5),
    ("ACME", {"priceToBook": 0.001, "bookValue": 300000.0, "currentPrice": 300.0}, None),     # out of bounds: dropped
    ("ACME", {"priceToBook": 60.0}, None),
    ("ACME", {"priceToBook": "n/a"}, None),
    ("ACME", {"bookValue": 50.0, "currentPrice": 210.0}, None),                               # not derived
])
def test_other_tickers_keep_the_vendors_price_to_book(ticker, info, expected):
    assert _stock(ticker, info)["pb_ratio"] == expected


# ── the BRK-B unit fix ───────────────────────────────────────────────────────

QUARTER = 1790726400                       # 2026-09-30 00:00 UTC
A_SHARE = {"bookValue": 300000.0, "priceToBook": 320.0 / 300000.0, "currentPrice": 320.0,
           "mostRecentQuarter": QUARTER, "currency": "USD", "financialCurrency": "USD",
           "regularMarketTime": 1797973354, "exchangeTimezoneName": "America/New_York",
           "impliedSharesOutstanding": 1000.0}


@pytest.mark.parametrize("ticker", ["BRK-B", "BRK/B", "BRK.B", " brk-b "])
def test_class_a_book_value_is_converted(ticker):
    assert bv.normalize_ticker(ticker) == "BRK-B"
    assert bv.per_share_book_value(ticker, A_SHARE) == bv.BookValue(200.0, date(2026, 9, 30), 1500)
    assert _stock(ticker, A_SHARE)["pb_ratio"] == pytest.approx(1.6)


def test_exchange_suffixes_are_not_touched():
    assert bv.normalize_ticker("syn.l") == "SYN.L"
    assert bv.normalize_ticker("BF/B") == "BF-B"


def test_no_conversion_once_the_vendor_gives_a_class_b_figure():
    fixed = {**A_SHARE, "bookValue": 200.0, "priceToBook": 1.6}
    assert bv.per_share_book_value("BRK-B", fixed) == bv.BookValue(200.0, date(2026, 9, 30), 1)
    assert _stock("BRK-B", fixed)["pb_ratio"] == pytest.approx(1.6)


@pytest.mark.parametrize("info", [
    {**A_SHARE, "priceToBook": 0.00001},                 # neither reading fits
    {**A_SHARE, "bookValue": None}, {**A_SHARE, "bookValue": -5.0}, {}])
def test_an_unusable_figure_gives_none(info):
    assert bv.per_share_book_value("BRK-B", info) is None
    assert _stock("BRK-B", info)["pb_ratio"] is None


def test_both_readings_in_bounds_give_none(monkeypatch):
    monkeypatch.setitem(bv.SHARE_CLASS_RATIO, "BRK-B", 10)
    assert bv.per_share_book_value("BRK-B", {**A_SHARE, "priceToBook": 1.0}) is None


def test_an_ordinary_ticker_is_never_converted():
    info = {**A_SHARE, "bookValue": 200.0, "priceToBook": 1.6}
    assert bv.per_share_book_value("ACME", info) == bv.BookValue(200.0, date(2026, 9, 30), 1)
    assert bv.per_share_book_value("ACME", A_SHARE) is None


def test_only_book_value_py_reads_the_vendor_fields():
    root = Path(__file__).resolve().parents[3] / "src"
    readers = {p.relative_to(root).as_posix() for p in root.rglob("*.py")
               if re.search(r"""["'](priceToBook|bookValue)["']""", p.read_text(encoding="utf-8"))}
    assert readers == {"services/valuation/fetchers/book_value.py"}


# ── SEC check and the anchor quote ───────────────────────────────────────────

def _sec(value, end="2026-09-30", form="10-Q", filed="2026-11-09"):
    return {"end": end, "val": value, "form": form, "filed": filed}


@pytest.fixture
def quote(monkeypatch):
    """``quote(info, entries)``: the vendor and the SEC both faked."""
    asked = []

    def run(info, entries=(), ticker="BRK-B"):
        def get(url, **kwargs):
            asked.append((url, kwargs))
            if isinstance(entries, Exception):
                raise entries
            return MagicMock(json=lambda: {"units": {"USD": list(entries)}})
        monkeypatch.setattr(bv, "d1_get", get)
        with patch("yfinance.Ticker", return_value=MagicMock(info=info)):
            return bv.fetch_anchor_quote(ticker, RunBudget(60))
    run.asked = asked
    return run


@pytest.mark.parametrize("equity,expected", [
    (200_000.0, "verified"), (196_100.0, "verified"), (204_000.0, "verified"),
    (195_000.0, "mismatch"), (205_000.0, "mismatch"), (300_000_000.0, "mismatch")])
def test_sec_check_within_two_percent(quote, equity, expected):
    assert quote(A_SHARE, [_sec(1.0, end="2026-06-30"), _sec(equity)]).sec_check == expected


def test_sec_check_uses_the_latest_filing_of_that_quarter(quote):
    entries = [_sec(200_000.0, filed="2027-02-20", form="10-K"), _sec(100.0), _sec(5.0, form="8-K", filed="2027-03-01")]
    assert quote(A_SHARE, entries).sec_check == "verified"


@pytest.mark.parametrize("entries", [[], [_sec(200_000.0, end="2026-06-30")], D1FetchError("timeout"), [{"end": "2026-09-30"}]])
def test_sec_check_unavailable_keeps_the_book_value(quote, entries):
    result = quote(A_SHARE, entries)
    assert (result.sec_check, result.book.value) == ("unavailable", 200.0)


def test_sec_request_carries_a_generic_agent(quote, monkeypatch):
    monkeypatch.delenv("UIS_SEC_USER_AGENT", raising=False)
    quote(A_SHARE, [_sec(200_000.0)])
    url, kwargs = quote.asked[0]
    assert "CIK0001067983" in url
    assert kwargs["headers"] == {"User-Agent": cfg.sec_user_agent()}
    assert "@" not in cfg.sec_user_agent()


def test_other_tickers_have_no_sec_check(quote):
    result = quote({**A_SHARE, "bookValue": 200.0, "priceToBook": 1.6}, ticker="ACME")
    assert (result.sec_check, quote.asked) == ("not_applicable", [])
    assert (result.price, result.price_date, result.currency) == (320.0, date(2026, 12, 22), "USD")


def test_a_currency_mismatch_gives_no_book_value(quote):
    result = quote({**A_SHARE, "bookValue": 200.0, "priceToBook": 1.6, "financialCurrency": "EUR"}, ticker="ACME")
    assert (result.book, result.currency, result.financial_currency) == (None, "USD", "EUR")


def test_the_price_date_is_the_exchanges_own_day(quote):
    sydney = {**A_SHARE, "regularMarketTime": 1797980400, "exchangeTimezoneName": "Australia/Sydney"}  # 23:00 UTC 12-22
    assert quote(sydney, ticker="ACME").price_date == date(2026, 12, 23)
    assert quote({**sydney, "exchangeTimezoneName": None}, ticker="ACME").price_date == date(2026, 12, 22)


@pytest.mark.parametrize("info", [{}, {**A_SHARE, "currentPrice": None}, {**A_SHARE, "regularMarketTime": None}])
def test_a_quote_without_a_dated_price_fails(quote, info):
    with pytest.raises(D1FetchError) as err:
        quote(info)
    assert err.value.code == "bad_payload"


@pytest.mark.parametrize("name,code", [("YFRateLimitError", "rate_limited"), ("ReadTimeout", "timeout"), ("SomethingElse", "network_error")])
def test_vendor_failures_are_coded(name, code):
    with patch("yfinance.Ticker", side_effect=type(name, (Exception,), {})("synthetic")):
        with pytest.raises(D1FetchError) as err:
            bv.fetch_anchor_quote("ACME", RunBudget(60))
    assert err.value.code == code


def test_no_quote_is_started_without_budget():
    with patch("yfinance.Ticker") as ticker, pytest.raises(D1FetchError) as err:
        bv.fetch_anchor_quote("ACME", RunBudget(1))
    assert err.value.code == "budget_exhausted" and not ticker.called
