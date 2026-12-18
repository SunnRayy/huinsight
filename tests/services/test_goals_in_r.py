"""Goals in their own currency, shown in R (goals-target-currency.md G3, G4; G9 items 3, 4, 10).

Temp DBs with persona numbers only: the G3 worked example ($50,000 of USD assets and ¥300,000 of
CNY assets; u_today 7.00; Goal A ¥1,000,000, Goal B $100,000) to the cent in both views, and its
6.60 follow-up. Rates pinned by stored ``fx_daily`` rows; no network.
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import goals_in_r as gr
from src.services.money.reporting import CurrencyChoice, build_context
from tests.services.money._fx_helpers import seed_today_rate

TODAY = date(2026, 11, 20)
GOAL_A = SimpleNamespace(id=1, target_amount=1_000_000.0, target_currency="CNY")
GOAL_B = SimpleNamespace(id=2, target_amount=100_000.0, target_currency="USD")


def _db(tmp_path, rate=7.00, *, with_rate=True, usd_native=50_000.0):
    conn = DatabaseConnector(str(tmp_path / "goals_in_r.duckdb"))
    initialize_schema(conn)
    if with_rate:
        seed_today_rate(conn, rate, day=TODAY)
    rows = [  # (asset, currency, CNY value, native, source, shadow)
        ("US_STK_PERSONA", "USD", round(50_000 * rate, 2), usd_native, "Persona", False),
        ("CN_FUND_PERSONA", "CNY", 300_000.0, 300_000.0, "Persona", False),
        ("CN_FUND_PERSONA", "CNY", 999_999.0, 999_999.0, "PIS", True),  # a shadowed row: never counted
        ("Property_PERSONA", "CNY", 2_000_000.0, 2_000_000.0, "Persona", False),  # non-rebalanceable
    ]
    for asset, currency, value, native, source, shadow in rows:
        conn.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, "
            "account, source_system, is_shadow, market_value_native, fx_rate) "
            "VALUES (?, ?, ?, 1, ?, ?, 'T', ?, ?, ?, 1.0)",
            [TODAY, asset, asset, value, currency, source, shadow, native])
    for asset, cls, rebalanceable in (("US_STK_PERSONA", "US Equity", True),
                                      ("CN_FUND_PERSONA", "CN Equity", True),
                                      ("Property_PERSONA", "Property", False)):
        conn.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
                     "VALUES (?, ?, ?, ?)", [asset, asset, cls, rebalanceable])
    return conn


def _ctx(conn, currency):
    return build_context(conn, CurrencyChoice(currency, "query"), usd_ready=True, today=TODAY)


def _item(conn, ctx, goal):
    return gr.goal_item(conn, ctx, goal, {})


def test_g3_worked_example_to_the_cent(tmp_path):
    conn = _db(tmp_path)
    assert gr.liquid_net_worth(conn).value == pytest.approx(650_000.0)  # property, shadow row left out
    cny, usd = _ctx(conn, "CNY"), _ctx(conn, "USD")
    assert usd.currency == "USD"
    assert round(gr.liquid_net_worth(conn, ctx=cny).value, 2) == 650_000.00
    assert round(gr.liquid_net_worth(conn, ctx=usd).value, 2) == 92_857.14  # 50,000 + 300,000 / 7
    expected = {
        ("CNY", 1): (1_000_000.00, 65.00), ("USD", 1): (142_857.14, 65.00),
        ("CNY", 2): (700_000.00, 92.86), ("USD", 2): (100_000.00, 92.86),
    }
    for view, ctx in (("CNY", cny), ("USD", usd)):
        for goal in (GOAL_A, GOAL_B):
            item = _item(conn, ctx, goal)
            assert (item["target_in_view"], item["progress_pct"]) == expected[(view, goal.id)]
            assert item["target_currency"] == goal.target_currency
            assert item["target_in_view_reason"] is None and item["progress_reason"] is None


def test_the_dollar_falls_to_6_60(tmp_path):
    """G3 follow-up: Goal A's progress falls to 63.00, Goal B's rises to 95.45, in both views."""
    conn = _db(tmp_path, rate=6.60)
    assert gr.liquid_net_worth(conn).value == pytest.approx(630_000.0)
    for view in ("CNY", "USD"):
        ctx = _ctx(conn, view)
        assert _item(conn, ctx, GOAL_A)["progress_pct"] == 63.00
        assert _item(conn, ctx, GOAL_B)["progress_pct"] == 95.45


def test_goal_context_is_the_request_context_when_the_currencies_match(tmp_path):
    conn = _db(tmp_path)
    usd = _ctx(conn, "USD")
    usd.today_rate()
    assert gr.goal_context(usd, "USD") is usd
    cny = gr.goal_context(usd, "CNY")
    assert cny.currency == "CNY" and cny is not usd
    assert cny.today_rate() == usd.today_rate()  # one today rate per request


def test_usd_goal_without_a_stored_rate_is_missing_rate(tmp_path):
    """G9 item 10: no stored USDCNY row → the USD goal's figures are null with missing_rate."""
    conn = _db(tmp_path, with_rate=False)
    served = _ctx(conn, "USD")
    assert served.currency == "CNY" and served.reason == "rate_unavailable"
    assert gr.goal_context(served, "USD") is None
    item = _item(conn, served, GOAL_B)
    assert item["target_in_view"] is None and item["target_in_view_reason"] == "missing_rate"
    assert item["progress_pct"] is None and item["progress_reason"] == "missing_rate"
    cny_item = _item(conn, served, GOAL_A)  # a CNY goal needs no rate
    assert cny_item["progress_reason"] is None and cny_item["target_in_view"] == 1_000_000.00


