"""The AI context in the reporting currency R (text-outputs-currency.md T10.1-T10.3; acceptance T17 item 9; WS-5e 5e-4).

Synthetic Tier D fixture (``tests/api/_tier_d_fixture.py``; today 2026-11-20 at 6.60) with the one USD row that has
no native amount given one (``US_STK_NONAT``), so the USD view is known end to end; the unknown cases use the
fixture as it is. The CNY text is pinned by ``test_context_cny_golden.py``. No network, no LLM.
"""
from __future__ import annotations

import re
from datetime import date

import pytest

from src.services.ai_advisor import context_builder as cbm
from src.services.ai_advisor.context_money import MONEY_LABELS, Money
from src.services.ai_advisor.fx_context import build_currency_block
from src.services.investment_returns import format_account_returns
from src.services.money.reporting import CurrencyChoice, build_context
from tests.api import _money_fixture as fx
from tests.api import _tier_d_fixture as td
from tests.api.money_endpoints import TEXT_OUTPUTS
from tests.services.ai_advisor.test_context_cny_golden import render_text, stable_rows
from tests.services.fx_effect._helpers import TODAY, holding, make_cfg, rate_path

RATE = fx.TODAY_RATE


def _seed_known(db, with_rates=True):
    td.seed_tier_d(db, with_rates=with_rates)
    db.execute("UPDATE holdings SET market_value_native = 1000.0 WHERE asset_id = ?", [td.NO_NATIVE_ASSET])


@pytest.fixture(scope="module")
def known_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("ctx_in_r_known"), seed=_seed_known)


@pytest.fixture(scope="module")
def fixture_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("ctx_in_r_fixture"))


@pytest.fixture
def known(known_db, monkeypatch):
    td.client_for(monkeypatch, known_db)


@pytest.fixture
def unknown(fixture_db, monkeypatch):
    td.client_for(monkeypatch, fixture_db)


def _money_line(text: str, label: str, symbol: str) -> float:
    match = re.search(rf"- {label}: {re.escape(symbol)}(-?[\d,]+)", text)
    assert match, f"{label} line not found with {symbol}"
    return float(match.group(1).replace(",", ""))


# ── T10.2: the amounts line ──────────────────────────────────────────────────

@pytest.mark.parametrize("lang,usd_line,cny_start", [
    ("en", "Amounts in USD; USD/CNY 6.6000 (2026-11-20, stored). Trade prices and trade amounts are in each "
           "asset's own currency.", "Amounts in CNY; USD/CNY 6.6000 (2026-11-20, stored)."),
    ("zh-CN", "金额单位：美元；美元兑人民币 6.6000（2026-11-20，已存储）。交易价格和交易金额为各资产本身的币种。",
     "金额单位：人民币；美元兑人民币 6.6000（2026-11-20，已存储）。"),
])
def test_the_first_line_names_the_served_currency(known, lang, usd_line, cny_start):
    assert render_text("brief", lang, "summary", currency="USD").split("\n")[0] == usd_line
    assert render_text("brief", lang, "summary", currency="CNY").split("\n")[0].startswith(cny_start)
    assert render_text("brief", lang, "summary").split("\n")[0].startswith(cny_start)   # use_currency not called


def test_the_line_says_so_when_the_rate_is_a_configured_one(tmp_path, monkeypatch):
    td.client_for(monkeypatch, td.build_db(tmp_path, with_rates=False))
    line = render_text("brief", "en", "summary", currency="USD").split("\n")[0]
    assert line.startswith("Amounts in CNY; USD/CNY ") and "configured rate, not a market rate" in line
    assert "2026" not in line                                         # no date for a configured rate


def test_labels_cover_both_languages():
    for key, variants in MONEY_LABELS.items():
        assert variants.get("en") and variants.get("zh-CN"), key


# ── parity × r ───────────────────────────────────────────────────────────────

def test_usd_net_worth_times_the_rate_is_the_cny_net_worth(known):
    usd = render_text("brief", "en", "detailed", currency="USD")
    cny = render_text("brief", "en", "detailed", currency="CNY")
    net_usd, net_cny = _money_line(usd, "Net Worth", "$"), _money_line(cny, "Net Worth", "¥")
    assert abs(net_usd * RATE - net_cny) <= RATE / 2 + 1              # each text rounds to the unit
    for label in ("Cost Basis", "Unrealized P&L", "Lifetime P&L"):
        assert abs(_money_line(usd, label, "$") * RATE - _money_line(cny, label, "¥")) <= RATE / 2 + 2, label


