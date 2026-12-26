"""Holdings writers store native value, rate and rate date (docs/api-specs/native-values.md §B 3-9).

In-memory DuckDB with the real schema; synthetic numbers; no network (the live FX chain is
patched to fail loudly).
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.money import run_rates
from src.services.money.fx import RunRate, RunRates
from src.sync.dsa_sync import _update_from_dsa
from src.sync.fx_revalue import revalue_current_foreign_rows
from src.sync.phases._ingest import _normalize_holdings_df, _upsert_holdings

D = date(2026, 11, 17)
RATES = RunRates({
    "USDCNY": RunRate("USDCNY", 6.6, D, "live:test", "today"),
    "HKDCNY": RunRate("HKDCNY", 0.85, D, "live:test", "today"),
})


@pytest.fixture(autouse=True)
def no_fx_network(monkeypatch):
    monkeypatch.setattr("src.market_data.fetchers.yfinance_fetcher.fetch_live_fx_quotes",
                        lambda: (_ for _ in ()).throw(AssertionError("no FX fetch in a writer")))


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    yield conn
    conn.close()


def put(db, snap, asset, source, *, qty=10.0, price=100.0, native=1000.0, mv=6700.0,
        rate=6.7, fx_date=date(2026, 11, 14), currency="USD", shadow=False):
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
        "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate, "
        "fx_date) VALUES (?, ?, ?, ?, ?, ?, ?, 'T', ?, ?, ?, ?, ?)",
        [snap, asset, asset, qty, price, mv, currency, source, shadow, native, rate, fx_date])


def row(db, snap, asset, source):
    r = db.execute(
        "SELECT CAST(market_value AS DOUBLE), CAST(market_value_native AS DOUBLE), "
        "CAST(fx_rate AS DOUBLE), fx_date, CAST(market_price_unit AS DOUBLE) FROM holdings "
        "WHERE snapshot_date = ? AND asset_id = ? AND source_system = ?",
        [snap, asset, source]).fetchone()
    return r


def frame(**cols):
    base = dict(snapshot_date=D, asset_name="X", asset_type=None, quantity=1.0, unit=None,
                cost_price_unit=None, market_price_unit=None, account="T")
    base.update(cols)
    return pd.DataFrame([base])


# §B 3 ─────────────────────────────────────────────────────────────────────────

def test_upsert_converts_foreign_native_and_keeps_cny(db):
    _upsert_holdings(db, frame(asset_id="US_STK_A", currency="USD", source_system="Schwab_CSV",
                               market_value=None, market_value_native=5000.00), rates=RATES)
    _upsert_holdings(db, frame(asset_id="CN_FUND_1", currency="CNY", source_system="CN_Fund_Excel",
                               market_value=1234.5), rates=RATES)
    assert row(db, D, "US_STK_A", "Schwab_CSV")[:4] == (33000.0, 5000.0, 6.6, D)
    assert row(db, D, "CN_FUND_1", "CN_Fund_Excel")[:4] == (1234.5, 1234.5, 1.0, None)


def test_upsert_conflict_updates_native_columns(db):
    df = frame(asset_id="US_STK_A", currency="USD", source_system="Schwab_CSV",
               market_value=None, market_value_native=5000.00)
    _upsert_holdings(db, df, rates=RATES)
    later = RunRates({"USDCNY": RunRate("USDCNY", 6.5, date(2026, 11, 18), "live:test", "today")})
    _upsert_holdings(db, df, rates=later)
    assert row(db, D, "US_STK_A", "Schwab_CSV")[:4] == (32500.0, 5000.0, 6.5, date(2026, 11, 18))


def test_old_caller_foreign_row_keeps_value_with_unknown_native(db, caplog):
    _upsert_holdings(db, frame(asset_id="X_USD", currency="USD", source_system="Adapter_X",
                               market_value=700.0), rates=RATES)
    assert row(db, D, "X_USD", "Adapter_X")[:4] == (700.0, None, None, None)
    assert "no native" in caplog.text


def test_normalize_carries_native_and_fills_cny(db):
    hook = pd.DataFrame([{"asset_id": "US_STK_A", "quantity": 1, "market_price_unit": 5,
                          "market_value": None, "market_value_native": 5.0, "snapshot_date": D}])
    out = _normalize_holdings_df(hook, "Schwab_CSV")
    assert out.iloc[0]["market_value_native"] == 5.0 and pd.isna(out.iloc[0]["market_value"])
    cny = _normalize_holdings_df(pd.DataFrame([{"asset_id": "CN_FUND_1", "market_value": 9.5,
                                                "snapshot_date": D}]), "CN_Fund_Excel")
    assert cny.iloc[0]["market_value_native"] == 9.5


# §B 4 ─────────────────────────────────────────────────────────────────────────

def test_config_fallback_run_rate_has_no_date_and_warns(db):
    rates = run_rates.ensure_run_rates(db)  # empty fx_daily, no live quote → configured fallback
    assert {r.basis for r in rates.rates.values()} == {"config_fallback"}
    _upsert_holdings(db, frame(asset_id="US_STK_A", currency="USD", source_system="Schwab_CSV",
                               market_value=None, market_value_native=100.0), rates=rates)
    value, native, rate, rate_date, _ = row(db, D, "US_STK_A", "Schwab_CSV")
    assert rate_date is None and rate == pytest.approx(rates.rates["USDCNY"].rate)
    info, warnings = run_rates.run_rate_messages(rates)
    assert info.startswith("FX for this sync: USD/CNY")
    assert any("configured fallback" in w for w in warnings)


def test_sync_resolves_once_at_p2_start_and_records_lines(db):
    from src.sync.orchestrator import _dispatch_phase2_readers
    from src.sync.phases._common import SyncResult

    db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 6.6, 'live:yfinance')", [date.today()])
    result = SyncResult(success=True)
    with patch("src.financial_analysis.flow_coverage.extend_flow_coverage",
               return_value={"status": "skipped"}):
        _dispatch_phase2_readers(db, {}, result)
    assert result.run_rates.rates["USDCNY"].rate == 6.6
    assert result.run_rates.rates["USDCNY"].basis == "today"
    assert any(m.startswith("FX for this sync: USD/CNY 6.6000") and "live" in m
               for m in result.info_messages)
    # HKD has no stored row → configured fallback, said as a warning; the sync goes on
    assert any("HKD/CNY" in w and "configured fallback" in w for w in result.warnings)


# §B 5 ─────────────────────────────────────────────────────────────────────────

def _scene(db):
    put(db, "2026-11-10", "US_STK_GOOG", "Schwab_CSV")                 # superseded, active
    put(db, "2026-11-17", "US_STK_GOOG", "Schwab_CSV")                 # current
    put(db, "2026-11-17", "US_STK_GOOG", "PIS")                        # legacy, same code
    put(db, "2026-11-17", "US_STK_GOOG", "Broker_IBKR", qty=5, native=500.0, mv=3350.0,
        shadow=True)                                                    # current, shadowed
    db.execute("INSERT INTO market_daily (code, date, close, data_source) "
               "VALUES ('GOOG', '2026-11-18', 110, 'test')")


def test_dsa_reprices_current_row_only(db):
    _scene(db)
    assert _update_from_dsa(db, RATES) == 1
    assert row(db, "2026-11-17", "US_STK_GOOG", "Schwab_CSV") == (7260.0, 1100.0, 6.6, D, 110.0)
    assert row(db, "2026-11-10", "US_STK_GOOG", "Schwab_CSV")[0] == 6700.0
    assert row(db, "2026-11-17", "US_STK_GOOG", "PIS")[0] == 6700.0
    assert row(db, "2026-11-17", "US_STK_GOOG", "Broker_IBKR")[0] == 3350.0
    # The shadowed current broker row is revalued at the run rate (row 9), price unchanged
    assert revalue_current_foreign_rows(db, RATES) == 1
    assert row(db, "2026-11-17", "US_STK_GOOG", "Broker_IBKR") == (3300.0, 500.0, 6.6, D, 100.0)
    assert row(db, "2026-11-10", "US_STK_GOOG", "Schwab_CSV")[0] == 6700.0


def test_dsa_rate_change_alone_triggers_reprice(db):
    put(db, "2026-11-17", "US_STK_GOOG", "Schwab_CSV", price=110.0, native=1100.0, mv=7370.0)
    db.execute("UPDATE holdings SET price_updated_at = '2026-11-18'")
    db.execute("INSERT INTO market_daily (code, date, close, data_source) "
               "VALUES ('GOOG', '2026-11-18', 110, 'test')")
    assert _update_from_dsa(db, RATES) == 1
    assert row(db, "2026-11-17", "US_STK_GOOG", "Schwab_CSV")[:3] == (7260.0, 1100.0, 6.6)
    assert _update_from_dsa(db, RATES) == 0  # idempotent once the rate matches


# §B 6 and principle 4 ─────────────────────────────────────────────────────────

def test_revalue_cash_current_row_only(db):
    put(db, "2026-11-10", "CASH_USD", "Schwab_CSV", qty=1, price=1000.0)
    put(db, "2026-11-17", "CASH_USD", "Schwab_CSV", qty=1, price=1000.0)
    assert revalue_current_foreign_rows(db, RATES) == 1
    assert row(db, "2026-11-17", "CASH_USD", "Schwab_CSV")[:3] == (6600.0, 1000.0, 6.6)
    assert row(db, "2026-11-10", "CASH_USD", "Schwab_CSV")[:3] == (6700.0, 1000.0, 6.7)


def test_superseded_row_keeps_its_value_across_later_syncs(db):
    """A later sync at a new rate restates neither an older snapshot nor a sold asset's last row."""
    put(db, "2026-11-10", "US_STK_GOOG", "Schwab_CSV")                     # superseded, active
    put(db, "2026-11-17", "US_STK_GOOG", "Schwab_CSV")                     # current
    put(db, "2026-10-01", "US_STK_SOLD", "Schwab_CSV", shadow=True)        # left the source
    put(db, "2026-03-01", "US_STK_OLD", "Schwab_CSV", native=1000.0, mv=1000.0, rate=None,
        fx_date=None, shadow=True)                                          # A2 case 4, unrepaired
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES "
               "('GOOG', '2026-11-18', 110, 't'), ('SOLD', '2026-11-18', 50, 't')")
    before = db.execute("SELECT snapshot_date, asset_id, market_value FROM holdings "
                        "WHERE NOT (asset_id = 'US_STK_GOOG' AND snapshot_date = '2026-11-17') "
                        "ORDER BY 1, 2").fetchall()
    for rate, day in ((6.6, D), (6.4, date(2026, 11, 18))):
        rates = RunRates({"USDCNY": RunRate("USDCNY", rate, day, "live:test", "today")})
        _update_from_dsa(db, rates)
        revalue_current_foreign_rows(db, rates)
    after = db.execute("SELECT snapshot_date, asset_id, market_value FROM holdings "
                       "WHERE NOT (asset_id = 'US_STK_GOOG' AND snapshot_date = '2026-11-17') "
                       "ORDER BY 1, 2").fetchall()
    assert after == before
    assert row(db, "2026-11-17", "US_STK_GOOG", "Schwab_CSV")[:3] == (7040.0, 1100.0, 6.4)