def test_missing_native_is_unknown_in_usd_only(tmp_path):
    conn = _db(tmp_path, usd_native=None)
    cny, usd = _ctx(conn, "CNY"), _ctx(conn, "USD")
    assert gr.liquid_net_worth(conn, ctx=usd).reason == "missing_native"
    for ctx in (cny, usd):  # a USD goal's principal is in USD in both views
        item = _item(conn, ctx, GOAL_B)
        assert item["progress_pct"] is None and item["progress_reason"] == "missing_native"
        assert _item(conn, ctx, GOAL_A)["progress_reason"] is None
    block = gr.live_block(conn, usd)
    assert block["current_amount"] is None and block["current_amount_reason"] == "missing_native"
    assert "current_amount_reason" not in gr.live_block(conn, cny)


def test_to_view_is_the_identity_in_the_goal_currency(tmp_path):
    conn = _db(tmp_path)
    usd = _ctx(conn, "USD")
    assert gr.to_view(usd, 1234.5, "USD").value == 1234.5
    assert round(gr.to_view(usd, 7000.0, "CNY").value, 2) == 1000.00
    assert gr.to_view(usd, None, "CNY").reason == "missing_native"


def test_probability_is_evaluated_in_the_goal_currency(tmp_path, monkeypatch):
    """G4: P0, run-rate and basis all come from the goal's context; the same call in both views."""
    conn = _db(tmp_path)
    calls = []
    monkeypatch.setattr("src.services.north_star_glide._contribution_run_rate",
                        lambda db, *, ctx=None: ({"CNY": 7000.0, "USD": 1000.0}[ctx.currency], "available"))
    monkeypatch.setattr("src.financial_analysis.projection_defaults.forecast_basis",
                        lambda db, *, ctx=None: {"expected_return": {"CNY": 0.05, "USD": 0.03}[ctx.currency],
                                                 "volatility": 0.12, "return_basis": "measured"})
    monkeypatch.setattr("src.financial_analysis.goals.calculate_goal_probability",
                        lambda **kw: calls.append(kw) or 0.5)
    goal_b = SimpleNamespace(**vars(GOAL_B), months_remaining=120)
    bodies = [gr.goal_probability(conn, _ctx(conn, view), goal_b) for view in ("CNY", "USD")]
    assert bodies[0] == bodies[1]
    assert bodies[0]["evaluation_currency"] == "USD" and bodies[0]["probability"] == 0.5
    assert calls[0] == calls[1]
    assert calls[0]["monthly_contribution"] == 1000.0 and calls[0]["annual_return"] == 0.03
    assert calls[0]["target_amount"] == 100_000.0
    assert calls[0]["current_amount"] == pytest.approx(gr.liquid_net_worth(conn, ctx=_ctx(conn, "USD")).value)


def test_probability_reports_an_unknown_input_in_the_goal_currency(tmp_path, monkeypatch):
    conn = _db(tmp_path)
    monkeypatch.setattr("src.services.north_star_glide._contribution_run_rate",
                        lambda db, *, ctx=None: (None, "missing_native"))
    monkeypatch.setattr("src.financial_analysis.projection_defaults.forecast_basis",
                        lambda db, *, ctx=None: {"expected_return": 0.05, "volatility": 0.12})
    goal_b = SimpleNamespace(**vars(GOAL_B), months_remaining=120)
    body = gr.goal_probability(conn, _ctx(conn, "CNY"), goal_b)
    assert body["probability"] is None and body["status"] == "unavailable"
    assert body["reason"] == "missing_native"  # surfaced, never a CNY fallback
