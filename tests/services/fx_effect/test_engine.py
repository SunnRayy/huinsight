"""Currency-effect engine on a synthetic DB (docs/api-specs/fx-effect.md Section C 1–5).

Persona numbers only. The worked example of ADR-030 runs end to end; a richer portfolio checks
that asset rows plus the remainder add up to each group for every period (acceptance 2).
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from unittest.mock import patch

import pytest

from src.services.fx_effect import build_fx_snapshot, compute_fx_effect, compute_series
from src.services.money.fx import RunRate, RunRates
from tests.services.fx_effect._helpers import (
    TODAY, close, flow, holding, make_cfg, payload, rate, rate_path, snapshot_row, trade,
    twr_source,
)

BUY_DAY = date(2025, 3, 3)


def _worked_example(db, recorded_rate=7.30):
    """$10,000 in on BUY_DAY at 7.30 (fx_daily), all of it in VTI, price unchanged; now 6.60."""
    rate(db, BUY_DAY, 7.30)
    rate(db, TODAY, 6.60, source="live:yfinance")
    twr_source(db)
    flow(db, BUY_DAY, 10_000.0, recorded_rate)
    trade(db, BUY_DAY, "US_STK_VTI", "buy", 50, 200.0, -10_000.0)
    holding(db, TODAY, "US_STK_VTI", "Schwab_CSV", qty=50, native=10_000.0, rate_value=6.6,
            fx_date=TODAY)
    holding(db, TODAY, "CASH_USD", "Schwab_CSV", qty=0, native=0.0, rate_value=6.6, fx_date=TODAY)


# §C 1 ────────────────────────────────────────────────────────────────────────

def test_worked_example_through_the_engine(db):
    _worked_example(db)
    body = compute_fx_effect(db, period="all", group_by="asset", today=TODAY,
                             cfg=make_cfg("us_brokers"))
    total = body["total"]
    assert (total["currency_effect"], total["price_effect"], total["total_change"]) == (-7000.0, 0.0, -7000.0)
    assert total["method"] == "exact" and total["complete"] is True and total["missing"] == []
    assert body["period"] == "all" and body["from_date"] is None and body["to_date"] == TODAY.isoformat()
    assert body["rates"]["USDCNY"]["end"] == {"pair": "USDCNY", "date": TODAY.isoformat(),
                                              "rate": 6.6, "source": "live:yfinance"}
    assert body["rates"]["USDCNY"]["start"] is None and body["rates"]["USDCNY"]["change_pct"] is None
    vti, rest = body["rows"]
    assert (vti["key"], vti["currency_effect"], vti["price_effect"]) == ("US_STK_VTI", -7000.0, 0.0)
    assert vti["native_end"] == 10_000.0 and vti["value_end"] == 66_000.0
    assert rest["is_remainder"] and rest["key"] == "CASH_USD" and rest["currency_effect"] == 0.0
    assert body["problems"] == []


def test_cny_only_portfolio_is_zero_everywhere(db):
    rate(db, TODAY, 6.60)
    holding(db, TODAY, "CN_FUND_1", "CN_Fund_Excel", qty=100, native=5000.0, rate_value=1.0,
            currency="CNY")
    for group_by in ("total", "account", "asset", "class"):
        body = compute_fx_effect(db, period="all", group_by=group_by, today=TODAY, cfg=make_cfg())
        assert body["total"]["currency_effect"] == 0.0 and body["total"]["complete"] is True
        assert all(r["currency_effect"] == 0.0 for r in body["rows"])
    unconfigured = compute_fx_effect(db, period="all", today=TODAY, cfg=make_cfg("none"))
    assert unconfigured["total"]["currency_effect"] is None
    assert unconfigured["total"]["reason"] == "not_configured"


# §C 3 ────────────────────────────────────────────────────────────────────────

def test_reconciles_with_the_bridge_fx_line_same_rates(db):
    _worked_example(db)
    rec = compute_fx_effect(db, period="all", today=TODAY, cfg=make_cfg("us_brokers"))["reconciliation"]
    assert rec == {"bridge_fx": 7000.0, "exact_groups_currency_effect": -7000.0,
                   "rate_source_difference": 0.0, "difference": 0.0}


def test_reconciles_after_the_rate_source_difference(db):
    _worked_example(db, recorded_rate=7.25)
    body = compute_fx_effect(db, period="all", today=TODAY, cfg=make_cfg("us_brokers"))
    rec = body["reconciliation"]
    assert rec["bridge_fx"] == 6500.0 and rec["exact_groups_currency_effect"] == -7000.0
    assert rec["rate_source_difference"] == -500.0
    assert rec["difference"] == 0.0 and "reconciliation_gap" not in body["problems"]


def test_unlisted_usd_flow_source_shows_as_a_gap(db):
    _worked_example(db)
    flow(db, date(2025, 3, 3), 1_000.0, 7.30, source="OtherBroker")
    body = compute_fx_effect(db, period="all", today=TODAY, cfg=make_cfg("us_brokers"))
    assert body["reconciliation"]["difference"] == pytest.approx(700.0)
    assert "reconciliation_gap" in body["problems"]


# §C 4 ────────────────────────────────────────────────────────────────────────

def test_estimate_group_through_the_engine(db):
    rate(db, date(2026, 9, 30), 7.0)
    rate(db, date(2026, 10, 31), 6.9)
    payload(db, date(2026, 9, 1), {"USD_Deposit_BankA_USD": 1000.0, "USD_Deposit_BankA": 7000.0})
    payload(db, date(2026, 10, 1), {"USD_Deposit_BankA_USD": 1200.0, "USD_Deposit_BankA": 8280.0})
    body = compute_fx_effect(db, from_="2026-09-30", to="2026-10-31", group_by="account",
                             today=TODAY, cfg=make_cfg("usd_deposits"))
    row = body["rows"][0]
    assert row["currency_effect"] == -110.0 and row["method"] == "estimate"
    assert row["native_start"] == 1000.0 and row["native_end"] == 1200.0
    # A9.16: the balance change includes the 200 paid in, so no price split
    assert row["price_effect"] is None and row["total_change"] is None
    assert row["price_reason"] == "balance_only" and row["reason"] is None
    assert body["rates"]["USDCNY"]["change_pct"] == pytest.approx(-1.43)
    total = body["total"]
    assert total["currency_effect"] == -110.0 and total["complete"] is True
    assert total["price_effect"] is None and total["total_change"] is None
    assert total["price_reason"] == "balance_only" and total["price_scope"] == []
    for group_by in ("asset", "class"):
        rows = compute_fx_effect(db, from_="2026-09-30", to="2026-10-31", group_by=group_by,
                                 today=TODAY, cfg=make_cfg("usd_deposits"))["rows"]
        assert rows and all(r["price_effect"] is None and r["total_change"] is None
                            and r["price_reason"] == "balance_only" for r in rows), group_by
        assert sum(r["currency_effect"] for r in rows) == pytest.approx(-110.0)


def test_estimate_unknown_native_when_cny_column_holds_a_value(db):
    rate(db, date(2026, 9, 30), 7.0)
    rate(db, date(2026, 10, 31), 6.9)
    payload(db, date(2026, 9, 1), {"USD_Deposit_BankA_USD": 1000.0})
    payload(db, date(2026, 10, 1), {"USD_Deposit_BankA": 8280.0})  # native column left blank
    body = compute_fx_effect(db, from_="2026-09-30", to="2026-10-31", group_by="account",
                             today=TODAY, cfg=make_cfg("usd_deposits"))
    assert body["rows"][0]["currency_effect"] is None
    assert body["rows"][0]["reason"] == "missing_native"
    assert body["rows"][0]["price_reason"] == "balance_only"


# §C 5 ────────────────────────────────────────────────────────────────────────

def test_missing_flow_rate_nulls_the_group_and_flags_the_total(db):
    _worked_example(db)
    flow(db, date(2019, 6, 3), 500.0, 6.9)  # before any stored rate
    rate(db, date(2025, 9, 15), 7.10)
    flow(db, date(2025, 9, 15), 2_000.0, 7.10, source="RSU", kind="rsu_net_vest")
    holding(db, TODAY, "RSU_AMZN", "RSU_Excel", qty=10, native=2_000.0, rate_value=6.6, fx_date=TODAY)
    body = compute_fx_effect(db, period="all", group_by="account", today=TODAY,
                             cfg=make_cfg("us_brokers", "rsu"))
    brokers, rsu = body["rows"]
    assert brokers["currency_effect"] is None and brokers["reason"] == "missing_rate"
    assert rsu["currency_effect"] == pytest.approx(2000 * (6.6 - 7.1))
    assert body["total"]["complete"] is False and body["total"]["missing"] == ["us_brokers"]
    assert body["total"]["currency_effect"] == rsu["currency_effect"]
    # A9.16: an exact group unknown → no scoped price effect, with that group's reason
    assert body["total"]["price_effect"] is None and body["total"]["total_change"] is None
    assert body["total"]["price_reason"] == "missing_rate"
    assert body["total"]["price_scope"] == ["us_brokers", "rsu"]
    assert body["reconciliation"] is None and "reconciliation_unavailable" in body["problems"]


def test_since_last_sync_needs_two_snapshots(db):
    _worked_example(db)
    body = compute_fx_effect(db, period="since_last_sync", group_by="account", today=TODAY,
                             cfg=make_cfg("us_brokers"))
    assert body["total"]["reason"] == "no_previous_sync_snapshot"
    assert body["rows"][0]["reason"] == "no_previous_sync_snapshot"
    assert body["total"]["complete"] is False and body["total"]["missing"] == ["us_brokers"]


def test_mixed_valuation_rates_fall_back_to_the_newest_row(db):
    _worked_example(db)
    holding(db, TODAY, "US_STK_VOO", "Schwab_CSV", qty=1, native=500.0, rate_value=6.7, fx_date=None)
    body = compute_fx_effect(db, period="all", today=TODAY, cfg=make_cfg("us_brokers"))
    assert "mixed_valuation_rates" in body["problems"]
    assert body["rates"]["USDCNY"]["end"]["rate"] == 6.6


# §C 2 — every period, asset and class rows add up to the group ─────────────

RATES_NOW = RunRates({"USDCNY": RunRate("USDCNY", 6.6, TODAY, "live:yfinance", "today"),
                      "HKDCNY": RunRate("HKDCNY", 0.84, TODAY, "live:yfinance", "today")})


@pytest.fixture
def portfolio(db):
    rate_path(db, date(2024, 12, 1), TODAY, 7.30, -0.001)
    rate_path(db, date(2024, 12, 1), TODAY, 0.94, -0.0001, pair="HKDCNY")
    twr_source(db)
    for k in range(1, 23):  # month labels 2025-01 … 2026-10
        label = date(2025 + (k - 1) // 12, (k - 1) % 12 + 1, 1)
        payload(db, label, {"Brokerage_A_USD": 6000.0 + 300 * k, "Employer_Stock_USD": 2000.0 + 10 * k,
                            "USD_Deposit_BankA_USD": 1000.0 + 50 * k, "USD_Deposit_BankA": 7000.0,
                            "HKD_Deposit_BankB_HKD": 5000.0, "USD Rate": 7.1})
    # brokers: money in, two buys of VTI and one of BND, BND sold; history rows for quantities
    flow(db, date(2025, 3, 3), 8_000.0, 7.22)
    flow(db, date(2026, 2, 10), 3_000.0, 6.96)
    flow(db, date(2026, 10, 20), -500.0, 6.70, kind="external_withdrawal")
    trade(db, date(2025, 3, 3), "US_STK_VTI", "buy", 30, 200.0, -6_000.0)
    trade(db, date(2026, 2, 10), "US_STK_VTI", "buy", 10, 250.0, -2_500.0)
    trade(db, date(2025, 3, 5), "US_STK_BND", "buy", 20, 70.0, -1_400.0)
    trade(db, date(2026, 10, 5), "US_STK_BND", "sell", 20, 72.0, 1_440.0)
    holding(db, date(2025, 3, 31), "US_STK_VTI", "Schwab_CSV", qty=30, native=6300.0, shadow=True)
    holding(db, date(2026, 2, 28), "US_STK_VTI", "Schwab_CSV", qty=40, native=10_000.0, shadow=True)
    holding(db, date(2025, 3, 31), "US_STK_BND", "Schwab_CSV", qty=20, native=1420.0, shadow=True)
    holding(db, date(2026, 10, 6), "US_STK_BND", "Schwab_CSV", qty=0, native=0.0, rate_value=6.7,
            fx_date=date(2026, 10, 6))
    holding(db, TODAY, "US_STK_VTI", "Schwab_CSV", qty=40, native=10_400.0, rate_value=6.6, fx_date=TODAY)
    holding(db, TODAY, "CASH_USD", "Schwab_CSV", qty=1, native=1_600.0, rate_value=6.6, fx_date=TODAY)
    for day in ("2025-03-31", "2025-10-31", "2025-12-31", "2026-02-27", "2026-10-30", "2026-11-09"):
        close(db, "VTI", date.fromisoformat(day), 250.0)
        close(db, "BND", date.fromisoformat(day), 71.0)
    # RSU: one vest, part sold
    flow(db, date(2025, 9, 15), 2_200.0, 7.01, source="RSU", kind="rsu_net_vest")
    flow(db, date(2026, 3, 16), -1_100.0, 6.92, source="RSU", kind="rsu_sale")
    trade(db, date(2025, 9, 15), "RSU_AMZN", "vest", 10, 220.0, 2_200.0, source="RSU_Excel")
    trade(db, date(2026, 3, 16), "RSU_AMZN", "sell", 5, 220.0, -1_100.0, source="RSU_Excel")
    holding(db, date(2025, 9, 30), "RSU_AMZN", "RSU_Excel", qty=10, native=2_200.0, shadow=True)
    holding(db, TODAY, "RSU_AMZN", "RSU_Excel", qty=5, native=1_150.0, rate_value=6.6, fx_date=TODAY)
    for day in ("2025-10-31", "2025-12-31", "2026-10-30", "2026-11-09"):
        close(db, "AMZN", date.fromisoformat(day), 225.0)
    # two sync snapshots
    first = build_fx_snapshot(db, RATES_NOW, today=date(2026, 11, 9), cfg=make_cfg())
    first["rates"]["USDCNY"]["rate"] = 6.65
    first["groups"]["us_brokers"]["native"] = 11_500.0
    first["assets"]["US_STK_VTI"]["native"] = 10_200.0
    snapshot_row(db, first)
    snapshot_row(db, build_fx_snapshot(db, RATES_NOW, today=TODAY, cfg=make_cfg()))
    return db


PERIODS = [dict(period="all"), dict(period="ytd"), dict(period="1y"), dict(period="this_month"),
           dict(period="since_last_sync"), dict(from_="2025-10-31", to="2026-10-31"),
           dict(from_="2025-12-31")]


@pytest.mark.parametrize("kwargs", PERIODS)
def test_rows_add_up_to_each_group_for_every_period(portfolio, kwargs):
    cfg = make_cfg()
    groups = {r["key"]: r for r in compute_fx_effect(
        portfolio, group_by="account", today=TODAY, cfg=cfg, **kwargs)["rows"]}
    assert all(g["reason"] is None for g in groups.values()), groups
    exact_keys = [k for k, g in groups.items() if g["method"] == "exact"]
    assert exact_keys and len(exact_keys) < len(groups)  # the portfolio has both methods
    for group_by in ("account", "asset", "class"):
        rows = compute_fx_effect(portfolio, group_by=group_by, today=TODAY, cfg=cfg, **kwargs)["rows"]
        sums = defaultdict(lambda: [0.0, 0.0])
        for row in rows:
            assert row["reason"] is None, row
            sums[row["group"]][0] += row["currency_effect"]
            if row["group"] in exact_keys:  # identity on exact rows (A9.16)
                assert row["price_reason"] is None, row
                assert row["total_change"] == round(row["currency_effect"] + row["price_effect"], 2)
                sums[row["group"]][1] += row["price_effect"]
            else:  # estimate rows: currency effect only
                assert row["method"] == "estimate", row
                assert row["price_effect"] is None and row["total_change"] is None, row
                assert row["price_reason"] == "balance_only", row
        for key, group in groups.items():
            assert sums[key][0] == pytest.approx(group["currency_effect"], abs=1e-6), (group_by, key)
            if key in exact_keys:
                assert sums[key][1] == pytest.approx(group["price_effect"], abs=1e-6), (group_by, key)
    total = compute_fx_effect(portfolio, today=TODAY, cfg=cfg, **kwargs)["total"]
    assert total["complete"] is True
    assert total["currency_effect"] == pytest.approx(sum(g["currency_effect"] for g in groups.values()))
    assert total["price_scope"] == exact_keys and total["price_reason"] is None
    assert total["price_effect"] == pytest.approx(sum(groups[k]["price_effect"] for k in exact_keys))
    exact_currency = sum(groups[k]["currency_effect"] for k in exact_keys)
    assert total["total_change"] == pytest.approx(exact_currency + total["price_effect"], abs=0.011)
    assert total["total_change"] == pytest.approx(
        sum(groups[k]["total_change"] for k in exact_keys), abs=0.011)


def test_since_last_sync_uses_the_snapshots(portfolio):
    body = compute_fx_effect(portfolio, period="since_last_sync", group_by="account", today=TODAY,
                             cfg=make_cfg())
    assert (body["from_date"], body["to_date"]) == ("2026-11-09", TODAY.isoformat())
    brokers = next(r for r in body["rows"] if r["key"] == "us_brokers")
    assert brokers["native_start"] == 11_500.0 and brokers["native_end"] == 12_000.0
    assert brokers["currency_effect"] == pytest.approx(11_500.0 * (6.6 - 6.65))
    assert body["rates"]["USDCNY"]["start"]["rate"] == 6.65


def test_series_months_and_workbook_rate_flag(portfolio):
    body = compute_series(portfolio, months=3, today=TODAY, cfg=make_cfg())
    months = [i["month"] for i in body["items"]]
    assert months == ["2026-09", "2026-10", "2026-11"]
    assert [i["partial"] for i in body["items"]] == [False, False, True]
    sept = body["items"][0]
    assert sept["currency_effect"] == pytest.approx(sum(v for v in sept["by_group"].values()))
    # A9.16 per month: every group's currency effect counts; the series carries no price split
    estimate_keys = [g.key for g in make_cfg().groups.values() if g.method == "estimate"]
    assert estimate_keys and all(sept["by_group"][k] is not None for k in estimate_keys)
    assert not {"price_effect", "total_change"} & set(sept)
    assert sept["workbook_usd_rate"] == 7.1 and body["items"][-1]["workbook_usd_rate"] is None


@pytest.mark.parametrize("workbook, flagged", [(7.042, True), (7.028, False)])
def test_rate_diff_flag_threshold(db, workbook, flagged):
    rate(db, date(2026, 9, 30), 7.0)
    rate(db, date(2026, 10, 31), 7.0)
    payload(db, date(2026, 10, 1), {"USD Rate": workbook})
    item = compute_series(db, months=2, today=TODAY, cfg=make_cfg("usd_deposits"))["items"][0]
    assert item["month"] == "2026-10"
    assert item["rate_diff_pct"] == pytest.approx(100 * (workbook / 7.0 - 1), abs=0.005)
    assert item["rate_diff_flag"] is flagged


def test_not_included_counts_qdii_funds(db):
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) "
               "VALUES ('CN_FUND_QD', 'QDII fund', 'US Equity')")
    holding(db, TODAY, "CN_FUND_QD", "CN_Fund_Excel", qty=100, native=3000.0, rate_value=1.0,
            currency="CNY")
    body = compute_fx_effect(db, period="all", today=TODAY, cfg=make_cfg())
    assert body["not_included"] == {"value": 3000.0, "asset_count": 1}


# metrics.fx_snapshot ─────────────────────────────────────────────────────────

def test_sync_metrics_row_records_fx_snapshot(db):
    from src.services.sync_metrics_log import record_sync_metrics

    _worked_example(db)
    with patch("src.services.sync_metrics_log.headline_metrics", return_value={}), \
            patch("src.services.sync_metrics_log.ledger_input_hashes", return_value={}), \
            patch("src.services.money.exposure.load_exposure", return_value=make_cfg("us_brokers")):
        row_id = record_sync_metrics(db, {}, run_rates=RATES_NOW)
    metrics = json.loads(db.execute("SELECT metrics FROM sync_metrics_log WHERE id = ?",
                                    [row_id]).fetchone()[0])
    snap = metrics["fx_snapshot"]
    assert snap["rates"]["USDCNY"] == {"rate": 6.6, "date": TODAY.isoformat(), "source": "live:yfinance"}
    assert snap["groups"] == {"us_brokers": {"native": 10_000.0}}
    # since-last-sync.md A3.1: each asset also records its top class and scope flag
    assert snap["assets"]["US_STK_VTI"] == {"native": 10_000.0, "group": "us_brokers",
                                            "top_class": "Unclassified", "rebalanceable": True}
    assert "fx_used" in metrics


def test_fx_snapshot_failure_never_blocks_the_row(db):
    from src.services.sync_metrics_log import record_sync_metrics

    with patch("src.services.sync_metrics_log.headline_metrics", return_value={}), \
            patch("src.services.sync_metrics_log.ledger_input_hashes", return_value={}), \
            patch("src.services.fx_effect.snapshot.build_fx_snapshot", side_effect=RuntimeError):
        row_id = record_sync_metrics(db, {}, run_rates=RATES_NOW)
    metrics = json.loads(db.execute("SELECT metrics FROM sync_metrics_log WHERE id = ?",
                                    [row_id]).fetchone()[0])
    assert "fx_used" in metrics and "fx_snapshot" not in metrics
