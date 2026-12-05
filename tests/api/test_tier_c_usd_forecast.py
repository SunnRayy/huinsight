"""Forecast surfaces in the reporting currency (goals-target-currency.md G4, G6-G8; acceptance G9 items 4,
9, 10; WS-5d session 5).

``/north-star/panel`` (glide path), ``/forecast/levers``, ``/analytics/projection`` and
``/analytics/projection/defaults`` serve USD for ``?currency=USD``. The glide path and the levers are
evaluated in the North Star goal's currency G (years, CAGR and percentages identical in both views; money
G → R at today's rate); the generic projection runs in R. Synthetic Tier C fixture
(``tests/api/_tier_c_fixture.py``: today 2026-11-20 at 6.60, a stored rate every calendar day, the North Star
goal a CNY retirement goal). The CNY bodies are pinned by ``test_tier_c_golden.py`` and
``test_money_envelope_golden.py``.
"""
from __future__ import annotations

from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from tests.api import _money_fixture as fx
from tests.api import _returns_fixture as rf
from tests.api import _tier_c_fixture as tc

R = fx.TODAY_RATE
PANEL, LEVERS = "/north-star/panel", "/forecast/levers"
PROJECTION, DEFAULTS = "/analytics/projection", "/analytics/projection/defaults"
PATHS = [PANEL, LEVERS, PROJECTION, DEFAULTS, "/north-star/contributions"]
USD_GOAL = {"name": "Persona USD", "target_amount": 400_000.0, "target_date": "2045-01-01",
            "goal_type": "retirement", "target_currency": "USD"}   # furthest retirement goal: North Star
STATED_CNY = {"target_currency": "CNY", "evaluation_currency": "CNY", "amounts_rate_basis": "today",
              "return_currency": "CNY"}


@pytest.fixture(scope="module")
def tier_c_db(tmp_path_factory):
    return tc.build_db(tmp_path_factory.mktemp("tier_c_forecast"))


@pytest.fixture
def client(tier_c_db, monkeypatch):
    return tc.client_for(monkeypatch, tier_c_db, paths=PATHS)


def _get(client, path, currency=None, **params):
    resp = client.get(path, params={**params, **({"currency": currency} if currency else {})})
    assert resp.status_code == 200, (path, resp.text[:300])
    return resp.json()


def _contexts(db_path):
    db = DatabaseConnector(str(db_path), read_only=True)
    usd = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=fx.FROZEN_TODAY)
    return db, usd, cny_context(db, today=fx.FROZEN_TODAY)


def _cents(value):
    return round(value / R, 2)


# ── G9 item 10: each flipped row carries the envelope ────────────────────────

@pytest.mark.parametrize("path", [PANEL, LEVERS, PROJECTION, DEFAULTS])
def test_each_flipped_row_answers_usd(client, path):
    body = _get(client, path, "USD")
    assert body["reporting_currency"] == "USD" and body["fx_rate"] == R
    assert body["currency_meta"]["reason"] is None


# ── G9 item 4: a CNY goal's glide path and levers in both views ──────────────

def test_cny_goal_glide_path_identical_years_and_cagr_money_at_todays_rate(client):
    cny = _get(client, PANEL)["glide_path"]
    usd = _get(client, PANEL, "USD")["glide_path"]
    for key in ("reachable", "years_to_target", "years_to_target_by_scenario", "required_cagr_grid",
                "run_rate_status"):
        assert usd[key] == cny[key], key
    assert usd["headline"]["years_to_target"] == cny["headline"]["years_to_target"] is not None
    assert usd["headline"]["scenario_used"] == cny["headline"]["scenario_used"] == "current_run_rate"
    ca, ua = cny["assumptions"], usd["assumptions"]
    assert ca["current_nw"] > 0 and ua["current_nw"] == _cents(ca["current_nw"])
    assert ua["target"] == _cents(ca["target"]) == _cents(3_000_000.0)
    assert ua["current_run_rate_monthly"] == _cents(ca["current_run_rate_monthly"])
    assert usd["run_rate_monthly"] == _cents(cny["run_rate_monthly"])
    assert usd["headline"]["contribution_monthly"] == _cents(cny["headline"]["contribution_monthly"])
    for key in ("expected_return", "volatility", "return_basis", "trailing_twr_pct", "month_count"):
        assert ua[key] == ca[key], key
    for view in (ca, ua):
        assert {k: view[k] for k in STATED_CNY} == STATED_CNY


