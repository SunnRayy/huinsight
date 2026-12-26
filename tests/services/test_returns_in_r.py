"""Balance-sheet payload values in the reporting currency (returns-in-usd.md A1.1, A2, A3; C2 item 4).

Synthetic persona columns and rates only (in-memory DuckDB, rates from ``seed_rate_path``).
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from src.services.money.exposure import parse_exposure
from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from src.services.returns_in_r import (
    UnknownPoints, column_in_r, foreign_columns, history_points_in_r, household_point_in_r,
    payload_value_in_r,
)
from tests.services.money._fx_helpers import seed_rate_path

M = date(2026, 1, 30)          # a Friday month-end stand-in (the rule is "the month end's rate")
CFG = parse_exposure({
    "version": 1,
    "accounts": {
        "us_brokers": {"currency": "USD", "holdings_sources": ["Schwab_CSV"],
                       "month_end_native_columns": ["Brokerage_A_USD"]},
        "usd_deposits": {"currency": "USD", "assets": [
            {"asset_id": "CASH_Deposit_BankA_USD", "cny_column": "USD_Deposit_BankA",
             "native_column": "USD_Deposit_BankA_USD"},
            {"asset_id": "INS_PolicyA_USD", "cny_column": "保险_PolicyA", "native_column": "保险_PolicyA_USD"}]},
        "hkd_deposit": {"currency": "HKD", "assets": [
            {"asset_id": "CASH_Deposit_BankB_HKD", "cny_column": "HKD_Deposit_BankB",
             "native_column": "HKD_Deposit_BankB_HKD"}]},
    },
})


@pytest.fixture
def db():
    conn = duckdb.connect(":memory:")
    seed_rate_path(conn, {M: 6.80, date(2026, 2, 27): 6.90})
    seed_rate_path(conn, {M: 0.88}, pair="HKDCNY")
    yield conn
    conn.close()


def usd(db, today=date(2026, 3, 2)):
    return build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=today)


def fc_for(payload, cfg=CFG):
    return foreign_columns(cfg, payload.keys())


# ── A2: foreign columns ──────────────────────────────────────────────────────

def test_foreign_columns_come_from_the_config_not_the_suffix():
    keys = ["Brokerage_A", "Brokerage_A_USD", "USD_Deposit_BankA", "USD_Deposit_BankA_USD",
            "HKD_Deposit_BankB", "HKD_Deposit_BankB_HKD", "短期负债_信用卡_USD", "长期负债_房贷_USD",
            "合计总资产"]
    fc = foreign_columns(CFG, keys)
    assert {(c.cny_column, c.native_column, c.currency) for c in fc.columns} == {
        ("Brokerage_A", "Brokerage_A_USD", "USD"), ("USD_Deposit_BankA", "USD_Deposit_BankA_USD", "USD"),
        ("保险_PolicyA", "保险_PolicyA_USD", "USD"),
        ("HKD_Deposit_BankB", "HKD_Deposit_BankB_HKD", "HKD")}
    assert fc.unmapped == () and fc.problems == []       # liabilities are not foreign assets
    assert fc.currencies() == ("HKD", "USD")


def test_a_native_column_without_its_twin_is_unpaired():
    cfg = parse_exposure({"version": 1, "accounts": {"us_brokers": {
        "currency": "USD", "holdings_sources": ["Schwab_CSV"], "month_end_native_columns": ["Brokerage_B_USD"]}}})
    fc = foreign_columns(cfg, ["Brokerage_B_USD", "合计总资产"])
    assert [p["code"] for p in fc.problems] == ["foreign_column_unpaired"]
    assert fc.columns == () and fc.unmapped == ()        # the native is listed, not unmapped


def test_an_unlisted_usd_asset_key_makes_its_month_unknown(db):
    payload = {"合计总资产": 100000.0, "Other_Asset_USD": 500.0}
    fc = fc_for(payload)
    assert fc.unmapped == ("Other_Asset_USD",)
    assert "unmapped_foreign_column" in [p["code"] for p in fc.problems]
    point = household_point_in_r(payload, M, usd(db), fc)
    assert point.value is None and point.reason == "missing_native"
    known = household_point_in_r({**payload, "Other_Asset_USD": 0}, M, usd(db), fc)
    assert known.value == pytest.approx(100000.0 / 6.80)


# ── A3: the household point ──────────────────────────────────────────────────

def test_worked_example_native_first(db):
    """¥1,000,000, of which a USD deposit ¥70,000 = $10,000 (owner rate 7.00); u(m) 6.80."""
    payload = {"合计总资产": 1_000_000.0, "USD_Deposit_BankA": 70_000.0, "USD_Deposit_BankA_USD": 10_000.0,
               "现金_活期_BankA": 930_000.0}
    point = household_point_in_r(payload, M, usd(db), fc_for(payload))
    assert round(point.value, 2) == 146_764.71
    assert round(point.value, 2) != round(1_000_000 / 6.80, 2)   # 147,058.82: the shortcut


def test_hkd_native_goes_through_both_dated_legs(db):
    payload = {"合计总资产": 8800.0, "HKD_Deposit_BankB": 8800.0, "HKD_Deposit_BankB_HKD": 10_000.0}
    point = household_point_in_r(payload, M, usd(db), fc_for(payload))
    assert point.value == pytest.approx(10_000 * 0.88 / 6.80)


def test_the_filter_converts_each_marked_column_by_the_same_rule(db):
    payload = {"合计总资产": 500_000.0, "房产_HOME": 300_000.0, "保险_PolicyA": 70_000.0,
               "保险_PolicyA_USD": 10_000.0, "现金_活期_BankA": 130_000.0}
    ctx = usd(db)
    point = household_point_in_r(payload, M, ctx, fc_for(payload), adjust=True)
    total = (500_000 - 70_000) / 6.80 + 10_000
    assert point.value == pytest.approx(total - (300_000 / 6.80 + 10_000))
    assert point.value == pytest.approx(130_000 / 6.80)
    cny = household_point_in_r(payload, M, cny_context(db), fc_for(payload), adjust=True)
    assert cny.value == 500_000.0 - 300_000.0 - 70_000.0   # the CNY route's arithmetic


def test_column_rule_zero_and_missing_sides(db):
    ctx, fmap = usd(db), fc_for({"USD_Deposit_BankA": 0}).by_cny()
    assert column_in_r({"USD_Deposit_BankA": 0}, "USD_Deposit_BankA", fmap, M, ctx).value == 0.0
    absent = column_in_r({"USD_Deposit_BankA": 700.0}, "USD_Deposit_BankA", fmap, M, ctx)
    assert absent.value is None and absent.reason == "missing_native"
    one_side = column_in_r({"USD_Deposit_BankA": 0, "USD_Deposit_BankA_USD": 100.0},
                           "USD_Deposit_BankA", fmap, M, ctx)
    assert one_side.reason == "missing_native"
    other_side = column_in_r({"USD_Deposit_BankA": 680.0, "USD_Deposit_BankA_USD": 0},
                             "USD_Deposit_BankA", fmap, M, ctx)
    assert other_side.reason == "missing_native"
    cny_col = column_in_r({"现金_活期_BankA": 6800.0}, "现金_活期_BankA", fmap, M, ctx)
    assert cny_col.value == pytest.approx(1000.0)


def test_no_rate_within_five_days_is_missing_rate(db):
    payload = {"合计总资产": 6800.0}
    point = household_point_in_r(payload, date(2026, 2, 15), usd(db), fc_for(payload))
    assert point.value is None and point.reason == "missing_rate"


def test_cny_view_is_the_identity(db):
    payload = {"合计总资产": 1_000_000.0, "USD_Deposit_BankA": 70_000.0, "USD_Deposit_BankA_USD": 10_000.0}
    ctx = cny_context(db)
    assert household_point_in_r(payload, M, ctx, fc_for(payload)).value == 1_000_000.0
    assert payload_value_in_r(payload, ["USD_Deposit_BankA"], M, ctx, fc_for(payload).by_cny()).value == 70_000.0
    assert household_point_in_r({"合计净资产": 5.0}, M, ctx, fc_for({})) is None


def test_history_points_leave_out_unknown_months_and_count_them(db):
    rows = [
        (date(2026, 1, 1), {"合计总资产": 6800.0}),                                     # 6.80 on 01-30
        (date(2026, 2, 1), {"合计总资产": 6900.0, "USD_Deposit_BankA": 690.0}),          # no sibling
        (date(2026, 3, 1), {"合计总资产": 7000.0}),                                     # no rate near 03-31
        (date(2026, 4, 1), {"合计净资产": 1.0}),                                         # no total: skipped
    ]
    unknown = UnknownPoints()
    points = history_points_in_r(rows, usd(db, today=date(2026, 5, 20)), adjust=False, unknown=unknown, cfg=CFG)
    assert points == [{"name": "2026-01-01", "value": pytest.approx(1000.0)}]
    assert unknown.count == 2 and unknown.first_reason == "missing_native"
    assert unknown.headers() == {"X-History-Points-Unknown": "2", "X-History-Unknown-Reason": "missing_native"}
    assert UnknownPoints().headers() == {"X-History-Points-Unknown": "0"}


def test_a_month_end_after_today_uses_todays_date(db):
    """The open month's label is valued at today's date, not a future month end."""
    rows = [(date(2026, 2, 1), {"合计总资产": 6900.0})]
    points = history_points_in_r(rows, usd(db, today=date(2026, 2, 27)), adjust=False,
                                 unknown=UnknownPoints(), cfg=CFG)
    assert points[0]["value"] == pytest.approx(1000.0)
