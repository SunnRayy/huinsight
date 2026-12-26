"""The Excel archive: values only, and readable by the readers it came from (docs/api-specs/light-web-ledger.md §4)."""
from __future__ import annotations

from datetime import date

import openpyxl
import pandas as pd
import pytest

from src.services.intake.preflight_ledgers import run_gold_checks, run_rsu_checks
from src.services.light_ledger import archive_export
from src.services.light_ledger.errors import LedgerError
from src.sources.config_driven_reader import sync_config_source
from src.sources.reader_config import load_reader_config
from src.sources.workbook_formulas import uncached_formula_cells
from src.sync.phases._ingest import _normalize_transactions_df
from src.validation.source_format_validator import validate_gold_format, validate_rsu_format
from tests.services.light_ledger import _fixture as F
from tests.services.light_ledger import _ledgers as L

MONTH_END = date(2026, 6, 30)


@pytest.fixture
def web(db):
    L.seed_ledgers(db)
    L.to_web(db, L.GOLD, L.RSU)
    L.post(db, L.gold("2026-06-05", qty=8, commission_fee=3, memo="=1+1"))
    L.post(db, L.rsu("2026-06-05", tax_withheld_shares=4, bank_receipt=12.5, memo="=HYPERLINK(1)"))
    L.post(db, L.rsu("2026-06-06", "sell", 5, 130, commission_fee=2))
    return db


def built(db, tmp_path, scope):
    content, name = archive_export.build_archive_workbook(db, scope=scope)
    path = tmp_path / name
    path.write_bytes(content)
    return path


def table(path, sheet):
    rows = list(openpyxl.load_workbook(path)[sheet].iter_rows(values_only=True))
    return rows[0], [dict(zip(rows[0], r)) for r in rows[1:]]


def no_formulas(path):
    for sheet in openpyxl.load_workbook(path).worksheets:
        for row in sheet.iter_rows():
            assert not [c.coordinate for c in row if c.data_type == "f"], sheet.title
    assert uncached_formula_cells(path) == {}


@pytest.mark.parametrize("scope, name, sheets", [
    ("gold", "Gold_transactions_archive_20260615.xlsx", ["黄金持仓", "黄金交易记录"]),
    ("rsu", "RSU_transactions_archive_20260615.xlsx", ["Transactions"]),
    ("manual_flows", "Manual_Asset_Flows_archive_20260615.xlsx", ["资金流水", "汇总核对"]),
    ("all", "Huinsight_Ledger_Archive_20260615.xlsx",
     ["黄金持仓", "黄金交易记录", "Transactions", "资金流水", "汇总核对"]),
])
def test_names_sheets_and_values_only(web, tmp_path, scope, name, sheets):
    path = built(web, tmp_path, scope)
    assert path.name == name and openpyxl.load_workbook(path).sheetnames == sheets
    no_formulas(path)


def test_an_unknown_scope(web):
    with pytest.raises(LedgerError) as caught:
        archive_export.build_archive_workbook(web, scope="everything")
    assert (caught.value.status, caught.value.code) == (422, "ERR_INVALID_SCOPE")


# ── gold ─────────────────────────────────────────────────────────────────────

def test_the_gold_sheets(web, tmp_path):
    path = built(web, tmp_path, "gold")
    header, (position,) = table(path, "黄金持仓")
    assert header == archive_export.GOLD_HOLDINGS
    assert (position["标的名称"], position["持有数量"], position["单位"], position["单价"], position["当前市值"],
            position["交易账户"]) == ("纸黄金", 80, "克", 600, 48000, "汇总")
    assert position["未实现盈亏"] == pytest.approx(48000 - 80 * position["平均成本价"], abs=0.01)
    header, trades = table(path, "黄金交易记录")
    assert header == archive_export.GOLD_TRADES
    assert [(t["交易类型"], t["数量"], t["金额"], t["来源"]) for t in trades] == [
        ("买入", 100, 50000, "工作簿"), ("结息", 2, 0, "工作簿"), ("卖出", 30, 18000, "工作簿"),
        ("买入", 8, 4800, "网页录入")]


def gold_reader(path):
    """What the sync would read from this file."""
    config = {"source_registry": {"gold": {"enabled": True, "data_dir": str(path.parent),
                                           "file_patterns": {"workbook": path.name}}}}
    return sync_config_source(config, load_reader_config("config/readers/gold.yaml"))


def test_the_gold_archive_goes_back_in(web, tmp_path):
    path = built(web, tmp_path, "gold")
    assert validate_gold_format(path).is_valid
    checks = run_gold_checks((path, path.name, "staged"), MONTH_END, {}, None)
    assert [(c.check_id, c.severity) for c in checks] == [("PF-06", "pass")]
    assert _stored(web, L.GOLD) == _read(gold_reader(path), L.GOLD)


def test_gold_sold_out_leaves_a_row_of_zero_grams(web, tmp_path):
    L.post(web, L.gold("2026-06-15", "sell", 80, 620))
    path = built(web, tmp_path, "gold")
    _, (position,) = table(path, "黄金持仓")
    assert (position["标的名称"], position["持有数量"], position["当前市值"]) == ("纸黄金", 0, 0)
    assert validate_gold_format(path).is_valid
    assert [c.severity for c in run_gold_checks((path, path.name, "staged"), MONTH_END, {}, None)] == ["pass"]