# §B 7 ─────────────────────────────────────────────────────────────────────────

def test_consolidated_native_and_sum_after_revalue(db):
    from src.sync.phases._shadow import _consolidate_coauthority_holdings
    from src.validation.data_integrity_gate import _check_consolidated_equals_sum
    from src.validation.fx_checks import check_holdings_native_value_consistency

    for source, native in (("Schwab_CSV", 1000.10), ("Broker_IBKR", 2000.07)):
        _upsert_holdings(db, frame(asset_id="US_STK_SGOV", currency="USD", source_system=source,
                                   quantity=native / 100, market_price_unit=100.0,
                                   market_value=None, market_value_native=native), rates=RATES)
    assert _consolidate_coauthority_holdings(db, as_of_date=D) == 2
    cons = row(db, D, "US_STK_SGOV", "Consolidated")
    assert cons[1] == pytest.approx(3000.17) and cons[2:4] == (6.6, D)
    assert cons[0] == pytest.approx(6600.66 + 13200.46)  # Σ broker market_value
    later = RunRates({"USDCNY": RunRate("USDCNY", 6.5, date(2026, 11, 18), "live:test", "today")})
    assert revalue_current_foreign_rows(db, later) == 3   # Consolidated + both shadowed brokers
    assert _check_consolidated_equals_sum(db).passed
    assert check_holdings_native_value_consistency(db).passed


