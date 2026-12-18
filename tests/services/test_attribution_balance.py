"""Balance-type assets in Monthly Attribution (backlog B44; src/services/attribution_balance.py).

In-memory DBs, synthetic persona numbers, no network and no owner config.
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import attribution as attr
from src.services.attribution import _boundary_by_asset, _derive_dq_reason, compute_month_raw
from src.services.attribution_in_r import compute_month_raw_in_r
from tests.services.fx_effect._helpers import make_cfg, rate, trade

JUNE, TODAY = date(2026, 6, 1), date(2026, 11, 17)
CFG = make_cfg("us_brokers")  # no estimate groups
FS, CN, BROKER = "Financial_Summary_Excel", "CN_Fund_Excel", "Schwab_CSV"
EFFECTS = ("price_effect", "fx_effect", "trade_effect", "transfer_effect", "income_effect", "residual")


@pytest.fixture
def empty_db():
    """No rates stored."""
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.run_migrations()
    with patch.object(attr, "_coauthority_sources", return_value=frozenset({"Schwab_CSV", "Broker_IBKR"})):
        yield conn
    conn.close()


@pytest.fixture
def db(empty_db):
    """A flat 7.0 rate."""
    for day in ("2026-05-29", "2026-06-10", "2026-06-15", "2026-06-30"):
        rate(empty_db, day, 7.0)
    return empty_db


def _register(db, asset, asset_class):
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
               [asset, asset, asset_class])


def _hold(db, day, asset, source, value, *, qty=1.0, price=None, currency="CNY", fx=1.0):
    """``value`` is native; market_value = value × fx."""
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, market_value, "
        "currency, account, source_system, is_shadow, market_value_native, fx_rate) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'T', ?, FALSE, ?, ?)",
        [day, asset, asset, qty, price, round(value * fx, 2), currency, source, value, fx])


def _tag(db, asset, classification):
    db.execute("INSERT INTO cash_flow_tags (source_table, source_row_key, classification, tagged_by, amount_cny) "
               "VALUES ('fs_cash_delta', ?, ?, 'manual', 0)", [f"fscash:{asset}|2026-06", classification])


def _row(db, asset):
    """The June row; its identity holds in CNY and in USD, and USD agrees at the flat 7.0 rate."""
    row = {r["asset_id"]: r for r in compute_month_raw(db, JUNE, today=TODAY, exposure=CFG)}[asset]
    usd = {r["asset_id"]: r for r in compute_month_raw_in_r(db, JUNE, today=TODAY, exposure=CFG)}[asset]
    for r in (row, usd):
        assert r["mv_end"] - r["mv_start"] == pytest.approx(sum(r[k] or 0.0 for k in EFFECTS), abs=0.011)
    for k in EFFECTS:
        assert (usd[k] or 0.0) * 7.0 == pytest.approx(row[k] or 0.0, abs=0.1), k
    assert usd["dq_flag"] == row["dq_flag"]
    return row


# ── bank cash ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tag, bucket", [("internal_transfer", "transfer_effect"),
                                         ("external_contribution", "transfer_effect"),
                                         ("income_reinvested", "income_effect")])
def test_tagged_bank_cash_is_a_flow_not_a_price_loss(db, tag, bucket):
    _hold(db, "2026-05-31", "CASH_Deposit_A", FS, 30000.0)
    _hold(db, "2026-06-30", "CASH_Deposit_A", FS, 20000.0)
    _tag(db, "CASH_Deposit_A", tag)
    row = _row(db, "CASH_Deposit_A")
    assert row["price_effect"] == 0.0 and row[bucket] == pytest.approx(-10000.0)
    assert row["residual"] == 0.0 and row["dq_flag"] is False


@pytest.mark.parametrize("end, flagged", [(25000.0, True), (30900.0, False)])
def test_untagged_bank_cash_stays_visible_and_is_flagged_when_it_can_be_tagged(db, end, flagged):
    _hold(db, "2026-05-31", "CASH_Deposit_A", FS, 30000.0)
    _hold(db, "2026-06-30", "CASH_Deposit_A", FS, end)
    row = _row(db, "CASH_Deposit_A")
    assert row["price_effect"] == 0.0 and row["residual"] == pytest.approx(end - 30000.0)
    assert row["dq_flag"] is flagged


# ── bonds ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("start, end, transfer, income", [
    (50000.0, 50150.0, 0.0, 150.0),        # 0.3%: interest
    (50000.0, 60000.0, 10000.0, 0.0),      # more invested
    (50000.0, 20000.0, -30000.0, 0.0),     # part withdrawn
    (50000.0, 0.0, -50000.0, 0.0),         # redeemed
    (None, 50000.0, 50000.0, 0.0),         # first bought
])
def test_bond_move_is_interest_or_money_by_its_size(db, start, end, transfer, income):
    if start is not None:
        _hold(db, "2026-05-31", "Bond_A", FS, start)
    _hold(db, "2026-06-30", "Bond_A", FS, end)
    row = _row(db, "Bond_A")
    assert (row["transfer_effect"], row["income_effect"]) == (pytest.approx(transfer), pytest.approx(income))
    assert row["price_effect"] == 0.0 and row["residual"] == 0.0 and row["dq_flag"] is False


# ── broker cash ─────────────────────────────────────────────────────────────

def _broker_month(db, *, deposit_recorded=True):
    _hold(db, "2026-05-31", "CASH_USD", BROKER, 1000.0, currency="USD", fx=7.0)
    _hold(db, "2026-06-30", "CASH_USD", BROKER, 1545.0, currency="USD", fx=7.0)
    if deposit_recorded:
        trade(db, "2026-06-10", "UNKNOWN", "other", 0, None, 3000.0, source=BROKER)
    trade(db, "2026-06-15", "US_STK_SYN", "buy", 50, 60.0, -3000.0, source=BROKER)
    trade(db, "2026-06-15", "US_STK_SYN", "sell", 10, 50.0, 500.0, source=BROKER)
    trade(db, "2026-06-15", "US_STK_SYN", "dividend", 0, None, 50.0, source=BROKER)
    trade(db, "2026-06-15", "US_STK_SYN", "tax_adjustment", 0, None, -5.0, source=BROKER)


def test_broker_cash_is_split_by_the_brokers_ledger(db):
    _broker_month(db)
    trade(db, "2026-06-15", "CN_FUND_SYN", "sell", 10, 1.0, 999.0, source=CN, currency="CNY")  # not a broker
    row = _row(db, "CASH_USD")
    assert row["trade_effect"] == pytest.approx(-2500.0 * 7)
    assert row["transfer_effect"] == pytest.approx(3000.0 * 7)
    assert row["income_effect"] == pytest.approx(45.0 * 7)
    assert row["price_effect"] == 0.0 and row["residual"] == pytest.approx(0.0, abs=0.02)
    assert row["source_transition"] is False


def test_broker_cash_the_ledger_does_not_explain_stays_visible(db):
    _broker_month(db, deposit_recorded=False)
    row = _row(db, "CASH_USD")
    assert row["residual"] == pytest.approx(3000.0 * 7) and row["dq_flag"] is True
    assert _derive_dq_reason(db, "CASH_USD", JUNE)["dq_detail"]["kind"] != "fs_cash_untagged"


def test_broker_cash_currency_effect_covers_the_balance_and_each_movement(empty_db):
    db = empty_db
    for day, r in (("2026-05-29", 7.0), ("2026-06-15", 7.1), ("2026-06-30", 7.2)):
        rate(db, day, r)
    _hold(db, "2026-05-31", "CASH_USD", BROKER, 1000.0, currency="USD", fx=7.0)
    _hold(db, "2026-06-30", "CASH_USD", BROKER, 1500.0, currency="USD", fx=7.2)
    trade(db, "2026-06-15", "UNKNOWN", "other", 0, None, 500.0, source=BROKER)
    row = {r["asset_id"]: r for r in compute_month_raw(db, JUNE, today=TODAY, exposure=CFG)}["CASH_USD"]
    assert row["transfer_effect"] == pytest.approx(500 * 7.1)
    assert row["fx_effect"] == pytest.approx(1000 * 0.2 + 500 * 0.1)
    assert row["residual"] == pytest.approx(0.0, abs=0.02)


# ── money funds ─────────────────────────────────────────────────────────────

def _money_fund(db, start, end, buys=(), sells=(), asset="CN_FUND_MMF", asset_class="Money Market"):
    _register(db, asset, asset_class)
    _hold(db, "2026-05-31", asset, CN, start, qty=start, price=1.0)
    _hold(db, "2026-06-30", asset, CN, end, qty=end, price=1.0)
    for kind, amounts in (("buy", buys), ("sell", sells)):
        for a in amounts:
            trade(db, "2026-06-15", asset, kind, a, 1.0, a, source=CN, currency="CNY")
    return _row(db, asset)


def test_money_fund_top_up_keeps_its_direction(db):
    row = _money_fund(db, 20000.0, 28012.0, buys=(8000.0,))
    assert row["trade_effect"] == pytest.approx(8000.0) and row["income_effect"] == pytest.approx(12.0)
    assert row["residual"] == 0.0


def test_money_fund_use_recorded_as_a_buy_is_money_out(db):
    row = _money_fund(db, 20000.0, 2010.0, buys=(6000.0, 2000.0), sells=(10000.0,))
    assert row["trade_effect"] == pytest.approx(-18000.0) and row["income_effect"] == pytest.approx(10.0)
    assert row["residual"] == 0.0 and row["dq_flag"] is False


def test_money_fund_neither_direction_fits_stays_visible(db):
    """B52: the buys say nothing certain, so the whole move is transfer, and the flag says it is not recorded."""
    row = _money_fund(db, 20000.0, 15000.0, buys=(8000.0,))
    assert row["trade_effect"] == 0.0 and row["transfer_effect"] == pytest.approx(-5000.0)
    assert row["income_effect"] == 0.0 and row["residual"] == 0.0 and row["dq_flag"] is True


def test_an_ordinary_fund_at_price_one_is_not_a_money_fund(db):
    row = _money_fund(db, 20000.0, 2000.0, buys=(8000.0,), sells=(10000.0,),
                      asset="CN_FUND_SYN", asset_class="China Equity")
    assert row["trade_effect"] == pytest.approx(-2000.0) and row["residual"] == pytest.approx(-16000.0)


# ── insurance and positions closed without a zero row ───────────────────────

def test_policy_value_change_is_not_a_price_effect(db):
    _hold(db, "2026-05-31", "INS_A", "Insurance_Excel", 90000.0)
    _hold(db, "2026-06-30", "INS_A", "Insurance_Excel", 20000.0)
    row = _row(db, "INS_A")
    assert row["price_effect"] == 0.0 and row["residual"] == pytest.approx(-70000.0) and row["dq_flag"] is True
    assert _derive_dq_reason(db, "INS_A", JUNE)["dq_detail"]["kind"] == "policy_value_updated"


@pytest.mark.parametrize("june, flagged", [(18000.0, False), (19000.0, True)])
def test_a_policy_from_the_history_floor_is_flagged_only_when_its_value_changed(db, june, flagged):
    """B54: the floor opens the month and the reader closes it. An unchanged value is nothing to explain (no flag,
    a known currency effect in USD); a changed one keeps the source-change guard. Both tables."""
    _hold(db, "2026-05-31", "INS_A", "PIS_Historical", 18000.0)
    _hold(db, "2026-06-30", "INS_A", "Insurance_Excel", june)
    row = _row(db, "INS_A")
    usd = {r["asset_id"]: r for r in compute_month_raw_in_r(db, JUNE, today=TODAY, exposure=CFG)}["INS_A"]
    assert row["dq_flag"] is flagged and usd["dq_flag"] is flagged
    assert (usd["fx_effect"] is None) is flagged


def test_a_policy_missing_from_the_newest_list_is_closed_there(db):
    _hold(db, "2026-05-31", "INS_OLD", "Insurance_Excel", 9000.0)
    _hold(db, "2026-05-01", "INS_OLD", "PIS", 5000.0)           # never falls back to the old floor
    _hold(db, "2026-06-20", "INS_NEW", "Insurance_Excel", 4000.0)
    assert "INS_OLD" in _boundary_by_asset(db, date(2026, 5, 31), today=TODAY)
    june = _boundary_by_asset(db, date(2026, 6, 30), today=TODAY)
    assert "INS_OLD" not in june and june["INS_NEW"]["market_value"] == 4000.0
    assert _row(db, "INS_OLD")["residual"] == pytest.approx(-9000.0)


def test_two_copies_of_the_floor_are_not_added(db):
    _hold(db, "2026-05-31", "CN_FUND_KEPT", "PIS_Historical", 1000.0, qty=100, price=10.0)
    _hold(db, "2026-05-20", "CN_FUND_KEPT", "PIS", 1100.0, qty=100, price=11.0)
    may = _boundary_by_asset(db, date(2026, 5, 31), today=TODAY)
    assert may["CN_FUND_KEPT"]["market_value"] == 1000.0  # the newest copy only


def test_a_floor_asset_missing_from_the_newest_floor_snapshot_was_sold(db):
    for asset, last in (("CN_FUND_KEPT", "2026-05-20"), ("CN_FUND_SOLD", "2026-05-10")):
        _hold(db, last, asset, "PIS", 1100.0, qty=100, price=11.0)
    may = _boundary_by_asset(db, date(2026, 5, 31), today=TODAY)
    assert may["CN_FUND_KEPT"]["market_value"] == 1100.0 and "CN_FUND_SOLD" not in may


def test_a_reader_asset_missing_from_a_newer_snapshot_is_kept(db):
    """Only full-list sources close an absent asset; other readers roll over trades instead."""
    _hold(db, "2026-05-20", "CN_FUND_A", CN, 1000.0, qty=100, price=10.0)
    _hold(db, "2026-06-20", "CN_FUND_B", CN, 1000.0, qty=100, price=10.0)
    assert _boundary_by_asset(db, date(2026, 6, 30), today=TODAY)["CN_FUND_A"]["market_value"] == 1000.0
