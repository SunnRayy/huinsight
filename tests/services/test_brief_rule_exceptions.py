"""Tests for Brief Rule-Exception Inspector context block, exemption suppression, and non-overrideable prompts."""
from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock

import pytest

from src.database.connector import DatabaseConnector
from src.services.ai_advisor import prompts as prompts_module
from src.services.ai_advisor.context_builder import ContextBuilder, render_context
from src.services.ai_advisor.context_money import context_on
from src.services.ai_advisor.review_generator import review_context_config
from src.services.ai_advisor.rule_exceptions_context import build_rule_exceptions_context
from src.services.light_ledger.clock import app_today
from tests.mcp._fixture import build_mcp_db


@pytest.fixture
def db(tmp_path):
    path = build_mcp_db(tmp_path)
    with DatabaseConnector(str(path)) as conn:
        yield conn


def test_rule_exceptions_context_en_zh_cny_usd_and_exemption_separation(db):
    on = app_today()
    # Raise Cash to 220k so Cash drifts +8.9pp overweight (covered by seeded Cash 15pp overweight exemption!)
    db.execute(
        "UPDATE holdings SET market_value = 220000.0, market_value_native = 220000.0 WHERE asset_id = 'DEMO_CASH_A'"
    )
    # Add an overdue obligation and an over-allocated cash earmark so every sub-block fires
    db.execute(
        "INSERT INTO obligations (title, category, due_date, remind_days_before, status) "
        "VALUES ('Overdue Filing', 'hard_deadline', ?, 7, 'active')",
        [on - timedelta(days=3)],
    )
    db.execute(
        "INSERT INTO cash_earmarks (name, purpose, category, allocation_mode, amount, currency, status) "
        "VALUES ('Huge Deployment Pool', 'Reserve', 'deployment_pool', 'fixed_amount', 500000.00, 'CNY', 'active')"
    )

    # EN + CNY
    en_cny = build_rule_exceptions_context(db, language="en", ctx=context_on(db, "CNY"))
    assert "## Rule & Watcher Exceptions" in en_cny
    assert "Phase 1" not in en_cny
    assert "Overdue Filing" in en_cny
    assert "Unencumbered cash" in en_cny and "¥" in en_cny
    assert "DEMO_EQ_A" in en_cny  # due thesis / open valuation review
    # Active by-design exemption covering live drift MUST be labeled DO NOT flag!
    assert "DO NOT flag as drift alert" in en_cny
    assert "dry_powder_deployment" in en_cny
    # Expired Equity exemption MUST be flagged separately!
    assert "Expired / Lapsed Exemptions" in en_cny
    assert "strategic_transition" in en_cny

    # zh-CN + USD (native-first formatting with $)
    zh_usd = build_rule_exceptions_context(db, language="zh-CN", ctx=context_on(db, "USD"))
    assert "## 规则与监控例外汇总" in zh_usd
    assert "Phase 1" not in zh_usd
    assert "请勿视为偏离预警" in zh_usd
    assert "已过期或失效的豁免" in zh_usd
    assert "$" in zh_usd


def test_exemption_exceeded_cap_is_not_labeled_do_not_flag(db):
    # Set Cash exemption cap to 5pp while Cash drifts +12pp -> must NOT appear under "DO NOT flag"!
    db.execute("UPDATE deviation_exemptions SET max_exempt_drift_pp = 5.00 WHERE asset_class = 'Cash'")
    db.execute(
        "UPDATE holdings SET market_value = 255000.0, market_value_native = 255000.0 WHERE asset_id = 'DEMO_CASH_A'"
    )
    en_out = build_rule_exceptions_context(db, language="en", ctx=context_on(db, "CNY"))
    assert "DO NOT flag as drift alert" not in en_out
    assert "Unexempted Drifting Classes:" in en_out
    assert "Active exemptions not covering current drift:" in en_out

    zh_out = build_rule_exceptions_context(db, language="zh-CN", ctx=context_on(db, "CNY"))
    assert "请勿视为偏离预警" not in zh_out
    assert "已生效但未覆盖当前偏离的豁免：" in zh_out


