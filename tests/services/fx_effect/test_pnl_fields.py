"""Currency effect on the existing P&L endpoints, and price-based unrealized (fx-effect.md A6;
Section C 5 summary period, C 8).

Persona numbers only, in-memory DB, no network. The portfolio extends the ADR-030 worked
example: $11,000 in at 7.30, $10,000 of it in VTI (price unchanged), $1,000 left as cash; the
rate is now 6.60. Plus a CNY fund, a QDII fund (not included) and a USD position whose source
belongs to no group (not configured).
"""
from __future__ import annotations

import asyncio
from datetime import date

import pytest

from src.api.routes import performance as perf
from src.services.fx_effect.pnl_fields import AssetEffects, class_fields
from src.services.pnl.wealthos import build_wealthos_assets
from tests.services.fx_effect._helpers import TODAY, flow, make_cfg, rate, trade, twr_source

BUY_DAY = date(2025, 3, 3)
FIELDS = ("fx_effect", "fx_effect_reason", "total_including_fx")

# asset_id: (source, currency, registry class, qty, cost unit, price unit, valuation rate)
POSITIONS = {
    "US_STK_VTI": ("Schwab_CSV", "USD", "US Equity", 50, 200.0, 200.0, 6.6),
    "CASH_USD": ("Schwab_CSV", "USD", "Cash", 1000, 1.0, 1.0, 6.6),
    "CN_FUND_1": ("CN_Fund_Excel", "CNY", "CN Equity", 1000, 1.0, 1.2, 1.0),
    "CN_FUND_QDII": ("CN_Fund_Excel", "CNY", "US Equity", 500, 1.0, 1.2, 1.0),
    "US_STK_ELSE": ("Broker_Other", "USD", "Alternatives", 10, 10.0, 10.0, 6.6),
}


def _seed(db, vti_valuation_rate=6.6):
    db.execute("INSERT INTO taxonomy_classes (id, name, parent_id) VALUES (1, 'Equity', NULL), "
               "(2, 'US Equity', 1), (3, 'CN Equity', 1), (4, 'Cash', NULL), (5, 'Alternatives', NULL)")
    rate(db, BUY_DAY, 7.30)
    rate(db, TODAY, 6.60, source="live:yfinance")
    twr_source(db)
    flow(db, BUY_DAY, 11_000.0, 7.30)
    trade(db, BUY_DAY, "US_STK_VTI", "buy", 50, 200.0, -10_000.0)
    trade(db, BUY_DAY, "CN_FUND_1", "buy", 1000, 1.0, -1000.0, source="CN_Fund_Excel", currency="CNY")
    trade(db, BUY_DAY, "CN_FUND_QDII", "buy", 500, 1.0, -500.0, source="CN_Fund_Excel", currency="CNY")
    trade(db, BUY_DAY, "US_STK_ELSE", "buy", 10, 10.0, -100.0, source="Broker_Other")
    for aid, (source, currency, cls, qty, cost, price, fx_rate) in POSITIONS.items():
        if aid == "US_STK_VTI":
            fx_rate = vti_valuation_rate
        native = qty * price
        db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
                   [aid, aid, cls])
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
            "market_price_unit, market_value, currency, account, source_system, is_shadow, "
            "market_value_native, fx_rate, fx_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'T', ?, FALSE, ?, ?, ?)",
            [TODAY, aid, aid, qty, cost, price, round(native * fx_rate, 2), currency, source, native,
             fx_rate, TODAY])


@pytest.fixture
def portfolio(db, monkeypatch):
    monkeypatch.setattr("src.services.money.exposure.load_exposure",
                        lambda *a, **k: make_cfg("us_brokers"))
    _seed(db)
    return db


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _summary(db, period="all"):
    return _run(perf.get_performance_summary(period=period, exclude_non_balanceable=False,
                                             include_non_rebalanceable=True, db=db))


def _gains(db, period="all"):
    out = _run(perf.get_gains_analysis(period=period, exclude_non_balanceable=False,
                                       include_non_rebalanceable=True, db=db))
    return out, {r["asset_id"]: r for r in out["assets"]}