# §B 8 ─────────────────────────────────────────────────────────────────────────

def test_one_sync_two_foreign_readers_one_rate(db):
    from src.sources.hooks.ibkr import ibkr_holdings_from_flex
    from src.sources.hooks.rsu import derive_rsu_holdings
    from src.sources.hooks.schwab import schwab_holdings_from_csv
    from src.sync.phases._post_reader import _update_rsu_prices_from_external_sources

    schwab = schwab_holdings_from_csv(_schwab_positions(), {"positions_date": D})
    ibkr = ibkr_holdings_from_flex(pd.DataFrame(), _ibkr_metadata())
    rsu = derive_rsu_holdings(_rsu_ledger(), {"snapshot_date": D.isoformat()})
    for df, source in ((schwab, "Schwab_CSV"), (ibkr, "Broker_IBKR"), (rsu, "RSU_Excel")):
        _upsert_holdings(db, _normalize_holdings_df(df, source), rates=RATES)
    db.execute("INSERT INTO market_daily (code, date, close, data_source) "
               "VALUES ('VTI', '2026-11-17', 210, 'test')")
    _update_from_dsa(db, RATES)
    revalue_current_foreign_rows(db, RATES)
    with patch("src.market_data.service.MarketDataService.get_realtime_quote",
               return_value=SimpleNamespace(price=150.0)):
        assert _update_rsu_prices_from_external_sources(db, {}, rates=RATES) == 1
    used = db.execute("SELECT DISTINCT CAST(fx_rate AS DOUBLE), fx_date FROM holdings "
                      "WHERE currency = 'USD'").fetchall()
    assert used == [(6.6, D)]
    assert row(db, D, "RSU_AMZN", "RSU_Excel")[:2] == (1980.0, 300.0)


