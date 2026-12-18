"""Net-worth history and household risk in the reporting currency (returns-in-usd.md A3, A4.2, A5).

``/performance/history`` (array: envelope in headers) and ``/risk/metrics`` serve USD for
``?currency=USD`` (WS-5c session 1). Synthetic Returns window of ``tests/api/_returns_fixture.py``
(month ends at the fixture's falling USDCNY path, today's stored rate 6.60). The CNY bodies are
covered by ``test_returns_golden.py`` and ``test_money_envelope_golden.py``.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import duckdb
import pytest

from tests.api import _money_fixture as fx
from tests.api import _money_usd_fixture as ux
from tests.api import _returns_fixture as rf
from tests.services.money._fx_helpers import seed_rate_path

PATHS = ["/performance/history", "/risk/metrics", "/dashboard/kpi"]
GAP_MONTH = date(2026, 2, 1)       # its month end 2026-02-28 loses every rate within 5 days
NATIVE_MONTH = date(2026, 3, 1)    # its broker sibling is removed


def _client(tmp_path, monkeypatch, seed=None):
    return rf.client_for(monkeypatch, rf.build_db(tmp_path, seed=seed), paths=PATHS)


@pytest.fixture
def client(tmp_path, monkeypatch):
    return _client(tmp_path, monkeypatch)


def expected_usd_point(k: int) -> float:
    """(合计总资产 − Σ foreign CNY) ÷ u(m) + Σ natives: the CNY part is fund + deposit + property."""
    rest = rf.FUND_CNY[k] + rf.CNY_DEPOSIT_CNY + rf.PROPERTY_CNY
    u = fx.path_rate(rf.month_end(rf.LABELS[k]))
    return rest / u + rf.BROKER_USD[k] + rf.RSU_USD[k] + rf.DEPOSIT_USD


# ── /performance/history ─────────────────────────────────────────────────────

def test_history_headers_carry_usd_and_the_unknown_count(client):
    resp = client.get("/performance/history", params={"currency": "USD"})
    assert resp.status_code == 200 and isinstance(resp.json(), list)
    assert resp.headers["X-Reporting-Currency"] == "USD"
    assert resp.headers["X-FX-Rate"] == "6.6" and resp.headers["X-FX-As-Of"] == "2026-11-20"
    assert resp.headers["X-History-Points-Unknown"] == "0"
    assert "X-History-Unknown-Reason" not in resp.headers
    cny = client.get("/performance/history")
    assert cny.headers["X-Reporting-Currency"] == "CNY"
    assert "X-History-Points-Unknown" not in cny.headers


def test_each_month_at_its_own_month_end_rate_native_first(client):
    usd = client.get("/performance/history", params={"currency": "USD"}).json()
    cny = client.get("/performance/history").json()
    assert [p["name"] for p in usd] == [p["name"] for p in cny]
    for k, label in enumerate(rf.LABELS):
        assert usd[k]["name"] == label.isoformat()
        assert usd[k]["value"] == pytest.approx(expected_usd_point(k), abs=0.005)
        shortcut = cny[k]["value"] / fx.path_rate(rf.month_end(label))
        assert abs(usd[k]["value"] - shortcut) > 1.0   # the workbook rate ≠ fx_daily: never CNY ÷ u


def test_filtered_history_subtracts_the_property_in_usd(client):
    usd = client.get("/performance/history",
                     params={"currency": "USD", "include_non_rebalanceable": "false"}).json()
    for k, label in enumerate(rf.LABELS):
        u = fx.path_rate(rf.month_end(label))
        assert usd[k]["value"] == pytest.approx(expected_usd_point(k) - rf.PROPERTY_CNY / u, abs=0.005)


@pytest.mark.parametrize("history_params,kpi_params", [
    ({}, {"include_non_rebalanceable": "true"}),
    ({"include_non_rebalanceable": "false"}, {}),
])
def test_current_point_equals_kpi_net_worth_in_usd(client, history_params, kpi_params):
    for currency in ("CNY", "USD"):
        history = client.get("/performance/history", params={**history_params, "currency": currency}).json()
        kpi = client.get("/dashboard/kpi", params={**kpi_params, "currency": currency}).json()
        assert history[-1]["name"] == "2026-11-20"
        assert history[-1]["value"] == pytest.approx(kpi["net_worth"], abs=0.01), currency


def seed_rate_gap(db, *, with_rates: bool = True) -> None:
    rf.seed_returns(db, with_rates=with_rates)
    db.execute("DELETE FROM fx_daily WHERE pair = 'USDCNY' AND date BETWEEN ? AND ?",
               [date(2026, 2, 22), date(2026, 2, 28)])


def seed_missing_native(db, *, with_rates: bool = True) -> None:
    rf.seed_returns(db, with_rates=with_rates)
    payload = rf.payload(rf.LABELS.index(NATIVE_MONTH))
    payload.pop(rf.BROKER + "_USD")
    db.execute("UPDATE balance_sheet_monthly SET payload = ? WHERE snapshot_date = ?",
               [json.dumps(payload, ensure_ascii=False), NATIVE_MONTH])


@pytest.mark.parametrize("seed,month,reason", [
    (seed_rate_gap, GAP_MONTH, "missing_rate"),
    (seed_missing_native, NATIVE_MONTH, "missing_native"),
])
def test_an_unknown_month_is_left_out_and_counted(tmp_path, monkeypatch, seed, month, reason):
    client = _client(tmp_path, monkeypatch, seed=seed)
    resp = client.get("/performance/history", params={"currency": "USD"})
    names = [p["name"] for p in resp.json()]
    assert month.isoformat() not in names and len(names) == len(rf.LABELS)   # 12 months + today
    assert resp.headers["X-History-Points-Unknown"] == "1"
    assert resp.headers["X-History-Unknown-Reason"] == reason
    cny = client.get("/performance/history").json()
    assert month.isoformat() in [p["name"] for p in cny]                      # CNY unaffected


def test_history_rates_are_one_query_per_pair(tmp_path):
    """C4: the USD month points read ``fx_daily`` once (preload); today's rate is the envelope's."""
    from src.services.money.reporting import CurrencyChoice, build_context
    from src.services.returns_in_r import UnknownPoints, history_points_in_r

    conn = duckdb.connect(str(rf.build_db(tmp_path)), read_only=True)
    counter = _Counting(conn)
    ctx = build_context(counter, CurrencyChoice("USD", "query"), usd_ready=True, today=fx.FROZEN_TODAY)
    ctx.today_rate()
    before = counter.fx_queries
    rows = conn.execute("SELECT snapshot_date, payload FROM balance_sheet_monthly ORDER BY 1").fetchall()
    points = history_points_in_r(rows, ctx, adjust=False, unknown=UnknownPoints(), cfg=rf.exposure_cfg())
    assert len(points) == len(rf.LABELS)
    assert counter.fx_queries - before == 1
    conn.close()


class _Counting:
    def __init__(self, conn):
        self.conn, self.fx_queries = conn, 0

    def execute(self, sql, params=None):
        self.fx_queries += "fx_daily" in sql
        return self.conn.execute(sql) if params is None else self.conn.execute(sql, params)


# ── /risk/metrics ────────────────────────────────────────────────────────────

def _record_weights(monkeypatch):
    import src.api.routes.data as data

    seen, real = [], data.calculate_portfolio_risk

    def recording(weights, *a, **k):
        if weights:
            seen.append(dict(weights))
        return real(weights, *a, **k)

    monkeypatch.setattr(data, "calculate_portfolio_risk", recording)
    return seen


def test_risk_body_carries_the_usd_envelope(client):
    body = client.get("/risk/metrics", params={"currency": "USD"}).json()
    assert body["reporting_currency"] == "USD" and body["fx_rate"] == fx.TODAY_RATE
    assert body["currency_meta"]["reason"] is None
    assert {"volatility", "sharpe", "var_95", "beta", "div_score"} <= set(body)


def test_risk_weights_equal_cny_when_every_row_is_at_todays_rate(client, monkeypatch):
    seen = _record_weights(monkeypatch)
    cny = client.get("/risk/metrics").json()
    usd = client.get("/risk/metrics", params={"currency": "USD"}).json()
    assert len(seen) == 2 and seen[0].keys() == seen[1].keys()
    for key in seen[0]:
        assert seen[1][key] == pytest.approx(seen[0][key], abs=1e-12)
    assert usd["beta"] == cny["beta"] and usd["div_score"] == cny["div_score"]


def test_risk_weights_are_native_first(tmp_path, monkeypatch):
    """VTI's CNY value is at its own row rate 6.80: the USD weight uses its native amount."""
    client = ux.client_for(monkeypatch, fx.build_db(tmp_path, seed=ux.seed_row_rate))
    seen = _record_weights(monkeypatch)
    client.get("/risk/metrics", params={"currency": "USD"})
    vti, cash_usd = 50 * 220.0, 1000.0
    cn_fund, deposit = 10000 * 1.25 / 6.60, 50000.0 / 6.60       # Property is not rebalanceable
    total = vti + cash_usd + cn_fund + deposit
    assert seen[-1]["股票"] == pytest.approx((vti + cn_fund) / total)
    assert seen[-1]["现金"] == pytest.approx((cash_usd + deposit) / total)


