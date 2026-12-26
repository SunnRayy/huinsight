"""Tests for all 8 MCP read tools, 6 resources, serialization, error mapping, and DuckDB coexistence."""
from __future__ import annotations

import json
import re

import pytest

from src.database.connector import connect_readonly_with_retry
from src.mcp.protocol import dispatch_jsonrpc
from src.mcp.resources import RESOURCE_DEFINITIONS
from tests.mcp._fixture import build_mcp_db

_CNY_KEY_RE = re.compile(r'"[a-z_]+_cny"\s*:')


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    return build_mcp_db(tmp_path_factory.mktemp("mcp_tools"))


def _call_tool(path, name, arguments=None):
    def _read(fn):
        with connect_readonly_with_retry(str(path)) as ro:
            return fn(ro)

    resp = dispatch_jsonrpc(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}},
        read_runner=_read,
    )
    return resp["result"]


def _read_res(path, uri):
    def _read(fn):
        with connect_readonly_with_retry(str(path)) as ro:
            return fn(ro)

    return dispatch_jsonrpc(
        {"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": uri}},
        read_runner=_read,
    )["result"]


def test_all_eight_read_tools_and_zero_cny_wire_keys(db_path):
    for currency in ("CNY", "USD"):
        ov = _call_tool(db_path, "get_portfolio_overview", {"currency": currency, "include_pending": True, "holdings_limit": 2})
        assert ov["isError"] is False
        text = ov["content"][0]["text"]
        assert not _CNY_KEY_RE.search(text)
        data = json.loads(text)
        assert data["reporting_currency"] == currency
        assert isinstance(data["allocation"], list)
        assert data["pending_meta"]["pending_count"] >= 1
        assert data["holdings_truncated"] is True and len(data["holdings"]) == 2

        mc = _call_tool(db_path, "get_monthly_check_snapshot", {"currency": currency})
        assert mc["isError"] is False
        assert not _CNY_KEY_RE.search(mc["content"][0]["text"])
        assert json.loads(mc["content"][0]["text"])["reporting_currency"] == currency

        rm = _call_tool(db_path, "get_ratio_management_status", {"currency": currency})
        assert rm["isError"] is False
        assert not _CNY_KEY_RE.search(rm["content"][0]["text"])

        wd_active = json.loads(_call_tool(db_path, "get_watch_desk", {"currency": currency, "status": "active"})["content"][0]["text"])
        wd_all = json.loads(_call_tool(db_path, "get_watch_desk", {"currency": currency, "status": "all"})["content"][0]["text"])
        assert len(wd_active["obligations"]["obligations"]) == 1
        assert len(wd_all["obligations"]["obligations"]) == 2
        assert len(wd_active["exemptions"]["exemptions"]) == 1
        assert len(wd_all["exemptions"]["exemptions"]) == 2
        assert len(wd_active["valuation_reviews"]["reviews"]) == 1
        assert len(wd_all["valuation_reviews"]["reviews"]) == 2

        for metric in ("lifetime_gain", "unrealized_pnl", "xirr"):
            dd = _call_tool(db_path, "get_headline_drilldown", {"metric": metric, "currency": currency})
            assert dd["isError"] is False
            assert not _CNY_KEY_RE.search(dd["content"][0]["text"])
            if metric == "unrealized_pnl" and currency == "USD":
                dd_data = json.loads(dd["content"][0]["text"])
                gain_assets = dd_data["buckets"]["gains"]["assets"]
                eq = next(a for a in gain_assets if a["asset_id"] == "DEMO_EQ_A")
                assert eq["unrealized"] == pytest.approx(10000.0)

    vp = _call_tool(db_path, "get_valuation_panel", {"include_snapshots": True})
    assert vp["isError"] is False
    vp_data = json.loads(vp["content"][0]["text"])
    assert isinstance(vp_data["anchors"], list) and len(vp_data["anchors"]) == 1
    assert isinstance(vp_data["snapshots"], list)

    df = _call_tool(db_path, "get_data_freshness", {})
    assert df["isError"] is False
    df_data = json.loads(df["content"][0]["text"])
    assert isinstance(df_data["sources"], dict)
    assert all(isinstance(v, dict) and "stale_status" in v for v in df_data["sources"].values())

    md_res = _call_tool(db_path, "get_scenario_pack", {"pack": "monthly_check", "language": "en", "currency": "USD"})
    assert md_res["isError"] is False
    assert md_res["content"][0]["text"].startswith("# Huinsight Scenario Pack")
    assert "Amounts in USD;" in md_res["content"][0]["text"]


