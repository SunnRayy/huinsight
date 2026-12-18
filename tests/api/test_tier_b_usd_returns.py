"""Account returns, account risk and the WealthOS summary in the reporting currency (returns-in-usd.md
A1, A4.1, A8; spec C2 items 12-13, C4 item 2).

``/performance/returns``, ``/performance/risk-metrics`` and ``/wealthos/summary`` serve USD for
``?currency=USD`` (WS-5c session 2). Synthetic Returns window of ``tests/api/_returns_fixture.py``:
13 month ends on the fixture's falling USDCNY path (a stored row every calendar day), USD columns
stored at a "workbook" rate 0.02 above it, two USD and two CNY flows; today's stored rate 6.60. The
CNY bodies are pinned by ``test_returns_golden.py`` and ``test_money_envelope_golden.py``.
"""
from __future__ import annotations

import pytest

from src.financial_analysis.twr import calculate_twr_from_snapshots
from tests.api import _money_fixture as fx
from tests.api import _returns_fixture as rf

PATHS = ["/performance/returns", "/performance/risk-metrics", "/wealthos/summary", "/performance/summary"]
FLIPPED = ["/performance/returns", "/performance/risk-metrics", "/wealthos/summary"]


@pytest.fixture(scope="module")
def returns_db(tmp_path_factory):
    return rf.build_db(tmp_path_factory.mktemp("usd_returns"))


@pytest.fixture
def client(returns_db, monkeypatch):
    return rf.client_for(monkeypatch, returns_db, paths=PATHS)


def _usd(client, path, **params):
    return client.get(path, params={**params, "currency": "USD"}).json()


def expected_usd_inputs():
    """The window by hand in USD: USD columns at their natives, the CNY fund and CNY flows ÷ u(t)."""
    snapshots = [{"date": rf.month_end(label),
                  "value": rf.FUND_CNY[k] / fx.path_rate(rf.month_end(label)) + rf.BROKER_USD[k] + rf.RSU_USD[k]}
                 for k, label in enumerate(rf.LABELS)]
    flows = [{"date": day, "amount": native / fx.path_rate(day) if currency == "CNY" else native}
             for _id, day, _source, currency, native in rf.FLOWS]
    return snapshots, flows


# ── C2 item 12: the envelope of each flipped row ─────────────────────────────

@pytest.mark.parametrize("path", FLIPPED)
def test_each_flipped_row_answers_usd(client, path):
    resp = client.get(path, params={"currency": "USD"})
    body = resp.json()
    assert resp.status_code == 200 and resp.headers["X-Reporting-Currency"] == "USD"
    assert body["reporting_currency"] == "USD" and body["fx_rate"] == fx.TODAY_RATE
    assert body["fx_as_of"] == "2026-11-20" and body["currency_meta"]["reason"] is None


@pytest.mark.parametrize("path", FLIPPED)
def test_no_stored_rate_serves_cny_with_rate_unavailable(tmp_path, monkeypatch, path):
    client = rf.client_for(monkeypatch, rf.build_db(tmp_path, with_rates=False), paths=PATHS)
    resp = client.get(path, params={"currency": "USD"})
    body = resp.json()
    assert resp.headers["X-Reporting-Currency"] == "CNY"
    assert body["currency_meta"]["reason"] == "rate_unavailable"
    assert fx.canonical(body, strip_envelope=True) == fx.canonical(client.get(path).json(), strip_envelope=True)


# ── A1.1 / A1.3: the body in USD ─────────────────────────────────────────────

def test_returns_in_usd_are_computed_from_the_converted_inputs(client):
    usd, cny = _usd(client, "/performance/returns"), client.get("/performance/returns").json()
    snapshots, flows = expected_usd_inputs()
    assert usd["currency"] == "USD" and cny["currency"] == "CNY"
    assert usd["twr_cumulative"] == round(calculate_twr_from_snapshots(snapshots, flows) * 100, 2)
    assert usd["twr_cumulative"] != cny["twr_cumulative"]
    bridge = usd["investment_bridge"]
    assert bridge["opening_value"] == pytest.approx(snapshots[0]["value"], abs=1e-6)
    assert bridge["closing_value"] == pytest.approx(snapshots[-1]["value"], abs=1e-6)
    assert bridge["net_external_flow"] == pytest.approx(sum(f["amount"] for f in flows), abs=1e-6)
    assert bridge["investment_gain"] == pytest.approx(
        bridge["closing_value"] - bridge["opening_value"] - bridge["net_external_flow"], abs=1e-6)
    series = usd["account_series"]
    assert [p["value"] for p in series] == pytest.approx([s["value"] for s in snapshots], abs=1e-6)
    assert series[-1]["invested"] == pytest.approx(bridge["opening_value"] + bridge["net_external_flow"], abs=1e-6)
    for key in ("input_fingerprint", "twr_as_of", "twr_period_start", "twr_review_state", "mwr_period_start",
                "mwr_as_of", "history_changed_since_review", "coverage_status", "locked_history_corrections"):
        assert usd[key] == cny[key], key
    assert usd["missing_rate_from"] is None and usd["twr_unavailable_reason"] is None
    assert {"value_cny", "invested_cny"}.isdisjoint(series[0])                       # renames rows 22-23
    assert not {k for k in bridge if k.endswith("_cny")}


