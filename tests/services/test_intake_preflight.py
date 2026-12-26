"""Unit tests for all Month-End Intake pre-flight checks PF-00a through PF-08 (P13)."""
from __future__ import annotations

import json
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

import openpyxl
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.financial_analysis.twr import INVESTMENT_VALUE_COLUMNS
from src.services.intake.preflight import run_preflight_validation
from src.services.intake.staging import add_file_to_batch, create_batch, get_batch


def _make_xlsx_bytes(tmp_path: Path, name: str, sheets: dict[str, list[list]], *, formulas: dict | None = None) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sname, rows in sheets.items():
        ws = wb.create_sheet(sname)
        for r in rows:
            ws.append(r)
    if formulas:
        for (sname, cell_ref), formula_str in formulas.items():
            wb[sname][cell_ref] = formula_str
    p = tmp_path / name
    wb.save(p)
    return p.read_bytes()


def _inject_cached_formula_value(xlsx_path: Path, sheet_xml_path: str, cell_ref: str, formula: str, cached: str) -> None:
    """Write a formula cell WITH a cached <v> value so openpyxl data_only=True & False both read cleanly."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ET.register_namespace("", ns)
    with zipfile.ZipFile(xlsx_path, "r") as zin:
        items = {name: zin.read(name) for name in zin.namelist()}
    root = ET.fromstring(items[sheet_xml_path])
    for c in root.iter(f"{{{ns}}}c"):
        if c.get("r") == cell_ref:
            for child in list(c):
                c.remove(child)
            f_el = ET.SubElement(c, f"{{{ns}}}f")
            f_el.text = formula.lstrip("=")
            v_el = ET.SubElement(c, f"{{{ns}}}v")
            v_el.text = cached
            c.attrib.pop("t", None)
    items[sheet_xml_path] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with zipfile.ZipFile(xlsx_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in items.items():
            zout.writestr(name, data)


@pytest.fixture
def mem_db():
    db = DatabaseConnector(":memory:")
    initialize_schema(db)
    db.run_migrations()
    yield db
    db.close()


def _fs_base_sheets(rate_r6=7.2450, schwab_usd=5000.0, ibkr_usd=2600.0, gold_g=10.0, raw_r6=2000.0):
    headers = [
        "日期",
        "USD Rate",
        *INVESTMENT_VALUE_COLUMNS,
        "Schwab_USD",
        "IBKR_USD",
        "纸黄金(克)",
        "现金_储蓄A",
        "合计流动资产",
    ]
    return {
        "资产负债": [
            ["Title"], [], [], headers,
            ["2026-10-01", 7.1000, 10000, 30000, 15000, 5000, 0, 5000, 4200, 2100, 10.0, 1000.0, 100000],
            ["2026-11-01", rate_r6, 11000, 36225, 18837, 5200, 0, 5200, schwab_usd, ibkr_usd, gold_g, raw_r6, 120000],
            # In-progress draft month — must NOT hijack automatic target_month on 2026-12-23
            ["2026-12-01", 7.2500, 11500, 37000, 19000, 5300, 0, 5300, schwab_usd, ibkr_usd, gold_g, raw_r6, 125000],
        ],
        "月度收支": [["日期", "总收入"], ["2026-11-01", 10000]],
    }


def _settings_with_dirs(tmp_path: Path):
    dirs = {}
    for k in ("financial_summary", "cn_fund", "gold", "rsu", "insurance", "schwab", "ibkr"):
        d = tmp_path / "sources" / k
        d.mkdir(parents=True, exist_ok=True)
        dirs[k] = str(d)
    return {
        "source_registry": {
            "financial_summary": {"data_dir": dirs["financial_summary"], "file_patterns": {"main": "Financial_Summary.xlsx"}},
            "cn_fund": {"data_dir": dirs["cn_fund"], "file_patterns": {"main": "funding_transactions.xlsx"}},
            "gold": {"data_dir": dirs["gold"], "file_patterns": {"main": "gold.xlsx"}},
            "rsu": {"data_dir": dirs["rsu"], "file_patterns": {"main": "rsu.xlsx"}},
            "insurance": {"data_dir": dirs["insurance"], "file_patterns": {"main": "insurance.xlsx"}},
            "schwab": {"data_dir": dirs["schwab"], "file_patterns": {"positions": "Individual-Positions-*.csv", "transactions": "Individual_*_Transactions_*.csv"}},
            "ibkr": {"data_dir": dirs["ibkr"], "file_patterns": {"flex": "IBKR_UIS_Report*.csv"}},
        },
        "preflight": {"raw_input_columns": ["现金_储蓄A"]},
    }


def test_pf01_uncached_formula_and_pf03a_pf03b_and_pf03c(tmp_path, mem_db):
    root = tmp_path / "staging"
    settings = _settings_with_dirs(tmp_path)
    # Seed official last-business-day USDCNY rate for 2026-11-30 (Monday)
    mem_db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 7.2450, 'FRED:DEXCHUS')", [date(2026, 11, 30)])

    # Create FS with a hardcoded FX multiplier and stale USD Rate ref (cached values so openpyxl reads them)
    fs_path = tmp_path / "Financial_Summary.xlsx"
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sname, rows in _fs_base_sheets(rate_r6=7.2500, raw_r6=1000.0).items():
        ws = wb.create_sheet(sname)
        for r in rows:
            ws.append(r)
    wb.save(fs_path)
    _inject_cached_formula_value(fs_path, "xl/worksheets/sheet1.xml", "D6", "=$I6*7.1234", "35617")
    _inject_cached_formula_value(fs_path, "xl/worksheets/sheet1.xml", "E6", "=J6*$B$5", "18460")

    b = create_batch(staging_root=root)
    add_file_to_batch(b.batch_id, "Financial_Summary.xlsx", fs_path.read_bytes(), settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)

    report = run_preflight_validation(batch.files, mem_db, batch_dir=bdir, settings=settings, today=date(2026, 12, 23))
    # Auto target_month capped at 2026-11 despite 2026-12 draft row!
    assert report.target_month == "2026-11"
    by_id = {}
    for c in report.checks:
        by_id.setdefault(c.check_id, []).append(c)

    assert any(c.severity == "fail" and c.cell == "D6" for c in by_id["PF-03a"])
    assert any(c.severity == "fail" and c.cell == "E6" for c in by_id["PF-03b"])
    assert any(c.severity == "fail" for c in by_id["PF-03c"])  # 7.2500 vs official 7.2450
    assert any(c.severity == "warn" and c.cell == "L6" for c in by_id["PF-02"])  # 1000.0 == prev 1000.0
    assert any(c.severity == "info" and c.data["currency"] == "CNY" and c.data["basis"] == "raw_workbook"
               for c in by_id["PF-08"])
    assert report.can_commit is False

    # Now test uncached formula cell -> PF-01 FAIL
    uncached_bytes = _make_xlsx_bytes(tmp_path, "uncached.xlsx", _fs_base_sheets(), formulas={("资产负债", "D6"): "=I6*B6"})
    b2 = create_batch(staging_root=root)
    add_file_to_batch(b2.batch_id, "Financial_Summary.xlsx", uncached_bytes, settings, staging_root=root)
    batch2, bdir2 = get_batch(b2.batch_id, staging_root=root)
    rep2 = run_preflight_validation(batch2.files, mem_db, batch_dir=bdir2, settings=settings, today=date(2026, 12, 23))
    assert any(c.check_id == "PF-01" and c.severity == "fail" for c in rep2.checks)


def test_pf03c_warns_on_live_fx_and_official_csv_overrides(tmp_path, mem_db):
    root = tmp_path / "staging"
    settings = _settings_with_dirs(tmp_path)
    mem_db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 7.2000, 'live:yfinance')", [date(2026, 11, 30)])
    fs_bytes = _make_xlsx_bytes(tmp_path, "Financial_Summary.xlsx", _fs_base_sheets(rate_r6=7.2450))

    b = create_batch(target_month="2026-11", staging_root=root)
    add_file_to_batch(b.batch_id, "Financial_Summary.xlsx", fs_bytes, settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)
    rep = run_preflight_validation(batch.files, mem_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    pf03c = [c for c in rep.checks if c.check_id == "PF-03c"]
    assert pf03c[0].severity == "warn" and pf03c[0].blocking is False

    # Stage an official fx_reference CSV matching 7.2450 -> PASS
    add_file_to_batch(b.batch_id, "fx.csv", b"date,usd_cny\n2026-11-30,7.2450\n", settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)
    rep_ok = run_preflight_validation(batch.files, mem_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    assert [c for c in rep_ok.checks if c.check_id == "PF-03c"][0].severity == "pass"


def test_pf04_pf05_pf06_and_merged_context(tmp_path, mem_db):
    root = tmp_path / "staging"
    settings = _settings_with_dirs(tmp_path)
    mem_db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 7.2450, 'FRED:DEXCHUS')", [date(2026, 11, 30)])

    # Commit Financial Summary on disk (NOT staged) — verifies merged context!
    fs_committed = Path(settings["source_registry"]["financial_summary"]["data_dir"]) / "Financial_Summary.xlsx"
    fs_committed.write_bytes(_make_xlsx_bytes(tmp_path, "fs_c.xlsx", _fs_base_sheets(schwab_usd=5200.0, ibkr_usd=2600.0, gold_g=15.0)))

    # Stage Schwab Positions (with Account Total row — must NOT double-count!)
    schwab_csv = (
        '"Positions for account as of 11/30/2026"\n\n'
        '"Symbol","Description","Qty (Quantity)","Price","Mkt Val (Market Value)","Cost Basis","Security Type"\n'
        '"VOO","ETF","10","$500","$5,000.00","$4,000.00","ETF"\n'
        '"Cash & Cash Investments","Cash","--","--","$200.00","--","Cash and Money Market"\n'
        '"Account Total","Total","--","--","$5,200.00","$4,000.00",""\n'
    ).encode("utf-8")

    # Stage IBKR Flex CSV (POST 2500 + CRTT EndingCash 100 = 2600 -> matches FS)
    ibkr_csv = (
        '"BOF","1","2","3","20261101","20261130"\n'
        '"BOS","POST","Open Positions"\n'
        '"Symbol","Quantity","MarkPrice","PositionValueInBase","CostBasisPrice","FifoPnlUnrealized","ReportDate"\n'
        '"VOO","5","500","2500","400","500","2026-11-30"\n'
        '"EOS","POST"\n'
        '"BOS","CRTT","Cash Report"\n'
        '"CurrencyPrimary","EndingCash"\n'
        '"BASE_SUMMARY","100.00"\n'
        '"EOS","CRTT"\n'
    ).encode("utf-8")

    # Stage RSU with bad rows (unrecognized '卖出', positive Sell, negative cumulative)
    rsu_bytes = _make_xlsx_bytes(tmp_path, "rsu.xlsx", {
        "Transactions": [
            ["交易日期", "资产名称", "交易类型", "数量", "单位价格_USD"],
            ["2026-10-15", "StockA", "RSU Vest", 10, 100],
            ["2026-11-10", "StockA", "卖出", -2, 110],
            ["2026-11-15", "StockA", "Sell", 5, 110],
            ["2026-11-20", "StockA", "Sell", -20, 110],
        ]
    })

    # Stage Gold with 10g ledger vs 15g committed Financial Summary -> PF-06 WARN (cross-file merged context!)
    gold_bytes = _make_xlsx_bytes(tmp_path, "gold.xlsx", {
        "黄金持仓": [["标的名称", "持有数量", "当前市值", "交易账户"], ["纸黄金", 10.0, 5000, "BankA"]],
        "黄金交易记录": [["交易日期", "标的名称", "交易类型", "金额", "数量"], ["2026-11-10", "纸黄金", "买入", 5000, 10.0]],
    })

    b = create_batch(target_month="2026-11", staging_root=root)
    add_file_to_batch(b.batch_id, "Individual-Positions-2026-11-30.csv", schwab_csv, settings, staging_root=root)
    add_file_to_batch(b.batch_id, "IBKR_UIS_Report_20261130T235959Z.csv", ibkr_csv, settings, staging_root=root)
    add_file_to_batch(b.batch_id, "rsu.xlsx", rsu_bytes, settings, staging_root=root)
    add_file_to_batch(b.batch_id, "gold.xlsx", gold_bytes, settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)

    rep = run_preflight_validation(batch.files, mem_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    pf04 = [c for c in rep.checks if c.check_id == "PF-04"]
    assert len(pf04) == 2 and all(c.severity == "pass" for c in pf04)
    pf05a = [c for c in rep.checks if c.check_id == "PF-05a" and c.severity == "fail"]
    assert len(pf05a) == 2  # '卖出' unrecognized + positive Sell
    pf05b = [c for c in rep.checks if c.check_id == "PF-05b" and c.severity == "fail"]
    assert len(pf05b) == 1  # cumulative 10 + 5 - 20 = -5 < 0
    pf06 = [c for c in rep.checks if c.check_id == "PF-06" and c.severity == "warn"]
    assert len(pf06) == 1 and "Financial_Summary.xlsx" in pf06[0].detail


def test_pf00a_exempts_cn_partial_snapshot_and_pf07_and_pf00b(tmp_path, mem_db):
    root = tmp_path / "staging"
    settings = _settings_with_dirs(tmp_path)

    # CN Fund with partial snapshot (3 funds on 2026-10-31, only 1 fund on 2026-11-30) + short TWR估算口径
    cn_bytes = _make_xlsx_bytes(tmp_path, "funding_transactions.xlsx", {
        "基金持仓汇总": [
            ["Asset_ID", "Asset_Name", "Quantity", "Market_Price_Unit", "Market_Value_Raw", "Snapshot_Date"],
            ["CN_FUND_900001", "Fund1", 100, 1.0, 100, "2026-10-31"],
            ["CN_FUND_900002", "Fund2", 100, 1.0, 100, "2026-10-31"],
            ["CN_FUND_900003", "Fund3", 100, 1.0, 100, "2026-10-31"],
            ["CN_FUND_900001", "Fund1", 100, 1.1, 110, "2026-11-30"],
        ],
        "基金交易记录": [["交易日期", "基金代码", "基金名称", "操作类型", "交易金额", "交易份额"]],
        "TWR估算口径": [["coverage_end", "2026-10-31"]],
    })

    # Put a higher-sorting older IBKR file on disk to test PF-00b alphabetical selection
    ibkr_dir = Path(settings["source_registry"]["ibkr"]["data_dir"])
    (ibkr_dir / "IBKR_UIS_Report_20261115T999999Z.csv").write_text(
        '"BOF","1","2","3","20261101","20261115"\n"BOS","POST"\n"ReportDate"\n"2026-11-15"\n"EOS","POST"\n',
        encoding="utf-8",
    )
    staged_ibkr = (
        '"BOF","1","2","3","20261101","20261130"\n'
        '"BOS","POST"\n"Symbol","Quantity","MarkPrice","PositionValueInBase","ReportDate"\n'
        '"VOO","1","500","500","2026-11-30"\n"EOS","POST"\n'
        '"BOS","CRTT"\n"CurrencyPrimary","EndingCash"\n"BASE_SUMMARY","0"\n"EOS","CRTT"\n'
    ).encode("utf-8")

    # Multiple schwab:transactions allowed (no duplicate failure!)
    st1 = b'"Date","Action","Symbol","Description","Amount"\n"11/10/2026","Buy","VOO","B","-$100"\n'
    st2 = b'"Date","Action","Symbol","Description","Amount"\n"11/20/2026","Buy","VOO","B","-$100"\n'

    b = create_batch(target_month="2026-11", staging_root=root)
    add_file_to_batch(b.batch_id, "funding_transactions.xlsx", cn_bytes, settings, staging_root=root)
    add_file_to_batch(b.batch_id, "IBKR_UIS_Report_20261101T000000Z.csv", staged_ibkr, settings, staging_root=root)
    add_file_to_batch(b.batch_id, "Individual_XXX_Transactions_20261110.csv", st1, settings, staging_root=root)
    add_file_to_batch(b.batch_id, "Individual_XXX_Transactions_20261120.csv", st2, settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)

    rep = run_preflight_validation(batch.files, mem_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    # PF-00a must NOT fail on partial_snapshot_warning or on 2 schwab:transactions
    assert not any(c.check_id == "PF-00a" and c.severity == "fail" for c in rep.checks)
    # PF-07 emits WARN for partial snapshot AND short coverage
    pf07_warns = [c for c in rep.checks if c.check_id == "PF-07" and c.severity == "warn"]
    assert len(pf07_warns) == 2
    # PF-00b flags higher-sorting existing IBKR file and suggests higher rename because staged date 2026-11-30 >= 2026-11-15
    pf00b = [c for c in rep.checks if c.check_id == "PF-00b" and c.severity == "warn"]
    assert len(pf00b) == 1 and pf00b[0].data["suggested_commit_filename"] is not None

    # Adding a TTFund CLI pull covering 2026-11-30 clears the PF-07 coverage warning!
    tt = json.dumps({
        "format": "huinsight.ttfund_cli_pull.v1",
        "pulled_at": "2026-12-01T10:00:00",
        "query": {"start": "2026-11-01", "end": "2026-11-30"},
        "responses": [{"trade_type": "all", "result": {"success": True, "trade_list_result": {"trades": []}}}],
    }).encode("utf-8")
    add_file_to_batch(b.batch_id, "ttfund.json", tt, settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)
    rep2 = run_preflight_validation(batch.files, mem_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    assert len([c for c in rep2.checks if c.check_id == "PF-07" and c.severity == "warn"]) == 1


def test_preflight_corrupt_xlsx_and_all_missing_twr_cols_and_dup_commit_name(tmp_path, mem_db):
    from src.services.intake.staging import patch_staged_file

    root = tmp_path / "staging"
    settings = _settings_with_dirs(tmp_path)

    # #1: Corrupt .xlsx manually assigned to financial_summary/rsu/gold/cn_fund never crashes with 500
    b = create_batch(target_month="2026-11", staging_root=root)
    for idx, (rk, cname) in enumerate((
        ("financial_summary", "Financial_Summary.xlsx"),
        ("rsu", "rsu.xlsx"),
        ("gold", "gold.xlsx"),
        ("cn_fund", "funding_transactions.xlsx"),
    )):
        _, sf = add_file_to_batch(b.batch_id, f"corrupt_{idx}.xlsx", b"not-a-zip-xlsx", settings, staging_root=root)
        patch_staged_file(b.batch_id, sf.file_id, reader_key=rk, role="workbook", commit_filename=cname, settings=settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)
    rep = run_preflight_validation(batch.files, mem_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    assert rep.can_commit is False and rep.fail_count >= 4

    # #2: Duplicate (reader_key, commit_filename) in schwab:transactions -> PF-00a blocking FAIL
    tx = b'"Date","Action","Symbol","Description","Amount"\n"11/20/2026","Buy","VOO","B","-$100"\n'
    b2 = create_batch(target_month="2026-11", staging_root=root)
    _, t1 = add_file_to_batch(b2.batch_id, "Individual_XXX_Transactions_20261120.csv", tx, settings, staging_root=root)
    _, t2 = add_file_to_batch(b2.batch_id, "Individual_XXX_Transactions_20261121.csv", tx, settings, staging_root=root)
    patch_staged_file(b2.batch_id, t2.file_id, commit_filename=t1.commit_filename, settings=settings, staging_root=root)
    batch2, bdir2 = get_batch(b2.batch_id, staging_root=root)
    rep2 = run_preflight_validation(batch2.files, mem_db, batch_dir=bdir2, target_month="2026-11", settings=settings)
    assert any(c.check_id == "PF-00a" and c.severity == "fail" and "overwrite" in c.detail for c in rep2.checks)

    # #7: Financial Summary with ZERO INVESTMENT_VALUE_COLUMNS in row 4 -> PF-01 FAIL (not pass with 0)
    b3 = create_batch(target_month="2026-11", staging_root=root)
    empty_hdr_fs = _make_xlsx_bytes(tmp_path, "no_twr_cols.xlsx", {
        "资产负债": [[], [], [], ["日期", "USD Rate"], ["2026-11-01", 7.2450]],
        "月度收支": [["日期"], ["2026-11-01"]],
    })
    add_file_to_batch(b3.batch_id, "Financial_Summary.xlsx", empty_hdr_fs, settings, staging_root=root)
    batch3, bdir3 = get_batch(b3.batch_id, staging_root=root)
    rep3 = run_preflight_validation(batch3.files, mem_db, batch_dir=bdir3, target_month="2026-11", settings=settings)
    assert any(c.check_id == "PF-01" and c.severity == "fail" and "TWR scope" in c.detail for c in rep3.checks)


def test_preflight_schwab_txns_not_misrouted_as_positions_and_pf00b_workbook_hint(tmp_path, mem_db):
    root = tmp_path / "staging"
    settings = _settings_with_dirs(tmp_path)
    settings["source_registry"]["financial_summary"]["file_patterns"] = {"main": "Financial_Summary_*.xlsx"}

    # #3: Only schwab:transactions committed (no schwab:positions) -> PF-04 must NOT misroute transactions CSV!
    schwab_dir = Path(settings["source_registry"]["schwab"]["data_dir"])
    (schwab_dir / "Individual_XXX_Transactions_20261120.csv").write_text(
        '"Date","Action","Symbol","Description","Amount"\n"11/20/2026","Buy","VOO","B","-$100"\n', encoding="utf-8"
    )
    # #4: Existing workbook with older data (2026-10-01) sorts alphabetically AFTER staged newer workbook (2026-11-01)
    fs_dir = Path(settings["source_registry"]["financial_summary"]["data_dir"])
    old_fs = _make_xlsx_bytes(tmp_path, "old_fs.xlsx", {
        "资产负债": [[], [], [], ["日期"], ["2026-10-01"]], "月度收支": [["日期"]],
    })
    (fs_dir / "Financial_Summary_zzz_old.xlsx").write_bytes(old_fs)

    b = create_batch(target_month="2026-11", staging_root=root)
    new_fs = _make_xlsx_bytes(tmp_path, "Financial_Summary_2026-11-01.xlsx", _fs_base_sheets())
    add_file_to_batch(b.batch_id, "Financial_Summary_2026-11-01.xlsx", new_fs, settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)

    rep = run_preflight_validation(batch.files, mem_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    assert not any(c.check_id == "PF-04" for c in rep.checks)  # transactions CSV was NOT treated as positions!
    pf00b = [c for c in rep.checks if c.check_id == "PF-00b" and c.severity == "warn"]
    assert len(pf00b) == 1
    assert "appears newer" not in (pf00b[0].fix_hint or "")  # staged is newer, never claim existing is newer!
    assert pf00b[0].data["staged_date"] >= pf00b[0].data["existing_date"]