def test_the_exact_figure_is_the_cny_figure_to_the_cent(known):
    from src.database.connector import connect_readonly_with_retry
    from src.services.portfolio_semantics_in_r import summary_semantics_in_r

    db = connect_readonly_with_retry()
    try:
        ctx = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True)
        usd = summary_semantics_in_r(db, True, ctx)
        cny = summary_semantics_in_r(db, True, None)
    finally:
        db.close()
    assert abs(usd["net_worth"] * RATE - cny["net_worth"]) < 0.05
    assert usd["reasons"] == {}


def test_allocation_shares_do_not_change_with_the_currency(known):
    shares = lambda text: re.findall(r"- (\w[\w ]*): ([\d.]+)% ", text)          # noqa: E731
    usd, cny = (render_text("brief", "en", "summary", currency=c) for c in ("USD", "CNY"))
    assert shares(usd) and shares(usd) == shares(cny)
    assert "(¥" not in usd and "(¥" in cny


def test_the_cny_view_is_unchanged_apart_from_the_line(known):
    explicit = stable_rows(render_text("review", "zh-CN", "full", currency="CNY"))
    assert explicit == stable_rows(render_text("review", "zh-CN", "full"))


# ── the holdings table, the returns line, the Currency block ─────────────────

@pytest.mark.parametrize("lang,header", [("en", "Market Value (USD)"), ("zh-CN", "市值(USD)")])
def test_the_holdings_header_names_r(known, lang, header):
    assert header in render_text("brief", lang, "detailed", currency="USD")
    cny_header = header.replace("USD", "CNY")
    assert cny_header in render_text("brief", lang, "detailed", currency="CNY")


def test_holdings_rows_are_in_dollars_and_ratios_follow_the_r_figures(known):
    text = render_text("brief", "en", "detailed", currency="USD")
    vti = next(line for line in text.splitlines() if line.startswith("| VTI |"))
    assert vti.startswith("| VTI | $11,000 | $1,000 | 10.0% | 10.0% |")      # 50 × $220; native gain; ratios on R
    assert "¥" not in text.split("### Holdings Detail")[1].split("## Market")[0]


def test_account_returns_say_in_usd_terms(known):
    usd = render_text("brief", "en", "summary", currency="USD")
    assert "fixed investment_accounts scope; in USD terms." in usd
    assert "scope; CNY." in render_text("brief", "en", "summary", currency="CNY")
    assert format_account_returns({k: None for k in ("twr_cumulative", "twr_annualized", "mwr_xirr")},
                                  currency="USD").splitlines()[0].endswith("in USD terms.")


def test_the_currency_block_prints_effects_in_r_and_lists_cny_exposure(monkeypatch):
    from src.database.connector import DatabaseConnector
    from src.database.schema import initialize_schema

    db = DatabaseConnector(":memory:")
    initialize_schema(db)
    try:
        monkeypatch.setattr("src.services.money.exposure.load_exposure",
                            lambda *a, **k: make_cfg("us_brokers", cny=("insurance",)))
        rate_path(db, date(2026, 6, 1), TODAY, 7.10, -0.002)
        holding(db, date(2026, 6, 30), "INS_POLICY_A", "Insurance_Excel", qty=1, native=50_000.0, currency="CNY")
        ctx = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)
        text = build_currency_block(db, "en", 100_000.0, today=TODAY, ctx=ctx)
        cny_text = build_currency_block(db, "en", 100_000.0, today=TODAY)
    finally:
        db.close()
    exposure = next(line for line in text.splitlines() if "foreign exposure" in line)
    assert "CNY " in exposure and "of net worth" in exposure          # the position that is not R, as a share
    assert "$" in text and "¥" not in text.split("currency effect")[1].split("\n")[0]
    assert "USD/CNY" in text.splitlines()[0]                          # the rate header stays a rate
    assert "foreign exposure: USD" in cny_text                        # the CNY view lists USD, as before


# ── unknowns ─────────────────────────────────────────────────────────────────