def _by_class(db, period="all"):
    return _run(perf.get_performance_by_class(period=period, exclude_non_balanceable=False,
                                              include_non_rebalanceable=True, db=db))


def _named(rows, key):
    """Class rows by English name (the display name may carry a Chinese suffix)."""
    return {r[key].split(" (")[0]: r for r in rows}


def _pick(row):
    return tuple(row[k] for k in FIELDS)


# ── summary (A6 row 1; C 5) ──────────────────────────────────────────────────

def test_summary_fx_effect_is_the_all_time_total(portfolio):
    out = _summary(portfolio)
    # lifetime = CN_FUND_1 200 + QDII 100 (VTI price unchanged, cash 0, ELSE flat)
    assert out["total_lifetime_pl"] == pytest.approx(300.0)
    assert _pick(out) == (-7700.0, None, -7400.0)          # 11,000 × (6.60 − 7.30)
    assert "fx_effect_cny" not in out                       # removed (field-renames-cny.md A3 row 6)


@pytest.mark.parametrize("period", ["12m", "36m", "1m"])
def test_summary_other_period_is_period_not_supported(portfolio, period):
    out = _summary(portfolio, period)
    assert _pick(out) == (None, "period_not_supported", None)


def test_summary_incomplete_total_is_unknown_not_a_partial_sum(portfolio, monkeypatch):
    # The rsu group has holdings and no native amount: its effect is unknown.
    monkeypatch.setattr("src.services.money.exposure.load_exposure",
                        lambda *a, **k: make_cfg("us_brokers", "rsu"))
    portfolio.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, currency, account, "
        "source_system, is_shadow) VALUES (?, 'RSU_X', 10, 660, 'USD', 'T', 'RSU_Excel', FALSE)", [TODAY])
    fx, reason, total = _pick(_summary(portfolio))
    assert fx is None and total is None and reason == "missing_native"


# ── per asset: gains and WealthOS (A6 row 2) ─────────────────────────────────

EXPECTED_ASSETS = {
    "US_STK_VTI": (-7000.0, None, -7000.0),      # 10,000 × (6.60 − 7.30), price effect 0
    "CASH_USD": (-700.0, None, -700.0),          # the remainder: 1,000 × (6.60 − 7.30)
    "CN_FUND_1": (0.0, None, 200.0),             # a CNY asset: a measured zero
    "CN_FUND_QDII": (None, "not_included", None),
    "US_STK_ELSE": (None, "not_configured", None),
}


def test_gains_rows_carry_the_asset_effect(portfolio):
    _, rows = _gains(portfolio)
    assert {aid: _pick(row) for aid, row in rows.items()} == EXPECTED_ASSETS


def test_gains_other_period_is_period_not_supported(portfolio):
    _, rows = _gains(portfolio, "12m")
    assert {_pick(r) for r in rows.values()} == {(None, "period_not_supported", None)}


def test_wealthos_rows_carry_the_asset_effect(portfolio):
    out = build_wealthos_assets(portfolio, include_non_rebalanceable=True)
    rows = {r["code"]: r for r in out["assets"] + out["non_rebalanceable_assets"]}
    assert {aid: _pick(row) for aid, row in rows.items()} == EXPECTED_ASSETS
    assert rows["CN_FUND_1"]["pl"] == pytest.approx(200.0)


# ── by class (A6 row 3) ──────────────────────────────────────────────────────

def test_by_class_sums_members_and_skips_not_included(portfolio):
    out = _by_class(portfolio)
    top = _named(out["top_classes"], "class_name")
    sub = _named(out["sub_classes"], "sub_class")
    # Equity = VTI −7,000 + CN_FUND_1 0; the QDII fund is left out, not a null.
    assert _pick(top["Equity"]) == (-7000.0, None, round(top["Equity"]["lifetime_pl"] - 7000.0, 2))
    assert _pick(sub["US Equity"])[:2] == (-7000.0, None)
    assert _pick(sub["CN Equity"]) == (0.0, None, 200.0)
    assert _pick(top["Cash"]) == (-700.0, None, -700.0)
    assert _pick(top["Alternatives"]) == (None, "not_configured", None)


