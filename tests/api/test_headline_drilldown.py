"""API route tests for Headline Figure Drill-Down endpoints (P2)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from tests.api import _money_fixture as fx


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = fx.build_db(tmp_path)
    fx.isolate(monkeypatch, db_path)
    fx.freeze_clock(monkeypatch)

    def _override_get_db():
        conn = DatabaseConnector(str(db_path), read_only=True)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.parametrize("prefix", ["", "/api"])
@pytest.mark.parametrize(
    "path,metric",
    [
        ("/performance/drilldown/lifetime-gain", "lifetime_gain"),
        ("/performance/drilldown/unrealized-pnl", "unrealized_pnl"),
        ("/performance/drilldown/xirr", "xirr"),
    ],
)
def test_drilldown_routes_200_cny_and_usd(client, prefix, path, metric):
    for currency in ("CNY", "USD"):
        resp = client.get(f"{prefix}{path}", params={"currency": currency})
        assert resp.status_code == 200, (prefix + path, currency, resp.text[:300])
        assert resp.headers["X-Reporting-Currency"] == currency
        body = resp.json()
        assert body["metric"] == metric
        assert body["reporting_currency"] == currency
        assert "reconciliation" in body
        assert "scope" in body
        assert "headline" in body


def test_lifetime_gain_and_unrealized_reconcile_on_money_fixture(client):
    for currency in ("CNY", "USD"):
        lg = client.get("/performance/drilldown/lifetime-gain", params={"currency": currency}).json()
        assert lg["reconciliation"]["reconciled"] is True
        summary = client.get("/performance/summary", params={"currency": currency}).json()
        assert lg["headline"]["lifetime_pl"] == pytest.approx(summary["total_lifetime_pl"], abs=0.05)

        up = client.get("/performance/drilldown/unrealized-pnl", params={"currency": currency}).json()
        assert up["reconciliation"]["reconciled"] is True
        assert up["headline"]["unrealized_pl"] == pytest.approx(summary["total_unrealized_pl"], abs=0.05)


def test_invalid_period_and_surface_return_422_rule12_without_envelope(client):
    for path, params in (
        ("/performance/drilldown/lifetime-gain", {"period": "5y"}),
        ("/performance/drilldown/unrealized-pnl", {"period": "bogus"}),
        ("/performance/drilldown/xirr", {"period": "7d"}),
        ("/performance/drilldown/xirr", {"surface": "mobile"}),
    ):
        resp = client.get(path, params=params)
        assert resp.status_code == 422, (path, params, resp.text)
        assert "X-Reporting-Currency" not in resp.headers
        body = resp.json()
        assert set(body) == {"error"}
        assert body["error"]["code"] == "ERR_HEADLINE_DRILLDOWN"


def test_db_failure_returns_rule12_500_never_empty_200():
    class _BrokenDB:
        def execute(self, *_args, **_kwargs):
            raise RuntimeError("simulated database failure")

    def _broken_db():
        yield _BrokenDB()

    app.dependency_overrides[get_db] = _broken_db
    try:
        c = TestClient(app)
        for path in (
            "/performance/drilldown/lifetime-gain",
            "/performance/drilldown/unrealized-pnl",
            "/performance/drilldown/xirr",
        ):
            resp = c.get(path)
            assert resp.status_code == 500, (path, resp.status_code, resp.text)
            body = resp.json()
            assert set(body) == {"error"}
            assert body["error"]["code"] == "ERR_HEADLINE_DRILLDOWN"
            assert "simulated database failure" not in body["error"]["message"]
    finally:
        app.dependency_overrides.pop(get_db, None)
