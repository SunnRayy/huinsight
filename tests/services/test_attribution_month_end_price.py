"""Every month end takes its own price (BACKLOG B50, attribution_close.price_at_boundary;
docs/archive/2026-12-14-month-end-prices.md).

Temp in-memory DBs, synthetic persona numbers, no network.
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import attribution as attr
from src.services.attribution import _boundary_by_asset, compute_month_raw
from src.services.attribution_in_r import compute_month_raw_in_r
from tests.services.fx_effect._helpers import close, make_cfg, rate, trade

MAY_END, JUN_END, JUL_END = date(2026, 5, 31), date(2026, 6, 30), date(2026, 7, 31)
JUNE, JULY = date(2026, 6, 1), date(2026, 7, 1)
TODAY = date(2026, 8, 12)
NO_EXPOSURE = make_cfg("us_brokers")
COAUTH = frozenset({"Schwab_CSV", "Broker_IBKR"})


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.run_migrations()
    for day, value in (("2026-05-29", 7.0), ("2026-06-30", 7.2), ("2026-07-31", 7.1), ("2026-08-11", 7.3)):
        rate(conn, day, value)
    with patch.object(attr, "_coauthority_sources", return_value=COAUTH):
        yield conn
    conn.close()


def _hold(db, snap, asset, source, qty, price, rate_value=1.0, currency="USD", asset_class="US Equity"):
    native = qty * price
    db.execute("INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
               "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, 'T', ?, FALSE, ?, ?)",
               [snap, asset, asset, qty, price, round(native * rate_value, 2), currency, source, native, rate_value])
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?) "
               "ON CONFLICT DO NOTHING", [asset, asset, asset_class])


def _at(db, day, asset, **kw):
    return _boundary_by_asset(db, day, today=kw.pop("today", TODAY), **kw)[asset]


def _month(db, month, asset, usd=False):
    f = compute_month_raw_in_r if usd else compute_month_raw
    return next(r for r in f(db, month, today=TODAY, exposure=NO_EXPOSURE) if r["asset_id"] == asset)


def test_a_price_carried_forward_is_replaced(db):
    """No trade since the 06-05 snapshot: June's end used to keep that day's price and rate."""
    _hold(db, "2026-06-05", "US_STK_SYN", "Schwab_CSV", 10, 100.0, 7.05)
    close(db, "SYN", "2026-06-29", 119.0)
    close(db, "SYN", "2026-06-30", 120.0)
    got = _at(db, JUN_END, "US_STK_SYN")
    assert got["market_value"] == pytest.approx(10 * 120.0 * 7.2) and got["native"] == pytest.approx(1200.0)
    assert (got["fx_rate"], got["market_price_unit"]) == (7.2, 120.0)
    assert (got["price_date"], got["price_kept"]) == (JUN_END, None)
    assert got["snapshot_date"] == date(2026, 6, 5) and got["quantity"] == 10  # the quantity's own day


def test_a_price_carried_back_is_replaced(db):
    """The live refresh repriced a source's newest row (06-29) with an August price."""
    _hold(db, "2026-06-29", "ALTS_Paper_Gold", "Gold_Excel", 10, 900.0, currency="CNY", asset_class="Gold")
    close(db, "Gold", "2026-06-30", 800.0)
    close(db, "Gold", "2026-08-11", 900.0)
    assert _at(db, JUN_END, "ALTS_Paper_Gold")["market_value"] == pytest.approx(8000.0)


def test_the_window_is_seven_days_before_the_month_end(db):
    _hold(db, "2026-05-28", "CN_FUND_900001", "CN_Fund_Excel", 1000, 1.0, currency="CNY", asset_class="CN Equity")
    close(db, "900001", "2026-05-29", 1.1)        # Friday; 05-31 is a Sunday
    close(db, "900001", "2026-06-22", 1.3)        # 8 days before 06-30
    assert _at(db, MAY_END, "CN_FUND_900001")["market_value"] == pytest.approx(1100.0)
    june = _at(db, JUN_END, "CN_FUND_900001")
    assert june["market_value"] == pytest.approx(1000.0) and june["price_kept"] == "no_close"


