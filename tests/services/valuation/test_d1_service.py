"""Refresh, storage and panel of the D1 engine, on a temp DB with a fake network (valuation-d1-engine.md).

Hang Seng source 1, expiry and manual values are in ``test_d1_service_values.py``.
"""
import json
import threading
import time
from datetime import date, timedelta

import pytest

from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from src.services.valuation import d1_config as cfg
from src.services.valuation import d1_service
from src.services.valuation import d1_store as store
from src.services.valuation.d1_engine import RawPoint
from src.services.valuation.d1_errors import D1FetchError, D1RateLimited, D1RefreshInProgress, D1ValidationError
from tests.services.valuation import _d1_fixture as fx
from tests.services.valuation._d1_fixture import (
    CODES, FRIDAY, TODAY, YESTERDAY, manual, outcomes, panel, series, source,
)

NOVEMBER_END = date(2026, 11, 30)


@pytest.fixture
def path(tmp_path):
    return fx.build_db(tmp_path / "d1.duckdb")


@pytest.fixture
def net():
    return fx.FakeNet()


@pytest.fixture
def refresh(path, net, monkeypatch):
    yield from fx.refresher(path, net, monkeypatch)


# ── reading an empty and a full panel ────────────────────────────────────────

def test_nothing_stored_is_absence_not_an_error(path):
    result = panel(path)
    assert [r["code"] for r in result["csi"]] == ["000300", "000905", "000016", "931139", "000510"]
    for row in result["csi"] + result["hsi"]["sources"]:
        assert (row["auto"], row["in_use"], row["not_in_use_reason"]) == (None, None, "no_value")
        assert row["last_attempt"] == {"status": "never", "error_code": None, "attempted_at": None}
    assert (result["hsi"]["veto_gate"], result["hsi"]["dca_pause"], result["hsi"]["uses_manual"]) == ("incomplete", None, False)
    assert {(r["veto_gate"], r["dca_multiplier"], r["dca_reason"]) for r in result["csi"]} == {("incomplete", None, "no_usable_value")}


def test_a_good_refresh_fills_every_row(path, refresh, net):
    net.csi["000905"] = series(74.95)
    net.csi["000016"] = series(82)
    result = refresh()
    json.dumps(result)
    assert (result["status"], result["forced"]) == ("ok", False)
    assert result["started_at"].endswith("+00:00")
    assert outcomes(result)["anchors"] == ("skipped_not_configured", None)
    shown = panel(path)
    first, near, high = (source(shown, k) for k in ("csi_000300", "csi_000905", "csi_000016"))
    assert (first["veto_gate"], first["dca_multiplier"], first["needs_recheck"]) == ("pass", 1.0, True)   # 50.00
    assert near["auto"]["near_decision_lines"] == [75] and near["recheck_reasons"] == ["near_line"]
    assert (high["veto_gate"], high["dca_multiplier"]) == ("vetoed", 1.0)
    auto = first["auto"]
    assert (auto["as_of_date"], auto["age_days"], auto["window_start"], auto["window_end"]) == (
        "2026-12-22", 1, "2016-12-23", "2026-12-23")
    assert auto["calendar"] == {"calendar_source": "csi300", "dropped_dates": [], "missing_dates": []}
    assert auto["fetched_at"] == "2026-12-23T01:00:00+00:00"
    assert (shown["hsi"]["veto_gate"], shown["hsi"]["dca_pause"]) == ("pass", False)


def test_stored_snapshots_equal_a_recompute_from_history(path, refresh, net):
    net.eniu, net.month_end = series(58, last=FRIDAY, fingerprints=False), None
    net.month_end = net._month_ends() + [RawPoint(NOVEMBER_END, 12.0)]
    refresh()
    stored, recomputed = panel(path), panel(path, end_date=TODAY)
    for row in stored["csi"] + stored["hsi"]["sources"]:
        again = source(recomputed, row["series_key"])["auto"]
        assert {**row["auto"], "calendar": None} == again


# ── order and connections ────────────────────────────────────────────────────

def test_no_connection_is_open_while_fetching(path, refresh, net):
    def check(_name):                                  # a writable open fails while any reader is open
        with DatabaseConnector(path, read_only=False) as db:
            db.execute("SELECT 1")
    net.on_call = check
    assert refresh()["status"] == "ok"
    assert set(net.calls) == {"csindex", "eniu", "hsi_month_end", "danjuan"}


def test_a_reader_open_at_the_store_step_only_delays_it(path, refresh, net):
    readers, lock = [], threading.Lock()

    def open_reader(_name):
        with lock:
            if not readers:
                readers.append(connect_readonly_with_retry(path))
                threading.Timer(0.6, readers[0].close).start()
    net.on_call = open_reader
    started = time.monotonic()
    assert refresh()["status"] == "ok"
    assert time.monotonic() - started >= 0.4
    assert source(panel(path), "csi_000300")["auto"] is not None


