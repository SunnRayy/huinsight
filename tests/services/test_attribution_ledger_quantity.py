"""Month ends at their own quantity (BACKLOG B52, attribution_close.ledger_quantities;
docs/archive/2026-12-14-month-end-quantities.md).

Temp in-memory DBs, synthetic persona numbers, no network.
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import attribution as attr
from src.services.attribution import RECOMPUTE_FLAG, STALE_CLOSE_FLAG, _boundary_by_asset, compute_month_raw
from src.services.attribution_in_r import compute_month_raw_in_r
from tests.services.fx_effect._helpers import close, make_cfg, rate, trade

APR_END, MAY_END, JUN_END = date(2026, 4, 30), date(2026, 5, 31), date(2026, 6, 30)
JUNE, JULY = date(2026, 6, 1), date(2026, 7, 1)
TODAY = date(2026, 10, 12)
CN, GOLD, MMF, STK = "CN_FUND_900001", "ALTS_Paper_Gold", "CN_FUND_900009", "US_STK_SYN"
UNPRICED = "CN_FUND_900002"  # no market_daily close at all
NO_EXPOSURE = make_cfg("us_brokers")


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.run_migrations()
    for month in range(3, 11):
        for day in (1, 28):
            rate(conn, f"2026-{month:02d}-{day:02d}", 7.0)
            for code, price in (("900001", 2.0), ("Gold", 800.0), ("SYN", 100.0)):
                close(conn, code, f"2026-{month:02d}-{day:02d}", price)
    with patch.object(attr, "_coauthority_sources", return_value=frozenset({"Schwab_CSV", "Broker_IBKR"})):
        yield conn
    conn.close()


def _hold(db, snap, asset, source, qty, price=2.0, currency="CNY", asset_class="CN Equity"):
    fx = 7.0 if currency == "USD" else 1.0
    db.execute("INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
               "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, 'T', ?, FALSE, ?, ?)",
               [snap, asset, asset, qty, price, qty * price * fx, currency, source, qty * price, fx])
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?) "
               "ON CONFLICT DO NOTHING", [asset, asset, asset_class])


def _buy(db, day, qty, asset=CN, kind="buy", price=2.0, source="CN_Fund_Excel", currency="CNY"):
    trade(db, day, asset, kind, qty, price, qty * price, source=source, currency=currency)


def _at(db, day, asset=CN, today=TODAY):
    return _boundary_by_asset(db, day, today=today).get(asset)


def _month(db, month, asset=CN, usd=False):
    f = compute_month_raw_in_r if usd else compute_month_raw
    return next(r for r in f(db, month, today=TODAY, exposure=NO_EXPOSURE) if r["asset_id"] == asset)


def _floor_with_later_positions(db):
    """The baseline row of 05-31 already holds the sale of 06-08."""
    _buy(db, "2026-03-02", 1000)
    _buy(db, "2026-06-08", 400, kind="sell")
    _hold(db, "2026-05-31", CN, "PIS_Historical", 600)


def test_a_floor_row_takes_the_quantity_its_ledger_proves(db):
    _floor_with_later_positions(db)
    _hold(db, "2026-06-29", CN, "CN_Fund_Excel", 600)
    close(db, "900001", "2026-06-30", 2.5)
    may = _at(db, MAY_END)
    assert (may["quantity"], may["market_value"], may["is_legacy"]) == (1000.0, 2000.0, False)
    assert may["from_ledger"] == [{"before": 600.0, "quantity": 1000.0}]
    june = _month(db, JUNE)  # no source change any more: the price effect is measured
    assert june["price_effect"] == pytest.approx(1000 * 0.5 - 400 * 0.5)
    assert june["residual"] == 0.0 and not june["dq_flag"]


@pytest.mark.parametrize("snapshot", [None, 640.0])
def test_an_unproven_floor_row_stays_and_the_guard_still_fires(db, snapshot):
    _floor_with_later_positions(db)
    if snapshot:
        _hold(db, "2026-06-29", CN, "CN_Fund_Excel", snapshot)
    may = _at(db, MAY_END)
    assert may["quantity"] == 600.0 and may["is_legacy"] and may["from_ledger"] is None
    if snapshot:
        june = _month(db, JUNE)
        assert june["source_transition"] and june["price_effect"] == 0.0 and june["dq_flag"]


def test_a_floor_row_with_two_reader_sources_stays(db):
    _buy(db, "2026-03-02", 10, STK, source="Schwab_CSV", currency="USD", price=100.0)
    _buy(db, "2026-03-03", 5, STK, source="Broker_IBKR", currency="USD", price=100.0)
    _hold(db, "2026-05-31", STK, "PIS_Historical", 12, 100.0, "USD", "US Equity")
    _hold(db, "2026-06-29", STK, "Broker_IBKR", 15, 100.0, "USD", "US Equity")  # one broker's row, both ledgers
    assert _at(db, MAY_END, STK)["quantity"] == 12.0


def test_a_snapshot_that_misses_a_sale_of_its_own_day(db):
    for day, qty, kind in (("2026-03-02", 132, "buy"), ("2026-06-26", 19, "sell"), ("2026-06-29", 40, "buy")):
        _buy(db, day, qty, STK, kind, 100.0, "Schwab_CSV", "USD")
    _hold(db, "2026-06-26", STK, "Schwab_CSV", 132, 100.0, "USD", "US Equity")
    assert _at(db, JUN_END, STK)["quantity"] == 172.0  # rolled from the snapshot: the sale is lost
    _hold(db, "2026-07-02", STK, "Schwab_CSV", 153, 100.0, "USD", "US Equity")
    june = _at(db, JUN_END, STK)
    assert june["quantity"] == 153.0 and june["market_value"] == pytest.approx(153 * 100 * 7.0)
    assert june["native"] == pytest.approx(15300.0)
    assert june["from_ledger"] == [{"before": 172.0, "quantity": 153.0}] and june["rolled"] is None


def test_a_snapshot_that_misses_an_earlier_buy(db):
    _buy(db, "2026-05-11", 20, GOLD, source="Gold_Excel", price=800.0)
    _buy(db, "2026-06-24", 5, GOLD, source="Gold_Excel", price=800.0)
    for day, qty in (("2026-05-28", 20), ("2026-06-11", 20), ("2026-06-26", 20), ("2026-07-06", 25)):
        _hold(db, day, GOLD, "Gold_Excel", qty, 800.0, asset_class="Gold")
    assert _at(db, JUN_END, GOLD)["quantity"] == 25.0
    june, july = _month(db, JUNE, GOLD), _month(db, JULY, GOLD)
    assert june["residual"] == july["residual"] == 0.0 and june["mv_end"] == july["mv_start"] == 20000.0


def test_an_ordinary_roll_is_not_named(db):
    _buy(db, "2026-03-02", 100)
    _buy(db, "2026-06-20", 50)
    _hold(db, "2026-06-10", CN, "CN_Fund_Excel", 100)
    _hold(db, "2026-07-10", CN, "CN_Fund_Excel", 150)
    june = _at(db, JUN_END)
    assert june["quantity"] == 150.0 and june["from_ledger"] is None


def test_a_newest_snapshot_ahead_of_the_ledger_keeps_the_history(db):
    _buy(db, "2026-03-02", 100)
    _hold(db, "2026-06-29", CN, "CN_Fund_Excel", 90)    # wrong
    _hold(db, "2026-07-10", CN, "CN_Fund_Excel", 100)   # proves June
    _hold(db, "2026-10-10", CN, "CN_Fund_Excel", 175)   # a trade not yet in the ledger
    assert _at(db, JUN_END)["quantity"] == 100.0


def test_a_reader_row_is_not_proven_by_a_distant_snapshot(db):
    """A trade booked late makes the ledger fit only from then on; it must not rewrite far months."""
    _buy(db, "2026-03-02", 100)
    _buy(db, "2026-08-29", 2)                           # units held since spring, booked in August
    for day in ("2026-04-28", "2026-05-28", "2026-08-30"):
        _hold(db, day, CN, "CN_Fund_Excel", 102)
    assert _at(db, APR_END)["quantity"] == 102.0 and _at(db, MAY_END)["quantity"] == 102.0


def test_provisional_rows_prove_nothing(db):
    _buy(db, "2026-03-02", 100)
    _buy(db, "2026-06-20", 50)
    db.execute("UPDATE transactions SET is_provisional = TRUE WHERE transaction_date = DATE '2026-06-20'")
    _hold(db, "2026-06-29", CN, "CN_Fund_Excel", 90)
    _hold(db, "2026-07-10", CN, "CN_Fund_Excel", 150)
    assert _at(db, JUN_END)["quantity"] == 90.0


def test_consolidated_needs_a_consolidated_snapshot_its_brokers_explain(db):
    _buy(db, "2026-03-02", 10, STK, source="Schwab_CSV", currency="USD", price=100.0)
    _buy(db, "2026-06-18", 5, STK, source="Broker_IBKR", currency="USD", price=100.0)
    _hold(db, "2026-06-20", STK, "Consolidated", 10, 100.0, "USD", "US Equity")   # misses the second broker
    assert _at(db, JUN_END, STK)["quantity"] == 10.0
    _hold(db, "2026-07-04", STK, "Consolidated", 15, 100.0, "USD", "US Equity")
    assert _at(db, JUN_END, STK)["quantity"] == 15.0


def test_incomplete_broker_records_do_not_empty_a_consolidated_row(db):
    _hold(db, "2026-06-20", STK, "Consolidated", 10, 100.0, "USD", "US Equity")
    _hold(db, "2026-07-20", STK, "Consolidated", 15, 100.0, "USD", "US Equity")
    _buy(db, "2026-07-08", 5, STK, source="Broker_IBKR", currency="USD", price=100.0)
    assert _at(db, JUN_END, STK)["quantity"] == 10.0


@pytest.mark.parametrize("asset, quantity, value", [(CN, 100.0, 200.0), (UNPRICED, 0.0, 0.0)])
def test_a_false_zero_row_needs_a_close(db, asset, quantity, value):
    _buy(db, "2026-03-02", 100, asset)
    _hold(db, "2026-06-29", asset, "CN_Fund_Excel", 0)
    _hold(db, "2026-07-10", asset, "CN_Fund_Excel", 100)
    june = _at(db, JUN_END, asset)
    assert (june["quantity"], june["market_value"]) == (quantity, value)


def test_the_current_month_and_the_integrity_valuation_stay(db):
    _floor_with_later_positions(db)
    _hold(db, "2026-06-29", CN, "CN_Fund_Excel", 600)
    assert _at(db, MAY_END, today=MAY_END)["quantity"] == 600.0
    assert attr._latest_snapshot_by_asset(db, MAY_END)[CN]["quantity"] == 600.0


# ── money funds ──────────────────────────────────────────────────────────────

def _money_fund_opened_in_june(db):
    rate(db, "2026-06-05", 7.0)
    _hold(db, "2026-05-31", MMF, "PIS_Historical", 2600, 1.0, asset_class="Money Market")
    _buy(db, "2026-06-05", 14000, MMF, "transfer_in", 1.0)
    _buy(db, "2026-06-08", 4000, MMF, "buy", 1.0)     # money out, recorded as a buy
    _buy(db, "2026-06-08", 1000, MMF, "sell", 1.0)
    _hold(db, "2026-06-29", MMF, "CN_Fund_Excel", 2650, 1.0)


def test_a_money_fund_without_records_yet_is_not_held(db):
    _money_fund_opened_in_june(db)
    may = _at(db, MAY_END, MMF)
    assert (may["quantity"], may["market_value"], may["not_opened"], may["is_legacy"]) == (0.0, 0.0, True, False)


@pytest.mark.parametrize("usd, r", [(False, 1.0), (True, 7.0)])
def test_a_money_move_the_records_do_not_explain_is_a_flagged_transfer(db, usd, r):
    _money_fund_opened_in_june(db)
    row = _month(db, JUNE, MMF, usd)
    assert row["trade_effect"] == pytest.approx(-1000 / r, abs=0.01)     # the sell is certain, the buy is not
    assert row["transfer_effect"] == pytest.approx(3650 / r, abs=0.01)
    assert row["residual"] == 0.0 and row["dq_flag"] is True
    assert attr._derive_dq_reason(db, MMF, JUNE)["dq_detail"]["kind"] == "money_move_unrecorded"


def test_a_money_fund_floor_row_its_ledger_confirms_is_not_a_source_change(db):
    _buy(db, "2026-03-02", 500, MMF, "buy", 1.0)
    _hold(db, "2026-05-31", MMF, "PIS_Historical", 500, 1.0, asset_class="Money Market")
    _hold(db, "2026-06-29", MMF, "CN_Fund_Excel", 500, 1.0)
    row = _month(db, JUNE, MMF)
    assert not row["source_transition"] and not row["dq_flag"] and row["residual"] == 0.0


def test_the_currency_effect_keeps_an_unopened_money_fund_unknown():
    from types import SimpleNamespace

    from src.services.fx_effect.assets import asset_native_at

    data = SimpleNamespace(quantities=lambda day, ids: {MMF: {"quantity": 0.0, "not_opened": True}})
    point = SimpleNamespace(kind="month_end", day=MAY_END)
    assert asset_native_at(data, None, MMF, point, [MMF]) is None


# ── stored months ────────────────────────────────────────────────────────────

def _sync(db):
    with patch("src.services.attribution_in_r.backfill_usd_once", return_value=(None, None)):
        return attr.recompute_after_sync(db, TODAY)


def test_a_quantity_proven_or_corrected_later_moves_the_recompute_back(db):
    for flag in (RECOMPUTE_FLAG, STALE_CLOSE_FLAG):
        db.execute("INSERT INTO sync_state (key, value) VALUES (?, '{}')", [flag])
    _buy(db, "2026-03-02", 100)
    _buy(db, "2026-06-24", 5)
    _hold(db, "2026-06-26", CN, "CN_Fund_Excel", 100)
    attr.compute_range(db, date(2026, 3, 1), date(2026, 10, 1))
    assert "current + previous" in _sync(db)[0]

    _hold(db, "2026-07-06", CN, "CN_Fund_Excel", 105)     # entered late: it proves the end of June
    info, _ = _sync(db)
    assert "recomputed from 2026-06" in info and "month-end values changed" in info
    assert f"2026-06-30 {CN} 100.00 -> 105.00" in info
    stored = dict(db.execute("SELECT strftime(month, '%m'), mv_end FROM attribution_monthly WHERE asset_id = ?",
                             [CN]).fetchall())
    assert float(stored["06"]) == 210.0
    assert "current + previous" in _sync(db)[0]           # nothing left to change
