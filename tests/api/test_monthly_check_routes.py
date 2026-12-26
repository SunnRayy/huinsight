"""Route tests for GET /monthly-check and GET /api/monthly-check."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from tests.api import _money_fixture as fx


@pytest.fixture
def money_client(tmp_path, monkeypatch):
    db_path = fx.build_db(tmp_path)
    fx.isolate(monkeypatch, db_path)
    client = TestClient(app, raise_server_exceptions=False)
    client.get("/monthly-check")  # warm up lazy imports before freezing clock
    fx.freeze_clock(monkeypatch)
    return client


@pytest.mark.parametrize("path", ["/monthly-check", "/api/monthly-check"])
def test_get_monthly_check_cny_and_usd_envelope(money_client, path):
    cny_resp = money_client.get(path)
    assert cny_resp.status_code == 200
    assert cny_resp.headers["X-Reporting-Currency"] == "CNY"
    cny = cny_resp.json()
    assert cny["reporting_currency"] == "CNY"
    assert cny["as_of"] == fx.FROZEN_TODAY.isoformat()
    assert set(cny) >= {
        "as_of", "checklist_summary", "failed_sections",
        "intake_and_freshness", "ratio_management", "valuation", "watchers", "decisions_queue",
        "reporting_currency", "fx_rate", "fx_as_of", "currency_meta",
    }
    for key in ("reporting_currency", "fx_rate", "fx_as_of", "currency_meta"):
        assert key not in cny["ratio_management"]["status"]

    usd_resp = money_client.get(path, params={"currency": "USD"})
    assert usd_resp.status_code == 200
    assert usd_resp.headers["X-Reporting-Currency"] == "USD"
    usd = usd_resp.json()
    assert usd["reporting_currency"] == "USD"
    assert usd["fx_rate"] == fx.TODAY_RATE
    assert usd["ratio_management"]["status"]["denominator"]["effective_denominator"] == pytest.approx(
        cny["ratio_management"]["status"]["denominator"]["effective_denominator"] / fx.TODAY_RATE, abs=0.05
    )


def test_invalid_currency_returns_422_rule12_envelope(money_client):
    resp = money_client.get("/monthly-check", params={"currency": "EUR"})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "ERR_REPORTING_CURRENCY"
    assert "EUR" not in resp.text


def test_total_failure_returns_500_and_lock_conflict_returns_503():
    def _failing_db():
        conn = MagicMock(spec=DatabaseConnector)
        conn.execute.side_effect = RuntimeError("internal /secret/path failure")
        conn.close = MagicMock()
        yield conn

    app.dependency_overrides[get_db] = _failing_db
    try:
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/monthly-check")
        assert resp.status_code == 500
        assert resp.json()["error"]["code"] == "ERR_MONTHLY_CHECK"
        assert "secret" not in resp.text

        with patch(
            "src.api.routes.monthly_check.get_monthly_check_snapshot",
            side_effect=RuntimeError("IO Error: Could not set lock on file"),
        ):
            busy = client.get("/monthly-check")
        assert busy.status_code == 503
        assert busy.json()["error"]["code"] == "ERR_MONTHLY_CHECK"
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_partial_section_failure_returns_200_with_failed_section_metadata(money_client):
    with patch("src.services.monthly_check._build_valuation", side_effect=RuntimeError("hidden /path")):
        resp = money_client.get("/monthly-check")
    assert resp.status_code == 200
    body = resp.json()
    assert body["valuation"] is None
    assert body["ratio_management"] is not None
    assert body["checklist_summary"]["partial"] is True
    assert body["checklist_summary"]["overall_status"] == "partial_error"
    assert body["failed_sections"] == [{"section": "valuation", "error_type": "RuntimeError"}]
    assert "hidden /path" not in resp.text
