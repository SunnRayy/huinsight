"""Account TWR / XIRR and account risk in the reporting currency (returns-in-usd.md A1, A4.1).

Spec C2 items 1-3 (the A1.6 worked examples and the A1.5 relation), 8 (account half), 10, 11.
Each test builds a qualified Returns window in an in-memory DuckDB (as
``tests/financial_analysis/test_estimated_investment_twr.py`` does) with a pinned dated USDCNY
path (``seed_rate_path``). The exposure config is the synthetic one of ``_returns_fixture``: the
broker column is USD with its ``_USD`` sibling, the fund column is CNY. Synthetic numbers only.
"""
from __future__ import annotations

import json
from datetime import date

import duckdb
import pytest

from src.financial_analysis.twr import (
    INVESTMENT_VALUE_COLUMNS, _input_fingerprint, _valuation_fingerprint, load_investment_return_inputs,
    twr_from_inputs,
)
from src.financial_analysis.xirr import xirr_from_inputs
from src.services import investment_returns as returns_mod
from src.services.investment_returns import build_investment_returns
from src.services.investment_risk import build_investment_risk
from src.services.money.reporting import CurrencyChoice, build_context
from src.services.returns_in_r import inputs_in_r
from tests.api import _returns_fixture as rf
from tests.services.money._fx_helpers import seed_rate_path

USD_COL, CNY_COL = rf.BROKER, rf.CNY_FUND


@pytest.fixture(autouse=True)
def _exposure(monkeypatch):
    monkeypatch.setattr("src.services.money.exposure.load_exposure", lambda *a, **k: rf.exposure_cfg())

    def no_fallback(*_a, **_k):
        raise AssertionError("the configured fallback rate was used")

    monkeypatch.setattr("src.data_manager.currency_converter.get_default_rate", no_fallback)
    monkeypatch.setattr("src.data_manager.currency_converter.get_default_usd_cny_rate", no_fallback)


def month_ends(first: date, n: int):
    out, (y, m) = [], (first.year, first.month)
    for _ in range(n):
        out.append(rf.month_end(date(y, m, 1)))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def window_db(points, rates, flows=()):
    """``points``: ``[(month end, {column: value})]`` (CNY columns and ``_USD`` siblings);
    ``flows``: ``[(id, date, currency, original_amount, amount_cny)]``; ``rates``: ``{date: USDCNY}``."""
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE balance_sheet_monthly (snapshot_date DATE, payload JSON, record_key VARCHAR, "
                 "source_system VARCHAR)")
    conn.execute("CREATE TABLE investment_twr_source (coverage_start DATE, coverage_end DATE, quality VARCHAR, "
                 "valuation_sha256 VARCHAR, input_fingerprint VARCHAR, invalid_reason VARCHAR)")
    conn.execute("CREATE TABLE investment_external_flows (flow_id VARCHAR, event_date DATE, amount_cny DECIMAL(18,2), "
                 "original_amount DECIMAL(18,2), original_currency VARCHAR, fx_date DATE, "
                 "fx_cny_per_native DECIMAL(18,10), source VARCHAR, kind VARCHAR, evidence_status VARCHAR, "
                 "evidence VARCHAR, date_basis VARCHAR)")
    for day, columns in points:
        payload = {**{key: 0 for key in INVESTMENT_VALUE_COLUMNS}, **columns}
        label = day.replace(day=1)
        conn.execute("INSERT INTO balance_sheet_monthly VALUES (?, ?, ?, 'Financial_Summary_Excel')",
                     [label, json.dumps(payload, ensure_ascii=False), label.isoformat()])
    for flow_id, day, currency, original, amount_cny in flows:
        conn.execute("INSERT INTO investment_external_flows VALUES (?, ?, ?, ?, ?, ?, NULL, 'Schwab', "
                     "'external_contribution', 'test', NULL, NULL)",
                     [flow_id, day, amount_cny, original, currency, day])
    start, end = points[0][0], points[-1][0]
    conn.execute("INSERT INTO investment_twr_source VALUES (?, ?, 'estimated', NULL, NULL, NULL)", [start, end])
    conn.execute("UPDATE investment_twr_source SET valuation_sha256 = ?", [_valuation_fingerprint(conn, start, end)])
    conn.execute("UPDATE investment_twr_source SET input_fingerprint = ?", [_input_fingerprint(conn, start, end)])
    seed_rate_path(conn, rates)
    return conn


def usd_ctx(conn, today=date(2026, 11, 20)):
    return build_context(conn, CurrencyChoice("USD", "query"), usd_ready=True, today=today)


def raw(conn, ctx, monthly=True):
    """The pure TWR / XIRR results of the whole window in the context's currency."""
    inputs = inputs_in_r(conn, load_investment_return_inputs(conn, require_monthly_values=monthly), ctx).inputs
    return (twr_from_inputs if monthly else xirr_from_inputs)(inputs)