def test_an_unknown_figure_prints_unknown_never_a_zero(unknown):
    text = render_text("brief", "en", "detailed", currency="USD")
    assert "- Net Worth: unknown (missing_native)" in text
    allocation = text.split("## Current Asset Allocation")[1].split("## Performance")[0]
    assert "unknown (missing_native)" in allocation and "$0" not in allocation
    assert re.search(r"\| NONAT \| unknown \(missing_native\) \|", text)
    table = text.split("### Holdings Detail")[1].split("## Market")[0]
    weights = [line.rsplit("|", 2)[-2].strip() for line in table.splitlines() if line.startswith("| ")][2:]
    assert weights and all(w == "unknown (missing_native)" for w in weights)   # the total is unknown, so is each share
    assert "$0" not in text.split("Net Worth")[1].split("Investment-account")[0]
    zh = render_text("brief", "zh-CN", "detailed", currency="USD")
    assert "- Net Worth: 未知（missing_native）" in zh


def test_money_formats_unknown_in_both_languages():
    assert Money(None, "en").fmt(None, "missing_rate") == "unknown (missing_rate)"
    assert Money(None, "zh-CN").fmt(None, "missing_rate") == "未知（missing_rate）"
    assert Money(None, "en").fmt(1234.4) == "¥1,234"
    assert Money(None, "en").signed(-5.0) == "−¥5"


# ── the render route (T16 TEXT_OUTPUTS) ──────────────────────────────────────

@pytest.mark.parametrize("method,path,body,usd_ready", TEXT_OUTPUTS)
def test_text_outputs_first_line_and_envelope_agree(known_db, monkeypatch, method, path, body, usd_ready):
    client = td.client_for(monkeypatch, known_db)
    # A JSON output carries the envelope in its body; a text output (the export, T12) in X-Reporting-* headers.
    for currency, symbol in (("USD", "USD"), ("CNY", "CNY")):
        if method == "GET":
            resp = client.request(method, path, json=None, params={**body, "currency": currency})
        else:
            resp = client.request(method, path, json=body or None, params={"currency": currency})
        assert resp.status_code == 200, resp.text
        if resp.headers.get("content-type", "").startswith("application/json"):
            out = resp.json()
            text = out["context_text"]
            assert out["reporting_currency"] == symbol and out["fx_rate"] == RATE and out["fx_as_of"] == "2026-11-20"
            assert out["currency_meta"]["reason"] is None
        else:
            text = resp.text
            assert resp.headers["X-Reporting-Currency"] == symbol
            assert float(resp.headers["X-FX-Rate"]) == RATE and resp.headers["X-FX-As-Of"] == "2026-11-20"
            if path == "/export/ai-context":
                assert resp.headers.get("X-Scenario-Pack") == body.get("pack", "full")
        # The render starts with the T10.2 line; the export carries it in its header block.
        assert any(line.startswith(f"Amounts in {symbol}; USD/CNY 6.6000") for line in text.splitlines()[:6])
        if symbol == "USD" and path == "/ai-advisor/context/render":
            assert "Market Value (USD)" in text
    if method == "GET":
        bad = client.request(method, path, json=None, params={**body, "currency": "EUR"})
    else:
        bad = client.request(method, path, json=body, params={"currency": "EUR"})
    assert bad.status_code == 422


def test_no_stored_rate_serves_cny_with_the_reason(tmp_path, monkeypatch):
    client = td.client_for(monkeypatch, td.build_db(tmp_path, with_rates=False))
    method, path, body, _ = TEXT_OUTPUTS[0]
    out = client.request(method, path, json=body, params={"currency": "USD"}).json()
    assert out["reporting_currency"] == "CNY" and out["currency_meta"]["reason"] == "rate_unavailable"
    assert out["context_text"].startswith("Amounts in CNY;")


def test_the_context_never_outlives_its_connection(known):
    builder = cbm.ContextBuilder()
    cbm.use_currency(builder, "USD")
    ctx = builder._ctx
    cbm.render_context(builder, {"tiers": {"portfolio": {"enabled": True, "detail": "summary"}}}, language="en")
    builder.close()
    envelope = ctx.envelope()                                        # memoised: no connection read after close
    assert envelope["reporting_currency"] == "USD" and envelope["fx_rate"] == RATE
