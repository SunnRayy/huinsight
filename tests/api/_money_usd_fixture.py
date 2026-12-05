"""Variants of the Tier A synthetic portfolio for the USD-view tests (WS-5b session 1).

Each ``seed_*`` runs ``tests/api/_money_fixture.seed_portfolio`` and then changes only the rows a
test needs (money-conversion-layer.md §A9; worker brief WS-5b "Add only the rows a test needs"):

- ``seed_row_rate``: the current VTI row valued at 6.80 (its own row rate) while today's stored
  rate is 6.60, so its native value and its CNY value ÷ 6.60 differ (the two-sources guard);
- ``seed_missing_native``: the current USD cash row has no native amount;
- ``seed_usd_pending``: the only pending trade is a USD buy of 1,000;
- ``seed_allocations(keep)``: ``current_allocations`` holds only the classes in ``keep``
  (BACKLOG B16: the endpoint used to fail with fewer than two rows).

Synthetic persona numbers only.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from tests.api import _money_fixture as fx

ROW_RATE = 6.80


def seed_row_rate(db, *, with_rates: bool = True) -> None:
    fx.seed_portfolio(db, with_rates=with_rates)
    db.execute(
        "UPDATE holdings SET market_value = ROUND(market_value_native * ?, 2), fx_rate = ? "
        "WHERE asset_id = 'US_STK_VTI' AND snapshot_date = ?", [ROW_RATE, ROW_RATE, fx.FROZEN_TODAY])


def seed_missing_native(db, *, with_rates: bool = True) -> None:
    fx.seed_portfolio(db, with_rates=with_rates)
    db.execute("UPDATE holdings SET market_value_native = NULL "
               "WHERE asset_id = 'CASH_USD' AND snapshot_date = ?", [fx.FROZEN_TODAY])


def seed_usd_pending(db, *, with_rates: bool = True) -> None:
    fx.seed_portfolio(db, with_rates=with_rates)
    db.execute("UPDATE trade_logs SET verification_status = 'verified'")
    db.execute(
        "INSERT INTO trade_logs (id, log_date, asset_id, asset_name, action, price, quantity, amount, "
        "currency, verification_status) VALUES (2, ?, 'US_STK_VTI', 'US_STK_VTI', 'BUY', 200, 5, "
        "1000, 'USD', 'pending')", [fx.FROZEN_TODAY])


MANUAL_ENTRY = date(2025, 11, 1)     # its stored rate is set to 7.00 (WS-5b session 2)
MANUAL_RATE = 7.00


def seed_manual(entry: date = MANUAL_ENTRY):
    """A bank bond (balance only, CNY 77,000) with an owner-entered cost of 70,000 and realized
    14,000, entered on ``entry``; the stored rate on MANUAL_ENTRY is 7.00."""
    def seed(db, *, with_rates: bool = True) -> None:
        fx.seed_portfolio(db, with_rates=with_rates)
        db.execute("UPDATE fx_daily SET rate = ? WHERE date = ? AND pair = 'USDCNY'",
                   [MANUAL_RATE, MANUAL_ENTRY])
        db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, "
                   "is_rebalanceable) VALUES ('Bond_Bank', 'Bond_Bank', 'CN Bonds', TRUE)")
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
            "market_price_unit, market_value, currency, account, source_system, is_shadow, "
            "market_value_native, fx_rate) VALUES (?, 'Bond_Bank', 'Bond_Bank', 1, NULL, 77000, 77000, "
            "'CNY', 'T', 'Financial_Summary_Excel', FALSE, 77000, 1.0)", [fx.FROZEN_TODAY])
        db.execute("INSERT INTO manual_asset_pnl (asset_id, cost_basis_cny, realized_pnl_cny, as_of_date) "
                   "VALUES ('Bond_Bank', 70000, 14000, ?)", [entry])
    return seed


class _AllocationFilter:
    """A connection wrapper that drops ``current_allocations`` inserts outside ``keep``."""

    def __init__(self, db, keep) -> None:
        self._db, self._keep = db, set(keep)

    def execute(self, sql, params=None):
        if sql.startswith("INSERT INTO current_allocations") and params and params[0] not in self._keep:
            return None
        return self._db.execute(sql) if params is None else self._db.execute(sql, params)

    def executemany(self, sql, rows):
        return self._db.executemany(sql, rows)


def seed_allocations(keep):
    def seed(db, *, with_rates: bool = True) -> None:
        fx.seed_portfolio(_AllocationFilter(db, keep), with_rates=with_rates)
    return seed


def client_for(monkeypatch, db_path: Path) -> TestClient:
    """A TestClient on ``db_path`` through the real get_db, no network, clock frozen."""
    from src.api.main import app

    fx.isolate(monkeypatch, db_path)
    client = TestClient(app)
    client.get("/performance/movers", params={"window": "30d"})  # warm-up lazy imports
    client.get("/compass/allocation", params={"include_pending": "true"})
    fx.freeze_clock(monkeypatch)
    return client


def current_rows(db_path: Path):
    """``(currency, market_value, market_value_native)`` of the current rows (read-only)."""
    import duckdb

    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        return conn.execute(
            "SELECT currency, CAST(market_value AS DOUBLE), CAST(market_value_native AS DOUBLE) "
            "FROM holdings WHERE is_shadow = FALSE AND snapshot_date = ?", [fx.FROZEN_TODAY]).fetchall()
    finally:
        conn.close()


def window_ratio(code: str = "VTI", window_start: date = date(2026, 10, 21)) -> float:
    """``1 − p_then/p_now`` of the synthetic market_daily path (linear, 2026-09-01 → today)."""
    first, last = {"VTI": (210.0, 220.0), "1": (1.20, 1.25)}[code]
    n = (fx.FROZEN_TODAY - date(2026, 9, 1)).days
    k = (window_start - date(2026, 9, 1)).days
    p_then = round(first + (last - first) * k / n, 4)
    return 1.0 - p_then / last
