"""The Returns chart's latest point and its net-worth reconciliation (returns-latest-point.md).
Synthetic returns fixture only; the dependency override is `rf.client_for` (get_db → the temp DB)."""
from __future__ import annotations

import math

import pytest

from tests.api import _returns_fixture as rf

PATHS = ["/performance/returns", "/dashboard/kpi"]


@pytest.fixture(scope="module")
def returns_db(tmp_path_factory):
    return rf.build_db(tmp_path_factory.mktemp("returns_latest"))


@pytest.fixture
def client(returns_db, monkeypatch):
    return rf.client_for(monkeypatch, returns_db, paths=PATHS)


def _get(client, path, **params):
    resp = client.get(path, params=params)
    assert resp.status_code == 200, resp.text[:300]
    return resp.json()


@pytest.mark.parametrize("currency", ["CNY", "USD"])
@pytest.mark.parametrize("illiquid", ["false", "true"])
def test_reconciliation_adds_up_to_the_dashboard_net_worth(client, currency, illiquid):
    body = _get(client, "/performance/returns", currency=currency, include_non_rebalanceable=illiquid)
    kpi = _get(client, "/dashboard/kpi", currency=currency, include_non_rebalanceable=illiquid)
    rec = body["scope_reconciliation"]
    assert rec["include_non_rebalanceable"] is (illiquid == "true")
    assert math.isclose(rec["net_worth"], kpi["net_worth"], abs_tol=0.01)
    parts = rec["investment_accounts"] - rec["excluded_from_net_worth"] + sum(o["value"] for o in rec["outside"])
    assert math.isclose(parts, rec["net_worth"], abs_tol=0.02)
    assert rec["investment_accounts"] == body["latest_point"]["value"]


@pytest.mark.parametrize("currency", ["CNY", "USD"])
def test_latest_point_follows_the_last_month_end_and_continues_invested(client, currency):
    body = _get(client, "/performance/returns", currency=currency)
    point, last = body["latest_point"], body["account_series"][-1]
    assert point["source"] == "readers" and point["date"] > body["twr_as_of"] == last["date"]
    assert point["invested"] >= last["invested"] - 0.01      # flows after the month-end only add here
    assert "value_reason" not in point and "invested_reason" not in point


def test_the_point_never_changes_the_return_figures(client, returns_db):
    """The point is drawn only: TWR/XIRR equal build_investment_returns without it."""
    from src.database.connector import DatabaseConnector
    from src.services.investment_returns import build_investment_returns

    body = _get(client, "/performance/returns")
    plain = build_investment_returns(DatabaseConnector(str(returns_db)), period="all_time")
    for key in ("twr_cumulative", "twr_annualized", "mwr_xirr", "twr_as_of", "account_series"):
        assert body[key] == plain[key], key


def test_no_point_when_the_readers_are_not_newer_than_the_month_end(returns_db):
    from src.database.connector import DatabaseConnector
    from src.services.returns_latest import build_latest_point

    result = build_latest_point(DatabaseConnector(str(returns_db)), as_of="2999-12-31", last_invested=1.0)
    assert result["latest_point"] is None
    assert result["scope_reconciliation"]["net_worth"] is not None
