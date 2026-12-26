"""Valuation anchors: evaluation, settings checks and stored observations (valuation-d1-engine.md A5, F4).

Every line, price and book value here is invented.
"""
import json
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from src.database.connector import connect_readonly_with_retry, connect_writable_with_retry
from src.services.valuation import anchors, d1_guard, d1_service
from src.services.valuation import d1_store as store
from src.services.valuation.anchors import AnchorObservation, AnchorSettings, evaluate_anchor
from src.services.valuation.d1_errors import D1FetchError, D1ValidationError
from tests.services.valuation import _d1_fixture as fx
from tests.services.valuation._d1_fixture import TODAY, YESTERDAY

D = Decimal
QUARTER, EARLIER = date(2026, 9, 30), date(2026, 6, 30)
LINES = AnchorSettings(invalidation_threshold=D("2.10"), recovery_threshold=D("1.30"), historical_median=D("1.50"))


def seen(**change) -> AnchorObservation:
    values = dict(price=D("320.00"), price_date=YESTERDAY, currency="USD", financial_currency="USD",
                  denominator=D("200.00"), denominator_as_of=QUARTER, share_class_ratio=1, sec_check="not_applicable")
    return AnchorObservation(**{**values, **change})


def judge(settings=LINES, today=TODAY, **change):
    result = evaluate_anchor(settings, seen(**change), today=today)
    json.dumps(result)
    return result


# ── evaluation ───────────────────────────────────────────────────────────────

def test_distances_and_target_prices():
    result = judge()
    assert (result["current_value"], result["status"], result["status_reason"]) == (1.6, "neutral", None)
    assert result["invalidation"] == {"distance_pct": 31.25, "target_price": 420.0}
    assert result["recovery"] == {"distance_pct": -18.75, "target_price": 260.0}
    assert result["denominator"] == {"value": 200.0, "as_of": "2026-09-30", "source": "yfinance", "share_class_ratio": 1,
                                     "is_stale": False, "sec_check": "not_applicable"}


@pytest.mark.parametrize("price,status", [
    ("420.00", "invalidated"), ("419.99", "near_invalidation"),
    ("400.00", "near_invalidation"),                       # 2.10 / 2.00 − 1 is exactly 5 %
    ("399.99", "neutral"), ("260.01", "neutral"), ("260.00", "below_recovery"), ("10.00", "below_recovery")])
def test_status_boundaries_on_the_exact_ratio(price, status):
    assert judge(price=D(price))["status"] == status


@pytest.mark.parametrize("settings,price,status", [
    (AnchorSettings(invalidation_threshold=D("2.10")), "10", "neutral"),
    (AnchorSettings(invalidation_threshold=D("2.10")), "500", "invalidated"),
    (AnchorSettings(recovery_threshold=D("1.30")), "5000", "neutral"),
    (AnchorSettings(recovery_threshold=D("1.30")), "10", "below_recovery")])
def test_one_line_is_enough(settings, price, status):
    result = judge(settings, price=D(price))
    assert result["status"] == status
    assert (result["invalidation"] is None) is (settings.invalidation_threshold is None)
    assert (result["recovery"] is None) is (settings.recovery_threshold is None)


@pytest.mark.parametrize("settings,change,reason", [
    (AnchorSettings(), {}, "thresholds_not_set"),
    (AnchorSettings(), {"price": None}, "thresholds_not_set"),
    (LINES, {"price": None}, "price_missing"),
    (LINES, {"price": None, "denominator": None}, "price_missing"),
    (LINES, {"denominator": None}, "denominator_missing"),
    (LINES, {"denominator": None, "currency": "USD", "financial_currency": "TWD"}, "currency_mismatch"),
    (LINES, {"sec_check": "mismatch"}, "denominator_mismatch")])
def test_no_status_always_has_a_reason(settings, change, reason):
    result = judge(settings, **change)
    assert (result["status"], result["status_reason"]) == (None, reason)


def test_a_missing_price_keeps_the_denominator_and_the_reverse():
    assert judge(price=None)["denominator"]["value"] == 200.0
    assert judge(denominator=None)["price"] == 320.0


@pytest.mark.parametrize("close_day,source,price", [
    (YESTERDAY, "market_daily", 300.0), (TODAY, "market_daily", 300.0),
    (YESTERDAY - timedelta(days=1), "yfinance", 320.0)])
def test_the_later_price_wins_and_a_tie_goes_to_market_daily(close_day, source, price):
    result = judge(close=(close_day, D("300.00")))
    assert (result["price_source"], result["price"]) == (source, price)


@pytest.mark.parametrize("age,stale", [(7, False), (8, True)])
def test_an_old_price_is_marked(age, stale):
    result = judge(price_date=TODAY - timedelta(days=age))
    assert result["price_is_stale"] is stale and result["status"] == "neutral"


MANUAL = AnchorSettings(invalidation_threshold=D("2.10"), manual_denominator=D("160.00"), denominator_as_of=QUARTER)