def test_scenario_contribution_is_read_in_r_and_echoed(client):
    """G8: the request's monthly_contribution is in R; $1,000 in USD = ¥6,600 in CNY for a CNY goal."""
    cny = _get(client, PANEL, monthly_contribution=6600)["glide_path"]
    usd = _get(client, PANEL, "USD", monthly_contribution=1000)["glide_path"]
    assert usd["years_to_target"] == cny["years_to_target"] is not None
    assert usd["years_to_target_by_scenario"] == cny["years_to_target_by_scenario"]
    assert usd["required_cagr_grid"] == cny["required_cagr_grid"]
    assert usd["assumptions"]["monthly_contribution"] == 1000.0      # the echo is the request, in R
    assert cny["assumptions"]["monthly_contribution"] == 6600.0


def test_panel_contributions_block_is_in_r(client):
    usd = _get(client, PANEL, "USD")["contributions"]
    page = _get(client, "/north-star/contributions", "USD")
    for key in ("ytd_sum", "trailing_12m_sum", "unclassified_count"):
        assert usd[key] == page[key], key
    assert usd["trailing_12m_sum"] != _get(client, PANEL)["contributions"]["trailing_12m_sum"]


def test_cny_goal_levers_identical_years_money_at_todays_rate(client):
    cny, usd = _get(client, LEVERS), _get(client, LEVERS, "USD")
    cb, ub = cny["base"], usd["base"]
    for key in ("years_to_target", "crossing_years", "expected_return", "volatility", "median_return",
                "return_basis"):
        assert ub[key] == cb[key], key
    assert ub["years_to_target"] is not None
    for key in ("current_nw", "monthly_contribution", "target"):
        assert ub[key] == _cents(cb[key]), key
    assert {k: ub[k] for k in STATED_CNY} == {k: cb[k] for k in STATED_CNY} == STATED_CNY
    for lever in ("savings", "return", "volatility"):
        assert [r["years_to_target"] for r in usd["levers"][lever]] == \
            [r["years_to_target"] for r in cny["levers"][lever]]
        assert [r["delta_years"] for r in usd["levers"][lever]] == [r["delta_years"] for r in cny["levers"][lever]]
    for c, u in zip(cny["levers"]["savings"], usd["levers"]["savings"]):
        assert u["monthly_contribution"] == _cents(c["monthly_contribution"])
        assert c["label"].startswith("+") and "(¥" in c["label"]
        assert u["label"] == f"{c['label'].split(' ')[0]} (${u['monthly_contribution']:,.0f}/mo)"
    assert usd["combined"] == cny["combined"]
    assert usd["goal"] == cny["goal"]                              # the goal's own amount, in G
    sliders = {"savings_pct": 30, "return_pp": 1.5, "volatility_pp": 2}
    assert _get(client, LEVERS, "USD", **sliders)["combined"] == _get(client, LEVERS, **sliders)["combined"]


# ── G9 item 4: a USD goal is evaluated in USD in both views ──────────────────

