"""Domain service tests for Headline Figure Drill-Down (P2)."""
from __future__ import annotations

import contextlib
import io
import json
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database
from src.financial_analysis.twr import (
    INVESTMENT_VALUE_COLUMNS,
    _input_fingerprint,
    _valuation_fingerprint,
)
from src.services.drilldown import (
    build_lifetime_gain_drilldown,
    build_unrealized_pnl_drilldown,
    build_xirr_drilldown,
)
from src.services.money.exposure import parse_exposure
from src.services.money.reporting import CurrencyChoice, ReportingContext

TODAY = date(2026, 6, 30)
TODAY_FX = 7.00


def _exposure_cfg():
    return parse_exposure({
        "version": 1,
        "accounts": {
            "us_brokers": {
                "currency": "USD",
                "holdings_sources": ["Schwab_CSV", "Broker_IBKR", "Consolidated"],
                "flow_sources": ["Schwab", "IBKR"],
                "month_end_native_columns": ["投资资产_股票基金_美股基金_Schwab_USD"],
                "cash_asset_id": "CASH_USD",
            },
        },
    })


def _ctx(db: DatabaseConnector, currency: str = "CNY") -> ReportingContext:
    return ReportingContext(
        currency=currency,
        choice=CurrencyChoice(currency, "query"),
        reason=None,
        today=TODAY,
        db=db,
    )


def _month_payload(cn: float, schwab_usd: float, fx: float, gold: float, total: float) -> str:
    schwab_cny = round(schwab_usd * fx, 2)
    data = {col: 0.0 for col in INVESTMENT_VALUE_COLUMNS}
    data["投资资产_股票基金_A股基金"] = cn
    data["投资资产_股票基金_美股基金_Schwab"] = schwab_cny
    data["投资资产_股票基金_美股基金_Schwab_USD"] = schwab_usd
    data["投资资产_黄金_纸黄金(元)"] = gold
    data["合计总资产"] = total
    return json.dumps(data, ensure_ascii=False)


