"""Attribution boundary rows rolled forward over trades after their snapshot (backlog P9;
docs/archive/2026-12-11-attribution-stale-close.md).

Temp in-memory DBs, synthetic persona numbers, no network (rates are fx_daily rows, prices
market_daily rows).
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import attribution as attr
from src.services import attribution_in_r as air
from src.services.attribution import (
    STALE_CLOSE_FLAG,
    _boundary_by_asset,
    _derive_dq_reason,
    compute_month_raw,
    recompute_after_sync,
)
from src.services.attribution_close import signed_quantity
from src.services.attribution_fx import RECOMPUTE_FLAG
from tests.services.fx_effect._helpers import close, make_cfg, rate, trade

JUNE, JULY = date(2026, 6, 1), date(2026, 7, 1)
TODAY = date(2026, 11, 17)
NO_EXPOSURE = make_cfg("us_brokers")  # no estimate groups
COAUTH = frozenset({"Schwab_CSV", "Broker_IBKR"})


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.run_migrations()
    with patch.object(attr, "_coauthority_sources", return_value=COAUTH):
        yield conn
    conn.close()


def _register(db, asset_id, asset_class="US Equity"):
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
               [asset_id, asset_id, asset_class])


def _hold(db, snap, asset, source, qty, price, rate_value=1.0, currency="USD"):
    """A holdings row with a native unit price: native = qty·price, CNY = native·rate."""
    native = qty * price if price is not None else 0.0
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
        "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'T', ?, FALSE, ?, ?)",
        [snap, asset, asset, qty, price, round(native * rate_value, 2), currency, source,
         native, rate_value])


def _months(db, *months):
    return [{r["asset_id"]: r for r in compute_month_raw(db, m, today=TODAY, exposure=NO_EXPOSURE)}
            for m in months]


def _identity_gap(r):
    explained = (r["price_effect"] + (r["fx_effect"] or 0.0) + r["trade_effect"]
                 + r["transfer_effect"] + r["income_effect"] + r["residual"])
    return round(r["mv_end"] - r["mv_start"] - explained, 2)


def _rsu(db):
    """10 sh at 05-31 and at the stale 06-20 snapshot; 06-25 vest +5, sell 2 (RSU: negative qty)."""
    asset = "RSU_SYN"
    _register(db, asset)
    _hold(db, "2026-05-31", asset, "RSU_Excel", 10, 100.0, 7.0)
    _hold(db, "2026-06-20", asset, "RSU_Excel", 10, 105.0, 7.1)
    trade(db, "2026-06-25", asset, "vest", 5, 106.0, 530.0, source="RSU_Excel")
    trade(db, "2026-06-25", asset, "sell", -2, 107.0, -214.0, source="RSU_Excel")
    _hold(db, "2026-07-10", asset, "RSU_Excel", 13, 112.0, 7.2)   # the next sync agrees: 13 sh
    _hold(db, "2026-07-31", asset, "RSU_Excel", 13, 115.0, 7.3)
    close(db, "SYN", "2026-06-30", 110.0)
    for day, value in (("2026-05-29", 7.0), ("2026-06-25", 7.15), ("2026-06-30", 7.2), ("2026-07-31", 7.3)):
        rate(db, day, value)
    return asset


def test_signed_quantity_follows_the_effects_convention():
    ev = lambda t, q, src="X": {"type": t, "quantity": q, "source_system": src}  # noqa: E731
    assert signed_quantity(ev("sell", -2.5)) == -2.5            # RSU sell: negative stored
    assert signed_quantity(ev("transfer_out", 50000.0)) == -50000.0  # CN fund: positive stored
    assert signed_quantity(ev("transfer_out", -3)) == -3             # Schwab: negative stored
    assert signed_quantity(ev("vest", 6.5)) == 6.5
    assert signed_quantity(ev("dividend_reinvest", 4)) == 4
    assert signed_quantity(ev("interest", 0.0036, "Gold_Excel")) == 0.0036
    assert signed_quantity(ev("interest", 1.0)) == 0.0               # only Gold_Excel interest is units
    assert signed_quantity(ev("dividend", 0)) == 0.0


def test_vest_after_snapshot_rolls_the_usd_close_and_leaves_no_residual(db):
    asset = _rsu(db)
    june, july = _months(db, JUNE, JULY)
    row = june[asset]
    # 13 sh × $110 (market close 06-30) × 7.2 (dated 06-30 rate)
    assert row["mv_end"] == pytest.approx(10296.0)
    assert row["income_effect"] == pytest.approx(5 * 106.0 * 7.15)
    assert row["trade_effect"] == pytest.approx(-214.0 * 7.15)
    assert row["residual"] == pytest.approx(0.0, abs=0.02) and row["dq_flag"] is False
    assert _identity_gap(row) == 0.0
    # The next month opens where June closed, and no reversal lands in July's residual.
    assert july[asset]["mv_start"] == row["mv_end"]
    assert july[asset]["residual"] == pytest.approx(0.0, abs=0.02)
    info = _boundary_by_asset(db, date(2026, 6, 30), today=TODAY)[asset]
    assert info["quantity"] == pytest.approx(13.0) and info["native"] == pytest.approx(1430.0)
    assert info["rolled"][0]["price_basis"] == "market_close"


def test_the_usd_store_uses_the_same_rolled_close(db):
    asset = _rsu(db)
    rows = {r["asset_id"]: r for r in air.compute_month_raw_in_r(db, JUNE, "USD", today=TODAY,
                                                                exposure=NO_EXPOSURE)}
    assert rows[asset]["mv_end"] == pytest.approx(1430.0)  # native first: 13 × $110
    assert rows[asset]["residual"] == pytest.approx(0.0, abs=0.02)


def test_full_sale_after_snapshot_closes_at_zero_and_chains(db):
    asset = "US_STK_SYN"
    _register(db, asset)
    _hold(db, "2026-05-31", asset, "Schwab_CSV", 10, 100.0, 7.0)
    _hold(db, "2026-06-20", asset, "Schwab_CSV", 10, 104.0, 7.1)
    trade(db, "2026-06-25", asset, "sell", 10, 105.0, 1050.0)  # Schwab: positive qty
    for day, value in (("2026-05-29", 7.0), ("2026-06-25", 7.1), ("2026-06-30", 7.2)):
        rate(db, day, value)
    june, july = _months(db, JUNE, JULY)
    assert june[asset]["mv_end"] == 0.0
    assert june[asset]["trade_effect"] == pytest.approx(-1050.0 * 7.1)
    # The exit's realised gain (7455 − 7000) is price + fx since B34, not residual.
    assert june[asset]["residual"] == pytest.approx(0.0, abs=0.02)
    assert june[asset]["price_effect"] == pytest.approx(360.0) and june[asset]["fx_effect"] == pytest.approx(95.0)
    assert july[asset]["mv_start"] == 0.0 and july[asset]["residual"] == 0.0


def test_cn_fund_transfer_out_with_positive_quantity_closes_at_zero(db):
    asset = "CN_FUND_SYN"
    _register(db, asset, "China Equity")
    _hold(db, "2026-05-20", asset, "CN_Fund_Excel", 1000, 1.0, currency="CNY")
    trade(db, "2026-06-10", asset, "transfer_out", 1000, 1.2, 1200.0, source="CN_Fund_Excel",
          currency="CNY")
    june, july = _months(db, JUNE, JULY)
    row = june[asset]
    assert row["mv_start"] == 1000.0 and row["mv_end"] == 0.0
    assert row["transfer_effect"] == pytest.approx(-1000.0)
    assert row["residual"] == 0.0 and row["dq_flag"] is False
    assert july[asset]["mv_start"] == 0.0


def test_partial_cn_fund_transfer_out_is_valued_at_the_market_close(db):
    asset = "CN_FUND_SYN"
    _register(db, asset, "China Equity")
    _hold(db, "2026-05-20", asset, "CN_Fund_Excel", 1000, 1.0, currency="CNY")
    trade(db, "2026-06-10", asset, "transfer_out", 400, 1.1, 440.0, source="CN_Fund_Excel",
          currency="CNY")
    close(db, "SYN", "2026-06-29", 1.2)
    row = _months(db, JUNE)[0][asset]
    assert row["mv_end"] == pytest.approx(720.0)       # 600 units × 1.2
    assert row["price_effect"] == pytest.approx(200.0)  # 1000 × 0.2
    assert row["transfer_effect"] == pytest.approx(-480.0)
    assert row["residual"] == 0.0


def test_consolidated_row_rolls_with_broker_trades_without_double_counting(db):
    asset = "US_STK_SYN"
    _register(db, asset)
    for src, qty in (("Consolidated", 15), ("Schwab_CSV", 10), ("Broker_IBKR", 5)):
        _hold(db, "2026-05-31", asset, src, qty, 100.0, 7.0)
        _hold(db, "2026-06-20", asset, src, qty, 100.0, 7.0)
    _hold(db, "2026-06-30", asset, "Broker_IBKR", 8, 100.0, 7.0)  # fresher broker row, hidden
    trade(db, "2026-06-25", asset, "buy", 3, 100.0, -300.0, source="Broker_IBKR")
    trade(db, "2026-06-25", asset, "buy", 3, 100.0, 300.0, source="AIA")  # another source: never rolls
    for day in ("2026-05-29", "2026-06-25", "2026-06-30"):
        rate(db, day, 7.0)
    info = _boundary_by_asset(db, date(2026, 6, 30), today=TODAY)[asset]
    assert info["sources"] == ["Consolidated"]
    assert info["quantity"] == pytest.approx(18.0)  # 15 + 3, not + the AIA copy
    assert info["market_value"] == pytest.approx(18 * 100.0 * 7.0)


def test_no_price_keeps_the_stale_close_and_its_dq_reason(db):
    asset = "TEST_NOPRICE"  # no market code, no snapshot price
    _register(db, asset, "Alternatives")
    _hold(db, "2026-05-31", asset, "test", 100, None, currency="CNY")
    db.execute("UPDATE holdings SET market_value = 10000 WHERE asset_id = ?", [asset])
    trade(db, "2026-06-24", asset, "buy", 100, 100.0, 10000.0, source="test", currency="CNY")
    row = _months(db, JUNE)[0][asset]
    assert row["mv_end"] == 10000.0               # unchanged: no price to value 200 units at
    assert row["residual"] == pytest.approx(-10000.0) and row["dq_flag"] is True
    assert _boundary_by_asset(db, date(2026, 6, 30), today=TODAY)[asset]["rolled"] is None
    assert _derive_dq_reason(db, asset, JUNE)["dq_detail"]["kind"] == "snapshot_lag"


def test_unknown_boundary_rate_keeps_the_stale_close(db):
    asset = "US_STK_SYN"
    _register(db, asset)
    _hold(db, "2026-05-31", asset, "Schwab_CSV", 10, 100.0, 7.0)
    trade(db, "2026-06-25", asset, "buy", 5, 100.0, -500.0)
    close(db, "SYN", "2026-06-30", 101.0)
    rate(db, "2026-05-29", 7.0)  # nothing near 06-30: the rolled close cannot be converted
    info = _boundary_by_asset(db, date(2026, 6, 30), today=TODAY)[asset]
    assert info["quantity"] == 10.0 and info["market_value"] == 7000.0 and info["rolled"] is None


def test_market_close_outside_the_unit_band_falls_back_to_the_snapshot_price(db):
    asset = "US_STK_SYN"
    _register(db, asset)
    _hold(db, "2026-06-20", asset, "Schwab_CSV", 10, 100.0, 7.0)
    trade(db, "2026-06-25", asset, "buy", 5, 100.0, -500.0)
    close(db, "SYN", "2026-06-30", 700.0)  # a CNY-like price for a USD row: refused
    rate(db, "2026-06-30", 7.0)
    info = _boundary_by_asset(db, date(2026, 6, 30), today=TODAY)[asset]
    assert info["quantity"] == 15.0 and info["market_value"] == pytest.approx(15 * 100.0 * 7.0)
    assert info["rolled"][0]["price_basis"] == "snapshot_price"


def test_fs_cash_and_estimate_assets_never_roll(db):
    for asset in ("CASH_SYN", "Bond_SYN_USD"):
        _register(db, asset, "Cash")
        _hold(db, "2026-06-20", asset, "Schwab_CSV", 10, 100.0, 7.0)
        trade(db, "2026-06-25", asset, "buy", 5, 100.0, -500.0)
    rate(db, "2026-06-30", 7.0)
    out = _boundary_by_asset(db, date(2026, 6, 30), today=TODAY, skip={"Bond_SYN_USD"})
    assert out["CASH_SYN"]["quantity"] == 10.0 and out["CASH_SYN"]["rolled"] is None
    assert out["Bond_SYN_USD"]["quantity"] == 10.0 and out["Bond_SYN_USD"]["rolled"] is None


def test_stale_close_recompute_runs_once_from_the_floor(db):
    db.execute("INSERT INTO sync_state (key, value) VALUES (?, '{}')", [RECOMPUTE_FLAG])
    calls = []

    def counting(conn, month):
        calls.append(month)
        return {"month": month.isoformat(), "rows": 0, "dq_count": 0, "usd_warning": None}

    with patch.object(attr, "compute_month", side_effect=counting), \
            patch("src.services.attribution_in_r.backfill_usd_once", return_value=(None, None)):
        info, warning = recompute_after_sync(db, today=date(2026, 7, 15))
        assert calls == [date(2026, m, 1) for m in range(1, 8)] and "stale-close" in info
        assert warning is None
        assert db.execute("SELECT 1 FROM sync_state WHERE key = ?", [STALE_CLOSE_FLAG]).fetchone()
        calls.clear()
        info, _ = recompute_after_sync(db, today=date(2026, 7, 15))
    assert calls == [date(2026, 6, 1), date(2026, 7, 1)] and "current + previous" in info


def test_snapshot_price_stored_in_cny_is_not_converted_twice(db):
    """B44: a USD row with a correct native value but a CNY unit price (old Schwab_CSV rows)."""
    asset = "US_STK_SYN"
    _register(db, asset)
    _hold(db, "2026-05-31", asset, "Schwab_CSV", 100, 50.0, 7.0)
    _hold(db, "2026-06-20", asset, "Schwab_CSV", 100, 50.0, 7.0)
    db.execute("UPDATE holdings SET market_price_unit = 350.0 WHERE asset_id = ? "
               "AND snapshot_date = DATE '2026-06-20'", [asset])  # 50 USD x 7
    trade(db, "2026-06-25", asset, "buy", 20, 50.0, -1000.0, source="Schwab_CSV")
    rate(db, "2026-06-25", 7.0)
    rate(db, "2026-06-30", 7.0)

    row = _boundary_by_asset(db, date(2026, 6, 30), today=TODAY)[asset]  # no market close: own price

    assert row["quantity"] == pytest.approx(120)
    assert row["market_value"] == pytest.approx(120 * 50.0 * 7.0)
