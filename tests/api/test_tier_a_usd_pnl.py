"""P&L in the reporting currency R: the four rows WS-5b session 2 flipped.

``/performance/summary``, ``/performance/gains``, ``/performance/by-class`` and ``/wealthos/assets``
serve USD for ``?currency=USD`` (money-conversion-layer.md §A9 items 2-5; brief WS-5b-2).
Synthetic persona portfolio (``tests/api/_money_fixture.py``), today's stored rate 6.60. The CNY
bodies are covered by ``test_money_envelope_golden.py``; the per-record rules by
``tests/services/pnl/test_asset_in_r.py``.
"""
from __future__ import annotations

import pytest

from tests.api import _money_fixture as fx
from tests.api import _money_usd_fixture as ux

R = fx.TODAY_RATE
P_AND_L = ("/performance/summary", "/performance/gains", "/performance/by-class", "/wealthos/assets")


def _client(tmp_path, monkeypatch, seed=None):
    return ux.client_for(monkeypatch, fx.build_db(tmp_path, seed=seed))


@pytest.fixture
def client(tmp_path, monkeypatch):
    return _client(tmp_path, monkeypatch)


def _both(client, path, params=None):
    params = params or {}
    cny = client.get(path, params=params)
    usd = client.get(path, params={**params, "currency": "USD"})
    assert cny.status_code == 200 and usd.status_code == 200, (path, usd.text[:300])
    return cny.json(), usd.json()


def _times_r(usd, cny, keys, label="", abs_=0.01):
    """Every price-based money field: USD × 6.60 = CNY to the cent (all USD rows at 6.60)."""
    for key in keys:
        if cny[key] is None:
            assert usd[key] is None, (label, key)
        else:
            assert usd[key] * R == pytest.approx(cny[key], abs=abs_), (label, key)


def _equal(usd, cny, keys, label=""):
    for key in keys:
        assert usd[key] == pytest.approx(cny[key], abs=0.011) if cny[key] is not None \
            else usd[key] is None, (label, key)


# ── Envelope, renames, currency effect ──────────────────────────────────────

@pytest.mark.parametrize("path", P_AND_L)
def test_served_in_usd_with_the_envelope(client, path):
    resp = client.get(path, params={"currency": "USD"})
    assert resp.status_code == 200 and resp.headers["X-Reporting-Currency"] == "USD"
    body = resp.json()
    assert body["reporting_currency"] == "USD" and body["fx_rate"] == R
    assert body["currency_meta"]["reason"] is None


def test_old_names_are_gone_in_both_views(client):
    for currency in ("CNY", "USD"):
        q = {"currency": currency}
        summary = client.get("/performance/summary", params=q).json()
        assert "fx_effect_cny" not in summary
        gains = client.get("/performance/gains", params=q).json()["assets"]
        assert gains and all("invested" in a and "invested_cny" not in a for a in gains)
        by_class = client.get("/performance/by-class", params=q).json()
        for row in by_class["top_classes"] + by_class["sub_classes"]:
            assert "invested" in row and "invested_cny" not in row


def test_currency_effect_is_computed_in_r(client):
    """fx-effect.md A10.9: the USD view computes its own currency effect (never CNY ÷ rate).

    The fixture configures ``us_brokers`` only: for a USD reader its assets are a measured 0
    (exposure currency = R), the CNY positions belong to no configured group, so the summary
    is ``null`` (``not_configured``). The CNY view keeps its Phase 1 figures.
    """
    cny, usd = _both(client, "/performance/summary")
    assert cny["fx_effect"] is not None and cny["fx_effect_reason"] is None
    assert usd["fx_effect"] is None and usd["total_including_fx"] is None
    assert usd["fx_effect_reason"] == "not_configured"
    gains = {a["asset_id"]: a for a in _both(client, "/performance/gains")[1]["assets"]}
    for aid in ("US_STK_VTI", "CASH_USD"):
        assert gains[aid]["fx_effect"] == 0.0 and gains[aid]["fx_effect_reason"] is None, aid
        assert gains[aid]["total_including_fx"] == pytest.approx(gains[aid]["period_pl"]), aid
    assert gains["CN_FUND_1"]["fx_effect"] is None
    assert gains["CN_FUND_1"]["fx_effect_reason"] == "not_configured"