def test_a_current_row_without_native_is_unknown_not_zero(tmp_path, monkeypatch):
    """The USD cash row has no native amount: the current point is left out and counted, and the
    household risk has no weights in USD (null with the reason), never a figure built on 0."""
    client = ux.client_for(monkeypatch, fx.build_db(tmp_path, seed=ux.seed_missing_native))
    resp = client.get("/performance/history", params={"currency": "USD"})
    assert resp.json() == []
    assert resp.headers["X-History-Points-Unknown"] == "1"
    assert resp.headers["X-History-Unknown-Reason"] == "missing_native"
    risk = client.get("/risk/metrics", params={"currency": "USD"}).json()
    assert risk["reason"] == "missing_native" and risk["reporting_currency"] == "USD"
    assert all(risk[k] is None for k in ("volatility", "sharpe", "var_95", "beta", "div_score"))
    assert "reason" not in client.get("/risk/metrics").json()                 # CNY unaffected


# ── C2 item 8, household half: a USD-only household on a falling and a flat rate path ──

def _household_db(path_rate):
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE balance_sheet_monthly (snapshot_date DATE, payload JSON, "
                 "record_key VARCHAR, source_system VARCHAR)")
    conn.execute("CREATE TABLE holdings (snapshot_date DATE, asset_id VARCHAR, market_value DOUBLE, "
                 "is_shadow BOOLEAN, currency VARCHAR, market_value_native DOUBLE)")
    path = {}
    for k in range(13):
        label = date(2025 + (k + 9) // 12, (k + 9) % 12 + 1, 1)
        me = rf.month_end(label)
        u = path_rate(k)
        path[me] = u
        payload = {rf.USD_DEPOSIT: round(10_000 * u, 2), rf.USD_DEPOSIT_NATIVE: 10_000.0,
                   rf.TOTAL_ASSETS: round(10_000 * u, 2)}
        conn.execute("INSERT INTO balance_sheet_monthly VALUES (?, ?, ?, 'Financial_Summary_Excel')",
                     [label, json.dumps(payload, ensure_ascii=False), label.isoformat()])
    seed_rate_path(conn, path)
    return conn


@pytest.mark.parametrize("falling", [True, False])
def test_household_risk_on_a_no_flow_usd_household(monkeypatch, falling):
    from src.financial_analysis.metrics import calculate_portfolio_metrics
    from src.services.money.reporting import CurrencyChoice, build_context

    monkeypatch.setattr("src.services.money.exposure.load_exposure", lambda *a, **k: rf.exposure_cfg())
    conn = _household_db((lambda k: 7.30 - 0.05 * k + (0.04 if k % 3 == 0 else 0)) if falling
                         else (lambda k: 7.00))
    ctx = build_context(conn, CurrencyChoice("USD", "query"), usd_ready=True, today=date(2026, 11, 20))
    usd = calculate_portfolio_metrics(conn, ctx=ctx)
    cny = calculate_portfolio_metrics(conn)
    assert usd["data_points"] == cny["data_points"] == 13
    assert usd["volatility_annual"] == 0.0 and usd["max_drawdown"] == 0.0 and usd["total_return"] == 0.0
    if falling:
        assert cny["volatility_annual"] > 0 and cny["max_drawdown"] > 0
    else:
        assert cny["volatility_annual"] == usd["volatility_annual"]
        assert cny["max_drawdown"] == usd["max_drawdown"]
    conn.close()


# ── C4 item 1: preload_rates equals fx.rate day by day ───────────────────────

def test_preload_rates_equals_fx_rate_every_day():
    from src.services.money import fx as fx_rates
    from src.services.money.reporting import CurrencyChoice, build_context

    conn = duckdb.connect(":memory:")
    start = date(2026, 1, 1)
    path = {}
    for k in range(60):
        day = start + timedelta(days=k)
        if day.weekday() < 5 and not date(2026, 1, 20) <= day <= date(2026, 1, 26):   # weekends, a 7-day gap
            path[day] = round(7.10 - 0.002 * k, 6)
    seed_rate_path(conn, path)
    conn.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 6.95, 'live:yfinance')", [date(2026, 2, 28)])
    counter = _Counting(conn)
    ctx = build_context(counter, CurrencyChoice("USD", "query"), usd_ready=True, today=date(2026, 3, 5))
    ctx._memo[("dated", "USDCNY", date(2026, 1, 2))] = "kept"        # an existing memo entry is kept
    before = counter.fx_queries
    end = start + timedelta(days=61)
    assert ctx.preload_rates("USDCNY", start, end) == 1
    assert ctx.preload_rates("USDCNY", date(2026, 1, 10), date(2026, 2, 10)) == 0   # inside: no query
    assert counter.fx_queries - before == 1
    day, unknown = start, 0
    while day <= end:
        if day != date(2026, 1, 2):
            assert ctx.rate("USDCNY", day) == fx_rates.rate(conn, "USDCNY", day), day
            unknown += ctx.rate("USDCNY", day) is None
        day += timedelta(days=1)
    assert counter.fx_queries - before == 1                            # every lookup came from the memo
    assert ctx.rate("USDCNY", date(2026, 1, 2)) == "kept"
    assert unknown >= 1                                                  # the gap's last day is unknown
    assert ctx.rate("USDCNY", date(2026, 3, 1)).source == "live:yfinance"
    conn.close()
