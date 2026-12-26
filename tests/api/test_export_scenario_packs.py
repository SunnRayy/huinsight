"""API and domain tests for Scenario Context Export 2.0 (GET /export/ai-context & /export/scenario-packs)."""
from __future__ import annotations

import re
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from tests.mcp._fixture import build_mcp_db

_WALL_CLOCK_RE = re.compile(r"\b\d{2}:\d{2}:\d{2}\b")
_FORBIDDEN_MONEY_KEYS = frozenset({"market_value", "cost_basis", "net_worth", "unrealized_pl", "amount", "price"})


@pytest.fixture
def export_client(tmp_path, monkeypatch):
    db_path = build_mcp_db(tmp_path)
    monkeypatch.delenv("UIS_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("UIS_MCP_TOKEN", raising=False)
    monkeypatch.delenv("UIS_MCP_ALLOW_PROPOSALS", raising=False)

    def _override_db():
        conn = connect_readonly_with_retry(str(db_path))
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        yield TestClient(app), db_path
    finally:
        app.dependency_overrides.clear()


def test_scenario_packs_catalog_order_and_zero_money_fields(export_client):
    client, _db_path = export_client
    resp = client.get("/api/export/scenario-packs")
    assert resp.status_code == 200
    body = resp.json()
    assert [p["id"] for p in body["packs"]] == [
        "monthly_check",
        "quarterly_north_star",
        "single_asset_decision",
        "risk_verification",
        "full",
    ]
    assert body["packs"][2]["requires_asset_id"] is True
    assert all(p["requires_asset_id"] is False for p in body["packs"] if p["id"] != "single_asset_decision")

    assets = body["candidate_assets"]
    assert len(assets) >= 3
    # Held assets come before watchlist-only assets; zero money fields anywhere
    held_flags = [a["is_held"] for a in assets]
    assert held_flags == sorted(held_flags, reverse=True)
    for asset in assets:
        assert not (_FORBIDDEN_MONEY_KEYS & set(asset.keys()))
    eq = next(a for a in assets if a["asset_id"] == "DEMO_EQ_A")
    assert eq["is_held"] is True and eq["has_thesis"] is True and eq["has_anchor"] is True


@pytest.mark.parametrize("pack,extra", [
    ("monthly_check", {}),
    ("quarterly_north_star", {}),
    ("single_asset_decision", {"asset_id": "DEMO_EQ_A"}),
    ("risk_verification", {}),
])
@pytest.mark.parametrize("language,amt_prefix", [("en", "Amounts in "), ("zh-CN", "金额单位：")])
@pytest.mark.parametrize("currency", ["CNY", "USD"])
def test_all_four_packs_bilingual_dual_currency_and_deterministic_header(export_client, pack, extra, language, amt_prefix, currency):
    client, _db_path = export_client
    resp = client.get("/api/export/ai-context", params={"pack": pack, "language": language, "currency": currency, **extra})
    assert resp.status_code == 200, resp.text
    assert resp.headers["x-scenario-pack"] == pack
    assert resp.headers["x-content-language"] == language
    assert resp.headers["x-reporting-currency"] == currency
    assert "attachment; filename=Huinsight_" in resp.headers["content-disposition"]

    lines = resp.text.splitlines()
    assert lines[0].startswith("# ")
    assert re.fullmatch(rf"As of: \d{{4}}-\d{{2}}-\d{{2}} \| Pack: {pack}", lines[1])
    assert not _WALL_CLOCK_RE.search("\n".join(lines[:4]))
    assert any(line.startswith(amt_prefix) for line in lines[:6])


def test_full_pack_short_circuit_headers(export_client):
    client, _db_path = export_client
    resp = client.get("/api/export/ai-context", params={"pack": "full", "language": "zh-CN"})
    assert resp.status_code == 200
    assert resp.headers["x-scenario-pack"] == "full"
    assert resp.headers["x-content-language"] == "en"
    assert "Personal_Investment_Analysis_Context_" in resp.headers["content-disposition"]


def test_validation_422_404_and_non_ascii_asset_id_safe_filename(export_client):
    client, db_path = export_client

    # Invalid pack -> 422
    bad_pack = client.get("/api/export/ai-context", params={"pack": "bogus"})
    assert bad_pack.status_code == 422
    assert bad_pack.json()["error"]["code"] == "ERR_EXPORT_PACK_INVALID"

    # Missing asset_id -> 422
    missing = client.get("/api/export/ai-context", params={"pack": "single_asset_decision"})
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "ERR_EXPORT_ASSET_REQUIRED"

    # Unknown asset_id -> 404
    not_found = client.get("/api/export/ai-context", params={"pack": "single_asset_decision", "asset_id": "NO_SUCH_ASSET"})
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "ERR_EXPORT_ASSET_NOT_FOUND"

    # Non-ASCII / Chinese asset_id -> 200 with strictly ASCII Content-Disposition filename (latin-1 safe!)
    with DatabaseConnector(str(db_path)) as rw:
        rw.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
            "VALUES ('基金_沪深测试', '沪深测试基金', 'CN Equity', TRUE)"
        )
    zh_resp = client.get(
        "/api/export/ai-context",
        params={"pack": "single_asset_decision", "asset_id": "基金_沪深测试", "language": "zh-CN"},
    )
    assert zh_resp.status_code == 200
    cd = zh_resp.headers["content-disposition"]
    cd.encode("latin-1")
    assert "Huinsight_Single_Asset_asset_" in cd
    assert "基金_沪深测试" in zh_resp.text


