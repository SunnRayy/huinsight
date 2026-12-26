"""Regression tests for recency and verdict filtering in Compass pending overlay (P20 item 3)."""
from __future__ import annotations

from datetime import date, timedelta

from src.services.compass_allocation import build_compass_allocation
from tests.services.money._fx_helpers import refuse_live_chain
from tests.services.test_compass_pending_overlay import _build_db


def test_old_pending_and_judged_trades_excluded_from_overlay(tmp_path, monkeypatch):
    """P20 (3): ancient pre-2026-04-11 pending trades (>30d) and already-judged trades
    (verdict IS NOT NULL) must be excluded from the Compass provisional overlay, while
    recent unsettled unlinked pending trades (<=30d, verdict IS NULL) stay included."""
    refuse_live_chain(monkeypatch)
    today = date.today()
    db = _build_db(tmp_path)
    db.execute("ALTER TABLE trade_logs ADD COLUMN log_date DATE")
    db.execute("ALTER TABLE trade_logs ADD COLUMN verdict VARCHAR")
    db.execute("UPDATE holdings SET snapshot_date = ?", [today - timedelta(days=5)])

    db.execute(
        """
        INSERT INTO trade_logs
            (id, asset_id, action, quantity, price, amount, currency,
             verification_status, linked_transaction_id, log_date, verdict)
        VALUES
            -- Ancient pre-2026-04-11 pending trade: must be excluded
            (20, 'stock1', 'Buy', NULL, NULL, 900000.0, 'CNY', 'pending', NULL, DATE '2026-01-15', NULL),
            -- 31 days old pending trade (past 30d window): must be excluded
            (21, 'stock1', 'Buy', NULL, NULL, 800000.0, 'CNY', 'pending', NULL, ?, NULL),
            -- Recent but already-judged pending trade (verdict set): must be excluded
            (22, 'stock1', 'Buy', NULL, NULL, 700000.0, 'CNY', 'pending', NULL, ?, 'good_call'),
            -- Recent unlinked unsettled pending trade (within 30d, verdict NULL): included
            (23, 'stock1', 'Buy', NULL, NULL, 25000.0, 'CNY', 'pending', NULL, ?, NULL),
            -- Boundary (exactly 30d) unlinked pending_window trade: included
            (24, 'stock1', 'Buy', NULL, NULL, 15000.0, 'CNY', 'pending_window', NULL, ?, NULL)
        """,
        [
            today - timedelta(days=31),
            today - timedelta(days=2),
            today - timedelta(days=3),
            today - timedelta(days=30),
        ],
    )

    res = build_compass_allocation(db, include_pending=True)
    assert res["meta"]["pending_trade_count"] == 2
    eq = next(r for r in res["allocation"] if r["asset_class"] == "Equity (股票)" and r["is_top_level"])
    assert abs(eq["provisional_delta"] - 40_000.0) < 0.01
    assert abs(eq["provisional_value"] - 540_000.0) < 0.01