# ── RSU ──────────────────────────────────────────────────────────────────────

def test_the_rsu_sheet_uses_the_workbooks_names(web, tmp_path):
    L.post(web, L.rsu("2026-06-07", asset="RSU_AMZN"))           # the reader's own mapping names this one
    path = built(web, tmp_path, "rsu")
    header, trades = table(path, "Transactions")
    assert header == archive_export.RSU_TRADES
    assert {t["资产名称"] for t in trades} == {"DEMO", "GONE", "Amazon RSU"}
    vest, sale = trades[-3], trades[-2]
    assert (vest["交易类型"], vest["数量"], vest["总金额_USD"], vest["代扣税股数"], vest["到账金额"], vest["单位"]) == (
        "RSU Vest", 10, 1300, 4, 12.5, "股")
    assert (sale["交易类型"], sale["数量"], sale["总金额_USD"], sale["手续费_USD"]) == ("Sell", -5, -650, 2)
    assert vest["备注"] == "=HYPERLINK(1)"                       # text, not a formula


def test_the_rsu_archive_goes_back_in(web, tmp_path):
    path = built(web, tmp_path, "rsu")
    assert validate_rsu_format(path).is_valid
    checks, shares = run_rsu_checks((path, path.name, "staged"), MONTH_END)
    assert [(c.check_id, c.severity) for c in checks] == [("PF-05a", "pass"), ("PF-05b", "pass")]
    assert shares == {"DEMO": 30, "GONE": 0}
    config = {"source_registry": {"rsu": {"enabled": True, "data_dir": str(tmp_path),
                                          "file_patterns": {"workbook": path.name}}}}
    read = sync_config_source(config, load_reader_config("config/readers/rsu.yaml"))
    assert _stored(web, L.RSU) == _read(read, L.RSU)


_COLUMNS = ["transaction_date", "asset_id", "transaction_type", "quantity", "price_unit", "amount_gross", "amount_net",
            "commission_fee"]


def _stored(db, source):
    return _rows(pd.DataFrame(db.execute(f"SELECT {', '.join(_COLUMNS)} FROM transactions WHERE source_system = ?",
                                         [source]).fetchall(), columns=_COLUMNS))


def _read(result, source):
    return _rows(_normalize_transactions_df(result["transactions"], source)[_COLUMNS])


def _rows(frame):
    return sorted((str(r[0])[:10], r[1], r[2], *(round(float(v or 0), 4) for v in r[3:])) for r in
                  frame.itertuples(index=False))


# ── bank products ────────────────────────────────────────────────────────────

def test_the_bank_sheets(db, tmp_path):
    F.balances(db, F.WEALTH, [("2026-01", 100000), ("2026-02", 160000), ("2026-03", 160500)])
    F.flow(db, F.WEALTH, "2026-01-31", "opening", 100000)
    F.flow(db, F.WEALTH, "2026-03-05", "in", 100)
    F.flow(db, F.WEALTH, "2026-04-20", "out", 50)
    F.balances(db, F.BOND, [("2026-01", 5000)])
    F.flow(db, F.BOND, "2026-03-10", "opening", 5000)
    path = built(db, tmp_path, "manual_flows")
    header, flows = table(path, "资金流水")
    assert header == archive_export.FLOWS
    assert [(f["资产ID"], f["方向"], f["金额"], f["币种"]) for f in flows] == [
        (F.WEALTH, "期初", 100000, "CNY"), (F.WEALTH, "转入", 100, "CNY"), (F.BOND, "期初", 5000, "CNY"),
        (F.WEALTH, "转出", 50, "CNY")]
    header, summary = table(path, "汇总核对")
    assert header == archive_export.RECONCILIATION
    bond, wealth = summary
    assert (wealth["期初本金"], wealth["累计转入"], wealth["当前市值"], wealth["累计收益"]) == (100000, 100, 160500, 60400)
    assert wealth["月度核对状态"] == "待核对: 2026-02; 1 笔流水晚于最新余额"
    assert (bond["累计收益"], bond["月度核对状态"]) == (None, "期初之后尚无余额")


def test_an_older_database_exports_without_flows(db, tmp_path):
    L.seed_ledgers(db)
    F.before_v234(db)
    path = built(db, tmp_path, "all")
    assert table(path, "资金流水")[1] == [] and len(table(path, "Transactions")[1]) == 4


def test_legacy_rsu_vest_row_exports_positive_vest(web, tmp_path):
    web.execute(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, price_unit, "
        "amount_gross, amount_net, commission_fee, currency, source_system) "
        "VALUES (DATE '2026-01-15', ?, 'DEMO', 'rsu_vest', 12, 110, 1320, 1320, 0, 'USD', ?)",
        [L.DEMO, L.RSU],
    )
    path = built(web, tmp_path, "rsu")
    _, trades = table(path, "Transactions")
    legacy = next(t for t in trades if t["数量"] == 12)
    assert (legacy["交易类型"], legacy["数量"], legacy["总金额_USD"]) == ("RSU Vest", 12, 1320)