def _build_fixture_db(tmp_path: Path, *, with_returns: bool = True, with_fx: bool = True) -> DatabaseConnector:
    db_path = tmp_path / "drilldown.duckdb"
    db = DatabaseConnector(str(db_path))
    with contextlib.redirect_stdout(io.StringIO()):
        bootstrap_database(db)

    if with_fx:
        day = date(2024, 11, 1)
        rows = []
        while day <= TODAY:
            rate = TODAY_FX if day == TODAY else round(7.20 - 0.0003 * (day - date(2024, 11, 1)).days, 4)
            rows.append((day, "USDCNY", rate, "test"))
            day += timedelta(days=1)
        db.executemany("INSERT INTO fx_daily VALUES (?, ?, ?, ?)", rows)

    registry = [
        ("US_STK_ACME", "ACME Corp", "US Equity", True),
        ("CN_FUND_LOSS", "Synthetic CN Equity Fund", "CN Equity", True),
        ("CASH_USD", "USD Cash", "Cash Checking", True),
        ("US_STK_CLOSED", "Closed ACME Beta", "US Equity", True),
        ("BOND_UNCOSTED", "Uncosted Bond Balance", "Fixed Income", True),
        ("PROP_HOME", "Synthetic Home", "Real Estate", False),
    ]
    for cid, name, cls, reb in registry:
        db.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
            "VALUES (?, ?, ?, ?)",
            [cid, name, cls, reb],
        )

    # Active holdings (all native_value * fx_rate == market_value)
    holdings = [
        # Winner USD stock: cost 100*100=10000 USD, value 100*130=13000 USD (+3000 USD / +21000 CNY)
        (TODAY, "US_STK_ACME", "ACME Corp", 100.0, 100.0, 130.0, 91000.0, "USD", "Schwab", "Schwab_CSV", False, 13000.0, TODAY_FX),
        # Losing CN fund: cost 10000*2.0=20000 CNY, value 10000*1.5=15000 CNY (-5000 CNY)
        (TODAY, "CN_FUND_LOSS", "Synthetic CN Equity Fund", 10000.0, 2.0, 1.5, 15000.0, "CNY", "TTFund", "CN_Fund_Excel", False, 15000.0, 1.0),
        # Cash USD: cost 2000 USD, value 2000 USD (0 unrealized)
        (TODAY, "CASH_USD", "USD Cash", 2000.0, 1.0, 1.0, 14000.0, "USD", "Schwab", "Schwab_CSV", False, 2000.0, TODAY_FX),
        # Balance-only uncosted asset: no cost_price_unit, no transactions
        (TODAY, "BOND_UNCOSTED", "Uncosted Bond Balance", 1.0, None, 25000.0, 25000.0, "CNY", "Bank", "Financial_Summary_Excel", False, 25000.0, 1.0),
        # Non-rebalanceable property (earliest row in 2025-01-15 for fixed-asset XIRR)
        (date(2025, 1, 15), "PROP_HOME", "Synthetic Home", 1.0, 200000.0, 200000.0, 200000.0, "CNY", "Home", "Financial_Summary_Excel", True, 200000.0, 1.0),
        (TODAY, "PROP_HOME", "Synthetic Home", 1.0, 200000.0, 230000.0, 230000.0, "CNY", "Home", "Financial_Summary_Excel", False, 230000.0, 1.0),
    ]
    db.executemany(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
        "market_price_unit, market_value, currency, account, source_system, is_shadow, "
        "market_value_native, fx_rate) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        holdings,
    )

    txns = [
        (date(2024, 12, 10), "US_STK_ACME", "ACME Corp", "buy", 100.0, 100.0, -10000.0, "Schwab_CSV", "USD"),
        (date(2025, 2, 10), "CN_FUND_LOSS", "Synthetic CN Equity Fund", "buy", 10000.0, 2.0, -20000.0, "CN_Fund_Excel", "CNY"),
        (date(2025, 1, 5), "US_STK_CLOSED", "Closed ACME Beta", "buy", 50.0, 40.0, -2000.0, "Schwab_CSV", "USD"),
        (date(2025, 9, 10), "US_STK_CLOSED", "Closed ACME Beta", "sell", 50.0, 52.0, 2600.0, "Schwab_CSV", "USD"),
    ]
    db.executemany(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
        "price_unit, amount_net, source_system, currency, is_provisional) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, FALSE)",
        txns,
    )

    if with_returns:
        # Monthly valuations across 2024-12 .. 2026-06 (19 months across 3 calendar years)
        months = [
            (date(2024, 12, 1), 10000.0, 8000.0, 7.20, 5000.0),
            (date(2025, 1, 1), 10500.0, 8400.0, 7.18, 5000.0),
            (date(2025, 2, 1), 21000.0, 8600.0, 7.17, 5100.0),
            (date(2025, 3, 1), 20500.0, 9000.0, 7.16, 5200.0),
            (date(2025, 4, 1), 19800.0, 9200.0, 7.15, 5200.0),
            (date(2025, 5, 1), 19500.0, 9600.0, 7.14, 5300.0),
            (date(2025, 6, 1), 19200.0, 10000.0, 7.13, 5400.0),
            (date(2025, 7, 1), 18800.0, 10400.0, 7.12, 5400.0),
            (date(2025, 8, 1), 18200.0, 10800.0, 7.11, 5500.0),
            (date(2025, 9, 1), 17800.0, 11200.0, 7.10, 5600.0),
            (date(2025, 10, 1), 17400.0, 11500.0, 7.09, 5600.0),
            (date(2025, 11, 1), 17000.0, 11800.0, 7.08, 5700.0),
            (date(2025, 12, 1), 16800.0, 12200.0, 7.07, 5800.0),
            (date(2026, 1, 1), 16500.0, 12600.0, 7.05, 5900.0),
            (date(2026, 2, 1), 16200.0, 13000.0, 7.04, 6000.0),
            (date(2026, 3, 1), 15900.0, 13500.0, 7.03, 6000.0),
            (date(2026, 4, 1), 15600.0, 14000.0, 7.02, 6100.0),
            (date(2026, 5, 1), 15300.0, 14500.0, 7.01, 6100.0),
            (date(2026, 6, 1), 15000.0, 15000.0, 7.00, 6200.0),
        ]
        for snap_d, cn, usd, fx, gold in months:
            total = cn + usd * fx + gold + 255000.0
            db.execute(
                "INSERT INTO balance_sheet_monthly (snapshot_date, record_key, source_system, payload) "
                "VALUES (?, ?, 'Financial_Summary_Excel', ?)",
                [snap_d, snap_d.isoformat(), _month_payload(cn, usd, fx, gold, total)],
            )

        flows = [
            ("F1", date(2025, 2, 10), 10000.0, 10000.0, "CNY", date(2025, 2, 10), 1.0, "TTFund", "external_contribution", "verified"),
            ("F2", date(2025, 6, 15), round(1000.0 * 7.13, 2), 1000.0, "USD", date(2025, 6, 15), 7.13, "Schwab", "external_contribution", "verified"),
            ("F3", date(2026, 3, 12), -2000.0, -2000.0, "CNY", date(2026, 3, 12), 1.0, "TTFund", "external_withdrawal", "verified"),
        ]
        db.executemany(
            "INSERT INTO investment_external_flows (flow_id, event_date, amount_cny, original_amount, "
            "original_currency, fx_date, fx_cny_per_native, source, kind, evidence_status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            flows,
        )

        cov_start = date(2024, 12, 31)
        cov_end = date(2026, 6, 30)
        val_sha = _valuation_fingerprint(db, cov_start, cov_end)
        inp_sha = _input_fingerprint(db, cov_start, cov_end, valuation_sha=val_sha)
        db.execute(
            "INSERT INTO investment_twr_source (id, coverage_start, coverage_end, quality, "
            "source_sha256, valuation_sha256, input_fingerprint, history_changed_since_review) "
            "VALUES (1, ?, ?, 'estimated', 'src', ?, ?, FALSE)",
            [cov_start, cov_end, val_sha, inp_sha],
        )

    return db


