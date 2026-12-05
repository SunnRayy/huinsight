"""``convert`` and ``ReportingContext`` (docs/api-specs/money-conversion-layer.md C1-C7).

In-memory ``fx_daily`` only (``conftest.fx_db``), synthetic rates, no network.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from decimal import Decimal

import pytest

from src.services.money import reporting
from src.services.money.convert import convert, cross_rate
from src.services.money.reporting import (
    CurrencyChoice, EnvelopeCollision, build_context, cny_context, context_for_job, with_envelope,
)
from tests.services.money._fx_helpers import put

D_OLD, D_NOW = date(2025, 1, 2), date(2026, 11, 20)


@pytest.fixture
def worked(fx_db):
    """ADR-030 §3: USDCNY 7.30 on 2025-01-02 and 6.60 on 2026-11-20."""
    put(fx_db, D_OLD, "USDCNY", 7.30, "FRED:DEXCHUS")
    put(fx_db, D_NOW, "USDCNY", 6.60, "FRED:DEXCHUS")
    return fx_db


class Counting:
    """A DB proxy that counts ``execute`` calls."""

    def __init__(self, conn):
        self.conn, self.calls = conn, 0

    def execute(self, *args, **kwargs):
        self.calls += 1
        return self.conn.execute(*args, **kwargs)


# C1
def test_worked_example(worked):
    ctx = cny_context(worked, today=D_NOW)
    assert convert(worked, 10000, "USD", D_OLD, "CNY").amount == 73000.0
    assert convert(worked, 10000, "USD", None, "CNY", ctx=ctx).amount == 66000.0
    assert convert(worked, 66000, "CNY", None, "USD", ctx=ctx).amount == 10000.0
    back = convert(worked, 66000, "CNY", D_NOW, "USD")
    assert back.amount == 10000.0 and back.rate_date == D_NOW and back.source == "FRED:DEXCHUS"


# C2
@pytest.mark.parametrize("amount", [1234.5678, Decimal("1234.5678")])
def test_identity_returns_the_same_object(worked, amount):
    result = convert(worked, amount, "CNY", D_NOW, "CNY")
    assert result.amount is amount and result.rate == 1.0 and result.source == "identity"
    assert convert(worked, amount, "usd", None, "USD").amount is amount


# C3
def test_cross_rate_through_cny(fx_db):
    day = date(2026, 6, 1)
    put(fx_db, day, "HKDCNY", 0.85, "FRED:DEXCHUS/DEXHKUS")
    put(fx_db, day, "USDCNY", 6.80, "FRED:DEXCHUS")
    result = convert(fx_db, 100, "HKD", day, "USD")
    assert result.amount == 100 * 0.85 / 6.80
    assert result.rate_date == day and result.source == "FRED:DEXCHUS/DEXHKUS×FRED:DEXCHUS"
    assert cross_rate(fx_db, "HKD", "USD", day).amount == 1.0 * 0.85 / 6.80
    assert convert(fx_db, 100, "HKD", day + timedelta(days=30), "USD").reason == "missing_rate"


def test_cross_rate_with_one_leg_missing(fx_db):
    day = date(2026, 6, 1)
    put(fx_db, day, "USDCNY", 6.80, "FRED:DEXCHUS")
    result = convert(fx_db, 100, "HKD", day, "USD")
    assert (result.amount, result.reason) == (None, "missing_rate")


# C4
def test_unknown_is_unknown_never_zero_or_seven(fx_db):
    put(fx_db, date(2026, 1, 1), "USDCNY", 7.0, "FRED:DEXCHUS")
    cases = [
        (convert(fx_db, 100, "USD", date(2026, 1, 20), "CNY"), "missing_rate"),   # no row within 5 days
        (convert(fx_db, None, "USD", date(2026, 1, 1), "CNY"), "missing_native"),
        (convert(fx_db, 100, "EUR", date(2026, 1, 1), "CNY"), "unsupported_currency"),
        (convert(fx_db, 100, "CNY", date(2026, 1, 1), "EUR"), "unsupported_currency"),
    ]
    for result, reason in cases:
        assert result.amount is None and result.rate is None and result.reason == reason


def test_convert_never_uses_the_configured_fallback(fx_db):
    ctx = cny_context(fx_db, today=D_NOW)
    assert ctx.today_rate().basis == "config_fallback"
    result = convert(fx_db, 100, "USD", None, "CNY", ctx=ctx)
    assert (result.amount, result.reason) == (None, "missing_rate")
    assert ctx.to_r(100, "USD").amount is None


# C5
def test_today_rate_is_the_newest_row(fx_db):
    put(fx_db, D_NOW - timedelta(days=1), "USDCNY", 6.61, "FRED:DEXCHUS")
    put(fx_db, D_NOW, "USDCNY", 6.60, "live:yfinance")
    today = cny_context(fx_db, today=D_NOW).today_rate()
    assert (today.rate, today.date, today.source, today.basis) == (6.60, D_NOW, "live:yfinance", "stored")


def test_a_nine_day_old_row_is_stale_but_used(fx_db):
    put(fx_db, D_NOW - timedelta(days=9), "USDCNY", 6.70, "FRED:DEXCHUS")
    ctx = cny_context(fx_db, today=D_NOW)
    assert (ctx.today_rate().rate, ctx.today_rate().basis) == (6.70, "stale")
    assert ctx.usd_cny_today() == 6.70
    usd = build_context(fx_db, CurrencyChoice("USD", "query"), usd_ready=True, today=D_NOW)
    assert (usd.currency, usd.reason) == ("USD", None)  # a stale row still serves USD (the owner 2026-11-22)


def test_empty_table_cny_view_uses_the_labelled_fallback(fx_db):
    from src.data_manager.currency_converter import get_default_rate

    today = cny_context(fx_db, today=D_NOW).today_rate()
    assert (today.rate, today.date, today.source, today.basis) == (
        get_default_rate("USDCNY"), None, "config", "config_fallback")


def test_empty_table_usd_request_is_served_cny(fx_db):
    ctx = build_context(fx_db, CurrencyChoice("USD", "profile"), usd_ready=True, today=D_NOW)
    assert (ctx.currency, ctx.reason) == ("CNY", "rate_unavailable")
    assert ctx.today_rate().basis == "config_fallback"
    not_ready = build_context(fx_db, CurrencyChoice("USD", "query"), usd_ready=False, today=D_NOW)
    assert (not_ready.currency, not_ready.reason) == ("CNY", "endpoint_not_converted")


def test_usd_view_converts_native_first(worked):
    ctx = build_context(worked, CurrencyChoice("USD", "query"), usd_ready=True, today=D_NOW)
    assert ctx.currency == "USD"
    assert ctx.envelope()["currency_meta"]["fx_basis"] == "none"  # nothing asked for today's rate yet
    assert ctx.to_r(10000.0, "USD").amount == 10000.0      # identity, not value_cny ÷ r
    assert ctx.to_r(66000.0, "CNY").amount == 10000.0
    assert ctx.envelope()["reporting_currency"] == "USD" and ctx.envelope()["fx_rate"] == 6.60


# C6
def test_dated_and_today_lookups_are_memoised(worked):
    db = Counting(worked)
    ctx = cny_context(db, today=D_NOW)
    for _ in range(100):
        assert ctx.rate("USDCNY", D_OLD).rate == 7.30
    assert db.calls == 1
    for _ in range(100):
        ctx.today_rate()
        ctx.to_r(1.0, "USD")
    assert db.calls == 2


# C7
def test_net_worth_parity_across_currencies(worked):
    r = 6.60
    rows = [("USD", 12345.67), ("USD", 890.12), ("CNY", 50000.0), ("CNY", 1234.56)]
    nw_cny = sum(round(native * r, 2) if cur == "USD" else native for cur, native in rows)
    ctx = build_context(worked, CurrencyChoice("USD", "query"), usd_ready=True, today=D_NOW)
    nw_usd = sum(native if cur == "USD" else ctx.to_r(native, "CNY").amount for cur, native in rows)
    assert round(nw_usd * r, 2) == pytest.approx(round(nw_cny, 2), abs=0.01)


# Envelope helpers (reporting-currency.md A5, C9)
def test_envelope_shape_and_collision(worked):
    ctx = cny_context(worked, today=D_NOW)
    ctx.today_rate()
    body = with_envelope({"total": 1.0}, ctx)
    assert body == {"total": 1.0, "reporting_currency": "CNY", "fx_rate": 6.60, "fx_as_of": "2026-11-20",
                    "currency_meta": {"requested": "CNY", "requested_from": "default", "fx_pair": "USDCNY",
                                      "fx_source": "FRED:DEXCHUS", "fx_basis": "stored", "reason": None}}
    assert with_envelope({"reporting_currency": "CNY"}, ctx)["reporting_currency"] == "CNY"
    with pytest.raises(EnvelopeCollision):
        with_envelope({"reporting_currency": "USD"}, ctx)
    assert ctx.headers() == {"X-Reporting-Currency": "CNY", "X-FX-Rate": "6.6", "X-FX-As-Of": "2026-11-20"}


def test_with_envelope_leaves_arrays_and_direct_calls_alone(worked):
    ctx = cny_context(worked, today=D_NOW)
    rows = [{"value": 1.0}]
    assert with_envelope(rows, ctx) is rows
    body = {"value": 1.0}
    assert with_envelope(body, object()) is body  # a route called from Python without a context


def test_context_for_job_reads_the_profile(fx_db, caplog):
    fx_db.execute("CREATE TABLE user_profile (id INTEGER PRIMARY KEY, reporting_currency VARCHAR)")
    assert context_for_job(fx_db).choice == CurrencyChoice("CNY", "default")
    fx_db.execute("INSERT INTO user_profile VALUES (1, 'USD')")
    job = context_for_job(fx_db, usd_ready=True, today=D_NOW)
    assert job.choice == CurrencyChoice("USD", "profile")
    assert (job.currency, job.reason) == ("CNY", "rate_unavailable")
    with caplog.at_level(logging.WARNING, logger=reporting.__name__):
        assert reporting.read_stored_currency(object()) is None  # read error → default, logged
    assert "profile read failed" in caplog.text
