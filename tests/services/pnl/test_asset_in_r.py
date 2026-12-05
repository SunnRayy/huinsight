"""P&L records in the reporting currency R (money-conversion-layer.md §A9 items 2-5; brief WS-5b-2).

``src/services/pnl/in_r.py`` on hand-built ``AssetPnL`` records and a stored USDCNY row of 6.60:
the CNY view is the identity (same objects), the USD view is native first, owner-entered figures
convert at their entry date, and totals are sums of per-asset R figures. Synthetic numbers only.
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from src.services.pnl.aggregate import summary_totals
from src.services.pnl.in_r import PnlInR, summary_totals_in_r
from src.services.pnl.models import AssetPnL, Treatment
from tests.services.money._fx_helpers import seed_today_rate

TODAY = date(2026, 11, 20)
R = 6.60
ENTRY = date(2025, 6, 2)      # a manual override's entry date: synthetic rate 7.00
NO_RATE_ENTRY = date(2024, 1, 10)


@pytest.fixture
def db():
    conn = duckdb.connect(":memory:")
    seed_today_rate(conn, R, day=TODAY, source="live:yfinance")
    seed_today_rate(conn, 7.00, day=ENTRY)
    yield conn
    conn.close()


def _usd(db):
    ctx = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)
    assert ctx.currency == "USD"
    return PnlInR(ctx)


def _asset(aid, **kw) -> AssetPnL:
    base = dict(asset_id=aid, name=aid, top_class="Equity", sub_class="US Equity", source_system="T",
                currency="USD", market_value_cny=0.0, treatment=Treatment.traded, cost_basis_cny=None,
                unrealized_cny=None, realized_cny=0.0, lifetime_cny=None, return_pct=None,
                unrealized_current_lots_pct=None, first_acquired=None, has_manual_data=False)
    base.update(kw)
    return AssetPnL(**base)


def _portfolio():
    """USD stock, USD cash, CNY fund, closed USD (realized only), balance-only bond; all at 6.60."""
    stock = _asset("US_STK_VTI", market_value_cny=11000 * R, market_value_native=11000.0, quantity=50,
                   cost_price_unit=200.0, market_price_unit=220.0, cost_basis_cny=10000 * R,
                   unrealized_cny=1000 * R, unrealized_native=1000.0, realized_cny=150 * R,
                   realized_native=150.0, realized_currency="USD", lifetime_cny=1150 * R)
    cash = _asset("CASH_USD", top_class="Cash", sub_class="Cash Checking", treatment=Treatment.cash,
                  market_value_cny=1000 * R, market_value_native=1000.0, quantity=1000,
                  cost_price_unit=1.0, market_price_unit=1.0, cost_basis_cny=1000 * R,
                  unrealized_cny=0.0, unrealized_native=0.0, lifetime_cny=0.0)
    fund = _asset("CN_FUND_1", currency="CNY", sub_class="CN Equity", market_value_cny=12500.0,
                  market_value_native=12500.0, quantity=10000, cost_price_unit=1.0,
                  market_price_unit=1.25, cost_basis_cny=10000.0, unrealized_cny=2500.0,
                  unrealized_native=2500.0, realized_cny=400.0, realized_native=400.0,
                  lifetime_cny=2900.0)
    closed = _asset("US_STK_SOLD", is_current=False, realized_cny=200 * R, realized_native=200.0,
                    realized_currency="USD", lifetime_cny=200 * R)
    bond = _asset("Bond_FS", currency="CNY", top_class="Fixed Income", sub_class="CN Bonds",
                  treatment=Treatment.balance_only, market_value_cny=33000.0, quantity=1)
    return [stock, cash, fund, closed, bond]


FIELDS = ("market_value", "cost_basis", "unrealized", "realized", "lifetime")


def test_cny_view_is_the_identity(db):
    conv = PnlInR(cny_context(db, today=TODAY))
    for a in _portfolio():
        r = conv.asset(a)
        assert r.market_value.value is a.market_value_cny
        assert r.cost_basis.value is a.cost_basis_cny and r.unrealized.value is a.unrealized_cny
        assert r.realized.value is a.realized_cny and r.lifetime.value is a.lifetime_cny
        cny = 123.45
        assert conv.price(a, cny, 1.0).value is cny and conv.realized(a, cny).value is cny


def test_cny_totals_are_summary_totals_unchanged(db):
    assets = _portfolio()
    conv = PnlInR(cny_context(db, today=TODAY))
    kwargs = dict(excluded_ids=frozenset(), apply_name_filter=False)
    assert summary_totals_in_r(assets, conv, **kwargs) == summary_totals(assets, **kwargs)


def test_per_asset_identity_usd_times_rate_is_cny(db):
    conv = _usd(db)
    for a in _portfolio():
        r = conv.asset(a)
        for name in FIELDS:
            usd, cny = getattr(r, name), getattr(a, f"{name}_cny" if name != "cost_basis" else "cost_basis_cny")
            assert usd.reason is None, (a.asset_id, name)
            if cny is None:     # the balance-only nulls stay null
                assert usd.value is None, (a.asset_id, name)
            else:
                assert round(usd.value * R, 2) == round(cny, 2), (a.asset_id, name)


def test_usd_asset_is_native_first(db):
    conv = _usd(db)
    stock = _portfolio()[0]
    stock.market_value_cny = 11000 * 6.80   # its row valued at another rate: native wins
    r = conv.asset(stock)
    assert r.market_value.value == 11000.0 and r.cost_basis.value == 10000.0
    assert r.unrealized.value == 1000.0 and r.realized.value == 150.0


def test_missing_native_is_unknown_never_zero(db):
    conv = _usd(db)
    stock = _portfolio()[0]
    stock.market_value_native = None
    r = conv.asset(stock)
    assert r.market_value.value is None and r.market_value.reason == "missing_native"
    totals = summary_totals_in_r([stock], conv, excluded_ids=frozenset(), apply_name_filter=False)
    assert totals["net_worth"] is None and totals["reasons"]["net_worth_reason"] == "missing_native"


def test_adr030_worked_example(db):
    """$10,000 bought at 7.30, price unchanged, rate 6.60: USD cost 10,000, value 10,000, unrealized 0."""
    conv = _usd(db)
    a = _asset("US_STK_X", market_value_cny=10000 * R, market_value_native=10000.0, quantity=100,
               cost_price_unit=100.0, market_price_unit=100.0, cost_basis_cny=10000 * R,
               unrealized_cny=0.0, unrealized_native=0.0, lifetime_cny=0.0)
    r = conv.asset(a)
    assert (r.cost_basis.value, r.market_value.value, r.unrealized.value) == (10000.0, 10000.0, 0.0)


def _manual(entry):
    return _asset("Bond_Bank", currency="CNY", top_class="Fixed Income", sub_class="CN Bonds",
                  treatment=Treatment.manual, has_manual_data=True, market_value_cny=77000.0,
                  quantity=1, cost_basis_cny=70000.0, unrealized_cny=7000.0, realized_cny=14000.0,
                  realized_native=14000.0, lifetime_cny=21000.0, manual_applied=("cost", "realized"),
                  manual_entry_date=entry)


def test_manual_override_converts_at_its_entry_date(db):
    r = _usd(db).asset(_manual(ENTRY))
    assert r.cost_basis.value == pytest.approx(10000.0)          # 70,000 ÷ 7.00, not ÷ 6.60
    assert r.realized.value == pytest.approx(2000.0)             # 14,000 ÷ 7.00
    assert r.market_value.value == pytest.approx(77000.0 / R)
    assert r.unrealized.value == pytest.approx(77000.0 / R - 10000.0)
    assert r.lifetime.value == pytest.approx(77000.0 / R - 10000.0 + 2000.0)


def test_manual_override_without_a_rate_is_missing_rate(db):
    r = _usd(db).asset(_manual(NO_RATE_ENTRY))
    for part in (r.cost_basis, r.realized, r.unrealized, r.lifetime):
        assert part.value is None and part.reason == "missing_rate"
    assert r.market_value.reason is None  # today's value is still known


def test_totals_are_sums_of_per_asset_r_figures(db):
    conv = _usd(db)
    assets = _portfolio()
    assets[0].market_value_cny = 11000 * 6.80   # VTI's row rate differs from today's
    totals = summary_totals_in_r(assets, conv, excluded_ids=frozenset(), apply_name_filter=False)
    cny = summary_totals(assets, excluded_ids=frozenset(), apply_name_filter=False)
    expected = 11000.0 + 1000.0 + 12500.0 / R + 33000.0 / R
    assert totals["net_worth"] == pytest.approx(expected)
    assert totals["net_worth"] != pytest.approx(cny["net_worth"] / R)   # not the CNY total ÷ r
    assert totals["asset_count"] == cny["asset_count"] == 4
    assert totals["total_realized"] == pytest.approx(150.0 + 400.0 / R + 200.0)
    assert totals["return_pct"] == pytest.approx(cny["return_pct"])     # price-based ratio
    assert totals["reasons"] == {}
