"""Attribution counts each real trade once: legacy 'AIA' copies are not events (backlog B37).

The deprecated AI-advisor trade-log import ('AIA') left provisional CNY copies of Schwab_CSV
trades in ``transactions``, some imported twice. ``attribution._month_transactions`` (CNY and
USD stores, read-time dq reason) skips legacy sources and provisional rows, as the P&L engine
does. Temp in-memory DBs, synthetic numbers, no network (rates are fx_daily rows).
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import attribution as attr
from src.services import attribution_in_r as air
from src.services.attribution import _derive_dq_reason, _month_transactions, compute_month_raw
from tests.services.fx_effect._helpers import make_cfg, rate, trade

JUNE = date(2026, 6, 1)
TODAY = date(2026, 11, 17)
NO_EXPOSURE = make_cfg("us_brokers")  # no estimate groups
COAUTH = frozenset({"Schwab_CSV", "Broker_IBKR"})
ASSET = "US_STK_SYN"


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.run_migrations()
    with patch.object(attr, "_coauthority_sources", return_value=COAUTH):
        yield conn
    conn.close()


def _register(db, asset_id=ASSET):
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
               [asset_id, asset_id, "US Equity"])


def _hold(db, snap, qty, price, rate_value, asset=ASSET, source="Schwab_CSV"):
    native = qty * price
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
        "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate) "
        "VALUES (?, ?, ?, ?, ?, ?, 'USD', 'T', ?, FALSE, ?, ?)",
        [snap, asset, asset, qty, price, round(native * rate_value, 2), source, native, rate_value])


def _aia(db, day, ttype, qty, cny_price, *, provisional=True, asset=ASSET):
    """An AIA row as stored: 'Sell'/'Buy' (mixed case), CNY price, magnitude-only amount."""
    db.execute(
        "INSERT INTO transactions (transaction_date, asset_id, transaction_type, quantity, price_unit, "
        "amount_gross, amount_net, commission_fee, currency, source_system, is_provisional) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'CNY', 'AIA', ?)",
        [day, asset, ttype, qty, cny_price, qty * cny_price, qty * cny_price, provisional])


def _rates(db):
    for day, value in (("2026-05-29", 7.0), ("2026-06-10", 7.05), ("2026-06-25", 7.1), ("2026-06-30", 7.2)):
        rate(db, day, value)


def _full_exit_with_two_aia_copies(db):
    """10 sh at $100 (7.0) on 05-31; Schwab sells all 10 at $105 on 06-25 (7.1); the AIA
    import holds the same sale twice, at the CNY price 105 × 7.1 = 745.5."""
    _register(db)
    _hold(db, "2026-05-31", 10, 100.0, 7.0)
    trade(db, "2026-06-25", ASSET, "sell", 10, 105.0, 1050.0)  # Schwab_CSV, USD
    _aia(db, "2026-06-25", "Sell", 10, 745.5)
    _aia(db, "2026-06-25", "Sell", 10, 745.5)
    _rates(db)


def test_month_events_skip_aia_copies_and_provisional_rows(db):
    _full_exit_with_two_aia_copies(db)
    _aia(db, "2026-06-26", "Sell", 1, 750.0, provisional=False)  # legacy source alone is enough
    trade(db, "2026-06-27", ASSET, "buy", 1, 100.0, -100.0, source="Broker_IBKR")
    db.execute("UPDATE transactions SET is_provisional = TRUE WHERE source_system = 'Broker_IBKR'")
    events = _month_transactions(db, ASSET, JUNE, date(2026, 6, 30))
    assert [(e["source_system"], e["type"], e["quantity"]) for e in events] == [("Schwab_CSV", "sell", 10.0)]


def test_full_exit_counts_the_sale_once_and_closes_clean(db):
    _full_exit_with_two_aia_copies(db)
    row = {r["asset_id"]: r for r in compute_month_raw(db, JUNE, today=TODAY, exposure=NO_EXPOSURE)}[ASSET]
    assert (row["mv_start"], row["mv_end"]) == (7000.0, 0.0)
    assert row["trade_effect"] == pytest.approx(-1050.0 * 7.1)  # once, not three times
    assert row["price_effect"] == pytest.approx(360.0)            # B34 exit rule applies: 10 × $5 × 7.2
    assert row["fx_effect"] == pytest.approx(95.0)                # 1000 × 0.2 − 1050 × 0.1
    assert row["residual"] == 0.0 and row["dq_flag"] is False
    assert len(row["events"]) == 1


def test_usd_store_counts_the_sale_once(db):
    _full_exit_with_two_aia_copies(db)
    rows = {r["asset_id"]: r for r in air.compute_month_raw_in_r(db, JUNE, "USD", today=TODAY,
                                                                   exposure=NO_EXPOSURE)}
    row = rows[ASSET]
    assert row["mv_end"] == 0.0
    assert row["trade_effect"] == pytest.approx(-1050.0)
    assert row["residual"] == pytest.approx(0.0, abs=0.01) and row["dq_flag"] is False


def test_dq_reason_ignores_aia_rows_after_the_close_snapshot(db):
    """A close snapshot 06-10 and only an AIA row after it: not snapshot_lag (no reader trade
    is missing from the close), the stale close date is the reason."""
    _register(db)
    _hold(db, "2026-05-31", 10, 100.0, 7.0)
    _hold(db, "2026-06-10", 10, 100.0, 7.05)
    _aia(db, "2026-06-20", "Sell", 10, 705.0)
    _rates(db)
    detail = _derive_dq_reason(db, ASSET, JUNE)["dq_detail"]
    assert detail["kind"] == "stale_end_snapshot"
    assert detail["post_snapshot_tx_count"] == 0
