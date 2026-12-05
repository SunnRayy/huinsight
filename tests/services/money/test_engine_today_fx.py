"""P&L engine rate source (docs/api-specs/money-conversion-layer.md A3, A5 row 1).

``compute_portfolio_pnl`` uses ``scope.today_fx`` → ``ctx.usd_cny_today()``: the newest
stored USDCNY row, else the configured fallback. The live chain is never called (patched to
return 7.77 and record calls). Temp in-memory DB with the full schema; synthetic rates.
"""
from __future__ import annotations

from datetime import date

import pytest

import src.services.pnl.engine as engine
from src.data_manager.currency_converter import get_default_rate
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.money.reporting import CurrencyChoice, build_context
from src.services.pnl.models import Scope
from tests.services.money._fx_helpers import put, refuse_live_chain


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    yield conn
    conn.close()


@pytest.fixture
def live_calls(monkeypatch):
    calls: list = []
    refuse_live_chain(monkeypatch, record=calls)
    return calls


def test_newest_stored_row_wins(db, live_calls):
    put(db, "2026-11-12", "USDCNY", 6.70, "FRED:DEXCHUS")
    put(db, "2026-11-13", "USDCNY", 6.68, "live:yfinance")
    put(db, "2026-11-13", "HKDCNY", 0.86, "live:yfinance")

    result = engine.compute_portfolio_pnl(db, scope=Scope())

    assert result.today_fx == pytest.approx(6.68)
    assert live_calls == []


def test_empty_store_uses_config_fallback_not_live(db, live_calls):
    result = engine.compute_portfolio_pnl(db, scope=Scope())

    assert result.today_fx == pytest.approx(get_default_rate("USDCNY"))
    assert result.today_fx != pytest.approx(7.77)
    assert live_calls == []


def test_scope_override_beats_store(db, live_calls):
    put(db, "2026-11-13", "USDCNY", 6.68, "FRED:DEXCHUS")

    result = engine.compute_portfolio_pnl(db, scope=Scope(today_fx=7.1))

    assert result.today_fx == pytest.approx(7.1)
    assert live_calls == []


def test_db_without_fx_table_uses_config_fallback(live_calls):
    import duckdb

    conn = duckdb.connect(":memory:")
    try:
        assert engine._resolve_today_fx(conn) == pytest.approx(get_default_rate("USDCNY"))
    finally:
        conn.close()
    assert live_calls == []


def test_request_context_rate_is_the_engine_rate(db, live_calls):
    """C8: the engine computes with the same rate the request's envelope reports."""
    put(db, "2026-11-20", "USDCNY", 6.60, "FRED:DEXCHUS")
    ctx = build_context(db, CurrencyChoice("CNY", "default"), today=date(2026, 11, 22))

    result = engine.compute_portfolio_pnl(db, scope=Scope(), ctx=ctx)

    assert result.today_fx == pytest.approx(6.60)
    assert ctx.envelope()["fx_rate"] == pytest.approx(result.today_fx)
    assert ctx.envelope()["currency_meta"]["fx_basis"] == "stored"
    assert live_calls == []
