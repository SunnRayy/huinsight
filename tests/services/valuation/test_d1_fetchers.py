"""D1 fetchers on small invented payloads: parsing, pacing, waits and the time budget (F3, F5). No network."""
import io
from datetime import date, datetime
from unittest.mock import MagicMock

import pytest
import requests
from openpyxl import Workbook

from src.services.valuation import d1_config as cfg
from src.services.valuation.d1_errors import D1FetchError
from src.services.valuation.fetchers import csindex_d1, d1_http, hsi_pe
from src.services.valuation.fetchers.d1_http import RunBudget, d1_get

START, END = date(2024, 12, 30), date(2026, 6, 30)


class Clock:
    """Time that moves only when something sleeps, or by ``per_request`` for each request."""

    def __init__(self, per_request=0.0):
        self.now, self.sleeps, self.per_request = 0.0, [], per_request

    def budget(self, seconds=cfg.RUN_BUDGET_SECONDS):
        return RunBudget(seconds, clock=lambda: self.now, sleep=self._sleep)

    def _sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def reply(status=200, body=None, content=b"", headers=None):
    response = MagicMock(status_code=status, content=content, headers=headers or {})
    response.json.side_effect = (lambda: body) if body is not None else ValueError("not JSON")
    return response


@pytest.fixture
def web(monkeypatch):
    """``web(answers)``: each request takes the next answer (an exception is raised); a callable gets the call."""
    calls = []

    def install(answers, clock=None):
        queue = list(answers) if not callable(answers) else None

        def get(url, **kwargs):
            calls.append((url, kwargs))
            if clock is not None:
                clock.now += clock.per_request
            answer = answers(url, **kwargs) if queue is None else queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(d1_http, "http_get", get)
        return calls
    monkeypatch.delenv("UIS_D1_THROTTLE_SECONDS", raising=False)
    return install


def code_of(call):
    with pytest.raises(D1FetchError) as err:
        call()
    return err.value.code


# ── one GET ──────────────────────────────────────────────────────────────────

def test_the_clients_own_retries_are_off(web):
    calls = web([reply(body={})])
    d1_get("https://syn", source="eniu", budget=Clock().budget())
    options = calls[0][1]
    assert (options["retry_statuses"], options["respect_retry_after"], options["retry_connection"]) == (False,) * 3
    assert options["timeout"] == (cfg.CONNECT_TIMEOUT, cfg.READ_TIMEOUT["eniu"])


def test_a_retry_after_of_hours_is_ignored(web):
    clock = Clock()
    web([reply(429, headers={"Retry-After": "7200"}), reply(429, headers={"Retry-After": "7200"}), reply(body={})])
    d1_get("https://syn", source="csindex", budget=clock.budget(), limit_waits=(20, 60))
    assert clock.sleeps == [20, 60]


@pytest.mark.parametrize("failure,code", [
    (requests.ReadTimeout(), "timeout"), (requests.ConnectTimeout(), "timeout"),
    (requests.ConnectionError(), "network_error"), (requests.exceptions.SSLError(), "network_error"),
    (reply(503), "http_error")])
def test_a_transient_failure_is_tried_once_more(web, failure, code):
    clock = Clock()
    calls = web([failure, reply(body={}), failure, failure])
    assert d1_get("https://syn", source="hsi", budget=clock.budget()).status_code == 200
    assert code_of(lambda: d1_get("https://syn", source="hsi", budget=clock.budget())) == code
    assert (len(calls), clock.sleeps) == (4, [cfg.RETRY_WAIT_SECONDS] * 2)


@pytest.mark.parametrize("status,code", [(404, "http_error"), (403, "http_error"), (429, "rate_limited")])
def test_a_refusal_is_final(web, status, code):
    calls = web([reply(status)])
    assert code_of(lambda: d1_get("https://syn", source="hsi", budget=Clock().budget())) == code
    assert len(calls) == 1


def test_the_budget_is_checked_before_each_request_and_each_wait(web):
    clock = Clock()
    calls = web(lambda url, **_: reply(429))
    assert code_of(lambda: d1_get("https://syn", source="csindex", budget=clock.budget(15), limit_waits=(20,))) \
        == "budget_exhausted"
    assert (len(calls), clock.sleeps) == (1, [])                               # the wait did not fit
    assert code_of(lambda: d1_get("https://syn", source="csindex", budget=clock.budget(4))) == "budget_exhausted"
    assert len(calls) == 1                                                     # no request was started