def test_lifetime_gain_reconciles_cny_and_usd_and_toggle(tmp_path):
    db = _build_fixture_db(tmp_path)
    try:
        with patch("src.services.money.exposure.load_exposure", lambda *a, **k: _exposure_cfg()):
            for currency in ("CNY", "USD"):
                for inc in (False, True):
                    res = build_lifetime_gain_drilldown(
                        db,
                        period="all_time",
                        include_non_rebalanceable=inc,
                        ctx=_ctx(db, currency),
                    )
                    assert res["metric"] == "lifetime_gain"
                    assert res["reconciliation"]["reconciled"] is True, (currency, inc, res["reconciliation"])
                    assert abs(res["reconciliation"]["difference"]) <= 0.05
                    assert res["by_status"]["uncosted"]["count"] == 1
                    assert len(res["uncosted_assets"]) == 1
                    if not inc:
                        assert res["by_status"]["excluded_by_toggle"]["count"] == 1
                        assert res["scope"]["key"] == "rebalanceable_portfolio"
                    else:
                        assert res["by_status"]["excluded_by_toggle"]["count"] == 0
                        assert res["scope"]["key"] == "full_portfolio"
                    # Closed asset appears in assets with status CLOSED
                    closed = [a for a in res["assets"] if a["status"] == "CLOSED"]
                    assert len(closed) == 1 and closed[0]["asset_id"] == "US_STK_CLOSED"
                    assert len(res["periods"]["years"]) >= 2

            # Native-first USD check: US_STK_ACME unrealized = +3000 USD, US_STK_CLOSED realized = +600 USD
            usd_res = build_lifetime_gain_drilldown(db, period="all_time", ctx=_ctx(db, "USD"))
            acme = next(a for a in usd_res["assets"] if a["asset_id"] == "US_STK_ACME")
            assert acme["unrealized"] == pytest.approx(3000.0, abs=0.01)
            closed = next(a for a in usd_res["assets"] if a["asset_id"] == "US_STK_CLOSED")
            assert closed["realized"] == pytest.approx(600.0, abs=0.01)

            # last_12m still reconciles cleanly
            r12 = build_lifetime_gain_drilldown(db, period="last_12m", ctx=_ctx(db, "CNY"))
            assert r12["reconciliation"]["reconciled"] is True
            assert r12["periods"]["bridge_to_headline"] is None
    finally:
        db.close()