# ── A1.6 example 1: a USD-only account, the ADR-030 example as a return ─────

def example_1():
    ends = month_ends(date(2025, 1, 31), 13)
    rates = {d: round(7.30 - 0.7 * k / 12, 6) for k, d in enumerate(ends)}       # 7.30 → 6.60
    points = [(d, {USD_COL: round(10_000 * rates[d], 2), USD_COL + "_USD": 10_000.0}) for d in ends]
    return window_db(points, rates), rates[ends[0]], rates[ends[-1]]


def test_example_1_usd_only_account_in_both_views():
    conn, u0, u1 = example_1()
    cny, usd = build_investment_returns(conn), build_investment_returns(conn, ctx=usd_ctx(conn))
    assert (u0, u1) == (7.30, 6.60)
    assert cny["twr_cumulative"] == -9.59 and cny["mwr_xirr"] == -9.59 and cny["currency"] == "CNY"
    assert usd["twr_cumulative"] == 0.0 and usd["mwr_xirr"] == 0.0 and usd["currency"] == "USD"
    assert usd["investment_bridge"] == {
        "period_start": "2025-01-31", "period_end": "2026-01-31", "opening_value": 10_000.0,
        "net_external_flow": 0, "investment_gain": 0.0, "closing_value": 10_000.0}
    assert cny["investment_bridge"]["opening_value"] == 73_000.0
    assert cny["investment_bridge"]["closing_value"] == 66_000.0
    assert [p["value"] for p in usd["account_series"]] == [10_000.0] * 13
    assert [p["invested"] for p in usd["account_series"]] == [10_000.0] * 13
    for key in ("input_fingerprint", "twr_period_start", "twr_as_of", "twr_review_state", "mwr_period_start"):
        assert usd[key] == cny[key], key
    assert usd["missing_rate_from"] is None and "missing_rate_from" not in cny
    # A1.5, exact without flows: (1 + R_cny) = (1 + R_usd) · u1 / u0, for TWR and the XIRR (τ = 1).
    for monthly, key in ((True, "cumulative"), (False, "annualized")):
        r_cny = raw(conn, build_context(conn, CurrencyChoice("CNY", "default")), monthly)[key]
        r_usd = raw(conn, usd_ctx(conn), monthly)[key]
        assert 1 + r_cny == pytest.approx((1 + r_usd) * u1 / u0, abs=1e-12)
    assert 1 * 6.60 / 7.30 == pytest.approx(1 - 0.095890, abs=1e-6)


# ── A1.6 example 2: a CNY fund for a USD reader ──────────────────────────────

def test_example_2_cny_fund_for_a_usd_reader():
    start, end = date(2025, 1, 31), date(2025, 2, 28)
    conn = window_db([(start, {CNY_COL: 70_000}), (end, {CNY_COL: 77_000})], {start: 7.00, end: 7.20})
    cny, usd = build_investment_returns(conn), build_investment_returns(conn, ctx=usd_ctx(conn))
    assert cny["twr_cumulative"] == 10.0 and usd["twr_cumulative"] == 6.94
    assert usd["investment_bridge"]["opening_value"] == pytest.approx(10_000.0, abs=1e-9)
    assert usd["investment_bridge"]["closing_value"] == pytest.approx(10_694.44, abs=0.005)
    cny_twr, usd_twr = raw(conn, build_context(conn, CurrencyChoice("CNY", "default"))), raw(conn, usd_ctx(conn))
    assert 1 + cny_twr["cumulative"] == pytest.approx((1 + usd_twr["cumulative"]) * 7.20 / 7.00, abs=1e-9)
    tau = (end - start).days / 365
    cny_x = raw(conn, build_context(conn, CurrencyChoice("CNY", "default")), monthly=False)["annualized"]
    usd_x = raw(conn, usd_ctx(conn), monthly=False)["annualized"]
    assert (1 + cny_x) ** tau == pytest.approx((1 + usd_x) ** tau * 7.20 / 7.00, abs=1e-9)


# ── A1.6 example 3: one month with a flow (tested by value, not by the relation) ──

def test_example_3_one_month_with_a_flow():
    start, flow_day, end = date(2025, 7, 31), date(2025, 8, 16), date(2025, 8, 31)
    assert (end - start).days == 31 and (end - flow_day).days == 15
    conn = window_db(
        [(start, {USD_COL: 73_000.0, USD_COL + "_USD": 10_000.0}),
         (end, {USD_COL: 82_800.0, USD_COL + "_USD": 11_500.0})],
        {start: 7.30, flow_day: 7.25, end: 7.20},
        flows=[("X1", flow_day, "USD", 1_000.0, 7_250.0)])
    usd = raw(conn, usd_ctx(conn))["cumulative"]
    cny = raw(conn, build_context(conn, CurrencyChoice("CNY", "default")))["cumulative"]
    assert round(usd * 100, 4) == 4.7692
    assert round(cny * 100, 4) == 3.3330
    no_flow_formula = 1.047692 * 7.20 / 7.30 - 1
    assert abs(cny - no_flow_formula) > 5e-6                     # the 0.001 pp gap of the spec
    body = build_investment_returns(conn, ctx=usd_ctx(conn))
    assert body["investment_bridge"]["net_external_flow"] == 1_000.0      # native first: original_amount