def test_wealthos_summary_in_usd_with_the_renamed_field(client):
    """Flipped in WS-5c session 2 (its account returns: ``tests/api/test_tier_b_usd_returns.py``)."""
    resp = client.get("/wealthos/summary", params={"currency": "USD"})
    body = resp.json()
    assert resp.headers["X-Reporting-Currency"] == "USD"
    assert body["currency_meta"]["reason"] is None
    assert "remaining_cost_basis" in body and "remaining_cost_basis_cny" not in body
    summary = client.get("/performance/summary", params={"currency": "USD"}).json()
    assert body["remaining_cost_basis"] == pytest.approx(summary["total_cost_basis"], abs=0.01)
    assert body["total_lifetime_gain"] == pytest.approx(summary["total_lifetime_pl"], abs=0.01)


# ── Per-asset identity and ratios (every USD row at 6.60) ───────────────────

MONEY_GAINS = ("market_value", "cost_basis", "unrealized_pl", "realized_pl", "period_pl", "invested")
RATIOS_GAINS = ("return_pct", "unrealized_pct", "lifetime_return_pct")
MONEY_CLASS = ("market_value", "cost_basis", "unrealized_pl", "realized_pl", "lifetime_pl",
               "invested", "costed_market_value", "uncosted_market_value")
RATIOS_CLASS = ("return_pct", "unrealized_pct", "lifetime_return_pct", "weight_pct")


@pytest.mark.parametrize("period", ["all_time", "12m"])
def test_summary_totals_times_rate_equal_cny(client, period):
    cny, usd = _both(client, "/performance/summary", {"period": period})
    _times_r(usd, cny, ("net_worth", "total_cost_basis", "total_unrealized_pl", "total_realized_pl",
                        "total_lifetime_pl"), period)
    assert usd["unrealized_pl_pct"] == cny["unrealized_pl_pct"]
    assert usd["asset_count"] == cny["asset_count"]
    assert usd["total_realized_pl"] != 0  # the period has sells: realized is in R, not dropped


@pytest.mark.parametrize("period", ["all_time", "12m"])
def test_gains_rows_identity_and_ratios(client, period):
    cny, usd = _both(client, "/performance/gains", {"period": period})
    by_id = {a["asset_id"]: a for a in cny["assets"]}
    assert {a["asset_id"] for a in usd["assets"]} == set(by_id)
    for row in usd["assets"]:
        base = by_id[row["asset_id"]]
        _times_r(row, base, MONEY_GAINS, row["asset_id"])
        _equal(row, base, RATIOS_GAINS, row["asset_id"])
        assert row["xirr_pct"] == base["xirr_pct"]   # native flows: identical, not converted
        for native in ("unrealized_pl_native", "realized_pl_native", "pnl_currency", "currency"):
            assert row[native] == base[native]
    _times_r(usd, cny, ("total_unrealized_pl", "total_realized_pl", "total_lifetime_pl",
                        "total_cost_basis", "total_market_value"))
    assert usd["unrealized_pl_pct"] == cny["unrealized_pl_pct"]


def test_gains_usd_stock_is_its_native_figure(client):
    vti = {a["asset_id"]: a for a in _both(client, "/performance/gains")[1]["assets"]}["US_STK_VTI"]
    assert (vti["market_value"], vti["cost_basis"], vti["unrealized_pl"]) == (11000.0, 10000.0, 1000.0)
    assert vti["invested"] == pytest.approx(10000.0)


@pytest.mark.parametrize("params", [{}, {"include_non_rebalanceable": "false"}, {"period": "12m"}])
def test_by_class_rows_identity_and_ratios(client, params):
    cny, usd = _both(client, "/performance/by-class", params)
    for key in ("top_classes", "sub_classes"):
        name = "class_name" if key == "top_classes" else "sub_class"
        base = {r[name]: r for r in cny[key]}
        assert [r[name] for r in usd[key]] == [r[name] for r in cny[key]]
        for row in usd[key]:
            _times_r(row, base[row[name]], MONEY_CLASS, row[name])
            _equal(row, base[row[name]], RATIOS_CLASS, row[name])
    _times_r(usd, cny, ("total_market_value", "total_cost_basis"))