# §B 9 ─────────────────────────────────────────────────────────────────────────

def _schwab_positions():
    return pd.DataFrame([
        {"Symbol": "VTI", "Qty (Quantity)": "10", "Price": "$200.00",
         "Mkt Val (Market Value)": "$2,000.00", "Cost Basis": "$1,500.00",
         "Gain $ (Gain/Loss $)": "$500.00", "Gain % (Gain/Loss %)": "33.33%",
         "Security Type": "ETFs & Closed End Funds"},
        {"Symbol": "Cash & Cash Investments", "Mkt Val (Market Value)": "$100.00"},
    ])


def _ibkr_metadata():
    post = pd.DataFrame([{"Symbol": "VTI", "Quantity": "5", "MarkPrice": "200",
                          "PositionValueInBase": "1000", "CostBasisPrice": "150",
                          "FifoPnlUnrealized": "250"}])
    crtt = pd.DataFrame([{"CurrencyPrimary": "BASE_SUMMARY", "EndingCash": "300"}])
    return {"flex_sections": {"POST": post, "CRTT": crtt}, "snapshot_date": D.isoformat(),
            "account_id": "U1"}


def _rsu_ledger():
    return pd.DataFrame([{"asset_id": "RSU_AMZN", "quantity": 2.0, "price_usd": 120.0,
                          "transaction_date": date(2026, 8, 1)}])


def test_hooks_emit_native_amounts_without_fx_calls():
    from src.sources.hooks.ibkr import ibkr_holdings_from_flex
    from src.sources.hooks.rsu import derive_rsu_holdings
    from src.sources.hooks.schwab import schwab_holdings_from_csv

    schwab = schwab_holdings_from_csv(_schwab_positions(), {"positions_date": D})
    assert dict(zip(schwab["asset_id"], schwab["market_value_native"])) == {
        "US_ETF_VTI": 2000.0, "CASH_USD": 100.0}  # US_STK_ after normalization
    ibkr = ibkr_holdings_from_flex(pd.DataFrame(), _ibkr_metadata())
    assert dict(zip(ibkr["asset_id"], ibkr["market_value_native"])) == {
        "US_STK_VTI": 1000.0, "CASH_USD": 300.0}
    rsu = derive_rsu_holdings(_rsu_ledger(), {"snapshot_date": D.isoformat()})
    assert rsu.iloc[0]["market_value_native"] == 240.0
    for df in (schwab, ibkr, rsu):
        assert df["market_value"].isna().all()


# §A5 ──────────────────────────────────────────────────────────────────────────

def test_sync_metrics_row_records_fx_used(db):
    import json

    from src.services.sync_metrics_log import record_sync_metrics

    with patch("src.services.sync_metrics_log.headline_metrics", return_value={}), \
            patch("src.services.sync_metrics_log.ledger_input_hashes", return_value={}):
        row_id = record_sync_metrics(db, {}, run_rates=RATES)
    metrics = json.loads(db.execute("SELECT metrics FROM sync_metrics_log WHERE id = ?",
                                    [row_id]).fetchone()[0])
    assert metrics["fx_used"]["USDCNY"] == {"rate": 6.6, "date": "2026-11-17",
                                            "source": "live:test", "basis": "today"}


# Writer 12 ────────────────────────────────────────────────────────────────────

def test_empty_source_tombstones_store_native_zero(db):
    from src.sync.phases._shadow import _tombstone_empty_verified_sources

    put(db, "2026-11-10", "RSU_AMZN", "RSU_Excel")
    put(db, "2026-11-10", "INS_A", "Insurance_Excel", native=50.0, mv=50.0, rate=1.0,
        fx_date=None, currency="CNY")
    assert _tombstone_empty_verified_sources(db, {"RSU_Excel", "Insurance_Excel"},
                                             as_of_date=D) == 2
    assert row(db, D, "RSU_AMZN", "RSU_Excel")[:4] == (0.0, 0.0, None, None)
    assert row(db, D, "INS_A", "Insurance_Excel")[:4] == (0.0, 0.0, 1.0, None)
