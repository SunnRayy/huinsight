"""Roadmap 3A 3-Way Transport Parity Gate: stdio MCP vs Streamable HTTP MCP vs HTTP REST.

Asserts exact-figure parity across all three paths in BOTH CNY and USD (net worth, cost basis,
P&L, ratio shares & action amounts, D1 percentiles/veto_gate/dca_multiplier, monthly-check
checklist counts) plus byte-for-byte identical ``monthly_check`` Markdown anchored to ``app_today()``.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db, get_db_path
from src.api.main import app
from src.database.connector import connect_readonly_with_retry
from src.services.light_ledger.clock import app_today
from tests.mcp._fixture import build_mcp_db

REPO_ROOT = Path(__file__).resolve().parents[2]
MCP_TOKEN = "parity-mcp-token-0123456789abcdef01234567"


def _run_stdio_batch(db_path: Path, calls: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    proc = subprocess.run(
        [sys.executable, "-m", "src.mcp", "--db", str(db_path), "--read-only"],
        input="\n".join(json.dumps(c) for c in calls) + "\n",
        text=True,
        capture_output=True,
        cwd=str(REPO_ROOT),
        env=env,
        timeout=45,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    responses: Dict[int, Dict[str, Any]] = {}
    for line in proc.stdout.splitlines():
        if line.strip():
            obj = json.loads(line)
            responses[int(obj["id"])] = obj
    return responses


@pytest.fixture
def parity_env(tmp_path, monkeypatch):
    on = app_today()
    db_path = build_mcp_db(tmp_path, today=on)
    monkeypatch.delenv("UIS_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("UIS_MCP_ALLOW_PROPOSALS", raising=False)
    monkeypatch.setenv("UIS_MCP_TOKEN", MCP_TOKEN)
    monkeypatch.setenv("UIS_DB_MIN_FILE_BYTES", "0")  # the demo database is smaller than a real one

    def _override_db():
        conn = connect_readonly_with_retry(str(db_path))
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_db_path] = lambda: str(db_path)
    try:
        yield TestClient(app), db_path, on.isoformat()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("currency", ["CNY", "USD"])
def test_three_way_parity_stdio_vs_http_mcp_vs_rest(parity_env, currency):
    client, db_path, today_iso = parity_env
    mcp_headers = {"Authorization": f"Bearer {MCP_TOKEN}"}

    rpc_calls = [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": "get_portfolio_overview", "arguments": {"currency": currency, "include_non_rebalanceable": False}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "get_ratio_management_status", "arguments": {"currency": currency}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "get_valuation_panel", "arguments": {"as_of": today_iso}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "get_monthly_check_snapshot", "arguments": {"currency": currency, "as_of": today_iso}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
         "params": {"name": "get_scenario_pack",
                    "arguments": {"pack": "monthly_check", "language": "en", "currency": currency, "as_of": today_iso}}},
    ]

    # 1. Local stdio MCP subprocess
    stdio_out = _run_stdio_batch(db_path, rpc_calls)

    # 2. Remote Streamable HTTP MCP
    http_mcp_resp = client.post("/api/mcp", json=rpc_calls, headers=mcp_headers)
    assert http_mcp_resp.status_code == 200, http_mcp_resp.text
    http_mcp_out = {int(item["id"]): item for item in http_mcp_resp.json()}

    for rid in (1, 2, 3, 4, 5):
        assert stdio_out[rid]["result"]["isError"] is False
        assert http_mcp_out[rid]["result"]["isError"] is False

    stdio_ov = json.loads(stdio_out[1]["result"]["content"][0]["text"])
    http_ov = json.loads(http_mcp_out[1]["result"]["content"][0]["text"])
    stdio_ratio = json.loads(stdio_out[2]["result"]["content"][0]["text"])
    http_ratio = json.loads(http_mcp_out[2]["result"]["content"][0]["text"])
    stdio_val = json.loads(stdio_out[3]["result"]["content"][0]["text"])
    http_val = json.loads(http_mcp_out[3]["result"]["content"][0]["text"])
    stdio_mc = json.loads(stdio_out[4]["result"]["content"][0]["text"])
    http_mc = json.loads(http_mcp_out[4]["result"]["content"][0]["text"])
    stdio_md = stdio_out[5]["result"]["content"][0]["text"]
    http_md = http_mcp_out[5]["result"]["content"][0]["text"]

    # 3. Authoritative HTTP REST domain routes
    perf_resp = client.get("/api/performance/summary", params={"include_non_rebalanceable": "false", "currency": currency})
    wo_resp = client.get("/api/wealthos/summary", params={"include_non_rebalanceable": "false", "currency": currency})
    ratio_resp = client.get("/api/ratio-management/status", params={"currency": currency})
    d1_resp = client.get("/api/valuation/d1")
    mc_resp = client.get("/api/monthly-check", params={"currency": currency})
    rest_md_resp = client.get(
        "/api/export/ai-context",
        params={"pack": "monthly_check", "language": "en", "currency": currency},
    )
    for r in (perf_resp, wo_resp, ratio_resp, d1_resp, mc_resp, rest_md_resp):
        assert r.status_code == 200, r.text
    rest_perf, rest_wo, rest_ratio, rest_d1, rest_mc = (
        perf_resp.json(), wo_resp.json(), ratio_resp.json(), d1_resp.json(), mc_resp.json(),
    )
    rest_md = rest_md_resp.text

    # 3A-1: Portfolio headline KPIs exact parity (0.00 diff) + non-vacuous guards
    assert stdio_ov["reporting_currency"] == http_ov["reporting_currency"] == rest_perf["reporting_currency"] == currency
    assert stdio_ov["summary"]["net_worth"] > 0
    assert stdio_ov["summary"]["total_realized_pl"] > 0
    assert round(stdio_ov["summary"]["net_worth"], 2) == round(http_ov["summary"]["net_worth"], 2) == round(rest_perf["net_worth"], 2)
    assert round(stdio_ov["summary"]["total_cost_basis"], 2) == round(http_ov["summary"]["total_cost_basis"], 2) == round(rest_wo["remaining_cost_basis"], 2)
    assert round(stdio_ov["summary"]["total_unrealized_pl"], 2) == round(http_ov["summary"]["total_unrealized_pl"], 2) == round(rest_perf["total_unrealized_pl"], 2)
    assert round(stdio_ov["summary"]["total_realized_pl"], 2) == round(http_ov["summary"]["total_realized_pl"], 2) == round(rest_perf["total_realized_pl"], 2)
    assert round(stdio_ov["summary"]["total_lifetime_pl"], 2) == round(http_ov["summary"]["total_lifetime_pl"], 2) == round(rest_wo["total_lifetime_gain"], 2)
    if currency == "CNY":
        assert stdio_mc["watchers"]["earmarks_reconciliation"]["liquid_cash_total"] == pytest.approx(100000.0)

    # 3A-2: Ratio management shares, denominator, status & action amount parity
    assert len(rest_ratio["groups"]) >= 1
    assert stdio_ratio["denominator"]["effective_denominator"] == http_ratio["denominator"]["effective_denominator"] == rest_ratio["denominator"]["effective_denominator"]
    for idx in range(len(rest_ratio["groups"])):
        for key in ("group_key", "current_pct", "status", "action_direction", "action_amount"):
            assert stdio_ratio["groups"][idx][key] == http_ratio["groups"][idx][key] == rest_ratio["groups"][idx][key]

    # 3A-3: D1 valuation percentiles, pe_ttm, veto_gate, dca_multiplier parity
    assert any(r.get("auto") for r in rest_d1["csi"])
    for idx in range(len(rest_d1["csi"])):
        s_row, h_row, r_row = stdio_val["d1"]["csi"][idx], http_val["d1"]["csi"][idx], rest_d1["csi"][idx]
        assert s_row["veto_gate"] == h_row["veto_gate"] == r_row["veto_gate"]
        assert s_row["dca_multiplier"] == h_row["dca_multiplier"] == r_row["dca_multiplier"]
        if r_row.get("auto"):
            assert s_row["auto"]["pe_ttm"] == h_row["auto"]["pe_ttm"] == r_row["auto"]["pe_ttm"]
            assert s_row["auto"]["percentile"] == h_row["auto"]["percentile"] == r_row["auto"]["percentile"]

    # 3A-4: Monthly-check checklist summary counts parity
    for key in (
        "overall_status", "ratio_actions_count", "valuation_recheck_count",
        "deadlines_overdue_count", "decisions_required_count",
    ):
        assert stdio_mc["checklist_summary"][key] == http_mc["checklist_summary"][key] == rest_mc["checklist_summary"][key]

    # 3A-5: Byte-for-byte identical monthly_check Markdown across all 3 transports!
    assert stdio_md == http_md == rest_md
    assert f"As of: {today_iso} | Pack: monthly_check" in rest_md