def test_usd_goal_glide_path_and_levers_evaluated_in_usd(tmp_path, monkeypatch):
    path = tc.build_db(tmp_path)
    client = tc.client_for(monkeypatch, path, paths=PATHS)
    assert client.post("/analytics/goals", json=USD_GOAL).status_code == 200
    import src.financial_analysis.projection_defaults as pd_mod
    real_basis, seen = pd_mod.forecast_basis, []
    monkeypatch.setattr(pd_mod, "forecast_basis",
                        lambda db, *, ctx=None: seen.append(ctx.currency) or real_basis(db, ctx=ctx))

    cny, usd = _get(client, PANEL)["glide_path"], _get(client, PANEL, "USD")["glide_path"]
    assert seen and set(seen) == {"USD"}                        # the basis is in USD terms in both views
    assert cny["assumptions"]["evaluation_currency"] == usd["assumptions"]["evaluation_currency"] == "USD"
    assert cny["assumptions"]["return_currency"] == "USD"
    for key in ("years_to_target_by_scenario", "required_cagr_grid", "reachable"):
        assert usd[key] == cny[key], key

    from src.services import goals_in_r as gr
    from src.services.north_star_glide import _contribution_run_rate, months_to_target
    db, usd_ctx, _cny_ctx = _contexts(path)
    try:
        p0_usd = gr.liquid_net_worth(db, ctx=usd_ctx).value
        run_rate_usd, status = _contribution_run_rate(db, ctx=usd_ctx)
    finally:
        db.close()
    assert status == "available"
    assert usd["assumptions"]["current_nw"] == round(p0_usd, 2)
    assert cny["assumptions"]["current_nw"] == round(round(p0_usd, 2) * R, 2)
    assert cny["assumptions"]["target"] == round(400_000.0 * R, 2) and usd["assumptions"]["target"] == 400_000.0
    assert usd["run_rate_monthly"] == run_rate_usd and cny["run_rate_monthly"] == round(run_rate_usd * R, 2)
    months = months_to_target(p0_usd, run_rate_usd, usd["assumptions"]["expected_return"], 400_000.0)
    assert usd["years_to_target_by_scenario"]["run_rate"] == round(months / 12.0, 2)

    cl, ul = _get(client, LEVERS)["base"], _get(client, LEVERS, "USD")["base"]
    assert ul["years_to_target"] == cl["years_to_target"] is not None
    assert ul["current_nw"] == round(p0_usd, 2) and cl["current_nw"] == round(p0_usd * R, 2)
    assert cl["evaluation_currency"] == "USD" and cl["target"] == round(400_000.0 * R, 2)


# ── G9 item 9: the generic projection in R ───────────────────────────────────

def test_projection_initial_value_is_the_kpi_liquid_sum_in_r(client):
    for currency in (None, "USD"):
        projection = _get(client, PROJECTION, currency)
        kpi = _get(client, "/dashboard/kpi", currency)
        assert projection["initial_value"] == pytest.approx(kpi["net_worth"], abs=0.01), currency
        assert projection["return_currency"] == (currency or "CNY")


def test_projection_params_read_as_r(client):
    from src.financial_analysis.monte_carlo import run_monte_carlo

    body = _get(client, PROJECTION, "USD", annual_contribution=12000, goal_target=500000)
    assert body["assumptions"]["annual_contribution"] == 12000.0 and body["goal_target"] == 500000.0
    expected = run_monte_carlo(initial_value=body["initial_value"], annual_return=body["assumptions"]["annual_return"],
                               annual_volatility=body["assumptions"]["annual_volatility"], years=10,
                               num_simulations=1000, annual_contribution=12000.0, seed=42, goal_target=500000.0)
    for band, values in expected["percentiles"].items():   # the body's initial value is rounded to the cent
        assert body["percentiles"][band] == pytest.approx(values, abs=0.05), band
    assert body["goal_probability"] == expected["goal_probability"]


def _stub_account(monkeypatch):
    """A synthetic qualified account whose return differs by terms: 5.5% / 15% in CNY, 8% / 18% in USD."""
    def returns(db, *, ctx=None, **_k):
        return {"twr_annualized": 8.0 if ctx is not None and ctx.currency == "USD" else 5.5}

    def risk(db, *, account_result=None, ctx=None, **_k):
        usd = ctx is not None and ctx.currency == "USD"
        return {"volatility_annual": 18.0 if usd else 15.0, "data_points": 81,
                "period_start": "2019-11-30", "as_of": "2026-08-31"}

    monkeypatch.setattr("src.services.investment_returns.build_investment_returns", returns)
    monkeypatch.setattr("src.services.investment_risk.build_investment_risk", risk)