def test_the_read_timeout_is_cut_to_what_is_left(web):
    calls = web([reply(body={})])
    d1_get("https://syn", source="eniu", budget=Clock().budget(7))
    assert calls[0][1]["timeout"] == (7, 7)


def test_the_whole_budget_is_240_seconds():
    assert cfg.RUN_BUDGET_SECONDS == 240


# ── CSIndex ──────────────────────────────────────────────────────────────────

def row(day, peg, close=None):
    return {"tradeDate": day.strftime("%Y%m%d"), "peg": peg, "close": close or day.toordinal(), "tradingVol": 7}


def test_rows_are_read_with_their_fingerprint(web):
    calls = web([reply(body={"data": [row(START, 12.3), row(date(2025, 1, 2), None)]})])
    points = csindex_d1.fetch_csindex(["000300"], START, END, Clock().budget())["000300"]
    assert [(p.day, p.pe, p.fingerprint) for p in points] == [
        (START, 12.3, (START.toordinal(), 7)), (date(2025, 1, 2), None, (date(2025, 1, 2).toordinal(), 7))]
    params = calls[0][1]["params"]
    assert params == {"indexCode": "000300", "startDate": "20241230", "endDate": "20260630"}


def test_requests_are_spaced(web, monkeypatch):
    clock = Clock()
    web(lambda url, **_: reply(body={"data": [row(START, 12.3)]}))
    csindex_d1.fetch_csindex(["1", "2", "3"], START, END, clock.budget())
    assert clock.sleeps == [3.0, 3.0]
    monkeypatch.setenv("UIS_D1_THROTTLE_SECONDS", "1.5")
    csindex_d1.fetch_csindex(["1", "2"], START, END, clock.budget())
    assert clock.sleeps[2:] == [1.5]


def test_a_truncated_answer_is_completed_by_year(web):
    asked = []

    def answer(url, params, **_):
        first, last = (datetime.strptime(params[k], "%Y%m%d").date() for k in ("startDate", "endDate"))
        asked.append((first, last))
        if first == START and last == END:
            return reply(body={"data": [row(date(2026, 3, 2), 15), row(date(2026, 3, 3), 16)]})
        if first == date(2025, 1, 1):          # the invented row of a holiday start, then the real day
            return reply(body={"data": [row(first, 13, 500), row(date(2025, 1, 2), 13, 500), row(date(2025, 1, 3), 14)]})
        return reply(body={"data": [row(first, 12)] if first == START else None})
    web(answer)
    points = csindex_d1.fetch_csindex(["000300"], START, END, Clock().budget())["000300"]
    assert asked[1:] == [(START, date(2024, 12, 31)), (date(2025, 1, 1), date(2025, 12, 31)),
                         (date(2026, 1, 1), date(2026, 3, 1))]
    assert [p.day for p in points] == [START, date(2025, 1, 2), date(2025, 1, 3), date(2026, 3, 2), date(2026, 3, 3)]


def test_a_young_index_with_empty_pe_rows_needs_no_segments(web):
    calls = web([reply(body={"data": [row(START, None), row(date(2026, 3, 2), 15)]})])
    assert len(csindex_d1.fetch_csindex(["000510"], START, END, Clock().budget())["000510"]) == 2
    assert len(calls) == 1


@pytest.mark.parametrize("status", [403, 429])
def test_rate_limit_waits_then_stops_for_the_remaining_indexes(web, status):
    clock = Clock()
    calls = web([reply(body={"data": [row(START, 12.3)]})] + [reply(status)] * 3)
    results = csindex_d1.fetch_csindex(["1", "2", "3", "4"], START, END, clock.budget())
    assert isinstance(results["1"], list)
    assert [results[c].code for c in ("2", "3", "4")] == ["rate_limited"] * 3
    assert (len(calls), clock.sleeps) == (4, [3.0, 20.0, 60.0])