def test_wealthos_assets_identity_and_ratios(client):
    for params in ({}, {"include_non_rebalanceable": "true"}):
        cny, usd = _both(client, "/wealthos/assets", params)
        for key in ("assets", "non_rebalanceable_assets"):
            base = {r["code"]: r for r in cny[key]}
            assert [r["code"] for r in usd[key]] == [r["code"] for r in cny[key]]
            for row in usd[key]:
                # cur is rounded to 2 dp in R: × 6.60 is within 0.005 × 6.60 of the CNY figure
                _times_r(row, base[row["code"]], ("invested", "cur", "pl"), row["code"], abs_=0.034)
                assert row["ret"] == base[row["code"]]["ret"]
                assert row["pl_native"] == base[row["code"]]["pl_native"]   # native, never converted
    closed = {r["code"]: r for r in _both(client, "/wealthos/assets")[1]["assets"]}["US_STK_SOLD"]
    assert (closed["invested"], closed["pl"]) == (1000.0, 200.0)


# ── Native first, unknown, manual overrides ─────────────────────────────────

def test_totals_are_sums_of_per_asset_r_figures(tmp_path, monkeypatch):
    """VTI's row carries 6.80: the USD net worth is natives + CNY ÷ 6.60, not the CNY total ÷ 6.60."""
    db_path = fx.build_db(tmp_path, seed=ux.seed_row_rate)
    client = ux.client_for(monkeypatch, db_path)
    cny, usd = _both(client, "/performance/summary")
    expected = sum(nat if cur == "USD" else mv / R for cur, mv, nat in ux.current_rows(db_path))
    assert usd["net_worth"] == pytest.approx(expected, abs=0.005)
    assert usd["net_worth"] != pytest.approx(cny["net_worth"] / R, abs=1.0)
    gains = {a["asset_id"]: a for a in _both(client, "/performance/gains")[1]["assets"]}
    assert gains["US_STK_VTI"]["market_value"] == pytest.approx(11000.0)
    assert gains["US_STK_VTI"]["unrealized_pl"] == pytest.approx(1000.0)   # price based


def test_missing_native_is_null_with_reason(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, seed=ux.seed_missing_native)
    cny, usd = _both(client, "/performance/summary")
    assert cny["net_worth"] > 0 and "net_worth_reason" not in cny
    assert usd["net_worth"] is None and usd["net_worth_reason"] == "missing_native"
    cash = {a["asset_id"]: a for a in _both(client, "/performance/gains")[1]["assets"]}["CASH_USD"]
    assert cash["market_value"] is None and cash["market_value_reason"] == "missing_native"
    wealthos = {r["code"]: r for r in _both(client, "/wealthos/assets")[1]["assets"]}["CASH_USD"]
    assert wealthos["cur"] is None and wealthos["cur_reason"] == "missing_native"
    by_class = _both(client, "/performance/by-class")[1]
    assert by_class["total_market_value"] is None
    assert by_class["total_market_value_reason"] == "missing_native"


def _bond(client, currency):
    rows = client.get("/wealthos/assets", params={"currency": currency}).json()["assets"]
    return {r["code"]: r for r in rows}["Bond_Bank"]


def test_manual_override_converts_at_its_entry_date(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, seed=ux.seed_manual())
    cny, usd = _bond(client, "CNY"), _bond(client, "USD")
    assert cny["has_manual_data"] and cny["invested"] == 70000.0
    assert usd["invested"] == pytest.approx(10000.0)                # 70,000 ÷ 7.00 on the entry date
    assert usd["cur"] == pytest.approx(77000.0 / R, abs=0.005)       # today's value at today's rate
    assert usd["pl"] == pytest.approx(77000.0 / R - 10000.0 + 14000.0 / 7.0, abs=0.001)
    cny_s, usd_s = _both(client, "/performance/summary")
    assert usd_s["total_realized_pl"] == pytest.approx((cny_s["total_realized_pl"] - 14000.0) / R + 2000.0)


def test_manual_override_without_a_rate_is_missing_rate(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, seed=ux.seed_manual(entry=fx.RATE_START.replace(year=2024)))
    usd = _bond(client, "USD")
    assert usd["invested"] is None and usd["invested_reason"] == "missing_rate"
    assert usd["pl"] is None and usd["pl_reason"] == "missing_rate"
    assert usd["cur"] == pytest.approx(77000.0 / R, abs=0.005)
    summary = _both(client, "/performance/summary")[1]
    assert summary["total_cost_basis"] is None
    assert summary["total_cost_basis_reason"] == "missing_rate"