@pytest.mark.parametrize("change,source,value", [
    ({}, "manual", 160.0),                                                    # the same quarter: typed wins
    ({"denominator_as_of": EARLIER}, "manual", 160.0),
    ({"denominator_as_of": date(2026, 12, 20)}, "yfinance", 200.0),           # a later report replaces it
    ({"denominator_as_of": date(2026, 12, 20), "sec_check": "mismatch"}, "manual", 160.0),
    ({"denominator_as_of": None}, "manual", 160.0), ({"denominator": None}, "manual", 160.0)])
def test_typed_book_value_against_the_automatic_one(change, source, value):
    block = judge(MANUAL, **change)["denominator"]
    assert (block["source"], block["value"]) == (source, value)
    assert block["sec_check"] == ("not_applicable")


@pytest.mark.parametrize("as_of,stale", [(TODAY - timedelta(days=160), False), (TODAY - timedelta(days=161), True), (None, True)])
def test_an_old_report_is_marked(as_of, stale):
    assert judge(denominator_as_of=as_of)["denominator"]["is_stale"] is stale


# ── settings ─────────────────────────────────────────────────────────────────

@pytest.fixture
def path(tmp_path):
    d1_guard.reset_for_tests()
    yield fx.build_db(tmp_path / "anchors.duckdb")
    d1_guard.reset_for_tests()


BODY = {"invalidation_threshold": 2.10, "recovery_threshold": 1.30, "historical_median": 1.50}


def put(path, body=None, ticker="ACME", metric="pb_ratio"):
    with connect_writable_with_retry(path) as db:
        return anchors.upsert_anchor(db, ticker, metric, BODY if body is None else body, today=TODAY)


def listed(path):
    with connect_readonly_with_retry(path) as db:
        result = anchors.get_anchors(db, today=TODAY)
    json.dumps(result)
    return result["anchors"]


def test_no_anchor_is_an_empty_list_in_a_dict(path):
    with connect_readonly_with_retry(path) as db:
        assert anchors.get_anchors(db) == {"anchors": []}


def test_put_replaces_every_setting(path):
    first = put(path, {**BODY, "manual_denominator": 200, "denominator_as_of": "2026-09-30", "notes": " Synthetic "})
    assert (first["invalidation_threshold"], first["historical_median"], first["manual_denominator"]) == (2.1, 1.5, 200.0)
    assert (first["denominator_as_of"], first["notes"]) == ("2026-09-30", "Synthetic")
    assert (first["status"], first["status_reason"]) == (None, "price_missing")
    assert first["last_attempt"] == {"status": "never", "error_code": None, "attempted_at": None}
    second = put(path, {"recovery_threshold": 1.25})
    assert second["recovery_threshold"] == 1.25
    for name in ("invalidation_threshold", "historical_median", "manual_denominator", "denominator_as_of", "notes"):
        assert second[name] is None
    assert listed(path) == [second]


@pytest.mark.parametrize("typed,stored", [("brk/b", "BRK-B"), ("BRK.B", "BRK-B"), (" acme ", "ACME")])
def test_one_spelling_per_ticker(path, typed, stored):
    assert put(path, ticker=typed)["ticker"] == stored
    assert put(path, ticker=stored)["ticker"] == stored and len(listed(path)) == 1


@pytest.mark.parametrize("change,code", [
    ({"invalidation_threshold": None, "recovery_threshold": None}, "anchor_lines_invalid"),
    ({"recovery_threshold": 2.10}, "anchor_lines_invalid"), ({"recovery_threshold": 2.2}, "anchor_lines_invalid"),
    ({"invalidation_threshold": 0}, "anchor_lines_invalid"), ({"recovery_threshold": -1}, "anchor_lines_invalid"),
    ({"historical_median": 0}, "anchor_lines_invalid"), ({"historical_median": "high"}, "anchor_lines_invalid"),
    ({"recovery_threshold": 0.00001}, "anchor_lines_invalid"), ({"invalidation_threshold": 1e12}, "anchor_lines_invalid"),
    ({"manual_denominator": 200}, "anchor_denominator_incomplete"),
    ({"denominator_as_of": "2026-09-30"}, "anchor_denominator_incomplete"),
    ({"manual_denominator": 0, "denominator_as_of": "2026-09-30"}, "anchor_denominator_incomplete"),
    ({"manual_denominator": 200, "denominator_as_of": "2026-12-24"}, "anchor_denominator_incomplete"),
    ({"manual_denominator": 200, "denominator_as_of": "Q3"}, "anchor_denominator_incomplete"),
    ({"notes": "x" * 501}, "notes_too_long")])
def test_settings_checks(path, change, code):
    with pytest.raises(D1ValidationError) as err:
        put(path, {**BODY, **change})
    assert err.value.code == code and listed(path) == []