def test_defaults_use_the_usd_terms_account_basis(client, monkeypatch, tier_c_db):
    _stub_account(monkeypatch)
    cny, usd = _get(client, DEFAULTS), _get(client, DEFAULTS, "USD")
    assert (cny["suggested_return"], cny["suggested_volatility"], cny["return_currency"]) == (0.055, 0.15, "CNY")
    assert (usd["suggested_return"], usd["suggested_volatility"], usd["return_currency"]) == (0.08, 0.18, "USD")
    assert usd["return_basis"] == cny["return_basis"] == "measured"
    assert usd["window_start"] == cny["window_start"] and usd["month_count"] == cny["month_count"]
    projection = _get(client, PROJECTION, "USD")
    assert projection["assumptions"]["annual_return"] == 0.08 and projection["return_basis"] == "measured"
    assert _get(client, PROJECTION, "USD", annual_return=0.03)["assumptions"]["annual_return"] == 0.03

    from src.services.north_star_glide import _contribution_run_rate
    db, usd_ctx, _cny_ctx = _contexts(tier_c_db)
    try:
        run_rate_usd = _contribution_run_rate(db, ctx=usd_ctx)[0]
    finally:
        db.close()
    assert usd["suggested_contribution_run_rate"] == run_rate_usd != cny["suggested_contribution_run_rate"]


def test_avg_monthly_investment_over_the_ledger_in_usd(client):
    """G6 / G5.1: each month's 投资理财 leaves in USD: the Schwab sibling native, the fund ÷ u(month end)."""
    usd, cny = _get(client, DEFAULTS, "USD"), _get(client, DEFAULTS)
    months = range(2, 14)                                        # the 12-month window: 2025-11 → 2026-10
    total = sum(tc.FUND_CNY[k] / fx.path_rate(rf.month_end(tc.LEDGER_LABELS[k])) + tc.SCHWAB_NATIVE[k]
                for k in months)
    assert usd["avg_monthly_investment_12m"] == float(round(total / 12))
    assert cny["avg_monthly_investment_12m"] == float(round(sum(
        tc.FUND_CNY[k] + round(tc.SCHWAB_NATIVE[k] * tc.owner_rate(tc.LEDGER_LABELS[k]), 2) for k in months) / 12))
    assert "avg_monthly_investment_12m_reason" not in usd


# ── Lead note: a USD-terms return that is unavailable passes through as unknown ──

def seed_rate_gap(db, *, with_rates: bool = True) -> None:
    """The Tier C fixture with no USDCNY row around one month end of the account window."""
    tc.seed_tier_c(db, with_rates=with_rates)
    db.execute("DELETE FROM fx_daily WHERE pair = 'USDCNY' AND date BETWEEN ? AND ?",
               [date(2026, 2, 22), date(2026, 2, 28)])


@pytest.fixture
def gap_client(tmp_path, monkeypatch):
    path = tc.build_db(tmp_path, seed=seed_rate_gap)
    client = tc.client_for(monkeypatch, path, paths=PATHS)
    from src.financial_analysis.projection_defaults import forecast_basis
    db, usd_ctx, cny_ctx = _contexts(path)
    try:
        basis = forecast_basis(db, ctx=usd_ctx)
        assert basis["return_basis"] == "unavailable" and basis["return_unknown_reason"] == "missing_rate"
        assert forecast_basis(db, ctx=cny_ctx)["expected_return"] is not None
    finally:
        db.close()
    return client


def _assert_unknown_basis(block):
    assert block["return_basis"] == "unavailable" and block["return_unknown_reason"] == "missing_rate"
    assert block["expected_return"] is None and block["volatility"] is None


def test_unavailable_basis_on_the_projection_defaults(gap_client):
    usd = _get(gap_client, DEFAULTS, "USD")
    _assert_unknown_basis(usd)
    assert usd["suggested_return"] is None and usd["suggested_volatility"] is None
    assert _get(gap_client, DEFAULTS)["suggested_return"] == 0.05       # the CNY view keeps its basis