# ── C2 item 8, account half: no-flow USD account, falling vs constant rate path ──

@pytest.mark.parametrize("falling", [True, False])
def test_account_risk_on_a_no_flow_usd_account(falling):
    ends = month_ends(date(2025, 1, 31), 13)
    rates = {d: (round(7.30 - 0.05 * k + (0.04 if k % 3 == 0 else 0), 6) if falling else 7.00)
             for k, d in enumerate(ends)}
    conn = window_db([(d, {USD_COL: round(10_000 * rates[d], 2), USD_COL + "_USD": 10_000.0}) for d in ends],
                     rates)
    usd, cny = build_investment_risk(conn, ctx=usd_ctx(conn)), build_investment_risk(conn)
    assert usd["currency"] == "USD" and cny["currency"] == "CNY"
    assert usd["data_points"] == cny["data_points"] == 12 and usd["reason"] is None
    assert usd["volatility_annual"] == 0.0 and usd["max_drawdown"] == 0.0 and usd["total_return"] == 0.0
    assert usd["risk_free"] == cny["risk_free"] == {"annual_rate_decimal": 0.03, "source": "fixed_assumption",
                                                     "as_of": None}
    if falling:
        assert cny["volatility_annual"] > 0 and cny["max_drawdown"] > 0
    else:
        for key in ("volatility_annual", "max_drawdown", "total_return"):
            assert cny[key] == pytest.approx(usd[key], abs=1e-9), key


# ── C2 item 10: a window before the first stored rate ────────────────────────

def test_before_history_is_unknown_in_usd_and_ytd_stays_known(monkeypatch):
    class _Today(date):
        @classmethod
        def today(cls):
            return date(2026, 4, 15)

    monkeypatch.setattr(returns_mod, "date", _Today)
    ends = month_ends(date(2025, 10, 31), 6)                     # 2025-10-31 → 2026-03-31
    rates = {d: 7.10 for d in ends if d >= date(2025, 12, 31)}   # first stored row 2025-12-31
    points = [(d, {CNY_COL: 50_000 + 1_000 * k, USD_COL: 7_100.0 * (1 + k), USD_COL + "_USD": 1_000.0 * (1 + k)})
              for k, d in enumerate(ends)]
    conn = window_db(points, rates)
    ctx = usd_ctx(conn, today=date(2026, 4, 15))
    cny, usd = build_investment_returns(conn), build_investment_returns(conn, ctx=ctx)
    assert cny["twr_cumulative"] is not None and cny["mwr_xirr"] is not None
    assert usd["twr_cumulative"] is None and usd["mwr_xirr"] is None and usd["investment_bridge"] is None
    assert usd["twr_unavailable_reason"] == usd["mwr_unavailable_reason"] == "missing_rate"
    assert usd["missing_rate_from"] == "2025-10-31"
    assert usd["account_series"] == [] and usd["twr_quality"] == "unavailable"
    assert usd["input_fingerprint"] == cny["input_fingerprint"] and usd["twr_as_of"] == cny["twr_as_of"]
    assert usd["twr_ytd"] is not None and usd["twr_ytd_start"] == "2025-12-31"   # its rates exist
    assert cny["twr_ytd"] is not None
    risk = build_investment_risk(conn, ctx=ctx)
    assert risk["reason"] == "missing_rate" and risk["volatility_annual"] is None and risk["currency"] == "USD"


# ── C2 item 11: a USD flow without its native amount ─────────────────────────

def test_usd_flow_without_original_amount_is_missing_native():
    start, flow_day, end = date(2025, 7, 31), date(2025, 8, 15), date(2025, 8, 31)
    conn = window_db(
        [(start, {USD_COL: 73_000.0, USD_COL + "_USD": 10_000.0}),
         (end, {USD_COL: 82_800.0, USD_COL + "_USD": 11_500.0})],
        {start: 7.30, flow_day: 7.25, end: 7.20},
        flows=[("X1", flow_day, "USD", None, 7_250.0)])
    cny, usd = build_investment_returns(conn), build_investment_returns(conn, ctx=usd_ctx(conn))
    assert cny["twr_cumulative"] is not None and cny["investment_bridge"]["net_external_flow"] == 7_250.0
    assert usd["twr_cumulative"] is None and usd["mwr_xirr"] is None
    assert usd["twr_unavailable_reason"] == usd["mwr_unavailable_reason"] == "missing_native"
    assert usd["missing_rate_from"] is None
    assert build_investment_risk(conn, ctx=usd_ctx(conn))["reason"] == "missing_native"