@pytest.mark.parametrize("ticker,metric,code", [
    ("ACME", "pe_ratio", "anchor_metric_unsupported"), ("", "pb_ratio", "anchor_ticker_invalid"),
    ("A B", "pb_ratio", "anchor_ticker_invalid"), ("X" * 16, "pb_ratio", "anchor_ticker_invalid"),
    ("A';--", "pb_ratio", "anchor_ticker_invalid")])
def test_key_checks(path, ticker, metric, code):
    with connect_writable_with_retry(path) as db:
        for call in (lambda: anchors.upsert_anchor(db, ticker, metric, BODY), lambda: anchors.delete_anchor(db, ticker, metric)):
            with pytest.raises(D1ValidationError) as err:
                call()
            assert err.value.code == code


def test_delete(path):
    put(path)
    with connect_writable_with_retry(path) as db:
        assert anchors.delete_anchor(db, "acme", "pb_ratio") is True
        assert anchors.delete_anchor(db, "acme", "pb_ratio") is False
    assert listed(path) == []


# ── refresh ──────────────────────────────────────────────────────────────────

def run(path, net, force=False):
    d1_guard.reset_for_tests()
    return d1_service.refresh_d1(path, targets=["anchors"], force_refresh=force, today=TODAY, fetchers=net.fetchers())


def test_no_anchor_is_skipped_never_failed(path):
    net = fx.FakeNet()
    result = run(path, net)
    assert (result["status"], net.calls) == ("skipped", [])
    assert result["results"] == [{"key": "anchors", "outcome": "skipped_not_configured", "as_of_date": None, "error_code": None}]


def test_a_refresh_fills_the_observation_and_settings_survive_it(path, monkeypatch):
    monkeypatch.setattr(store, "utc_now", lambda: datetime(2026, 12, 23, 1, 0, 0))
    net = fx.FakeNet()
    put(path)
    result = run(path, net)
    assert result["results"] == [{"key": "ACME/pb_ratio", "outcome": "refreshed", "as_of_date": "2026-12-22", "error_code": None}]
    row = listed(path)[0]
    assert (row["current_value"], row["status"], row["price_currency"]) == (1.6, "neutral", "USD")
    assert (row["invalidation_threshold"], row["last_attempt"]["status"]) == (2.1, "ok")
    assert put(path, {"invalidation_threshold": 1.62})["status"] == "near_invalidation"      # no new fetch needed
    assert run(path, net)["results"][0]["outcome"] == "skipped_today" and net.calls == ["ACME"]


def test_a_failed_refresh_keeps_the_last_price(path):
    net = fx.FakeNet()
    put(path)
    run(path, net)
    net.quotes["ACME"] = D1FetchError("timeout")
    result = run(path, net, force=True)
    assert (result["status"], result["results"][0]["error_code"]) == ("failed", "timeout")
    row = listed(path)[0]
    assert (row["price"], row["status"]) == (320.0, "neutral")
    assert (row["last_attempt"]["status"], row["last_attempt"]["error_code"]) == ("failed", "timeout")


def test_one_ticker_failing_does_not_stop_the_other(path):
    net = fx.FakeNet()
    net.quotes["ZETA"] = D1FetchError("no_price")
    put(path)
    put(path, ticker="ZETA")
    assert run(path, net)["status"] == "partial"
    assert [(r["ticker"], r["status"]) for r in listed(path)] == [("ACME", "neutral"), ("ZETA", None)]


def test_market_daily_supplies_a_later_price(path):
    put(path, ticker="BRK-B")
    net = fx.FakeNet()
    net.quotes["BRK-B"] = fx.quote(price=320.0, day=YESTERDAY, ratio=1500, sec="verified")
    run(path, net)
    with connect_writable_with_retry(path) as db:
        db.execute("INSERT INTO market_daily VALUES ('BRK-B', ?, 340.0), ('BRK-B', ?, NULL)", [TODAY, TODAY + timedelta(days=1)])
    row = listed(path)[0]
    assert (row["price"], row["price_date"], row["price_source"]) == (340.0, TODAY.isoformat(), "market_daily")
    assert (row["denominator"]["share_class_ratio"], row["denominator"]["sec_check"]) == (1500, "verified")


@pytest.mark.parametrize("later,verdict", [
    (dict(), "mismatch"),                                   # the same figure: the failed check still counts
    (dict(book=210.0), "unavailable"), (dict(as_of=date(2026, 12, 20)), "unavailable")])
def test_an_unanswered_check_keeps_the_verdict_on_the_same_figure(path, later, verdict):
    net = fx.FakeNet()
    put(path)
    net.quotes["ACME"] = fx.quote(sec="mismatch")
    run(path, net)
    assert listed(path)[0]["status_reason"] == "denominator_mismatch"
    net.quotes["ACME"] = fx.quote(sec="unavailable", **later)
    run(path, net, force=True)
    row = listed(path)[0]
    if verdict == "mismatch":
        assert (row["denominator"], row["status_reason"]) == (None, "denominator_mismatch")
    else:
        assert row["denominator"]["sec_check"] == verdict and row["status"] is not None
