"""Workbook pages in the reporting currency (text-outputs-currency.md T3, T4; acceptance T17 items 2-3).

Synthetic payloads on an in-memory DB with pinned rates: the T3.4 balance-sheet table to the cent, the
unknown-snapshot rule (every leaf null with the reason), the unpaired cases, the ledger months of the G5
example and the ``computed`` / ``reference`` / unknown-month rules.
"""
from __future__ import annotations

from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.ie_ledger import default_ie_column_mapping
from src.services.money.exposure import parse_exposure
from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from src.services.workbook_in_r import (
    balance_snapshots_in_r, classify_balance_key, ledger_months_in_r, liability_leaves_in_r,
)
from tests.services.money._fx_helpers import seed_rate_path

TODAY = date(2026, 11, 20)
CHASE, HKD, CARD = "美元存款_Chase", "HKD存款_HSBC", "短期负债_信用卡_美国信用卡账单"
EXPOSURE = parse_exposure({
    "version": 1,
    "accounts": {
        "usd_deposits": {"currency": "USD", "assets": [
            {"asset_id": "CASH_Chase", "cny_column": CHASE, "native_column": CHASE + "_USD"}]},
        "hkd_deposit": {"currency": "HKD", "assets": [
            {"asset_id": "CASH_HSBC_HKD", "cny_column": HKD, "native_column": HKD + "_HKD"}]},
    },
    "workbook_rate_columns": {"USD": "USD Rate", "HKD": "HKD Rate"},
})
SNAPSHOT = {  # the T3.4 table (2026-10-01; month end 2026-10-31: USDCNY 7.10, HKDCNY 0.91)
    "record_key": "2026-10-01", "snapshot_date": "2026-10-01",
    "RMB存款_中行": 71000.0,
    CHASE: 14600.0, CHASE + "_USD": 2000.0,
    HKD: 9100.0, HKD + "_HKD": 10000.0,
    CARD: 730.0, CARD + "_USD": 100.0,
    "长期负债_房贷": 355000.0,
    "投资资产_黄金_实物黄金(克)": 20.0,
    "合计总资产": 94700.0, "资产负债率 %": 12.5, "USD Rate": 7.30, "HKD Rate": 0.93,
}


@pytest.fixture
def conn():
    db = DatabaseConnector(":memory:")
    initialize_schema(db)
    seed_rate_path(db, {"2026-10-30": 7.10, "2019-11-29": 7.05, TODAY.isoformat(): 7.00})
    seed_rate_path(db, {"2026-10-30": 0.91, "2019-11-29": 0.90, TODAY.isoformat(): 0.90}, pair="HKDCNY")
    yield db
    db.close()


def _usd(db):
    return build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)


def _one(db, items, label=date(2026, 10, 1)):
    served, unconverted = balance_snapshots_in_r([(label, items)], _usd(db), EXPOSURE)
    return served[0][0], served[0][1], unconverted


def test_t34_table_to_the_cent(conn):
    [item], reason, unconverted = _one(conn, [dict(SNAPSHOT)])
    assert reason is None
    assert item["RMB存款_中行"] == pytest.approx(10000.00, abs=0.005)
    assert item[CHASE] == 2000.00                       # the native, not 14,600 / 7.10 = 2,056.34
    assert item[HKD] == pytest.approx(1281.69, abs=0.005)    # 10,000 x 0.91 / 7.10
    assert item[CARD] == 100.00                         # the liability's native twin
    assert item["长期负债_房贷"] == pytest.approx(50000.00, abs=0.005)
    assert item[CHASE + "_USD"] == 2000.0 and item[HKD + "_HKD"] == 10000.0 and item[CARD + "_USD"] == 100.0
    assert item["USD Rate"] == 7.30 and item["HKD Rate"] == 0.93       # rates as stored
    assert item["投资资产_黄金_实物黄金(克)"] == 20.0                     # grams as stored
    assert item["合计总资产"] is None and item["资产负债率 %"] is None
    assert unconverted == ["合计总资产", "资产负债率 %"]


def test_cny_view_is_the_identity(conn):
    items = [dict(SNAPSHOT)]
    served, unconverted = balance_snapshots_in_r([(date(2026, 10, 1), items)], cny_context(conn, today=TODAY), EXPOSURE)
    assert served == [(items, None)] and unconverted == []


def test_one_unknown_leaf_nulls_every_leaf_of_the_snapshot(conn):
    payload = {**SNAPSHOT, CARD + "_USD": 0.0}             # a liability pair with one side zero
    [item], reason, _ = _one(conn, [payload])
    assert reason == "missing_native"
    assert all(item[k] is None for k in ("RMB存款_中行", CHASE, HKD, CARD, "长期负债_房贷", "合计总资产"))
    assert item[CHASE + "_USD"] == 2000.0 and item["USD Rate"] == 7.30 and item["record_key"] == "2026-10-01"


