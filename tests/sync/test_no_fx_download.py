"""The suite-wide ``_no_fx_download`` fixture (tests/conftest.py): a sync in a test asks neither FRED nor the
live FX quote chain, while parsing, storage and the sync steps stay real code."""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

import src.sync.orchestrator as orch
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.financial_analysis.fx_daily import cache_fred_fx
from src.services.money import fred, fx, run_rates
from src.sync.phases._common import SyncResult


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def network_calls():
    """One layer below the fixture under test: a request that gets past it is refused and recorded (the
    rate code catches errors, so raising alone would not fail a test)."""
    reached = []

    def refuse(_self, method, url, *_a, **_k):
        reached.append(url)
        raise ConnectionError(f"a test reached the network: {url}")

    with patch("requests.Session.request", refuse), patch("curl_cffi.requests.Session.request", refuse):
        yield reached
    assert reached == []


@pytest.mark.parametrize("key, endpoint", [(None, "csv"), ("synthetic-key", "api")])
def test_fred_answers_nothing_published_on_both_endpoints(monkeypatch, key, endpoint):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    if key:
        monkeypatch.setenv("FRED_API_KEY", key)
    assert fred.fetch_series("DEXCHUS", date(2026, 11, 9), date(2026, 11, 13)) == ({}, endpoint, None)


def test_the_sync_fx_steps_stay_ok_and_write_nothing(db):
    result = SyncResult(success=True)
    with patch("src.market_data.refresh_guard.run_guarded_refresh", return_value={}):
        orch._run_phase3_price_refresh(db, result)
    step = next(s for s in result.steps if s.name == "P3.b_fx_rates")
    assert (step.status, step.error) == ("ok", None) and result.degraded is False
    assert cache_fred_fx(db, "2026-09-10", "2026-10-01") == 0                 # extend_flow_coverage(fetch_fx=True)
    assert {r.basis for r in run_rates.ensure_run_rates(db).rates.values()} == {"config_fallback"}
    assert db.execute("SELECT COUNT(*) FROM fx_daily").fetchone()[0] == 0


def test_a_test_that_brings_its_own_transport_still_wins(db, monkeypatch):
    from tests.services.money._fx_helpers import csv_response, rows

    monkeypatch.setattr("src.services.money.fred.http_get",
                        lambda url, params=None, **_: csv_response(params["id"], ["2026-11-13,6.6710"]))
    monkeypatch.setattr("src.market_data.fetchers.yfinance_fetcher.fetch_live_fx_quotes",
                        lambda: {"USD": (6.68, "yfinance")})
    fx.update_rates(db, today=date(2026, 11, 16))
    assert rows(db, "USDCNY") == [("2026-11-13", "USDCNY", 6.671, "FRED:DEXCHUS"),
                                  ("2026-11-16", "USDCNY", 6.68, "live:yfinance")]