def test_one_run_at_a_time(path, refresh, net):
    entered, leave, errors = threading.Event(), threading.Event(), []
    net.on_call = lambda name: (entered.set(), leave.wait(10))
    worker = threading.Thread(target=refresh)
    worker.start()
    assert entered.wait(10)
    try:
        d1_service.refresh_d1(path, today=TODAY, fetchers=net.fetchers())
    except D1RefreshInProgress as exc:
        errors.append(exc)
    leave.set()
    worker.join()
    assert len(errors) == 1


# ── cache and limits ─────────────────────────────────────────────────────────

def test_same_day_is_skipped_and_force_is_not(path, refresh, net):
    refresh()
    net.calls.clear()
    again = refresh()
    assert (again["status"], net.calls) == ("skipped", [])
    assert outcomes(again)["csi_000300"] == ("skipped_today", None)
    assert {r["as_of_date"] for r in again["results"] if r["key"] != "anchors"} == {"2026-12-22"}
    assert refresh(force_refresh=True)["status"] == "ok"
    net.calls.clear()
    assert refresh(today=TODAY + timedelta(days=1))["status"] == "ok" and net.calls


def test_the_five_indexes_are_one_unit_and_the_hang_seng_sources_are_not(path, refresh, net):
    net.csi["000510"] = D1FetchError("timeout")
    net.danjuan = D1FetchError("timeout")
    assert refresh()["status"] == "partial"
    net.calls.clear()
    second = outcomes(refresh())
    assert sorted(net.calls) == ["csindex", "danjuan"]
    assert second["csi_000300"][0] == "refreshed" and second["hsi_official"][0] == "skipped_today"


def test_sixty_seconds_between_two_runs_of_the_same_key(path, refresh, net):
    refresh(targets=["csindex"])
    with pytest.raises(D1RateLimited) as err:
        refresh(reset=False, force_refresh=True, targets=["csindex"])
    assert 1 <= err.value.retry_after <= 60
    mixed = refresh(reset=False, force_refresh=True, targets=["csindex", "hsi"])      # a new key runs at once
    assert outcomes(mixed)["csi_000300"][0] == "skipped_recent"
    assert outcomes(mixed)["hsi_official"][0] == "refreshed"


def test_forced_runs_are_limited_per_day(path, refresh, monkeypatch):
    monkeypatch.setenv("UIS_D1_FORCED_DAILY_LIMIT", "2")
    monkeypatch.setattr(cfg, "KEY_COOLDOWN_SECONDS", 0.0)
    refresh(force_refresh=True, targets=["hsi"])
    refresh(reset=False, force_refresh=True, targets=["hsi"])
    with pytest.raises(D1RateLimited) as err:
        refresh(reset=False, force_refresh=True, targets=["hsi"])
    assert 1 <= err.value.retry_after <= 86_400
    assert refresh(reset=False, targets=["csindex"])["status"] == "ok"                # a plain run is not counted
    assert refresh(reset=False, force_refresh=True, targets=["hsi"], today=TODAY + timedelta(days=1))


@pytest.mark.parametrize("targets", [[], ["other"], "hsi", [1]])
def test_unknown_targets(refresh, targets):
    with pytest.raises(D1ValidationError) as err:
        refresh(targets=targets)
    assert err.value.code == "refresh_target_invalid"


# ── failures ─────────────────────────────────────────────────────────────────

def test_a_failure_keeps_the_old_value_and_says_so(path, refresh, net):
    refresh()
    before = source(panel(path), "csi_000905")
    net.csi["000905"] = D1FetchError("timeout")
    assert refresh(force_refresh=True)["status"] == "partial"
    after = source(panel(path), "csi_000905")
    assert after["auto"] == before["auto"] and after["in_use"] == "auto"
    assert (after["last_attempt"]["status"], after["last_attempt"]["error_code"]) == ("failed", "timeout")


def test_all_failed_is_reported_and_stored(path, refresh, net):
    net.fail_all()
    result = refresh()
    assert result["status"] == "failed"                 # "anchors: not configured" is not an attempt
    assert {r["last_attempt"]["error_code"] for r in panel(path)["csi"]} == {"network_error"}


def test_an_unexpected_exception_is_one_sources_internal_error(path, refresh, net):
    net.danjuan = RuntimeError("synthetic /secret/path")
    result = refresh()
    assert outcomes(result)["hsi_danjuan"] == ("failed", "internal_error")
    assert "secret" not in json.dumps(result)


@pytest.mark.parametrize("bad,code", [(-1.0, "bad_payload"), (900.0, "bad_payload")])
def test_a_bad_value_fails_that_series_only(path, refresh, net, bad, code):
    net.csi["000016"] = net.csi["000016"][:-1] + [RawPoint(YESTERDAY, bad, (1, 1))]
    result = outcomes(refresh())
    assert result["csi_000016"] == ("failed", code) and result["csi_000905"] == ("refreshed", None)


def test_a_gap_inside_the_window_fails_the_series(path, refresh, net):
    full = series(50)
    net.csi["000905"] = [p for p in full if not date(2020, 3, 1) <= p.day <= date(2020, 3, 20)]
    result = outcomes(refresh())
    assert result["csi_000905"] == ("failed", "series_gap") and result["csi_000300"][1] is None


