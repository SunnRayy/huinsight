"""One rate everywhere, session r2 (docs/api-specs/money-conversion-layer.md A5 rows 9-12, C8).

One stored USDCNY row at 6.60 (today); the live chain is patched to return 7.77 and record
calls. North Star flows, RSU contributions, RSU realized gains and portfolio XIRR compute with
6.60, the live chain records zero calls, and a passed context's envelope reports the same rate.
RSU realized gains label the rate from ``TodayRate``. Temp in-memory DBs; synthetic numbers.
The C10 guard (empty allowlist, wrapper deleted) lives in tests/scripts/test_check_live_rate_calls.py.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.money.reporting import cny_context
from tests.services.money._fx_helpers import refuse_live_chain, seed_today_rate

STORED = 6.60
TODAY = date.today()


@pytest.fixture
def live_calls(monkeypatch):
    calls: list = []
    refuse_live_chain(monkeypatch, record=calls)
    return calls


def _db(seed: bool = True) -> DatabaseConnector:
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    if seed:
        seed_today_rate(conn, STORED)
    return conn


def _tx(conn, day, asset_id, kind, amount, currency="USD", source="test", qty=None, price=None) -> int:
    conn.execute(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
        "price_unit, amount_net, amount_gross, currency, source_system, is_provisional) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, FALSE)",
        [day, asset_id, asset_id, kind, qty, price, amount, amount, currency, source])
    return conn.execute(
        "SELECT id FROM transactions WHERE asset_id = ? AND transaction_type = ? ORDER BY id DESC LIMIT 1",
        [asset_id, kind]).fetchone()[0]


def _request_ctx(db):
    ctx = cny_context(db)
    ctx.today_rate()  # what the FastAPI dependency does before the route runs
    return ctx


def _tag_amount(conn, asset_id):
    """The stored tag amount of the row whose natural key names ``asset_id``."""
    return float(conn.execute("SELECT amount_cny FROM cash_flow_tags WHERE source_row_key LIKE ?",
                              [f"%|{asset_id}|%"]).fetchone()[0])


# ── Row 9: North Star flows (8 sites) ───────────────────────────────────────

def test_north_star_read_paths_use_stored_rate(live_calls):
    from src.services import north_star_flows as nsf

    conn = _db()
    try:
        tx_in = _tx(conn, TODAY, "US_STK_IN", "transfer_in", 1000.0)
        _tx(conn, TODAY, "RSU_V", "vest", 2000.0)
        assert nsf.classify_flows_heuristic(conn, dry_run=True)["would_tag"] == 1  # R3 rsu_vest

        unc = {r["source_row_key"]: r for r in nsf.list_unclassified_flows(conn)}
        assert unc[str(tx_in)]["amount"] == pytest.approx(1000.0 * STORED)
        status = nsf.flow_contamination_status(conn)
        assert status["has_large_untagged_inflow"] is False and status["unclassified_count"] == 2

        nsf.classify_flows_heuristic(conn)  # writes the R3 tag at the stored rate
        assert _tag_amount(conn, "RSU_V") == pytest.approx(2000.0 * STORED)
        classified = nsf.list_classified_flows(conn)
        assert [r["amount"] for r in classified] == [pytest.approx(2000.0 * STORED)]
        metrics = nsf.contribution_metrics(conn)
        assert metrics["trailing_12m_sum"] == pytest.approx(2000.0 * STORED)
        assert metrics["unclassified_count"] == 1
    finally:
        conn.close()
    assert live_calls == []


def test_north_star_manual_tags_store_amount_at_stored_rate(live_calls):
    from src.services import north_star_flows as nsf

    conn = _db()
    try:
        one = _tx(conn, TODAY, "US_STK_ONE", "transfer_in", 100.0)
        two = _tx(conn, TODAY, "US_STK_TWO", "transfer_in", 300.0)
        nsf.tag_flow_manual(conn, "transactions", str(one), "external_contribution")
        assert _tag_amount(conn, "US_STK_ONE") == pytest.approx(100.0 * STORED)
        out = nsf.tag_flows_bulk(conn, [{"source_table": "transactions", "source_row_key": str(two)}],
                                 "income_reinvested")
        assert out == {"tagged": 1, "not_found": 0}
        assert _tag_amount(conn, "US_STK_TWO") == pytest.approx(300.0 * STORED)
    finally:
        conn.close()
    assert live_calls == []


def test_contributions_summary_one_rate_incl_rsu(live_calls):
    """One context for the whole payload: tag sums and the RSU block use the envelope's rate."""
    import json

    from src.services import north_star_flows as nsf

    conn = _db()
    try:
        month = TODAY.replace(day=1)
        conn.execute("INSERT INTO income_expense_monthly (record_key, transaction_date, payload) VALUES (?, ?, ?)",
                     ["ie_0", month, json.dumps({"投资理财_股票基金_天天基金": 1000.0})])
        _tx(conn, month, "RSU_KEEP", "vest", 500.0, source="RSU_Excel", qty=5.0, price=100.0)
        nsf.classify_flows_heuristic(conn)
        ctx = _request_ctx(conn)
        out = nsf.contributions_summary(conn, ctx=ctx)

        assert out["by_classification"]["external_contribution"] == pytest.approx(500.0 * STORED)
        assert out["trailing_12m_sum"] == pytest.approx(500.0 * STORED)
        assert out["rsu"]["vest_gross_ttm"] == pytest.approx(500.0 * STORED)
        assert out["rsu"]["retained_ttm"] == pytest.approx(5.0 * 100.0 * STORED)
        assert ctx.envelope()["fx_rate"] == pytest.approx(STORED)
    finally:
        conn.close()
    assert live_calls == []