def test_last_12m_window_in_usd(client):
    usd = _usd(client, "/performance/returns", period="last_12m")
    assert usd["period"] == "last_12m" and usd["twr_period_start"] == "2025-10-31"
    assert usd["twr_cumulative"] == _usd(client, "/performance/returns")["twr_cumulative"]


def test_account_risk_in_usd(client):
    usd, cny = _usd(client, "/performance/risk-metrics"), client.get("/performance/risk-metrics").json()
    assert usd["currency"] == "USD" and cny["currency"] == "CNY"                      # renames row 25
    assert usd["data_points"] == cny["data_points"] == 12 and usd["reason"] is None
    assert usd["risk_free"] == cny["risk_free"]                                       # one fixed assumption
    snapshots, flows = expected_usd_inputs()
    index = 1.0
    for start, end in zip(snapshots, snapshots[1:]):
        index *= 1 + calculate_twr_from_snapshots([start, end], flows)
    assert usd["total_return"] == pytest.approx((index - 1) * 100, abs=1e-9)
    assert usd["volatility_annual"] != cny["volatility_annual"]
    returns = _usd(client, "/performance/returns")
    assert (usd["input_fingerprint"], usd["period_start"], usd["as_of"]) == (
        returns["input_fingerprint"], returns["twr_period_start"], returns["twr_as_of"])


# ── C2 item 13: /wealthos/summary in USD ─────────────────────────────────────

def test_wealthos_summary_in_usd(client):
    body = _usd(client, "/wealthos/summary")
    returns = _usd(client, "/performance/returns")
    summary = _usd(client, "/performance/summary")
    assert body["account_returns"]["currency"] == "USD"
    assert body["annualized_return"] == returns["mwr_xirr"] == body["account_returns"]["mwr_xirr"]
    assert body["annualized_return"] != client.get("/wealthos/summary").json()["annualized_return"]
    assert body["total_lifetime_gain"] == pytest.approx(summary["total_lifetime_pl"], abs=0.01)
    assert body["account_returns"]["investment_bridge"] == returns["investment_bridge"]


# ── C4 item 2: rate queries per pair ─────────────────────────────────────────

def test_returns_in_usd_read_fx_daily_at_most_twice_per_pair(client, monkeypatch):
    from src.database.connector import DatabaseConnector

    queries = []
    real = DatabaseConnector.execute

    def counting(self, query, params=()):
        if "fx_daily" in query:
            queries.append(tuple(p for p in (params or ()) if p in ("USDCNY", "HKDCNY")) or ("?",))
        return real(self, query, params)

    monkeypatch.setattr(DatabaseConnector, "execute", counting)
    for period in ("all_time", "last_12m"):
        queries.clear()
        assert client.get("/performance/returns", params={"currency": "USD", "period": period}).status_code == 200
        pairs = {pair for q in queries for pair in q}
        assert queries and pairs <= {"USDCNY"}, queries
        assert len(queries) <= 2, queries


# ── renames row 22: the stored sync-metrics keys keep their names ─────────────

def test_sync_metrics_log_maps_the_neutral_names_to_its_stored_keys(returns_db, monkeypatch):
    from src.database.connector import DatabaseConnector
    from src.services.investment_returns import build_investment_returns
    from src.services.sync_metrics_log import headline_metrics

    rf.isolate(monkeypatch, returns_db)
    db = DatabaseConnector(str(returns_db), read_only=True)
    try:
        bridge = build_investment_returns(db)["investment_bridge"]
        stored = headline_metrics(db)["returns"]["all_time"]
    finally:
        db.close()
    for name in ("opening_value", "closing_value", "net_external_flow", "investment_gain"):
        assert stored[name + "_cny"] == bridge[name], name