def test_a_shrunk_series_writes_nothing_until_it_is_accepted(path, refresh, net):
    refresh()
    with connect_readonly_with_retry(path) as db:
        before = store.load_series(db, "csi_000905")
    gone = {p.day for p in series(50)[100:1200:150]}                                   # 8 single days
    net.csi["000905"] = [p for p in series(70) if p.day not in gone]
    assert outcomes(refresh(force_refresh=True))["csi_000905"] == ("failed", "series_shrunk")
    with connect_readonly_with_retry(path) as db:
        assert store.load_series(db, "csi_000905") == before
    assert outcomes(refresh(force_refresh=True, allow_shrink=True))["csi_000905"] == ("refreshed", None)
    with connect_readonly_with_retry(path) as db:
        assert not gone & set(store.load_series(db, "csi_000905"))
    assert source(panel(path), "csi_000905")["auto"]["calendar"]["missing_dates"] == sorted(d.isoformat() for d in gone)


def test_a_floating_last_point_is_replaced(path, refresh, net):
    net.danjuan = series(40, fingerprints=False, step=5) + [RawPoint(TODAY, 11.0)]
    refresh()
    later = TODAY + timedelta(days=2)
    net.danjuan = [p for p in net.danjuan if p.day != TODAY] + [RawPoint(later, 12.0)]
    refresh(today=later)
    with connect_readonly_with_retry(path) as db:
        days = store.load_series(db, "hsi_danjuan")
    assert TODAY not in days and later in days


# ── calendar fallback ────────────────────────────────────────────────────────

def test_without_csi300_its_stored_dates_are_the_calendar(path, refresh, net):
    holiday, new_day = date(2020, 6, 25), TODAY
    for code in CODES:
        net.csi[code] = [p for p in series(50) if p.day != holiday]
    refresh()
    with_filler = series(50, last=new_day)                                             # all others show the holiday
    net.csi = {code: with_filler for code in CODES}
    net.csi["000300"] = D1FetchError("timeout")
    tomorrow = TODAY + timedelta(days=1)
    result = outcomes(refresh(today=tomorrow))
    assert result["csi_000300"] == ("failed", "timeout") and result["csi_000905"] == ("refreshed", None)
    auto = source(panel(path, today=tomorrow), "csi_000905")["auto"]
    assert auto["calendar"]["calendar_source"] == "csi300_stored"
    assert auto["calendar"]["dropped_dates"] == ["2020-06-25"]                         # majority would have kept it
    assert auto["as_of_date"] == new_day.isoformat()                                   # newer day: majority vote


def test_without_any_csi300_date_majority_decides(path, refresh, net):
    net.csi["000300"] = D1FetchError("bad_payload")
    refresh()
    assert source(panel(path), "csi_000016")["auto"]["calendar"]["calendar_source"] == "majority"


def test_a_broken_csi300_series_is_not_used_as_the_calendar(path, refresh, net):
    net.csi["000300"] = [p for p in series(50) if not date(2020, 3, 1) <= p.day <= date(2020, 4, 20)]
    result = outcomes(refresh())
    assert result["csi_000300"] == ("failed", "series_gap") and result["csi_000905"] == ("refreshed", None)
    assert date(2020, 3, 10).isoformat() not in source(panel(path), "csi_000905")["auto"]["calendar"]["dropped_dates"]


# ── end_date ─────────────────────────────────────────────────────────────────

def test_end_date_recomputes_as_of_that_day(path, refresh, net):
    net.csi["000300"] = series(50, first=date(2015, 12, 23))
    refresh()
    shown = panel(path, end_date="2026-11-30")
    auto = source(shown, "csi_000300")["auto"]
    assert shown["evaluated_for"] == "2026-11-30"
    assert (auto["as_of_date"], auto["window_start"], auto["age_days"]) == ("2026-11-30", "2016-11-30", 0)
    assert auto["first_date"] == "2016-11-30" and auto["calendar"] is None
    assert auto["percentile"] == 100.0                                                 # the series rises to that day


def test_a_new_manual_value_does_not_change_last_months_gate(path):
    for key in ("hsi_official", "hsi_danjuan"):
        manual(path, key, 50.0, date(2026, 11, 28), today=date(2026, 11, 30))
    before = panel(path, end_date="2026-11-30")["hsi"]
    assert before["veto_gate"] == "pass"
    manual(path, "hsi_official", 90.0, date(2026, 12, 20))
    assert panel(path, end_date="2026-11-30")["hsi"] == before
    assert panel(path)["hsi"]["veto_gate"] == "vetoed"


@pytest.mark.parametrize("end_date", ["2026-12-24", "2025-12-22", "soon", ""])
def test_end_date_out_of_range(path, end_date):
    with pytest.raises(D1ValidationError) as err:
        panel(path, end_date=end_date)
    assert err.value.code == "end_date_out_of_range"
    assert panel(path, end_date="2025-12-23")["evaluated_for"] == "2025-12-23"


def test_every_reading_key_has_a_row(path):
    shown = panel(path)
    assert [r["series_key"] for r in shown["csi"] + shown["hsi"]["sources"]] == list(cfg.READINGS)