def test_unavailable_basis_on_the_projection(gap_client):
    usd = _get(gap_client, PROJECTION, "USD", goal_target=500000)
    assert usd["return_basis"] == "unavailable" and usd["return_unknown_reason"] == "missing_rate"
    assert usd["percentiles"] is None and usd["final_value_stats"] is None and usd["goal_probability"] is None
    assert usd["assumptions"]["annual_return"] is None and usd["assumptions"]["annual_volatility"] is None
    assert usd["initial_value"] > 0 and usd["return_currency"] == "USD"
    given = _get(gap_client, PROJECTION, "USD", annual_return=0.06, annual_volatility=0.15)
    assert given["percentiles"] is not None                       # explicit inputs still run


def test_unavailable_basis_on_a_usd_goals_glide_path_and_levers(gap_client):
    assert gap_client.post("/analytics/goals", json=USD_GOAL).status_code == 200
    for currency in (None, "USD"):
        glide = _get(gap_client, PANEL, currency)["glide_path"]
        _assert_unknown_basis(glide["assumptions"])
        assert glide["assumptions"]["evaluation_currency"] == "USD"
        assert glide["reachable"] is None and glide["years_to_target"] is None
        assert glide["years_to_target_by_scenario"] == {"zero": None, "run_rate": None, "scenario": None}
        assert glide["headline"]["years_to_target"] is None
        assert glide["assumptions"]["twr_basis"] is None and glide["assumptions"]["trailing_twr_pct"] is None
        levers = _get(gap_client, LEVERS, currency)
        _assert_unknown_basis(levers["base"])
        assert levers["base"]["years_to_target"] is None and levers["base"]["median_return"] is None
        assert levers["base"]["crossing_years"] == {"p25": None, "p50": None, "p75": None}
        assert levers["assumption"] is None                        # never the configured default
        assert all(r["years_to_target"] is None for rows in levers["levers"].values() for r in rows)


# ── G9 item 10: no stored rate ───────────────────────────────────────────────

def test_no_stored_rate_serves_cny_and_a_usd_goal_is_missing_rate(tmp_path, monkeypatch):
    path = tc.build_db(tmp_path, with_rates=False)
    client = tc.client_for(monkeypatch, path, paths=PATHS)
    for route in (PANEL, LEVERS, PROJECTION, DEFAULTS):
        body = _get(client, route, "USD")
        assert body["reporting_currency"] == "CNY" and body["currency_meta"]["reason"] == "rate_unavailable"
        assert fx.canonical(body, strip_envelope=True) == fx.canonical(_get(client, route), strip_envelope=True)
    assert client.post("/analytics/goals", json=USD_GOAL).status_code == 200
    glide = _get(client, PANEL, "USD")["glide_path"]
    a = glide["assumptions"]
    assert a["current_nw"] is None and a["current_nw_reason"] == "missing_rate"
    assert a["target"] is None and a["return_unknown_reason"] == "missing_rate"
    assert a["evaluation_currency"] == "USD" and glide["years_to_target_by_scenario"]["zero"] is None
    assert all(row["required_cagr_pct"] == {"zero": None, "current_run_rate": None, "scenario": None}
               for row in glide["required_cagr_grid"])
    base = _get(client, LEVERS, "USD")["base"]
    assert base["current_nw"] is None and base["current_nw_reason"] == "missing_rate"
    assert base["years_to_target"] is None and base["target"] is None


def seed_missing_native(db, *, with_rates: bool = True) -> None:
    tc.seed_tier_c(db, with_rates=with_rates)
    db.execute("UPDATE holdings SET market_value_native = NULL WHERE asset_id = 'US_STK_VTI'")


def test_projection_initial_value_missing_native_is_null(tmp_path, monkeypatch):
    client = tc.client_for(monkeypatch, tc.build_db(tmp_path, seed=seed_missing_native), paths=PATHS)
    usd = _get(client, PROJECTION, "USD")
    assert usd["initial_value"] is None and usd["initial_value_reason"] == "missing_native"
    assert usd["percentiles"] is None
    assert _get(client, PROJECTION)["percentiles"] is not None