def test_failed_checks_never_emit_all_clear_line(db, monkeypatch):
    # Clear all live rules so an unguarded catch would falsely print all-clear
    for tbl in ("ratio_groups", "valuation_anchors", "obligations", "cash_earmarks", "asset_theses", "deviation_exemptions", "valuation_reviews"):
        db.execute(f"DELETE FROM {tbl}")
    db.execute("UPDATE portfolio_denominator_settings SET mode = 'fixed_amount', fixed_amount = 10000, fixed_currency = 'CNY'")

    from src.services.valuation import d1_service
    from src.services.watchers import obligations as ob_svc

    monkeypatch.setattr(d1_service, "get_d1_panel", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("d1 boom")))
    monkeypatch.setattr(ob_svc, "list_obligations", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("ob boom")))

    en_out = build_rule_exceptions_context(db, language="en", ctx=context_on(db, "CNY"))
    assert "Could not be checked:" in en_out
    assert "d1_panel" in en_out and "obligations" in en_out
    assert "All checked rules and watchers are within bounds" not in en_out

    zh_out = build_rule_exceptions_context(db, language="zh-CN", ctx=context_on(db, "CNY"))
    assert "以下检查未能运行" in zh_out
    assert "所有已检查的规则与监控均在合规范围内" not in zh_out


def test_portfolio_context_tags_exempted_drift_rows(db):
    cb = ContextBuilder.__new__(ContextBuilder)
    cb._db = db
    cb._language = "en"
    cb._ctx = None
    # Active Cash exemption exists in fixture (Cash overweight <= 15pp); 220k/(540k+220k)=28.9% (+8.9pp <= 15pp)
    db.execute(
        "UPDATE holdings SET market_value = 220000.0, market_value_native = 220000.0 WHERE asset_id = 'DEMO_CASH_A'"
    )
    text = cb.build_portfolio_context(detail="summary", include_non_rebalanceable=False)
    assert "[by-design exemption]" in text


def test_render_context_defaults_false_survives_magicmock_and_fake_builders():
    # Default False: never invokes build_rule_exceptions_context unless opted in
    class _BareFakeBuilder:
        def build_identity_context(self, detail="summary"):
            return "## Identity"

    out_default = render_context(
        _BareFakeBuilder(),
        {
            "tiers": {"identity": {"enabled": True, "detail": "summary"}},
            "include_valuation_context": False,
            "include_technical_context": False,
        },
        language="en",
    )
    assert "## Identity" in out_default

    # Opt-in True on a fake builder missing build_rule_exceptions_context -> caught by try/except!
    out_missing_method = render_context(
        _BareFakeBuilder(),
        {
            "include_rule_exceptions": True,
            "tiers": {"identity": {"enabled": True, "detail": "summary"}},
            "include_valuation_context": False,
            "include_technical_context": False,
        },
        language="en",
    )
    assert "## Identity" in out_missing_method

    # MagicMock returning non-str MagicMock -> ignored by isinstance(block, str)!
    mock_cb = MagicMock()
    mock_cb.build_identity_context.return_value = "## Identity"
    out_mock = render_context(
        mock_cb,
        {
            "include_rule_exceptions": True,
            "tiers": {"identity": {"enabled": True, "detail": "summary"}},
            "include_valuation_context": False,
            "include_technical_context": False,
        },
        language="en",
    )
    assert "## Identity" in out_mock

    # review_context_config forces include_rule_exceptions = False
    rev_cfg = review_context_config({"include_rule_exceptions": True, "tiers": {"strategy": {"enabled": True}}})
    assert rev_cfg["include_rule_exceptions"] is False
    assert rev_cfg["tiers"]["strategy"]["enabled"] is False


def test_non_overrideable_rule_exception_and_exemption_guardrails_survive_custom_brief_override(monkeypatch):
    monkeypatch.setattr(
        prompts_module,
        "_get_prompts_config",
        lambda: {"brief_instructions": {"text": "Custom owner brief instructions only."}},
    )
    en_prompt = prompts_module.get_brief_system_prompt("en")
    assert "Custom owner brief instructions only." in en_prompt
    assert "Rule-Exception Inspector" in en_prompt
    assert "active by-design exemption" in en_prompt
    assert "Phase 1" not in en_prompt

    zh_prompt = prompts_module.get_brief_system_prompt("zh-CN")
    assert "Custom owner brief instructions only." in zh_prompt
    assert "规则例外巡检" in zh_prompt
    assert "设计性偏离豁免" in zh_prompt
    assert "Phase 1" not in zh_prompt