def test_unrealized_pnl_buckets_dilution_and_reconciliation(tmp_path):
    db = _build_fixture_db(tmp_path)
    try:
        for currency in ("CNY", "USD"):
            res = build_unrealized_pnl_drilldown(db, period="all_time", ctx=_ctx(db, currency))
            assert res["metric"] == "unrealized_pnl"
            assert res["reconciliation"]["reconciled"] is True
            assert abs(res["reconciliation"]["difference"]) <= 0.05
            assert res["buckets"]["losses"]["count"] == 1
            assert res["buckets"]["losses"]["assets"][0]["asset_id"] == "CN_FUND_LOSS"
            assert res["buckets"]["gains"]["count"] == 1
            assert res["buckets"]["gains"]["assets"][0]["asset_id"] == "US_STK_ACME"
            assert res["buckets"]["flat_cash"]["count"] == 1
            assert res["buckets"]["flat_cash"]["assets"][0]["asset_id"] == "CASH_USD"
            # Cash dilutes unrealized_pct compared to non_cash_unrealized_pct
            assert res["headline"]["cost_basis"] > res["headline"]["non_cash_cost_basis"]
            assert res["headline"]["non_cash_unrealized_pct"] > res["headline"]["unrealized_pct"]
            assert len(res["by_class"]) >= 2
            assert any("Equity" in c["top_class"] and c["gain_count"] == 1 and c["loss_count"] == 1 for c in res["by_class"])
            assert any(v["year"] == "2024" for v in res["by_vintage"])
            assert any(v["year"] == "2025" for v in res["by_vintage"])
    finally:
        db.close()


def test_xirr_periods_flows_account_and_wealthos_fixed(tmp_path):
    db = _build_fixture_db(tmp_path)
    try:
        with patch("src.services.money.exposure.load_exposure", lambda *a, **k: _exposure_cfg()):
            for currency in ("CNY", "USD"):
                res = build_xirr_drilldown(
                    db,
                    period="all_time",
                    include_non_rebalanceable=False,
                    surface="returns",
                    ctx=_ctx(db, currency),
                )
                assert res["metric"] == "xirr"
                assert res["reconciliation"]["reconciled"] is True, (currency, res["reconciliation"])
                assert abs(res["reconciliation"]["gain_difference"]) <= 0.05
                assert abs(res["reconciliation"]["flow_difference"]) <= 0.05
                assert len(res["periods"]) == 2  # 2025 and 2026
                for yr in res["periods"]:
                    month_gain = sum(m["investment_gain"] for m in yr["months"])
                    assert month_gain == pytest.approx(yr["investment_gain"], abs=0.05)
                assert res["headline"]["flow_count"] == 3
                assert len(res["flows_by_source"]) == 2
                assert len(res["top_flows"]) == 3
                assert res["scope"]["scope_reconciliation"] is not None
                assert res["scope"]["toggle_applies"] is False
                assert res["fixed_asset_adjustment"] is None
                assert res["by_account_xirr"] is not None
                assert res["by_account_xirr"]["basis"] == "transaction_constant_fx"

            # WealthOS with toggle ON includes fixed asset adjustment
            w_res = build_xirr_drilldown(
                db,
                period="all_time",
                include_non_rebalanceable=True,
                surface="wealthos",
                ctx=_ctx(db, "CNY"),
            )
            assert w_res["scope"]["toggle_applies"] is True
            assert w_res["scope"]["key"] == "investment_accounts_and_fixed_assets"
            assert w_res["fixed_asset_adjustment"] is not None
            assert w_res["fixed_asset_adjustment"]["fixed_assets_count"] == 1
            assert w_res["fixed_asset_adjustment"]["accounts_only_xirr_pct"] == w_res["headline"]["accounts_only_xirr_pct"]
    finally:
        db.close()