def test_a_month_with_no_rate_is_missing_rate(conn):
    [item], reason, _ = _one(conn, [dict(SNAPSHOT)], label=date(2024, 3, 1))
    assert reason == "missing_rate" and item["RMB存款_中行"] is None


def test_an_unlisted_asset_native_key_is_foreign_column_unpaired(conn):
    payload = {**SNAPSHOT, "投资资产_未登记_USD": 50.0}
    _, reason, _ = _one(conn, [payload])
    assert reason == "foreign_column_unpaired"
    _, reason, _ = _one(conn, [{**SNAPSHOT, "投资资产_未登记_USD": 0.0}])
    assert reason is None                                  # a zero native is no exposure
    _, reason, _ = _one(conn, [{**SNAPSHOT, "短期负债_孤儿_USD": 5.0}])
    assert reason == "foreign_column_unpaired"             # a liability native with no CNY twin


def test_no_snapshot_date_is_unknown_in_a_foreign_view(conn):
    served, _ = balance_snapshots_in_r([(None, [dict(SNAPSHOT)])], _usd(conn), EXPOSURE)
    [(items, reason)] = served
    assert reason == "no_snapshot_date" and items[0]["RMB存款_中行"] is None


def test_a_listed_asset_is_a_leaf_whatever_its_name():
    assert classify_balance_key("USD_Deposit_BankA", 1.0, ["USD Rate"], ["USD_Deposit_BankA"]) == "money"
    assert classify_balance_key("USD_Deposit_BankA", 1.0, ["USD Rate"]) == "other"
    assert classify_balance_key("USD Rate", 7.3, ["USD Rate"]) == "rate"
    assert classify_balance_key("record_key", "x", []) == "meta"


def test_liabilities_for_the_export(conn):
    leaves = liability_leaves_in_r(SNAPSHOT, date(2026, 10, 1), _usd(conn), EXPOSURE)
    assert leaves[CARD].value == 100.0 and round(leaves["长期负债_房贷"].value, 2) == 50000.0
    assert set(leaves) == {CARD, "长期负债_房贷"}


# ── the ledger (T4) ──────────────────────────────────────────────────────────

FUND, SCHWAB, SCHWAB_USD = "投资理财_股票基金_天天基金", "投资理财_股票基金_Schawab", "投资理财_股票基金_Schawab_USD"


def _ledger(db, months):
    return ledger_months_in_r(months, default_ie_column_mapping(), _usd(db))


def test_the_g5_example_through_the_ledger_rows(conn):
    month = {"record_key": "IE_20261001", FUND: 7100.0, SCHWAB: 14600.0, SCHWAB_USD: 2000.0,
             "参考_美元汇率": 7.30, "总收入合计": 123.0, "杂项_未映射": 9.0}
    [([item], reason)], unconverted = _ledger(conn, [("2026-10-01", [month])])
    assert reason is None
    assert item[FUND] == pytest.approx(1000.00, abs=0.005)            # CNY / u(month end)
    assert item[SCHWAB] == 2000.00 and item[SCHWAB_USD] == 2000.0       # the native sibling, never 14,600 / u
    assert item[FUND] + item[SCHWAB] == pytest.approx(3000.00, abs=0.005)
    assert item["参考_美元汇率"] == 7.30                                  # a reference column is as stored
    assert item["总收入合计"] is None and item["杂项_未映射"] is None      # computed / unmapped: null
    assert unconverted == sorted(["总收入合计", "杂项_未映射"])


def test_an_unknown_month_nulls_only_that_month(conn):
    good = {"record_key": "a", FUND: 7100.0}
    bad = {"record_key": "b", SCHWAB: 14600.0}                          # CNY with no sibling: missing_native
    served, _ = _ledger(conn, [("2026-10-01", [good]), ("2026-09-01", [bad])])
    assert served[0][1] is None and served[0][0][0][FUND] == pytest.approx(1000.0, abs=0.005)
    assert served[1][1] == "missing_native" and served[1][0][0][SCHWAB] is None
    assert served[1][0][0]["record_key"] == "b"


def test_the_ledger_cny_view_is_the_identity(conn):
    items = [{"record_key": "a", FUND: 7100.0, "总收入合计": 5.0}]
    served, unconverted = ledger_months_in_r([("2026-10-01", items)], default_ie_column_mapping(),
                                             cny_context(conn, today=TODAY))
    assert served == [(items, None)] and unconverted == []