# ── Row 10: RSU contributions ───────────────────────────────────────────────

def test_rsu_contributions_use_stored_rate(live_calls):
    from src.services.rsu_contributions import rsu_retained_ttm, rsu_vest_gross_ttm

    conn = _db()
    try:
        _tx(conn, "2025-03-15", "RSU_A", "vest", 1000.0, source="RSU_Excel", qty=10.0, price=100.0)
        assert rsu_vest_gross_ttm(conn, "2025-01", "2025-12") == pytest.approx(1000.0 * STORED)
        assert rsu_retained_ttm(conn, "2025-01", "2025-12")["retained_cny"] == pytest.approx(1000.0 * STORED)
    finally:
        conn.close()
    assert live_calls == []


# ── Row 11: RSU realized gains, rate and label from TodayRate ───────────────

def _rsu_gain_db(seed=True, day=None):
    conn = _db(seed=False)
    if seed:
        seed_today_rate(conn, STORED, day=day)
    _tx(conn, "2025-01-01", "RSU_G", "vest", 1000.0, source="RSU_Excel", qty=10.0, price=100.0)
    _tx(conn, "2025-05-01", "RSU_G", "sell", -1500.0, source="RSU_Excel", qty=-10.0, price=150.0)
    return conn


def test_rsu_realized_gains_stored_label(live_calls):
    from src.services.rsu_realized_gains import rsu_realized_gains_by_month

    conn = _rsu_gain_db()
    try:
        out = rsu_realized_gains_by_month(conn)
    finally:
        conn.close()
    assert out["fx_rate"] == pytest.approx(STORED)
    assert out["total_gain_cny"] == pytest.approx(500.0 * STORED)
    assert out["fx_rate_source"] == f"stored fx_daily {TODAY} (FRED:DEXCHUS)"
    assert out["fx_rate_is_fallback"] is False
    assert live_calls == []


def test_rsu_realized_gains_stale_and_fallback_labels(live_calls):
    from src.data_manager.currency_converter import get_default_usd_cny_rate
    from src.services.rsu_realized_gains import rsu_realized_gains_by_month

    stale_day = TODAY - timedelta(days=9)
    conn = _rsu_gain_db(day=stale_day)
    try:
        stale = rsu_realized_gains_by_month(conn)
    finally:
        conn.close()
    assert stale["fx_rate"] == pytest.approx(STORED) and stale["fx_rate_is_fallback"] is False
    assert stale["fx_rate_source"].startswith(f"stored fx_daily {stale_day} (FRED:DEXCHUS)")
    assert "stale" in stale["fx_rate_source"]

    conn = _rsu_gain_db(seed=False)
    try:
        fallback = rsu_realized_gains_by_month(conn)
        explicit = rsu_realized_gains_by_month(conn, fx_rate=7.1)
    finally:
        conn.close()
    assert fallback["fx_rate"] == pytest.approx(get_default_usd_cny_rate())
    assert fallback["fx_rate_is_fallback"] is True and "NOT an authoritative" in fallback["fx_rate_source"]
    # The explicit --fx-rate path is unchanged.
    assert explicit["fx_rate"] == 7.1 and explicit["fx_rate_source"] == "caller-supplied (--fx-rate)"
    assert explicit["fx_rate_is_fallback"] is False
    assert live_calls == []


# ── Row 12: portfolio XIRR (integrity-gate path) ────────────────────────────

def _xirr_db(seed=True):
    conn = _db(seed=seed)
    year_ago = TODAY - timedelta(days=365)
    _tx(conn, year_ago, "US_STK_X", "buy", 1000.0, source="Schwab_CSV")
    _tx(conn, year_ago, "CN_FUND_Y", "buy", 700.0, currency="CNY", source="CN_Fund_Excel")
    for aid, qty, price, mv, cur in (("US_STK_X", 10.0, 110.0, 1.0, "USD"), ("CN_FUND_Y", 1.0, 770.0, 770.0, "CNY")):
        conn.execute("INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
                     "market_value, currency, source_system, is_shadow) VALUES (?, ?, ?, ?, ?, ?, ?, 'test', FALSE)",
                     [TODAY, aid, aid, qty, price, mv, cur])
    return conn, year_ago


def test_portfolio_xirr_uses_stored_rate(live_calls):
    from src.financial_analysis.xirr import calculate_portfolio_xirr, calculate_xirr

    conn, year_ago = _xirr_db()
    try:
        got = calculate_portfolio_xirr(conn)
    finally:
        conn.close()
    want = calculate_xirr([(year_ago, -1000.0 * STORED), (year_ago, -700.0),
                           (TODAY, 10 * 110.0 * STORED + 770.0)])
    assert got == pytest.approx(want)
    assert live_calls == []


def test_portfolio_xirr_config_fallback_warns(live_calls, caplog):
    from src.data_manager.currency_converter import get_default_usd_cny_rate
    from src.financial_analysis.xirr import calculate_portfolio_xirr, calculate_xirr

    conn, year_ago = _xirr_db(seed=False)
    try:
        with caplog.at_level(logging.WARNING, logger="src.financial_analysis.xirr"):
            got = calculate_portfolio_xirr(conn)
    finally:
        conn.close()
    rate = get_default_usd_cny_rate()
    want = calculate_xirr([(year_ago, -1000.0 * rate), (year_ago, -700.0), (TODAY, 1100.0 * rate + 770.0)])
    assert got == pytest.approx(want)
    assert any("configured fallback" in r.getMessage() for r in caplog.records)
    assert live_calls == []
