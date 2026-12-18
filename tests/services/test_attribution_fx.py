"""Monthly Attribution currency split (Program DCY WS-3c; docs/api-specs/fx-effect.md A7, C7).

Temp in-memory DBs, synthetic persona numbers, no network (rates are fx_daily rows).
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import attribution as attr
from src.services.attribution import (
    _derive_dq_reason,
    compute_month,
    compute_month_raw,
    get_asset_history,
    get_monthly,
    get_summary,
    recompute_after_sync,
)
from src.services.attribution_fx import RECOMPUTE_FLAG
from tests.services.fx_effect._helpers import holding, make_cfg, payload, rate, trade

JUNE = date(2026, 6, 1)
TODAY = date(2026, 11, 17)
NO_EXPOSURE = make_cfg("us_brokers")  # no estimate groups


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.run_migrations()
    yield conn
    conn.close()


def _register(db, asset_id, asset_class="US Equity"):
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
               [asset_id, asset_id, asset_class])


def _usd_month(db, *, end_rate=7.2, trade_rate=True, asset="US_STK_SYN"):
    """ADR-030 persona: 10 sh @ $100 at 7.0 → buy 5 @ $110 at 7.1 → 15 sh @ $120 at 7.2."""
    _register(db, asset)
    holding(db, "2026-05-31", asset, "Schwab_CSV", qty=10, native=1000.0, rate_value=7.0, shadow=True)
    if end_rate is None:  # native known, rate unknown: market_value set by hand
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, currency, account, "
            "source_system, is_shadow, market_value_native) VALUES "
            "('2026-06-30', ?, 15, 12960.0, 'USD', 'T', 'Schwab_CSV', FALSE, 1800.0)", [asset])
    else:
        holding(db, "2026-06-30", asset, "Schwab_CSV", qty=15, native=1800.0, rate_value=end_rate)
    trade(db, "2026-06-10", asset, "buy", 5, 110.0, -550.0)  # Schwab: cash-flow signed
    if trade_rate:
        rate(db, "2026-06-10", 7.1)


def _row(rows, asset_id):
    return next(r for r in rows if r["asset_id"] == asset_id)


def _identity_gap(r):
    explained = (r["price_effect"] + (r["fx_effect"] or 0.0) + r["trade_effect"]
                 + r["transfer_effect"] + r["income_effect"] + r["residual"])
    return round(r["mv_end"] - r["mv_start"] - explained, 2)


def test_usd_split_price_fx_trade_at_dated_rates(db):
    _usd_month(db)
    row = _row(compute_month_raw(db, JUNE, today=TODAY, exposure=NO_EXPOSURE), "US_STK_SYN")
    assert row["mv_start"] == 7000.0 and row["mv_end"] == 12960.0
    assert row["price_effect"] == pytest.approx(1800.0)  # 10·20·7.2 + 5·10·7.2
    assert row["fx_effect"] == pytest.approx(255.0)      # 10·100·0.2 + 5·110·0.1
    assert row["trade_effect"] == pytest.approx(3905.0)  # 550 · 7.1 (trade date)
    assert row["residual"] == 0.0 and row["dq_flag"] is False
    assert _identity_gap(row) == 0.0


def test_unknown_end_rate_keeps_combined_price_and_null_fx(db):
    _usd_month(db, end_rate=None)
    row = _row(compute_month_raw(db, JUNE, today=TODAY, exposure=NO_EXPOSURE), "US_STK_SYN")
    assert row["fx_effect"] is None
    # combined term in CNY: 10·(864 − 700) + 5·(864 − 110·7.1)
    assert row["price_effect"] == pytest.approx(2055.0)
    assert row["trade_effect"] == pytest.approx(3905.0)
    assert row["residual"] == 0.0
    assert _identity_gap(row) == 0.0


def test_unknown_trade_rate_sends_event_to_residual_with_reason(db):
    _usd_month(db, trade_rate=False)
    row = _row(compute_month_raw(db, JUNE, today=TODAY, exposure=NO_EXPOSURE), "US_STK_SYN")
    assert row["trade_effect"] == 0.0
    assert row["price_effect"] == pytest.approx(1440.0)  # held term only
    assert row["fx_effect"] == pytest.approx(200.0)
    assert row["residual"] == pytest.approx(4320.0)
    assert row["dq_flag"] is True and row["fx_rate_missing"] == 1
    assert _identity_gap(row) == 0.0
    reason = _derive_dq_reason(db, "US_STK_SYN", JUNE)
    assert reason["dq_detail"]["kind"] == "fx_rate_missing"
    assert "汇率缺失" in reason["dq_reason"] and "FX rate missing" in reason["dq_reason"]


def test_cny_asset_has_zero_fx_and_unchanged_effects(db):
    _register(db, "CN_FUND_SYN", "China Equity")
    holding(db, "2026-05-31", "CN_FUND_SYN", "CN_Fund_Excel", qty=100, native=1000.0,
            rate_value=1.0, currency="CNY", shadow=True)
    holding(db, "2026-06-30", "CN_FUND_SYN", "CN_Fund_Excel", qty=120, native=1440.0,
            rate_value=1.0, currency="CNY")
    trade(db, "2026-06-10", "CN_FUND_SYN", "buy", 20, 11.0, 220.0, source="CN_Fund_Excel", currency="CNY")
    row = _row(compute_month_raw(db, JUNE, today=TODAY, exposure=NO_EXPOSURE), "CN_FUND_SYN")
    assert row["fx_effect"] == 0.0
    assert row["price_effect"] == pytest.approx(220.0)
    assert row["trade_effect"] == pytest.approx(220.0)
    assert row["residual"] == 0.0


def test_workbook_exposure_asset_takes_its_estimate_out_of_price(db):
    asset = "CASH_Deposit_BankA_USD"
    _register(db, asset, "Cash")
    holding(db, "2026-05-31", asset, "Financial_Summary_Excel", qty=1, native=7000.0, rate_value=1.0,
            currency="CNY", shadow=True)
    holding(db, "2026-06-30", asset, "Financial_Summary_Excel", qty=1, native=7200.0, rate_value=1.0,
            currency="CNY")
    payload(db, date(2026, 5, 1), {"USD_Deposit_BankA_USD": 1000, "USD_Deposit_BankA": 7000})
    payload(db, date(2026, 6, 1), {"USD_Deposit_BankA_USD": 1000, "USD_Deposit_BankA": 7200})
    rate(db, "2026-05-29", 7.0)
    rate(db, "2026-06-30", 7.2)
    row = _row(compute_month_raw(db, JUNE, today=TODAY, exposure=make_cfg("usd_deposits")), asset)
    assert row["fx_effect"] == pytest.approx(200.0)  # estimate: 1000 · (7.2 − 7.0)
    assert row["price_effect"] == pytest.approx(0.0)
    assert row["residual"] == 0.0
    assert _identity_gap(row) == 0.0


def test_stored_rows_and_api_fields(db):
    _usd_month(db)
    _usd_month(db, end_rate=None, trade_rate=False, asset="US_STK_SYN2")  # rate row already there
    with patch.object(attr, "exposure_estimates", return_value={}):
        compute_month(db, JUNE)
    stored = db.execute("SELECT asset_id, fx_effect FROM attribution_monthly ORDER BY 1").fetchall()
    assert [(a, None if v is None else float(v)) for a, v in stored] == [
        ("US_STK_SYN", 255.0), ("US_STK_SYN2", None)]

    assets = get_monthly(db, JUNE, level="asset")
    assert {r["asset_id"]: r["fx_effect"] for r in assets["rows"]} == {"US_STK_SYN": 255.0, "US_STK_SYN2": None}
    # A group with an unknown member: fx NULL (never a partial sum), price carries the known fx.
    sub = get_monthly(db, JUNE, level="sub_class")["rows"][0]
    assert sub["fx_effect"] is None
    assert sub["price_effect"] == pytest.approx(1800.0 + 255.0 + 2055.0)
    assert _identity_gap(sub) == 0.0
    totals = get_monthly(db, JUNE, level="total")["totals"]
    assert totals["fx_effect"] is None and totals["price_effect"] == pytest.approx(4110.0)
    month = get_summary(db, months=12)["months"][0]
    assert month["fx_effect"] is None and month["price_effect"] == pytest.approx(4110.0)
    history = get_asset_history(db, "US_STK_SYN", months=6)["months"][0]
    assert history["fx_effect"] == 255.0


def test_range_fx_is_null_when_any_month_is_unknown(db):
    _usd_month(db)
    with patch.object(attr, "exposure_estimates", return_value={}):
        compute_month(db, JUNE)
    holding(db, "2026-07-31", "US_STK_SYN", "Schwab_CSV", qty=15, native=1800.0, rate_value=7.3)
    with patch.object(attr, "exposure_estimates", return_value={}):
        compute_month(db, date(2026, 7, 1))
    known = get_monthly(db, JUNE, level="asset", month_to=date(2026, 7, 1))["rows"][0]
    assert known["fx_effect"] == pytest.approx(255.0 + 1800.0 * 0.1)
    db.execute("UPDATE attribution_monthly SET price_effect = price_effect + fx_effect, fx_effect = NULL "
               "WHERE month = '2026-07-01'")
    rng = get_monthly(db, JUNE, level="asset", month_to=date(2026, 7, 1))
    row = rng["rows"][0]
    assert row["fx_effect"] is None and rng["totals"]["fx_effect"] is None
    assert row["price_effect"] == pytest.approx(1800.0 + 255.0 + 180.0)
    assert _identity_gap(row) == 0.0


def test_one_time_full_recompute_then_two_months(db):
    _usd_month(db)
    calls = []
    real = attr.compute_month

    def counting(conn, month):
        calls.append(month)
        with patch.object(attr, "exposure_estimates", return_value={}):
            return real(conn, month)

    with patch.object(attr, "compute_month", side_effect=counting):
        info, warning = recompute_after_sync(db, today=date(2026, 7, 15))
        assert "one-time" in info  # the fixture stores no close: each month end says so (B50)
        assert warning.startswith("Attribution month ends without that day's price: 2026-05 US_STK_SYN (no_close)")
        assert calls == [date(2026, m, 1) for m in range(1, 8)]
        assert db.execute("SELECT 1 FROM sync_state WHERE key = ?", [RECOMPUTE_FLAG]).fetchone()
        calls.clear()
        info, _ = recompute_after_sync(db, today=date(2026, 7, 15))
        assert calls == [date(2026, 6, 1), date(2026, 7, 1)] and "current + previous" in info


def test_full_recompute_waits_for_the_v214_archive(db):
    db.execute("DELETE FROM schema_version WHERE version = 214")
    with patch.object(attr, "compute_month") as cm:
        info, warning = recompute_after_sync(db, today=date(2026, 7, 15))
    assert cm.call_count == 2 and "V214" in warning
    assert not db.execute("SELECT 1 FROM sync_state WHERE key = ?", [RECOMPUTE_FLAG]).fetchone()