def test_all_six_resources_and_ro_coexistence(db_path):
    with connect_readonly_with_retry(str(db_path)):
        for desc in RESOURCE_DEFINITIONS:
            res = _read_res(db_path, desc["uri"])
            contents = res["contents"]
            assert len(contents) == 1
            assert contents[0]["uri"] == desc["uri"]
            assert contents[0]["mimeType"] == "application/json"
            assert not _CNY_KEY_RE.search(contents[0]["text"])
            assert isinstance(json.loads(contents[0]["text"]), dict)


def test_usd_missing_native_preserves_order_and_surfaces_unknown_reason(tmp_path):
    path = build_mcp_db(tmp_path, name="missing_native.duckdb", with_missing_native=True)
    res = _call_tool(path, "get_portfolio_overview", {"currency": "USD"})
    assert res["isError"] is False
    data = json.loads(res["content"][0]["text"])
    ids = [h["asset_id"] for h in data["holdings"]]
    assert ids == ["DEMO_EQ_A", "DEMO_FUND_B", "DEMO_CASH_A", "DEMO_NONAT_USD"]
    nonat = next(h for h in data["holdings"] if h["asset_id"] == "DEMO_NONAT_USD")
    assert nonat["market_value"] is None and nonat["market_value_reason"] == "missing_native"

    pack = _call_tool(path, "get_scenario_pack", {"pack": "risk_verification", "currency": "USD", "language": "en"})
    assert pack["isError"] is False
    assert "unknown (missing_native)" in pack["content"][0]["text"]


def test_usd_without_rates_falls_back_with_rate_unavailable(tmp_path):
    path = build_mcp_db(tmp_path, name="no_rates.duckdb", with_rates=False)
    data = json.loads(_call_tool(path, "get_portfolio_overview", {"currency": "USD"})["content"][0]["text"])
    assert data["reporting_currency"] == "CNY"
    assert data["currency_meta"]["reason"] == "rate_unavailable"


@pytest.mark.parametrize("name,args", [
    ("get_portfolio_overview", {"currency": "EUR"}),
    ("get_portfolio_overview", {"holdings_limit": 0}),
    ("get_valuation_panel", {"end_date": "1990-01-01"}),
    ("get_watch_desk", {"status": "closed"}),
    ("get_headline_drilldown", {"metric": "bad_metric"}),
    ("get_headline_drilldown", {"metric": "xirr", "period": "bad_period"}),
    ("get_headline_drilldown", {"metric": "xirr", "surface": "bad_surface"}),
    ("get_scenario_pack", {"pack": "unknown_pack"}),
    ("get_scenario_pack", {"pack": "single_asset_decision"}),
    ("get_scenario_pack", {"pack": "single_asset_decision", "asset_id": "NO_SUCH_ASSET"}),
    ("list_strategy_proposals", {"status": "bad_status"}),
    ("list_strategy_proposals", {"limit": 500}),
])
def test_domain_validation_errors_return_is_error_true(db_path, name, args):
    result = _call_tool(db_path, name, args)
    assert result["isError"] is True
    err = json.loads(result["content"][0]["text"])["error"]
    assert err["code"] and isinstance(err["message"], str)


@pytest.mark.parametrize("name,extra", [
    ("get_monthly_check_snapshot", {}),
    ("get_watch_desk", {}),
    ("get_data_freshness", {}),
    ("get_scenario_pack", {"pack": "monthly_check"}),
])
def test_historical_as_of_rejected_on_current_holdings_tools(db_path, name, extra):
    from datetime import timedelta

    from src.services.light_ledger.clock import app_today

    past_day = (app_today() - timedelta(days=60)).isoformat()
    result = _call_tool(db_path, name, {**extra, "as_of": past_day})
    assert result["isError"] is True
    err = json.loads(result["content"][0]["text"])["error"]
    assert err["code"] == "as_of_historical_not_supported"