def test_the_current_month_keeps_the_live_rows(db):
    _hold(db, "2026-08-11", "US_STK_SYN", "Schwab_CSV", 10, 131.0, 7.31)
    close(db, "SYN", "2026-08-11", 130.0)
    for boundary, today in ((date(2026, 8, 31), TODAY), (TODAY, TODAY)):
        assert _at(db, boundary, "US_STK_SYN", today=today)["market_value"] == pytest.approx(10 * 131.0 * 7.31)


@pytest.mark.parametrize("case", ["no_close", "unit_guard", "currency", "no_rate"])
def test_a_row_that_cannot_be_priced_keeps_its_value_and_says_why(db, case):
    _hold(db, "2026-06-05", "US_STK_SYN", "Schwab_CSV", 10, 100.0, 7.05,
          currency="HKD" if case == "currency" else "USD")
    if case != "no_close":
        close(db, "SYN", "2026-06-30", 250.0 if case == "unit_guard" else 110.0)
    if case == "no_rate":
        db.execute("UPDATE fx_daily SET rate = 0")
    got = _at(db, JUN_END, "US_STK_SYN")
    assert got["price_kept"] == case and got["market_value"] == pytest.approx(7050.0)


def test_the_unit_guard_compares_with_the_native_price(db):
    """Old Schwab rows hold a CNY unit price beside a USD native value: not a reason to refuse the close."""
    _hold(db, "2026-06-05", "US_STK_SYN", "Schwab_CSV", 10, 100.0, 7.05)
    db.execute("UPDATE holdings SET market_price_unit = 705.0")
    close(db, "SYN", "2026-06-30", 110.0)
    assert _at(db, JUN_END, "US_STK_SYN")["native"] == pytest.approx(1100.0)


def test_two_brokers_and_a_consolidated_row(db):
    _hold(db, "2026-06-05", "US_STK_SYN", "Schwab_CSV", 10, 100.0, 7.05)
    _hold(db, "2026-06-12", "US_STK_SYN", "Broker_IBKR", 5, 104.0, 7.1)
    close(db, "SYN", "2026-06-30", 110.0)
    close(db, "SYN", "2026-07-31", 120.0)
    assert _at(db, JUN_END, "US_STK_SYN")["market_value"] == pytest.approx(15 * 110.0 * 7.2)
    _hold(db, "2026-07-10", "US_STK_SYN", "Consolidated", 15, 112.0, 7.1)
    july = _at(db, JUL_END, "US_STK_SYN")
    assert july["market_value"] == pytest.approx(15 * 120.0 * 7.1) and july["sources"] == ["Consolidated"]


def test_a_rolled_row_is_priced_at_the_month_end_too(db):
    _hold(db, "2026-06-05", "RSU_SYN", "RSU_Excel", 10, 100.0, 7.05)
    trade(db, "2026-06-20", "RSU_SYN", "vest", 4, 105.0, 420.0, source="RSU_Excel")
    close(db, "SYN", "2026-06-30", 110.0)
    got = _at(db, JUN_END, "RSU_SYN")
    assert got["quantity"] == 14 and got["market_value"] == pytest.approx(14 * 110.0 * 7.2)
    assert got["rolled"][0]["price_basis"] == "market_close" and got["rolled"][0]["price_date"] == JUN_END


def test_a_history_floor_row_is_priced_but_never_rolled(db):
    """January opens from baseline rows that carry a later price."""
    _hold(db, "2026-05-31", "CN_FUND_900001", "PIS_Historical", 1000, 1.2, currency="CNY", asset_class="CN Equity")
    trade(db, "2026-06-10", "CN_FUND_900001", "buy", 100, 1.0, 100.0, currency="CNY", source="CN_Fund_Excel")
    close(db, "900001", "2026-05-29", 1.0)
    close(db, "900001", "2026-06-30", 1.1)
    assert _at(db, MAY_END, "CN_FUND_900001")["market_value"] == pytest.approx(1000.0)
    june = _at(db, JUN_END, "CN_FUND_900001")
    assert june["is_legacy"] and june["quantity"] == 1000 and june["market_value"] == pytest.approx(1100.0)


