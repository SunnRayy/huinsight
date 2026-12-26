"""Currency block of the AI context (Program DCY WS-4b, docs/api-specs/fx-effect.md A8).

Synthetic persona (ADR-030 worked example: $10,000 bought at 7.30, price unchanged, rate now
6.60); in-memory DB with the real schema; no network.
"""
from __future__ import annotations

from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.ai_advisor import fx_context
from src.services.ai_advisor.context_builder import ContextBuilder, _resolve_context_language
from src.services.ai_advisor.fx_context import CURRENCY_LABELS, build_currency_block
from src.services.context_generator import FX_EFFECT_NOTE
from tests.services.fx_effect._helpers import TODAY, flow, holding, make_cfg, rate, rate_path


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr("src.market_data.fetchers.yfinance_fetcher.fetch_live_fx_quotes",
                        lambda: (_ for _ in ()).throw(AssertionError("no live FX")))
    monkeypatch.setattr("src.services.money.exposure.load_exposure",
                        lambda db=None, path=None: make_cfg("us_brokers"))


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    yield conn
    conn.close()


def _worked_example(db, *, history=True):
    if history:
        rate_path(db, date(2025, 11, 1), date(2026, 1, 4), 7.30, 0.0)
        rate_path(db, date(2026, 1, 5), date(2026, 11, 16), 7.30, -0.0022)
    rate(db, TODAY, 6.60, source="live:yfinance")
    flow(db, date(2026, 1, 5), 10_000.0, 7.30)
    holding(db, TODAY, "US_STK_VTI", "Schwab_CSV", qty=50, native=10_000.0, rate_value=6.6, fx_date=TODAY)
    holding(db, TODAY, "CASH_USD", "Schwab_CSV", qty=0, native=0.0, rate_value=6.6, fx_date=TODAY)


def test_block_renders_the_worked_example_in_english(db):
    _worked_example(db)
    text = build_currency_block(db, "en", 100_000.0, today=TODAY)
    lines = text.splitlines()
    assert lines[0] == "Currency (USD/CNY 6.6000, 2026-11-17, live):"
    assert lines[1].startswith("  rate change: 1M ") and "YTD" in lines[1] and "1Y" in lines[1]
    assert "unknown" not in lines[1]
    assert "USD 66% of net worth" in lines[2] and "not included (QDII funds): 0%" in lines[2]
    assert "all time −¥7,000" in lines[3]  # 10,000 x (6.60 - 7.30)
    assert lines[4].strip().startswith("asset P&L figures are in local-currency price terms")


def test_block_renders_in_chinese_with_the_ruled_terms(db):
    _worked_example(db)
    text = build_currency_block(db, "zh-CN", 100_000.0, today=TODAY)
    assert "汇率影响" in text and "−¥7,000" in text
    assert "占净资产" in text and "unknown" not in text
    assert "对冲" not in text


def test_a_null_prints_unknown_with_its_reason(db):
    # No rate before this month: the month and year-to-date effects cannot be dated.
    rate_path(db, date(2026, 11, 1), date(2026, 11, 16), 6.7, -0.005)
    rate(db, TODAY, 6.60, source="live:yfinance")
    flow(db, date(2026, 11, 3), 10_000.0, 6.70)
    holding(db, TODAY, "US_STK_VTI", "Schwab_CSV", qty=50, native=10_000.0, rate_value=6.6, fx_date=TODAY)
    text = build_currency_block(db, "en", None, today=TODAY)
    assert "unknown (net_worth_unavailable)" in text           # exposure needs a net worth
    assert "unknown (missing_rate)" in text                    # 1Y/YTD change, not a 0
    assert "YTD unknown (" in text or "1Y unknown (" in text
    zh = build_currency_block(db, "zh-CN", None, today=TODAY)
    assert "未知（" in zh


def test_no_rate_at_all_is_unknown_not_a_default(db):
    assert build_currency_block(db, "en", 1.0, today=TODAY) == "Currency: unknown (no_rate_stored)"


def test_engine_failure_is_unknown_never_zero(db, monkeypatch):
    _worked_example(db)

    def boom(*a, **k):
        raise RuntimeError("inputs absent")
    monkeypatch.setattr("src.services.fx_effect.engine.compute_fx_effect", boom)
    text = build_currency_block(db, "en", 100_000.0, today=TODAY)
    assert "this month unknown (not_configured); YTD unknown (not_configured)" in text
    assert "¥0" not in text


def test_no_prompt_text_mentions_hedging():
    texts = [v for variants in CURRENCY_LABELS.values() for v in variants.values()]
    texts.append(FX_EFFECT_NOTE)
    texts.append(open(fx_context.__file__, encoding="utf-8").read())
    for text in texts:
        assert "hedg" not in text.lower() and "对冲" not in text


def test_hedging_absent_from_the_rendered_block(db):
    _worked_example(db)
    for language in ("en", "zh-CN"):
        text = build_currency_block(db, language, 100_000.0, today=TODAY)
        assert "hedg" not in text.lower() and "对冲" not in text


def test_every_label_has_both_languages():
    for key, variants in CURRENCY_LABELS.items():
        assert variants.get("en") and variants.get("zh-CN"), key


def test_performance_context_ends_with_the_block(db, monkeypatch):
    _worked_example(db)
    builder = ContextBuilder.__new__(ContextBuilder)
    builder._db, builder._aia = db, {}
    builder._language = _resolve_context_language("en")
    monkeypatch.setattr("src.services.ai_advisor.context_builder.build_portfolio_summary_semantics",
                        lambda *a, **k: {"net_worth": 100_000.0})
    monkeypatch.setattr("src.services.ai_advisor.context_builder.build_investment_returns",
                        lambda *a, **k: {})
    monkeypatch.setattr("src.services.ai_advisor.context_builder.build_investment_risk",
                        lambda *a, **k: {})
    monkeypatch.setattr("src.services.ai_advisor.context_builder.format_account_returns", lambda r: "")
    monkeypatch.setattr("src.services.ai_advisor.context_builder.format_account_risk", lambda r: "")
    text = builder._build_performance_context(True)
    assert "Currency (USD/CNY 6.6000, 2026-11-17" in text.replace("2026-11-17, live", "2026-11-17")
