"""Stored audit records are CNY by design (text-outputs-currency.md T2, T9.3, T17 items 5 and 13).

Every ``CNY_BY_DESIGN`` row, in both connection styles (the ``get_db`` dependency and a route's own
connection), serves CNY whatever was asked: a USD request gets ``reason "cny_by_design"``, a CNY one
``null``, and the body equals its CNY golden apart from the envelope. The POST on-demand audit is tested
directly (its audit is mocked: it reads the reader sources).
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.api import _money_fixture as fx
from tests.api import _tier_d_fixture as td
from tests.api.money_endpoints import CNY_BY_DESIGN, golden_name, without_additive
from tests.api.test_tier_d_golden import _stable

GOLDEN_DIR = Path(__file__).parent / "golden" / "tier_d"
ROWS = [(path, params) for path, params, _tier in CNY_BY_DESIGN]


@pytest.fixture(scope="module")
def tier_d_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("tier_d_cny_by_design"))


@pytest.fixture(scope="module")
def tier_d_no_rate_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("tier_d_cny_by_design_norate"), with_rates=False)


@pytest.fixture
def client(tier_d_db, monkeypatch):
    return td.client_for(monkeypatch, tier_d_db, paths=[path for path, _ in ROWS])


def _golden(path, params):
    return json.loads((GOLDEN_DIR / golden_name(path, params)).read_text(encoding="utf-8"))


def _meta(body):
    return body["currency_meta"]


def test_the_registry_has_the_eight_t93_rows():
    assert len(CNY_BY_DESIGN) == 8
    assert {tier for _, _, tier in CNY_BY_DESIGN} == {"D"}


@pytest.mark.parametrize("path,params", ROWS)
def test_usd_request_is_served_cny_with_the_reason(client, path, params):
    resp = client.get(path, params={**params, "currency": "USD"})
    assert resp.status_code == 200, resp.text[:300]
    body = resp.json()
    assert body["reporting_currency"] == "CNY"
    assert _meta(body)["requested"] == "USD"
    assert _meta(body)["reason"] == "cny_by_design"
    assert resp.headers["X-Reporting-Currency"] == "CNY"


@pytest.mark.parametrize("path,params", ROWS)
def test_cny_request_has_no_reason_and_the_golden_body(client, path, params):
    resp = client.get(path, params={**params, "currency": "CNY"})
    assert resp.status_code == 200, resp.text[:300]
    body = resp.json()
    assert body["reporting_currency"] == "CNY"
    assert _meta(body)["reason"] is None
    golden = _golden(path, params)
    stripped = {k: v for k, v in body.items() if k not in fx.ENVELOPE_KEYS or k in golden}
    assert fx.canonical(without_additive(_stable(stripped), golden)) == golden


@pytest.mark.parametrize("path,params", ROWS)
def test_usd_and_cny_bodies_are_identical_apart_from_the_envelope(client, path, params):
    usd = client.get(path, params={**params, "currency": "USD"}).json()
    cny = client.get(path, params={**params, "currency": "CNY"}).json()
    assert fx.canonical(_stable(usd), strip_envelope=True) == fx.canonical(_stable(cny), strip_envelope=True)
    assert usd["fx_rate"] == cny["fx_rate"] and usd["fx_as_of"] == cny["fx_as_of"]


@pytest.mark.parametrize("path,params", ROWS)
def test_the_reason_holds_without_a_stored_rate(tier_d_no_rate_db, monkeypatch, path, params):
    client = td.client_for(monkeypatch, tier_d_no_rate_db, paths=[path])
    body = client.get(path, params={**params, "currency": "USD"}).json()
    assert body["reporting_currency"] == "CNY"
    assert _meta(body)["reason"] == "cny_by_design"        # not rate_unavailable: the surface is CNY anyway


def test_the_profile_currency_is_resolved_on_the_routes_own_connection(tmp_path, monkeypatch):
    """No ``?currency=``: the saved profile (USD) is the request, read on each style's connection."""
    def seed(db, **kw):
        td.seed_tier_d(db, **kw)
        if db.execute("SELECT COUNT(*) FROM user_profile").fetchone()[0]:
            db.execute("UPDATE user_profile SET reporting_currency = 'USD'")
        else:
            db.execute("INSERT INTO user_profile (id, reporting_currency) VALUES (1, 'USD')")

    client = td.client_for(monkeypatch, td.build_db(tmp_path, seed=seed),
                           paths=["/audit/v2/reports", "/integrity/status", "/settings/sources/health"])
    for path in ("/audit/v2/reports", "/integrity/status", "/settings/sources/health"):  # own / dependency / own
        body = client.get(path).json()
        assert _meta(body)["requested"] == "USD" and _meta(body)["requested_from"] == "profile", path
        assert _meta(body)["reason"] == "cny_by_design", path


def test_an_unsupported_currency_is_still_rejected(client):
    for path in ("/audit/v2/reports", "/integrity/status", "/settings/sources/health"):
        assert client.get(path, params={"currency": "EUR"}).status_code == 422, path


def test_a_null_body_carries_nothing(client):
    with patch("src.api.routes.audit_v2.get_latest_sync_audits", return_value=[]):
        resp = client.get("/audit/v2/latest", params={"currency": "USD"})
    assert resp.status_code == 200 and resp.json() is None
    assert "X-Reporting-Currency" not in resp.headers


def test_the_sync_history_list_is_untouched(client):
    body = client.get("/operations/sync-history").json()
    assert not set(fx.ENVELOPE_KEYS) & set(body)           # percentages and counts only (T9.4)


def test_post_on_demand_audit_is_cny_by_design(client):
    from src.validation.sync_audit import OnDemandAuditReport

    report = OnDemandAuditReport(report_id="on-demand-1", source_discrepancies=[],
                                 integrity={"all_passed": True, "passed_count": 1, "total_count": 1, "checks": []},
                                 overall_status="healthy")
    with patch("src.api.routes.audit_v2.run_on_demand_audit", return_value=report), \
            patch("src.api.routes.audit_v2.load_config", return_value={}):
        usd = client.post("/audit/v2/on-demand", params={"currency": "USD"})
        cny = client.post("/audit/v2/on-demand", params={"currency": "CNY"})
    assert usd.status_code == cny.status_code == 200
    assert _meta(usd.json())["reason"] == "cny_by_design" and usd.json()["reporting_currency"] == "CNY"
    assert _meta(cny.json())["reason"] is None
    assert fx.canonical(usd.json(), strip_envelope=True) == fx.canonical(cny.json(), strip_envelope=True)
    assert usd.json()["report_id"] == "on-demand-1"
