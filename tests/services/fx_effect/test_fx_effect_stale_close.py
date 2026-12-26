"""Currency effect: a month-end quantity rolled forward over trades after its snapshot (backlog B39;
docs/archive/2026-12-11-attribution-stale-close.md).

The exact groups value an asset at a month end from ``attribution._boundary_by_asset``: a
``Consolidated`` row dated before a co-authority broker buy in the same month includes that buy;
a month with no trade after its snapshot is unchanged; a legacy (AIA/PIS) floor is never rolled.
Synthetic persona numbers, in-memory DB (conftest), no network, no config files read for the
exposure (``make_cfg``).
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from src.services import attribution as attr
from src.services.fx_effect import compute_fx_effect
from src.services.fx_effect.assets import AssetData
from src.services.fx_effect.inputs import Inputs
from tests.services.fx_effect._helpers import TODAY, close, make_cfg, payload, rate_path, trade, twr_source

COAUTH = frozenset({"Schwab_CSV", "Broker_IBKR"})
ASSET = "US_STK_SYNB"  # a T-bill-like ETF (persona)
RATE = 7.0
SEP_END, OCT_END = date(2026, 9, 30), date(2026, 10, 31)


@pytest.fixture(autouse=True)
def coauthority():
    with patch.object(attr, "_coauthority_sources", return_value=COAUTH):
        yield


def _hold(db, snap, asset, source, qty, price, *, shadow=False, currency="USD"):
    native = qty * price
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
        "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate, fx_date) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'T', ?, ?, ?, ?, ?)",
        [snap, asset, asset, qty, price, round(native * RATE, 2), currency, source, shadow, native, RATE, snap])


@pytest.fixture
def sgov_like(db):
    """500 sh in the Consolidated row of 10-20; the IBKR broker buys 300 more on 10-24 (its own row
    of 10-30 is superseded by Consolidated); the next Consolidated row (11-05) shows 800."""
    rate_path(db, date(2026, 8, 1), TODAY, RATE, 0.0)
    twr_source(db)
    _hold(db, date(2026, 9, 28), ASSET, "Consolidated", 500, 100.0, shadow=True)
    _hold(db, date(2026, 10, 20), ASSET, "Consolidated", 500, 100.4, shadow=True)
    _hold(db, date(2026, 10, 20), ASSET, "Schwab_CSV", 500, 100.4, shadow=True)
    trade(db, date(2026, 10, 24), ASSET, "buy", 300, 100.5, -30_150.0, source="Broker_IBKR")
    _hold(db, date(2026, 10, 30), ASSET, "Broker_IBKR", 300, 101.0, shadow=True)
    _hold(db, date(2026, 11, 5), ASSET, "Consolidated", 800, 101.0)
    _hold(db, date(2026, 11, 5), "CASH_USD", "Schwab_CSV", 0, 1.0)
    for day, price in (("2026-09-30", 100.0), ("2026-10-20", 100.4), ("2026-10-24", 100.5),
                       ("2026-10-30", 101.0), ("2026-11-05", 101.0)):
        close(db, "SYNB", date.fromisoformat(day), price)
    # the broker account: 50,000 in the ETF + 30,150 cash at 09-30; all of it in the ETF at 10-31
    payload(db, date(2026, 9, 1), {"Brokerage_A_USD": 80_150.0})
    payload(db, date(2026, 10, 1), {"Brokerage_A_USD": 80_800.0})
    return db


def _rows(db, **kwargs):
    body = compute_fx_effect(db, group_by="asset", today=TODAY, cfg=make_cfg("us_brokers"), **kwargs)
    return {r["key"]: r for r in body["rows"]}


def test_month_end_includes_a_coauthority_buy_after_the_consolidated_snapshot(sgov_like):
    rows = _rows(sgov_like, from_="2026-09-30", to="2026-10-31")
    etf, cash = rows[ASSET], rows["CASH_USD"]
    assert etf["native_start"] == 50_000.0
    assert etf["native_end"] == 80_800.0          # (500 + 300) × 101, not 500 × 101
    assert etf["net_flows_native"] == 30_150.0
    # the market move only: 500 × (101 − 100) + 300 × (101 − 100.5) = 650 USD, at a flat 7.0
    assert etf["price_effect"] == pytest.approx(650 * RATE, abs=0.01)
    assert etf["currency_effect"] == pytest.approx(0.0, abs=0.01)
    # the remainder is the cash that bought the shares: nothing left over as a price effect
    assert cash["is_remainder"] and cash["price_effect"] == pytest.approx(0.0, abs=0.01)


def test_the_next_period_opens_from_the_rolled_close(sgov_like):
    etf = _rows(sgov_like, period="this_month")[ASSET]  # 10-31 → now (11-17)
    assert etf["native_start"] == 80_800.0 and etf["native_end"] == 80_800.0
    assert etf["price_effect"] == pytest.approx(0.0, abs=0.01)


def test_a_month_without_trades_after_its_snapshot_is_unchanged(sgov_like):
    data = AssetData(Inputs(sgov_like, make_cfg("us_brokers"), TODAY))
    info = data.quantities(SEP_END, [ASSET])[ASSET]
    assert info["quantity"] == 500 and info["rolled"] is None
    unrolled = attr._latest_snapshot_by_asset(sgov_like, SEP_END, [ASSET])[ASSET]
    assert info["quantity"] == unrolled["quantity"] and info["sources"] == unrolled["sources"]
    # the October close does roll, by the IBKR buy only
    oct_info = data.quantities(OCT_END, [ASSET])[ASSET]
    assert oct_info["quantity"] == 800 and oct_info["sources"] == ["Consolidated"]
    assert oct_info["rolled"][0]["source_system"] == "Consolidated"


def test_a_legacy_floor_is_never_rolled(db):
    """Only an AIA row on or before the month end: its later trades (its own and a broker's) do
    not move it, so it stays the floor it was (unknown in the USD group, never a rolled value)."""
    rate_path(db, date(2026, 8, 1), TODAY, RATE, 0.0)
    legacy = "US_STK_SYNL"
    _hold(db, date(2026, 10, 10), legacy, "AIA", 100, 50.0, shadow=True)
    trade(db, date(2026, 10, 20), legacy, "buy", 40, 50.0, -2_000.0, source="AIA")
    trade(db, date(2026, 10, 21), legacy, "buy", 40, 50.0, -2_000.0, source="Schwab_CSV")
    close(db, "SYNL", OCT_END, 51.0)
    data = AssetData(Inputs(db, make_cfg("us_brokers"), TODAY))
    info = data.quantities(OCT_END, [legacy])[legacy]
    assert info["is_legacy"] is True and info["quantity"] == 100 and info["rolled"] is None


def test_workbook_estimate_assets_are_never_rolled(db):
    data = AssetData(Inputs(db, make_cfg(), TODAY))
    assert data._estimate_assets() == {"CASH_Deposit_BankA_USD", "CASH_Deposit_BankB_HKD"}
