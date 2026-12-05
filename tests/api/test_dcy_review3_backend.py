"""Third-ultrareview backend fixes (Program DCY): undated ledger rows, the analysis system prompt's
currency sentence, and the export's memoised totals. Synthetic Tier D fixture only."""
from __future__ import annotations

import json

import pytest

from tests.api import _tier_c_fixture as tc
from tests.api import _tier_d_fixture as td

PATHS = ["/analytics/cashflow-forecast", "/income-expense/summary"]


def _with_undated_row(db, **_kw):
    """The repaired ledger plus one row with no transaction_date."""
    td.seed_tier_d(db)
    key = f"IE_{td.UNPAIRED_LEDGER_MONTH.strftime('%Y%m%d')}"
    data = json.loads(db.execute("SELECT payload FROM income_expense_monthly WHERE record_key = ?", [key]).fetchone()[0])
    data[tc.SCHWAB_USD] = 1000
    db.execute("UPDATE income_expense_monthly SET payload = ? WHERE record_key = ?", [json.dumps(data), key])
    db.execute("INSERT INTO income_expense_monthly (record_key, transaction_date, payload) VALUES (?, NULL, ?)",
               ["IE_UNDATED", json.dumps(data)])


def _all_undated(db, **_kw):
    td.seed_tier_d(db)
    db.execute("UPDATE income_expense_monthly SET transaction_date = NULL")


@pytest.fixture(scope="module")
def undated_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("dcy3_undated"), seed=_with_undated_row)


@pytest.fixture(scope="module")
def all_undated_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("dcy3_all_undated"), seed=_all_undated)


def _get(client, path, currency=None):
    resp = client.get(path, params={"currency": currency} if currency else {})
    assert resp.status_code == 200, resp.text[:300]
    return resp.json()


# F2 ----------------------------------------------------------------------------------------------

def test_usd_forecast_with_an_undated_row_is_unknown_with_a_reason_not_empty(undated_db, monkeypatch):
    client = td.client_for(monkeypatch, undated_db, paths=PATHS)
    body = _get(client, "/analytics/cashflow-forecast", "USD")
    assert body["income_forecast"] is None and body["forecast_reason"] == "no_snapshot_date"
    assert "error" not in body


def test_cny_forecast_with_an_undated_row_is_unchanged(undated_db, monkeypatch):
    """The CNY path keeps the undated row as month 'None' (as before); the forecast still runs."""
    client = td.client_for(monkeypatch, undated_db, paths=PATHS)
    body = _get(client, "/analytics/cashflow-forecast")
    assert body["forecast_reason"] is None and len(body["income_forecast"]) == 6


# F3 ----------------------------------------------------------------------------------------------

def test_usd_summary_with_no_dated_row_nulls_the_leaves_with_a_reason(all_undated_db, monkeypatch):
    client = td.client_for(monkeypatch, all_undated_db, paths=PATHS)
    body = _get(client, "/income-expense/summary", "USD")
    assert body["latest_month"] is None and body["currency_reason"] == "no_snapshot_date"
    assert body["rows"] and body["rows"][0][tc.SALARY] is None


def test_cny_summary_with_no_dated_row_serves_the_stored_amounts(all_undated_db, monkeypatch):
    client = td.client_for(monkeypatch, all_undated_db, paths=PATHS)
    body = _get(client, "/income-expense/summary")
    assert body["currency_reason"] is None and body["rows"][0][tc.SALARY] is not None


# F6 ----------------------------------------------------------------------------------------------

def test_us_system_prompt_follows_the_reporting_currency():
    from src.analysis.prompts import get_analysis_system_prompt as prompt

    usd = prompt("US_STOCK", currency="USD")
    assert "市值以CNY计价" not in usd and "市值以USD计价" in usd and "对USD市值" in usd
    cny = prompt("US_STOCK")
    assert prompt("US_STOCK", currency="CNY") == cny and "市值以CNY计价，但需注明原始美元计价" in cny
    assert prompt("CN_INDEX", currency="USD") == prompt("CN_INDEX")   # only the US instructions changed


# F9 ----------------------------------------------------------------------------------------------

def test_export_total_runs_one_query_per_kind(tmp_path, monkeypatch):
    from src.database.connector import DatabaseConnector
    from src.services.context_export_in_r import ExportR
    from src.services.money.reporting import build_context, resolve_choice

    path = td.build_db(tmp_path)
    td.isolate(monkeypatch, path)
    db = DatabaseConnector(str(path))
    try:
        ctx = build_context(db, resolve_choice(db, "USD"), usd_ready=True)
        export = ExportR(db, ctx, lambda: {})
        seen = []
        real = db.execute
        monkeypatch.setattr(db, "execute", lambda sql, *a, **k: (seen.append(sql), real(sql, *a, **k))[1])
        first = [export.total("reb", 0.0) for _ in range(3)]
        all_ = [export.total("all", 0.0) for _ in range(2)]
        assert len(seen) == 2                                   # one SQL per kind, not per call
        assert first[0] == first[1] == first[2] or all(v != v for v in first)
        assert all_[0] == all_[1] or all(v != v for v in all_)
        identity = ExportR(db, build_context(db, resolve_choice(db, "CNY"), usd_ready=True), lambda: {})
        assert identity.total("reb", 12.5) == 12.5 and len(seen) == 2
    finally:
        db.close()