def test_missing_returns_and_missing_fx_never_coerce_to_zero(tmp_path):
    # 1. Missing monthly returns inputs -> clean empty periods, null xirr with reason
    db_no_ret = _build_fixture_db(tmp_path / "no_ret", with_returns=False, with_fx=True)
    try:
        res_x = build_xirr_drilldown(db_no_ret, period="all_time", ctx=_ctx(db_no_ret, "CNY"))
        assert res_x["periods"] == []
        assert res_x["headline"]["xirr_pct"] is None
        assert res_x["headline"]["xirr_reason"] is not None
        res_l = build_lifetime_gain_drilldown(db_no_ret, period="all_time", ctx=_ctx(db_no_ret, "CNY"))
        assert res_l["periods"]["years"] == []
        assert res_l["periods"]["bridge_to_headline"] is None
        assert res_l["reconciliation"]["reconciled"] is True
    finally:
        db_no_ret.close()

    # 2. Missing native on USD row in USD mode -> None + reason, NEVER 0
    db_bad = _build_fixture_db(tmp_path / "bad_native", with_returns=False, with_fx=True)
    try:
        db_bad.execute("UPDATE holdings SET market_value_native = NULL WHERE asset_id = 'US_STK_ACME'")
        res_l = build_lifetime_gain_drilldown(db_bad, period="all_time", ctx=_ctx(db_bad, "USD"))
        assert res_l["headline"]["net_worth"] is None
        assert res_l["headline"]["net_worth_reason"] == "missing_native"
    finally:
        db_bad.close()


def test_unknown_unrealized_lands_in_unknown_bucket_not_flat_cash(tmp_path):
    """B3 regression: active costed asset with unknown unrealized in USD goes to buckets.unknown."""
    db = _build_fixture_db(tmp_path, with_returns=False, with_fx=True)
    try:
        # Manual cost dated far before fx_daily starts -> missing_rate in USD mode
        db.execute(
            "INSERT INTO manual_asset_pnl (asset_id, cost_basis_cny, as_of_date, memo) "
            "VALUES ('BOND_UNCOSTED', 20000.0, ?, 'early manual cost')",
            [date(2020, 1, 15)],
        )
        res = build_unrealized_pnl_drilldown(db, period="all_time", ctx=_ctx(db, "USD"))
        assert res["buckets"]["unknown"]["count"] == 1
        unk_row = res["buckets"]["unknown"]["assets"][0]
        assert unk_row["asset_id"] == "BOND_UNCOSTED"
        assert unk_row["unrealized"] is None
        assert unk_row["unrealized_reason"] == "missing_rate"
        assert all(a["asset_id"] != "BOND_UNCOSTED" for a in res["buckets"]["flat_cash"]["assets"])
        assert res["headline"]["unrealized_pl"] is None
        assert res["reconciliation"]["reconciled"] is False
    finally:
        db.close()


def test_xirr_wealthos_guards_non_all_time_and_zero_fixed_assets(tmp_path):
    """B4 regression: wealthos toggle ignores non-all_time periods and zero fixed assets."""
    db = _build_fixture_db(tmp_path, with_returns=True, with_fx=True)
    try:
        with patch("src.services.money.exposure.load_exposure", lambda *a, **k: _exposure_cfg()):
            # 1. last_12m must NOT apply all-time fixed-asset adjustment
            r12 = build_xirr_drilldown(
                db,
                period="last_12m",
                include_non_rebalanceable=True,
                surface="wealthos",
                ctx=_ctx(db, "CNY"),
            )
            assert r12["scope"]["toggle_applies"] is False
            assert r12["scope"]["key"] == "investment_accounts"
            assert r12["fixed_asset_adjustment"] is None

            # 2. all_time with zero fixed assets held must NOT emit fixed_asset_adjustment
            db.execute("UPDATE holdings SET quantity = 0, market_value = 0, market_value_native = 0 WHERE asset_id = 'PROP_HOME'")
            r_no_fixed = build_xirr_drilldown(
                db,
                period="all_time",
                include_non_rebalanceable=True,
                surface="wealthos",
                ctx=_ctx(db, "CNY"),
            )
            assert r_no_fixed["scope"]["toggle_applies"] is True
            assert r_no_fixed["scope"]["key"] == "investment_accounts"
            assert r_no_fixed["fixed_asset_adjustment"] is None
    finally:
        db.close()