def test_by_class_other_period_is_period_not_supported(portfolio):
    out = _by_class(portfolio, "12m")
    assert {_pick(r) for r in out["top_classes"]} == {(None, "period_not_supported", None)}


def test_class_fields_rules():
    assert _pick(class_fields([(1.5, None), (None, "not_included"), (2.0, None)], 10.0)) == (3.5, None, 13.5)
    assert _pick(class_fields([(1.5, None), (None, "missing_rate")], 10.0)) == (None, "missing_rate", None)
    assert _pick(class_fields([(None, "not_included")], 10.0)) == (None, "not_included", None)
    assert _pick(class_fields([(0.0, None)], None)) == (0.0, None, None)


def test_asset_lookup_order():
    effects = AssetEffects({"A": (5.0, None), "B": (None, "missing_native")}, frozenset({"Q"}))
    assert effects.effect("A", "USD") == (5.0, None)
    assert effects.effect("B", "USD") == (None, "missing_native")
    assert effects.effect("Q", "CNY") == (None, "not_included")
    assert effects.effect("C", "CNY") == (0.0, None)
    assert effects.effect("D", "USD") == (None, "not_configured")
    assert AssetEffects({}, unavailable="period_not_supported").effect("A", "CNY") == \
        (None, "period_not_supported")


def test_unavailable_inputs_are_unknown_not_zero(db, monkeypatch):
    """A DB the engine cannot read (no holdings table) gives null with a reason, never 0."""
    from src.services.fx_effect.pnl_fields import asset_effects, summary_fields
    monkeypatch.setattr("src.services.fx_effect.engine.compute_fx_effect",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no inputs")))
    assert _pick(summary_fields(db, lifetime=1.0, all_time=True)) == (None, "not_configured", None)
    assert asset_effects(db).effect("CN_FUND_1", "CNY") == (None, "not_configured")


# ── price-based unrealized everywhere (A6 last paragraph; C 8) ──────────────

def test_unrealized_is_price_based_and_equal_across_surfaces(db, monkeypatch):
    """VTI stored at a 6.70 valuation rate while today's rate is 6.60.

    Value-based unrealized booked that gap (10,000 × 0.10 = 1,000) as profit; price-based
    does not. Summary, gains, by-class and WealthOS now state one number. Net worth, cost and
    realized are untouched: only unrealized and what is defined from it (lifetime, its %) move.
    """
    monkeypatch.setattr("src.services.money.exposure.load_exposure",
                        lambda *a, **k: make_cfg("us_brokers"))
    _seed(db, vti_valuation_rate=6.7)
    summary = _summary(db)
    gains, _ = _gains(db)
    by_class = _by_class(db)
    wealthos = build_wealthos_assets(db, include_non_rebalanceable=True)

    assert summary["net_worth"] == pytest.approx(67000 + 6600 + 1200 + 600 + 660)  # stored values
    assert summary["total_cost_basis"] == pytest.approx(66000 + 6600 + 1000 + 500 + 660)
    assert summary["total_realized_pl"] == 0.0
    value_based = summary["net_worth"] - summary["total_cost_basis"]
    assert value_based == pytest.approx(1300.0)
    assert summary["total_unrealized_pl"] == pytest.approx(300.0)
    assert summary["total_lifetime_pl"] == pytest.approx(300.0)
    assert summary["unrealized_pl_pct"] == round(300.0 / summary["total_cost_basis"] * 100, 2)

    assert gains["total_unrealized_pl"] == pytest.approx(summary["total_unrealized_pl"])
    assert sum(c["unrealized_pl"] for c in by_class["top_classes"]) == pytest.approx(300.0)
    active = [r for r in wealthos["assets"] + wealthos["non_rebalanceable_assets"] if r["pl"] is not None]
    assert sum(r["pl"] for r in active) == pytest.approx(300.0)
