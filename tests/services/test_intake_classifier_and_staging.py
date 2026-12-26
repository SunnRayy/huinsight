"""Unit tests for Month-End Intake classifier, filename rules, and ephemeral staging (P13)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import openpyxl
import pytest

from src.services.intake.classifier import classify_file, validate_commit_filename
from src.services.intake.staging import (
    BatchExpiredError,
    BatchLimitError,
    FileTooLargeError,
    InvalidBatchIdError,
    MAX_OPEN_BATCHES,
    add_file_to_batch,
    create_batch,
    get_batch,
    patch_staged_file,
    remove_file_from_batch,
)


def _make_xlsx(path: Path, sheets: dict[str, list[list]]) -> Path:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    wb.save(path)
    return path


def _settings():
    return {
        "source_registry": {
            "financial_summary": {"file_patterns": {"main": "Financial_Summary_*.xlsx"}},
            "cn_fund": {"file_patterns": {"main": "funding_transactions.xlsx"}},
            "gold": {"file_patterns": {"main": "gold_ledger.xlsx"}},
            "rsu": {"file_patterns": {"main": "rsu_ledger.xlsx"}},
            "insurance": {"file_patterns": {"main": "insurance_ledger.xlsx"}},
        }
    }


def test_classifier_detects_all_ten_known_formats_by_content(tmp_path):
    s = _settings()

    fs = _make_xlsx(tmp_path / "random_fs.xlsx", {"资产负债": [[], [], [], ["日期"], ["2026-11-01"]], "月度收支": [["日期"]]})
    c = classify_file(fs, "random_fs.xlsx", s)
    assert (c.reader_key, c.role) == ("financial_summary", "workbook")
    assert c.commit_filename == "Financial_Summary_2026-11-01.xlsx"

    cn = _make_xlsx(tmp_path / "my_cn.xlsx", {"基金持仓汇总": [["Snapshot_Date"], ["2026-11-30"]], "基金交易记录": [["交易日期"]]})
    c = classify_file(cn, "my_cn.xlsx", s)
    assert (c.reader_key, c.role) == ("cn_fund", "workbook")
    assert c.commit_filename == "funding_transactions.xlsx"

    gold = _make_xlsx(tmp_path / "g.xlsx", {"黄金持仓": [["标的名称"]], "黄金交易记录": [["交易日期"], ["2026-11-20"]]})
    assert (classify_file(gold, "g.xlsx", s).reader_key) == "gold"

    rsu = _make_xlsx(tmp_path / "r.xlsx", {"Transactions": [["交易日期", "交易类型", "数量", "单位价格_USD"], ["2026-11-15", "RSU Vest", 10, 100]]})
    assert (classify_file(rsu, "r.xlsx", s).reader_key) == "rsu"

    ins = _make_xlsx(tmp_path / "i.xlsx", {"保险汇总": [["产品名称"]], "保费记录": [["日期"], ["2026-06-01"]]})
    assert (classify_file(ins, "i.xlsx", s).reader_key) == "insurance"

    # Schwab positions (uses Asset Type alias)
    sp = tmp_path / "export.csv"
    sp.write_text(
        '"Positions for account as of 11/30/2026"\n\n'
        '"Symbol","Description","Qty (Quantity)","Price","Mkt Val (Market Value)","Cost Basis","Asset Type"\n'
        '"VOO","ETF","10","$500","$5,000","$4,000","ETF"\n',
        encoding="utf-8",
    )
    c_sp = classify_file(sp, "export.csv", s)
    assert (c_sp.reader_key, c_sp.role) == ("schwab", "positions")
    assert c_sp.commit_filename == "Individual-Positions-2026-11-30.csv"

    # Schwab transactions
    st = tmp_path / "tx.csv"
    st.write_text(
        '"Date","Action","Symbol","Description","Quantity","Price","Fees & Comm","Amount"\n'
        '"11/25/2026","Buy","VOO","Buy","1","$500","$0","-$500"\n',
        encoding="utf-8",
    )
    c_st = classify_file(st, "tx.csv", s)
    assert (c_st.reader_key, c_st.role) == ("schwab", "transactions")
    assert c_st.commit_filename.startswith("Individual_XXX_Transactions_20261125")

    # IBKR flex CSV — compact YYYYMMDD sorts AFTER existing 20261101T...Z.csv
    ibkr = tmp_path / "flex.csv"
    ibkr.write_text(
        '"BOF","1","2","3","20261101","20261130"\n'
        '"BOS","POST","Open Positions"\n'
        '"Symbol","Quantity","MarkPrice","PositionValueInBase","ReportDate"\n'
        '"VOO","5","500","2500","2026-11-30"\n'
        '"EOS","POST"\n'
        '"BOS","CRTT","Cash Report"\n'
        '"CurrencyPrimary","EndingCash"\n'
        '"BASE_SUMMARY","100.00"\n'
        '"EOS","CRTT"\n',
        encoding="utf-8",
    )
    c_ibkr = classify_file(ibkr, "flex.csv", s)
    assert (c_ibkr.reader_key, c_ibkr.role) == ("ibkr", "flex_csv")
    assert c_ibkr.commit_filename == "IBKR_UIS_Report_20261130T235959Z.csv"
    assert c_ibkr.commit_filename > "IBKR_UIS_Report_20261101T120000Z.csv"

    # TTFund CLI pull JSON
    tt = tmp_path / "pull.json"
    tt.write_text(json.dumps({
        "format": "huinsight.ttfund_cli_pull.v1",
        "pulled_at": "2026-12-01T10:00:00",
        "query": {"start": "2026-11-01", "end": "2026-11-30"},
        "responses": [{"trade_type": "all", "result": {"success": True, "trade_list_result": {"trades": []}}}],
    }), encoding="utf-8")
    c_tt = classify_file(tt, "pull.json", s)
    assert (c_tt.reader_key, c_tt.role) == ("ttfund_cli_pull", "ttfund_json")
    assert c_tt.report_date == "2026-11-30"

    # FX reference CSV
    fx_csv = tmp_path / "fx.csv"
    fx_csv.write_text("date,DEXCHUS\n2026-11-30,7.2450\n", encoding="utf-8")
    c_fx = classify_file(fx_csv, "fx.csv", s)
    assert (c_fx.reader_key, c_fx.role) == ("fx_reference", "fx_csv")


@pytest.mark.parametrize("bad_name", ["legacy.xls", "macro.xlsm", "statement.pdf", "notes.txt"])
def test_classifier_rejects_disallowed_extensions_as_unknown(tmp_path, bad_name):
    p = tmp_path / bad_name
    p.write_bytes(b"dummy")
    c = classify_file(p, bad_name, _settings())
    assert (c.reader_key, c.role) == ("unknown", "unsupported")


def test_commit_filename_safety_validation():
    s = _settings()
    assert validate_commit_filename("Individual-Positions-2026-11-30.csv", "schwab", "positions", s)[0] is True
    for bad in (
        "../Individual-Positions-2026-11-30.csv",
        "sub/Individual-Positions-2026-11-30.csv",
        "sub\\Individual-Positions-2026-11-30.csv",
        "Individual-Positions-2026-11-30.csv\x00",
        "Individual-Positions-\n2026.csv",
        "Individual-Positions-2026-11-30.xlsx",
        "wrong_name.csv",
    ):
        ok, err = validate_commit_filename(bad, "schwab", "positions", s)
        assert not ok and err, f"Expected rejection for {bad!r}"


def test_staging_limits_eviction_and_ttl(tmp_path):
    root = tmp_path / "staging"
    base_now = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)

    # Create MAX_OPEN_BATCHES + 1 batches; oldest idle should be evicted
    batches = []
    for i in range(MAX_OPEN_BATCHES + 1):
        b = create_batch(staging_root=root, now=base_now + timedelta(minutes=i))
        batches.append(b)
    with pytest.raises(BatchExpiredError):
        get_batch(batches[0].batch_id, staging_root=root, now=base_now + timedelta(minutes=10))
    latest_b, _ = get_batch(batches[-1].batch_id, staging_root=root, now=base_now + timedelta(minutes=10))
    assert latest_b.batch_id == batches[-1].batch_id

    # Invalid UUID4 rejected
    with pytest.raises(InvalidBatchIdError):
        get_batch("../../etc/passwd", staging_root=root)

    # TTL expiration (61 minutes idle)
    with pytest.raises(BatchExpiredError):
        get_batch(latest_b.batch_id, staging_root=root, now=base_now + timedelta(minutes=75))


def test_staging_add_patch_remove_and_size_caps(tmp_path, monkeypatch):
    root = tmp_path / "staging"
    b = create_batch(target_month="2026-11", staging_root=root)
    csv_bytes = b"date,usd_cny\n2026-11-30,7.24\n"
    b2, staged = add_file_to_batch(b.batch_id, "fx.csv", csv_bytes, _settings(), staging_root=root)
    assert len(b2.files) == 1
    assert staged.reader_key == "fx_reference"

    # Patch invalid filename fails
    with pytest.raises(ValueError):
        patch_staged_file(b.batch_id, staged.file_id, reader_key="schwab", role="positions",
                          commit_filename="bad.csv", settings=_settings(), staging_root=root)

    # Patch valid override succeeds
    b3, patched = patch_staged_file(
        b.batch_id, staged.file_id, reader_key="schwab", role="positions",
        commit_filename="Individual-Positions-2026-11-30.csv", settings=_settings(), staging_root=root,
    )
    assert patched.reader_key == "schwab" and patched.detected_by == "manual"

    # Remove file
    b4 = remove_file_from_batch(b.batch_id, staged.file_id, staging_root=root)
    assert b4.files == []

    # Per-file size cap check
    monkeypatch.setattr("src.services.intake.staging.max_file_bytes", lambda: 10)
    with pytest.raises(FileTooLargeError):
        add_file_to_batch(b.batch_id, "big.csv", b"01234567890", _settings(), staging_root=root)

    # Max files per batch check
    monkeypatch.setattr("src.services.intake.staging.max_file_bytes", lambda: 1024)
    monkeypatch.setattr("src.services.intake.staging.MAX_FILES_PER_BATCH", 1)
    add_file_to_batch(b.batch_id, "one.csv", b"a,b\n1,2\n", _settings(), staging_root=root)
    with pytest.raises(BatchLimitError):
        add_file_to_batch(b.batch_id, "two.csv", b"a,b\n1,2\n", _settings(), staging_root=root)


def test_staging_auto_increments_multifile_collision_and_strips_windows_paths(tmp_path):
    root = tmp_path / "staging"
    b = create_batch(target_month="2026-11", staging_root=root)
    tx_csv = b'"Date","Action","Symbol","Description","Amount"\n"11/20/2026","Buy","VOO","B","-$100"\n'

    # Two generic-named schwab:transactions files -> auto-increment -01, -02
    _, f1 = add_file_to_batch(b.batch_id, "tx_a.csv", tx_csv, _settings(), staging_root=root)
    _, f2 = add_file_to_batch(b.batch_id, "tx_b.csv", tx_csv, _settings(), staging_root=root)
    assert f1.commit_filename == "Individual_XXX_Transactions_20261120-01.csv"
    assert f2.commit_filename == "Individual_XXX_Transactions_20261120-02.csv"

    # Windows backslash path stripped cleanly to plain basename
    _, f3 = add_file_to_batch(
        b.batch_id, r"C:\Users\owner\Downloads\fx_rates.csv", b"date,usd_cny\n2026-11-30,7.24\n",
        _settings(), staging_root=root,
    )
    assert f3.original_filename == "fx_rates.csv"
    assert f3.commit_filename == "fx_rates.csv"
    assert "\\" not in f3.original_filename


def test_staging_concurrent_uploads_preserve_all_files(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    root = tmp_path / "staging"
    b = create_batch(target_month="2026-11", staging_root=root)
    tx_csv = b'"Date","Action","Symbol","Description","Amount"\n"11/20/2026","Buy","VOO","B","-$100"\n'

    def _upload(idx: int):
        return add_file_to_batch(
            b.batch_id, f"tx_{idx}.csv", tx_csv, _settings(), staging_root=root
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_upload, range(6)))

    assert len(results) == 6
    final_batch, _ = get_batch(b.batch_id, staging_root=root)
    assert len(final_batch.files) == 6
    commit_names = {f.commit_filename for f in final_batch.files}
    assert len(commit_names) == 6  # zero lost files and zero colliding commit_filenames