def test_another_failure_does_not_stop_the_remaining_indexes(web):
    web([reply(404), reply(body={"data": [row(START, 12.3)]})])
    results = csindex_d1.fetch_csindex(["1", "2"], START, END, Clock().budget())
    assert results["1"].code == "http_error" and isinstance(results["2"], list)


def test_a_slow_source_runs_out_of_budget_not_of_time(web):
    clock = Clock(per_request=29)
    calls = web(lambda url, **_: requests.ReadTimeout(), clock)
    results = csindex_d1.fetch_csindex([str(n) for n in range(5)], START, END, clock.budget())
    assert results["4"].code == "budget_exhausted"
    assert clock.now <= cfg.RUN_BUDGET_SECONDS + 30 and len(calls) < 10


@pytest.mark.parametrize("body", [
    None, [], {}, {"data": "x"}, {"data": [{"peg": 1}]}, {"data": [{**row(START, 1), "tradeDate": "soon"}]},
    {"success": False, "code": "500", "data": None},
    {"success": True, "code": "403", "data": None},
    {"code": 500, "data": []},
])
def test_an_unknown_format_is_a_bad_payload(web, body):
    web([reply(body=body)])
    assert csindex_d1.fetch_csindex(["1"], START, END, Clock().budget())["1"].code == "bad_payload"


# ── Hang Seng ────────────────────────────────────────────────────────────────

def test_eniu_arrays(web):
    web([reply(body={"date": ["1973-05-31", "2026-06-30"], "pe": [40.0, 11.11], "close": [None, 9]})])
    assert [(p.day, p.pe, p.fingerprint) for p in hsi_pe.fetch_eniu(Clock().budget())] == [
        (date(1973, 5, 31), 40.0, None), (date(2026, 6, 30), 11.11, None)]


@pytest.mark.parametrize("body", [{"date": ["2026-06-30"], "pe": []}, {"pe": []}, [], {"date": ["x"], "pe": [1]}])
def test_eniu_bad_payload(web, body):
    web([reply(body=body)])
    assert code_of(lambda: hsi_pe.fetch_eniu(Clock().budget())) == "bad_payload"


def workbook(rows, title="HSI"):
    book = Workbook()
    book.active.title = title
    for values in rows:
        book.active.append(values)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


HEAD = [["MONTH-END P/E (times)"], ["(last update on 30 Jun 2026)"]]


def test_month_end_file_is_read_by_its_heading(web):
    rows = HEAD + [[None, "Hang Seng Index - Finance", "Hang Seng Index"], [datetime(2026, 5, 29), 5.0, 11.2],
                   [datetime(2026, 6, 30), 6.0, 11.3], [None, None, None], ["note", 1, 2]]
    web([reply(content=workbook(rows))])
    assert [(p.day, p.pe) for p in hsi_pe.fetch_hsi_month_end(Clock().budget())] == [
        (date(2026, 5, 29), 11.2), (date(2026, 6, 30), 11.3)]


@pytest.mark.parametrize("content,code", [
    (b"<html>", "bad_payload"), (workbook(HEAD, title="Other"), "bad_payload"), (workbook(HEAD), "bad_payload"),
    (workbook(HEAD + [[None, "Hang Seng Index"]]), "no_pe_rows")],
    ids=["not_xlsx", "other_sheet", "no_rows", "no_value"])       # fixed: a workbook's bytes hold the time
def test_month_end_file_unreadable(web, content, code):
    web([reply(content=content)])
    assert code_of(lambda: hsi_pe.fetch_hsi_month_end(Clock().budget())) == code


def test_danjuan_timestamps_are_midnight_in_hong_kong(web):
    calls = web([reply(body={"data": {"index_eva_pe_growths": [{"pe": 9.8765, "ts": 1797868800000}]}})])
    assert [(p.day, p.pe) for p in hsi_pe.fetch_danjuan(Clock().budget())] == [(date(2026, 12, 22), 9.8765)]
    assert calls[0][1]["params"] == {"day": "all"}


@pytest.mark.parametrize("body", [{}, {"data": None}, {"data": {"index_eva_pe_growths": [{"pe": 1}]}}])
def test_danjuan_bad_payload(web, body):
    web([reply(body=body)])
    assert code_of(lambda: hsi_pe.fetch_danjuan(Clock().budget())) == "bad_payload"