def test_unknown_missing_native_renders_honest_unknown_in_both_languages(tmp_path, monkeypatch):
    db_path = build_mcp_db(tmp_path, name="missing_nat_export.duckdb", with_missing_native=True)
    monkeypatch.delenv("UIS_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("UIS_MCP_TOKEN", raising=False)
    monkeypatch.delenv("UIS_MCP_ALLOW_PROPOSALS", raising=False)

    def _override_db():
        conn = connect_readonly_with_retry(str(db_path))
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        en_resp = client.get("/api/export/ai-context", params={"pack": "risk_verification", "language": "en", "currency": "USD"})
        zh_resp = client.get("/api/export/ai-context", params={"pack": "risk_verification", "language": "zh-CN", "currency": "USD"})
        assert en_resp.status_code == 200 and zh_resp.status_code == 200
        assert "unknown (missing_native)" in en_resp.text
        assert "未知（missing_native）" in zh_resp.text
    finally:
        app.dependency_overrides.clear()


def test_quarterly_and_risk_body_mapping_glide_hit_rate_fx_reason_and_zh_unknowns(export_client):
    """Regression test for B1 (glide assumptions), B2 (hit_rate.rate), B4 (fx total.reason),
    null unforced-error cost rendering as '—', and zh-CN anchor unknown localization."""
    client, db_path = export_client
    with DatabaseConnector(str(db_path)) as rw:
        today_row = rw.execute("SELECT MAX(snapshot_date) FROM holdings").fetchone()[0]
        # Seed explicit financial goal (¥2,000,000 target), 2 judged decisions (1 good_call + 1 regret = 50.0%),
        # 1 unforced error with NULL cost, and 1 anchor with missing price/denominator for zh-CN unknown check.
        rw.execute(
            "INSERT INTO goals (id, name, target_amount, target_date, goal_type, status, target_currency) "
            "VALUES (901, 'Demo Target', 2000000.0, DATE '2035-12-31', 'retirement', 'active', 'CNY')"
        )
        rw.execute(
            "INSERT INTO trade_logs (id, log_date, asset_id, asset_name, action, price, quantity, amount, "
            "currency, decision_reason, verdict, verification_status) "
            "VALUES (201, ?, 'DEMO_EQ_A', 'ACME Broad Index ETF', 'BUY', 100.0, 10, 1000.0, 'USD', 'Good', 'good_call', 'verified'), "
            "(202, ?, 'DEMO_FUND_B', 'Demo CSI Index Fund', 'SELL', 2.0, 500, 1000.0, 'CNY', 'Regret', 'regret', 'verified')",
            [today_row, today_row],
        )
        rw.execute(
            "INSERT INTO unforced_errors (id, error_date, description, est_cost_cny) "
            "VALUES (901, ?, 'Skipped checklist without cost estimate', NULL)",
            [today_row],
        )
        rw.execute(
            "INSERT INTO valuation_anchors (ticker, metric, invalidation_threshold, created_at, updated_at) "
            "VALUES ('NOAUTO', 'pb_ratio', 3.0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )

    q_en = client.get("/api/export/ai-context", params={"pack": "quarterly_north_star", "language": "en", "currency": "CNY"})
    assert q_en.status_code == 200, q_en.text
    # B1: Glide Path Current / Target renders real numeric figures (¥640,000 / ¥2,000,000), not unknown (unavailable)
    glide_line = next(ln for ln in q_en.text.splitlines() if "Glide Path Current / Target" in ln)
    assert "¥640,000 / ¥2,000,000" in glide_line and "unknown (unavailable)" not in glide_line
    # B2: Decision Hit Rate reads hr["rate"] -> 50.0%
    assert "Decision Hit Rate (12m): 50.0%" in q_en.text
    # Null owner-entered unforced error cost renders '—', not unknown (unavailable)
    assert "Skipped checklist without cost estimate (est. cost: —)" in q_en.text
    # B4: Currency Effect reads exact fx_tot["reason"] (never generic unknown (unavailable))
    from src.services.fx_effect import compute_fx_effect
    from src.services.light_ledger.clock import app_today

    with connect_readonly_with_retry(str(db_path)) as ro:
        fx_tot = compute_fx_effect(ro, period="all", today=app_today())["total"]
    fx_q_line = next(ln for ln in q_en.text.splitlines() if "Currency Effect (All-Time)" in ln)
    assert "unknown (unavailable)" not in fx_q_line
    if fx_tot.get("currency_effect") is None and fx_tot.get("reason"):
        assert f"unknown ({fx_tot['reason']})" in fx_q_line

    r_en = client.get("/api/export/ai-context", params={"pack": "risk_verification", "language": "en", "currency": "CNY"})
    assert r_en.status_code == 200, r_en.text
    fx_r_line = next(ln for ln in r_en.text.splitlines() if "Currency Effect / Price Effect" in ln)
    assert "unknown (unavailable)" not in fx_r_line
    if fx_tot.get("currency_effect") is None and fx_tot.get("reason"):
        assert f"unknown ({fx_tot['reason']})" in fx_r_line

    # zh-CN unknown anchor status renders localized 未知（...）
    mc_zh = client.get("/api/export/ai-context", params={"pack": "monthly_check", "language": "zh-CN", "currency": "CNY"})
    assert mc_zh.status_code == 200, mc_zh.text
    assert "NOAUTO" in mc_zh.text and "未知（price_missing）" in mc_zh.text

    # Blocker 4: risk_verification surfaces incomplete D1 gates AND unassessed anchors with reasons
    assert "Incomplete Valuation Gates:" in r_en.text and "HSI" in r_en.text
    assert "Unassessed Anchors: 1" in r_en.text
    assert "unassessed anchor `NOAUTO` (pb_ratio): unknown (price_missing)" in r_en.text


def test_partial_currency_effect_labelled_and_failed_monthly_section_never_prints_none(export_client, monkeypatch):
    """Regression test for Blocker 2 (partial FX label in USD EN & zh-CN) and Blocker 3 (never 'None' on failed counts)."""
    client, _db_path = export_client

    fake_partial_fx = {
        "total": {
            "currency_effect": 1200.0,
            "reason": None,
            "complete": False,
            "missing": ["hkd_deposit", "cn_bank"],
            "price_effect": 5000.0,
            "price_reason": None,
        },
        "problems": ["missing_snapshot"],
    }
    monkeypatch.setattr("src.services.scenario_packs.quarterly_pack.compute_fx_effect", lambda *a, **k: fake_partial_fx)
    monkeypatch.setattr("src.services.scenario_packs.risk_pack.compute_fx_effect", lambda *a, **k: fake_partial_fx)

    for pack in ("quarterly_north_star", "risk_verification"):
        en = client.get("/api/export/ai-context", params={"pack": pack, "language": "en", "currency": "USD"})
        zh = client.get("/api/export/ai-context", params={"pack": pack, "language": "zh-CN", "currency": "USD"})
        assert en.status_code == 200 and zh.status_code == 200
        assert "+$1,200 (Partial: hkd_deposit, cn_bank)" in en.text
        assert "+$1,200 (部分：hkd_deposit, cn_bank)" in zh.text

    # Blocker 3: failing ratio_management section in monthly_check must never render literal "None" for counts
    def _fail_ratio(*_a, **_k):
        raise RuntimeError("ratio boom")

    monkeypatch.setattr("src.services.monthly_check.get_ratio_management_status", _fail_ratio)
    mc_en = client.get("/api/export/ai-context", params={"pack": "monthly_check", "language": "en", "currency": "CNY"})
    mc_zh = client.get("/api/export/ai-context", params={"pack": "monthly_check", "language": "zh-CN", "currency": "CNY"})
    assert mc_en.status_code == 200 and mc_zh.status_code == 200
    ratio_en = next(ln for ln in mc_en.text.splitlines() if "Ratio Actions / Exceptions" in ln)
    ratio_zh = next(ln for ln in mc_zh.text.splitlines() if "比例动作 / 异常" in ln)
    assert "None" not in ratio_en and "unknown (section_failed)" in ratio_en
    assert "None" not in ratio_zh and "未知（section_failed）" in ratio_zh
    hsi_en = next(ln for ln in mc_en.text.splitlines() if "- HSI " in ln)
    assert "`None`" not in hsi_en


def test_rule12_5xx_on_broken_db(monkeypatch):
    monkeypatch.delenv("UIS_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("UIS_MCP_TOKEN", raising=False)
    monkeypatch.delenv("UIS_MCP_ALLOW_PROPOSALS", raising=False)
    broken = MagicMock()
    broken.execute.side_effect = RuntimeError("db broken")
    app.dependency_overrides[get_db] = lambda: broken
    try:
        client = TestClient(app)
        r1 = client.get("/api/export/scenario-packs")
        r2 = client.get("/api/export/ai-context", params={"pack": "monthly_check"})
        assert r1.status_code == 500 and r1.json()["error"]["code"] == "ERR_EXPORT_SCENARIO_PACKS"
        assert r2.status_code == 500 and r2.json()["error"]["code"] == "ERR_EXPORT_AI_CONTEXT"
    finally:
        app.dependency_overrides.clear()