def test_what_is_never_repriced(db):
    """Money funds (price 1), insurance, cash, workbook estimates and closed positions."""
    rows = [("CN_FUND_900009", "CN_Fund_Excel", 500, 1.0, "Money Market"),
            ("INS_Policy", "Insurance_Excel", 1, 8000.0, "Insurance"),
            ("CASH_USD", "Schwab_CSV", 1, 300.0, "Cash"),
            ("CN_FUND_900002", "Financial_Summary_Excel", 1, 4000.0, "CN Equity"),
            ("CN_FUND_900003", "CN_Fund_Excel", 0, 1.0, "CN Equity"),
            ("CN_FUND_900004", "CN_Fund_Excel", 100, 1.0, "CN Equity")]
    for asset, source, qty, price, cls in rows:
        _hold(db, "2026-06-30", asset, source, qty, price, currency="CNY", asset_class=cls)
    for code in ("900009", "Policy", "USD", "900002", "900003", "900004"):
        close(db, code, "2026-06-30", 1.5)
    before = {a: qty * price for a, _, qty, price, _ in rows}
    got = _boundary_by_asset(db, JUN_END, today=TODAY, skip={"CN_FUND_900004"})
    assert {a: got[a]["market_value"] for a in before} == pytest.approx(before)
    assert all(got[a]["price_kept"] is None and got[a]["price_date"] is None for a in before)


def _two_months(db):
    """10 units, one stale snapshot; prices 100, 110, 90 and rates 7.0, 7.2, 7.1 at the three month ends."""
    _hold(db, "2026-05-30", "US_STK_SYN", "Schwab_CSV", 10, 133.0, 6.9)
    for day, price in (("2026-05-29", 100.0), ("2026-06-30", 110.0), ("2026-07-31", 90.0)):
        close(db, "SYN", day, price)


def test_effects_follow_the_month_end_prices_and_the_months_chain(db):
    _two_months(db)
    june, july = _month(db, JUNE, "US_STK_SYN"), _month(db, JULY, "US_STK_SYN")
    assert (june["mv_start"], june["mv_end"], july["mv_end"]) == (7000.0, 7920.0, 6390.0)
    assert june["mv_end"] == july["mv_start"]
    assert june["price_effect"] == pytest.approx(10 * 10.0 * 7.2) and june["fx_effect"] == pytest.approx(200.0)
    assert july["price_effect"] == pytest.approx(-10 * 20.0 * 7.1) and july["fx_effect"] == pytest.approx(-110.0)
    assert june["residual"] == july["residual"] == 0.0 and not june["dq_flag"]


def test_the_usd_store_uses_the_same_prices(db):
    _two_months(db)
    june, july = _month(db, JUNE, "US_STK_SYN", usd=True), _month(db, JULY, "US_STK_SYN", usd=True)
    assert (june["mv_start"], june["mv_end"], july["mv_end"]) == pytest.approx((1000.0, 1100.0, 900.0))
    assert (june["price_effect"], july["price_effect"]) == pytest.approx((100.0, -200.0))


def test_a_kept_price_is_named_in_the_sync_warning():
    warn = attr._price_kept_warning
    months = [{"month": "2026-06-01", "price_kept": [f"US_STK_{c} (no_close)" for c in "ABC"]},
              {"month": "2026-07-01", "price_kept": [f"US_STK_{c} (no_rate)" for c in "ABC"]}]
    assert warn([{"month": "2026-06-01", "price_kept": []}, {"month": "2026-07-01"}]) is None
    text = warn(months)
    assert text.startswith("Attribution month ends without that day's price: 2026-06 US_STK_A (no_close), ")
    assert text.endswith("2026-07 US_STK_B (no_rate) (+1 more)")
