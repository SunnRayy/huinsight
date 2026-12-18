"""One rate everywhere, session r1 (docs/api-specs/money-conversion-layer.md A5 rows 1-8, C8, C9).

One stored USDCNY row at 6.60 (today); the live chain is patched to return 7.77 and record
calls. Every moved function computes with 6.60, the live chain records zero calls, and where a
request context exists the figure uses the same rate its envelope reports. C9: the AI view's
lifetime P&L is price-based for a USD row valued at 6.80. Temp in-memory DB; synthetic numbers.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.money.reporting import cny_context
from tests.services.money._fx_helpers import refuse_live_chain, seed_today_rate

STORED = 6.60
ROW_RATE = 6.80   # the rate the USD holdings row was valued at (an older sync)
YESTERDAY = date.today() - timedelta(days=1)


@pytest.fixture
def live_calls(monkeypatch):
    calls: list = []
    refuse_live_chain(monkeypatch, record=calls)
    return calls


def _holding(db, aid, cls, *, qty, cpu, mpu, mv, currency="CNY", source="test"):
    db.execute(
        "INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
        [aid, aid, cls])
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
        "market_price_unit, market_value, currency, source_system, is_shadow, price_updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, FALSE, ?)",
        [YESTERDAY, aid, aid, qty, cpu, mpu, mv, currency, source, datetime.now()])


def _txn(db, aid, kind, qty, price, currency, day):
    db.execute(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, "
        "quantity, price_unit, amount_net, currency, source_system) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'test')",
        [day, aid, aid, kind, qty, price, qty * price, currency])


@pytest.fixture
def db():
    """US_STK_A: USD, 10 @ cost 100, price 120, valued at 6.80; realized 50 USD (sold 5 @ 110).
    CN_FUND_B: CNY, 1000 @ 2.0, price 2.5. CASH_X: cash 5000. BOND_BAL: balance-only 10000."""
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.execute("INSERT INTO taxonomy_classes (id, name, parent_id) VALUES "
                 "(1, 'Equity', NULL), (2, 'US Equity', 1), (3, 'CN Equity', 1), "
                 "(4, 'Cash', NULL), (5, 'CN Bonds', NULL)")
    _holding(conn, "US_STK_A", "US Equity", qty=10, cpu=100.0, mpu=120.0,
             mv=120.0 * 10 * ROW_RATE, currency="USD", source="Schwab_CSV")
    _txn(conn, "US_STK_A", "buy", 15, 100.0, "USD", date(2025, 1, 10))
    _txn(conn, "US_STK_A", "sell", 5, 110.0, "USD", date(2025, 6, 1))
    _holding(conn, "CN_FUND_B", "CN Equity", qty=1000, cpu=2.0, mpu=2.5, mv=2500.0)
    _txn(conn, "CN_FUND_B", "buy", 1000, 2.0, "CNY", date(2025, 2, 1))
    _holding(conn, "CASH_X", "Cash", qty=5000, cpu=1.0, mpu=1.0, mv=5000.0,
             source="Financial_Summary_Excel")
    _holding(conn, "BOND_BAL", "CN Bonds", qty=1, cpu=None, mpu=10000.0, mv=10000.0,
             source="Financial_Summary_Excel")
    seed_today_rate(conn, STORED)
    yield conn
    conn.close()


def _request_ctx(db):
    ctx = cny_context(db)
    ctx.today_rate()  # what the FastAPI dependency does before the route runs
    return ctx


# ── Rows 1-2: engine and /performance/summary ───────────────────────────────

def test_performance_summary_uses_the_envelope_rate(db, live_calls):
    from src.api.routes import performance as perf

    ctx = _request_ctx(db)
    out = asyncio.new_event_loop().run_until_complete(perf.get_performance_summary(
        period="all", exclude_non_balanceable=False, include_non_rebalanceable=True, db=db, ctx=ctx))

    assert out["fx_rate"] == pytest.approx(STORED)
    # USD cost 100 × 10 × 6.60 + CNY 2000 + cash 5000 (balance-only excluded)
    assert out["total_cost_basis"] == pytest.approx(6600.0 + 2000.0 + 5000.0)
    assert out["total_unrealized_pl"] == pytest.approx(20 * 10 * STORED + 500.0)
    assert live_calls == []


# ── Row 3: Brinson ──────────────────────────────────────────────────────────

def test_brinson_uses_stored_rate(db, live_calls):
    from src.financial_analysis.attribution import calculate_portfolio_attribution

    result = calculate_portfolio_attribution(db, ctx=_request_ctx(db))
    equity = next(c for c in result["classes"] if c["class"] == "Equity")
    # (20 × 10 × 6.60 + 500) / (100 × 10 × 6.60 + 2000); at 7.77 it would be 0.2102
    assert equity["portfolio_return"] == pytest.approx((1320.0 + 500.0) / 8600.0, abs=1e-4)  # 4 dp
    assert live_calls == []


# ── Row 4: AI view per-asset semantics (C8 rate, C9 price-based lifetime) ───

def test_wealthos_active_holdings_price_based_lifetime(db, live_calls):
    from src.services.portfolio_semantics import fetch_wealthos_active_holdings

    rows = {r["asset_id"]: r for r in fetch_wealthos_active_holdings(
        db, include_non_rebalanceable=True, ctx=_request_ctx(db))}

    usd = rows["US_STK_A"]
    assert usd["cost_basis"] == pytest.approx(100.0 * 10 * STORED)
    realized = 50.0 * STORED
    # C9: (price − cost) × qty × today's stored rate + realized ...
    assert usd["lifetime_pl"] == pytest.approx((120.0 - 100.0) * 10 * STORED + realized, abs=1e-3)
    # ... not market_value − cost × rate + realized (value-based would book the 6.80 → 6.60 gap)
    assert usd["lifetime_pl"] != pytest.approx(120.0 * 10 * ROW_RATE - 6600.0 + realized, abs=1.0)
    assert usd["unrealized_pct"] == pytest.approx(20.0)
    assert usd["return_pct"] == pytest.approx(round((1320.0 + realized) / 6600.0 * 100, 2))

    # CNY, cash and balance-only rows are unchanged by the rule.
    assert rows["CN_FUND_B"]["lifetime_pl"] == pytest.approx(500.0)
    assert rows["CN_FUND_B"]["cost_basis"] == pytest.approx(2000.0)
    assert rows["CASH_X"]["lifetime_pl"] == 0.0 and rows["CASH_X"]["cost_basis"] == pytest.approx(5000.0)
    bond = rows["BOND_BAL"]
    assert bond["cost_basis"] is None and bond["lifetime_pl"] is None and bond["return_pct"] is None
    assert live_calls == []


# ── Row 5: AI-context export, one context per export ────────────────────────

def test_context_export_uses_one_stored_rate(db, live_calls, monkeypatch):
    import src.services.context_generator as cg_mod

    seen: list = []

    def asset_xirr(_db, rate):
        seen.append(rate)
        return {"by_account": {}, "by_class": {}, "assets": [], "portfolio": None}

    def invested(_db, rate):
        seen.append(rate)
        return {}

    monkeypatch.setattr(cg_mod, "build_asset_xirr", asset_xirr)
    monkeypatch.setattr(cg_mod, "invested_and_xirr", invested)
    gen = cg_mod.MarkdownContextGenerator(db)

    assert gen._get_realized_map(["US_STK_A"])["US_STK_A"] == pytest.approx(50.0 * STORED)
    assert gen._engine_pnl_by_id()["US_STK_A"].cost_basis_cny == pytest.approx(6600.0)
    gen._section_2_4_asset_xirr()
    gen._section_4_holdings_detail()
    assert len(seen) == 2 and all(rate == pytest.approx(STORED) for rate in seen)
    assert gen.ctx.today_rate().basis == "stored"
    assert live_calls == []


# ── Row 6: Compass pending overlay ──────────────────────────────────────────

def test_compass_pending_overlay_uses_envelope_rate(db, live_calls):
    from src.services.compass_allocation import _compute_pending_overlay

    db.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS currency VARCHAR")  # migration V7 column
    db.execute("INSERT INTO trade_logs (id, log_date, asset_id, asset_name, action, amount, currency, "
               "verification_status) VALUES (1, ?, 'US_STK_A', 'US_STK_A', 'BUY', 1000, 'USD', 'pending')",
               [date.today()])
    ctx = _request_ctx(db)
    deltas, count = _compute_pending_overlay(db, {}, ctx)

    assert count == 1
    assert sum(deltas.values()) == pytest.approx(1000.0 * STORED)
    assert ctx.envelope()["fx_rate"] == pytest.approx(STORED)
    assert live_calls == []


# ── Rows 7-8: value-trap scan and loss-review current returns ───────────────

def _loss_db():
    """US_STK_L: cost 200, no unit price, value 100 USD × 10 at 6.60 → −50% at the stored rate
    (−57.5% if the 7.77 live quote were used to back out the price)."""
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    _holding(conn, "US_STK_L", "US Equity", qty=10, cpu=200.0, mpu=0.0, mv=100.0 * 10 * STORED,
             currency="USD", source="Schwab_CSV")
    seed_today_rate(conn, STORED)
    return conn


def test_value_trap_scan_uses_stored_rate(live_calls):
    from src.services.value_trap import scan_value_traps
    from src.services.verification_config import VerificationConfig

    conn = _loss_db()
    try:
        summary = scan_value_traps(conn, VerificationConfig())
        assert summary["evaluated"] == 1 and summary["opened"] == 1
        pct = conn.execute("SELECT unrealized_return_pct FROM value_trap_reviews").fetchone()[0]
        assert float(pct) == pytest.approx(-50.0, abs=0.01)
    finally:
        conn.close()
    assert live_calls == []


def test_loss_review_current_returns_use_stored_rate(live_calls):
    from src.services.loss_review_loop import current_returns
    from src.services.verification_config import VerificationConfig

    conn = _loss_db()
    try:
        out = current_returns(conn, {"US_STK_L"}, VerificationConfig(), date.today())
        assert out["US_STK_L"] == pytest.approx(-50.0, abs=0.01)
        assert current_returns(conn, {"NOT_HELD"}, VerificationConfig(), date.today()) == {}
    finally:
        conn.close()
    assert live_calls == []
