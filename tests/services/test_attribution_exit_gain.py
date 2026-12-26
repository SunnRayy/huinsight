"""A full exit's realised gain is a price (and currency) effect, not a residual (backlog B34).

``attribution_fx.asset_effects`` at a close of 0 units: the held formula with ``q1 = 0``, which
no longer depends on the close price once the units reconcile. Temp in-memory DBs, synthetic
numbers, no network (rates are fx_daily rows).
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import attribution as attr
from src.services import attribution_in_r as air
from src.services.attribution import compute_month_raw
from src.services.attribution_fx import RateBook, asset_effects
from tests.services.fx_effect._helpers import make_cfg, rate, trade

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


def _month(db, month=JUNE):
    return {r["asset_id"]: r for r in compute_month_raw(db, month, today=TODAY, exposure=NO_EXPOSURE)}


def _identity_gap(r):
    explained = (r["price_effect"] + (r["fx_effect"] or 0.0) + r["trade_effect"]
                 + r["transfer_effect"] + r["income_effect"] + r["residual"])
    return round(r["mv_end"] - r["mv_start"] - explained, 2)


def _cny_fund(db, sell_price, amount_net, *, tombstone):
    """1,000 units at 1.0 on 05-31; all sold on 06-15. ``tombstone``: a 0-unit snapshot on 06-20
    closes the month, else the 05-31 row is rolled forward to 0 at the boundary."""
    asset = "CN_FUND_SYN"
    _register(db, asset, "China Equity")
    _hold(db, "2026-05-31", asset, "CN_Fund_Excel", 1000, 1.0, currency="CNY")
    trade(db, "2026-06-15", asset, "sell", 1000, sell_price, amount_net, source="CN_Fund_Excel",
          currency="CNY")
    if tombstone:
        _hold(db, "2026-06-20", asset, "CN_Fund_Excel", 0, None, currency="CNY")
    return asset


def _usd_rates(db, month_end=7.2):
    for day, value in (("2026-05-29", 7.0), ("2026-06-10", 7.05), ("2026-06-25", 7.1),
                       ("2026-06-30", month_end)):
        rate(db, day, value)


# ── CNY fund ────────────────────────────────────────────────────────────────

def test_cny_fund_full_exit_at_a_gain_is_a_price_effect(db):
    asset = _cny_fund(db, 1.2, 1200.0, tombstone=True)
    row = _month(db)[asset]
    assert (row["mv_start"], row["mv_end"]) == (1000.0, 0.0)
    assert row["price_effect"] == pytest.approx(200.0)   # 1,000 × (1.2 − 1.0)
    assert row["fx_effect"] == 0.0
    assert row["trade_effect"] == pytest.approx(-1200.0)
    assert row["residual"] == 0.0 and row["dq_flag"] is False
    assert _identity_gap(row) == 0.0


def test_cny_fund_full_exit_at_a_loss_leaves_only_the_fee(db):
    asset = _cny_fund(db, 0.9, 899.0, tombstone=False)  # rolled close; 1.00 redemption fee
    june, july = _month(db), _month(db, JULY)
    row = june[asset]
    assert row["mv_end"] == 0.0
    assert row["price_effect"] == pytest.approx(-100.0)  # 1,000 × (0.9 − 1.0)
    assert row["trade_effect"] == pytest.approx(-899.0)
    assert row["residual"] == pytest.approx(-1.0) and row["dq_flag"] is False  # the fee, as in a partial sale
    assert _identity_gap(row) == 0.0
    assert july[asset]["mv_start"] == 0.0 and july[asset]["price_effect"] == 0.0


def test_units_that_do_not_reconcile_keep_the_gain_in_the_residual(db):
    asset = "CN_FUND_SYN"
    _register(db, asset, "China Equity")
    _hold(db, "2026-05-31", asset, "CN_Fund_Excel", 100000, 1.0, currency="CNY")
    trade(db, "2026-06-15", asset, "sell", 60000, 1.2, 72000.0, source="CN_Fund_Excel", currency="CNY")
    _hold(db, "2026-06-20", asset, "CN_Fund_Excel", 0, None, currency="CNY")  # 40,000 units unexplained
    row = _month(db)[asset]
    assert row["price_effect"] == 0.0                      # no close price to value them at
    assert row["residual"] == pytest.approx(-28000.0) and row["dq_flag"] is True


# ── USD stock ───────────────────────────────────────────────────────────────

def _usd_stock(db, sold, end_qty=None, end_price=None):
    """10 sh at $100 (7.0) on 05-31; ``sold`` sh sold at $105 on 06-25 (7.1); month end 7.2."""
    asset = "US_STK_SYN"
    _register(db, asset)
    _hold(db, "2026-05-31", asset, "Schwab_CSV", 10, 100.0, 7.0)
    trade(db, "2026-06-25", asset, "sell", sold, 105.0, sold * 105.0)  # Schwab: positive qty
    if end_qty is not None:
        _hold(db, "2026-06-30", asset, "Schwab_CSV", end_qty, end_price, 7.2)
    return asset


def test_usd_full_exit_splits_price_at_the_month_end_rate_and_fx(db):
    asset = _usd_stock(db, 10)
    _usd_rates(db)
    row = _month(db)[asset]
    assert row["mv_end"] == 0.0 and row["trade_effect"] == pytest.approx(-1050.0 * 7.1)
    assert row["price_effect"] == pytest.approx(360.0)    # 10 × ($105 − $100) × 7.2
    assert row["fx_effect"] == pytest.approx(95.0)        # 1000 × (7.2 − 7.0) − 1050 × (7.2 − 7.1)
    assert row["residual"] == 0.0 and row["dq_flag"] is False
    assert _identity_gap(row) == 0.0


def test_partial_sale_is_unchanged_and_the_exit_is_its_per_unit_limit(db):
    """4 of 10 sold; 6 held to $110 at 7.2. Sold units: price 4 × $5 × 7.2, currency
    4 × ((105·7.1 − 100·7.0) − $5 × 7.2); held units: 6 × $10 × 7.2 and 6 × 100 × 0.2."""
    asset = _usd_stock(db, 4, end_qty=6, end_price=110.0)
    _usd_rates(db)
    row = _month(db)[asset]
    assert row["mv_end"] == pytest.approx(4752.0)
    assert row["price_effect"] == pytest.approx(4 * 5 * 7.2 + 6 * 10 * 7.2)   # 576
    assert row["fx_effect"] == pytest.approx(4 * 9.5 + 6 * 100 * 0.2)          # 158
    assert row["trade_effect"] == pytest.approx(-420.0 * 7.1)
    assert row["residual"] == 0.0
    # The full exit (previous test) is 10 sold units at the same per-unit figures: 360 and 95.


def test_exit_is_the_limit_of_a_partial_sale():
    """asset_effects directly: selling all but ε units converges on the full exit."""
    book = RateBook(None)
    book._cache.update({("USD", date(2026, 6, 25)): 7.1, ("USD", date(2026, 6, 30)): 7.2})
    start = {"quantity": 10.0, "market_value": 7000.0, "native": 1000.0, "fx_rate": 7.0,
             "currency": "USD", "market_price_unit": 100.0}

    def run(left):
        sold = 10.0 - left
        end = {"quantity": left, "market_value": left * 110.0 * 7.2, "native": left * 110.0,
               "fx_rate": 7.2 if left else None, "currency": "USD", "market_price_unit": None}
        ev = [{"date": date(2026, 6, 25), "type": "sell", "quantity": sold, "price_unit": 105.0,
               "amount_net": sold * 105.0, "currency": "USD", "source_system": "Schwab_CSV"}]
        return asset_effects(start, end, ev, book, source_transition=False, rate_day=date(2026, 6, 30))

    full, near = run(0.0), run(1e-6)
    assert full["exit"] is True and near["exit"] is False
    assert full["price"] == pytest.approx(360.0) and full["fx"] == pytest.approx(95.0)
    assert near["price"] == pytest.approx(full["price"], abs=1e-3)
    assert near["fx"] == pytest.approx(full["fx"], abs=1e-3)
    assert full["trade"] == pytest.approx(-1050.0 * 7.1)


def test_exit_after_a_same_month_buy(db):
    asset = "US_STK_SYN"
    _register(db, asset)
    _hold(db, "2026-05-31", asset, "Schwab_CSV", 10, 100.0, 7.0)
    trade(db, "2026-06-10", asset, "buy", 5, 102.0, -510.0)    # Schwab: negative cash flow
    trade(db, "2026-06-25", asset, "sell", 15, 105.0, 1575.0)
    _usd_rates(db)
    row = _month(db)[asset]
    assert row["mv_end"] == 0.0
    assert row["trade_effect"] == pytest.approx(510.0 * 7.05 - 1575.0 * 7.1)
    assert row["price_effect"] == pytest.approx((1575.0 - 1000.0 - 510.0) * 7.2)        # 468
    assert row["fx_effect"] == pytest.approx(1000 * 0.2 + 510 * 0.15 - 1575 * 0.1)      # 119
    assert row["residual"] == 0.0 and row["dq_flag"] is False


def test_round_trip_within_the_month_is_a_price_effect(db):
    asset = "US_STK_SYN"
    _register(db, asset)
    trade(db, "2026-06-10", asset, "buy", 5, 102.0, -510.0)
    trade(db, "2026-06-25", asset, "sell", 5, 105.0, 525.0)
    _usd_rates(db)
    row = _month(db)[asset]
    assert (row["mv_start"], row["mv_end"]) == (0.0, 0.0)  # no holdings row: the trades' currency
    assert row["price_effect"] == pytest.approx(15.0 * 7.2)
    assert row["fx_effect"] == pytest.approx(510 * 0.15 - 525 * 0.1)
    assert row["residual"] == 0.0


def test_unknown_month_end_rate_keeps_the_currency_effect_unknown(db):
    asset = "US_STK_SYN"
    _register(db, asset)
    _hold(db, "2026-05-31", asset, "Schwab_CSV", 10, 100.0, 7.0)
    trade(db, "2026-06-10", asset, "sell", 10, 105.0, 1050.0)
    rate(db, "2026-05-29", 7.0)
    rate(db, "2026-06-10", 7.1)  # nothing within 5 days of 06-30
    row = _month(db)[asset]
    assert row["fx_effect"] is None                       # unknown, never 0
    assert row["price_effect"] == pytest.approx(1050.0 * 7.1 - 7000.0)  # the combined term
    assert row["residual"] == 0.0


def test_usd_store_exit_is_a_price_effect_in_usd(db):
    asset = _usd_stock(db, 10)
    _usd_rates(db)
    rows = {r["asset_id"]: r for r in air.compute_month_raw_in_r(db, JUNE, "USD", today=TODAY,
                                                                exposure=NO_EXPOSURE)}
    row = rows[asset]
    assert (row["mv_start"], row["mv_end"]) == (1000.0, 0.0)
    assert row["price_effect"] == pytest.approx(50.0) and row["fx_effect"] == 0.0
    assert row["residual"] == 0.0
