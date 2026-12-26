"""Regression tests for Independent Opus Diff Review items (#1–#10)."""
from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from unittest.mock import patch

import openpyxl
import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.financial_analysis.twr import INVESTMENT_VALUE_COLUMNS
from src.services.intake import commit as commit_mod
from src.services.intake.commit import (
    BatchCommitInProgressError,
    SyncInProgressError,
    commit_intake_batch,
    record_sync_started_at,
)
from src.services.intake.preflight import run_preflight_validation
from src.services.intake.staging import add_file_to_batch, create_batch, get_batch


def _make_xlsx(tmp_path: Path, name: str, sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sname, rows in sheets.items():
        ws = wb.create_sheet(sname)
        for r in rows:
            ws.append(r)
    p = tmp_path / name
    wb.save(p)
    return p.read_bytes()


def _settings(tmp_path: Path) -> dict:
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


@pytest.fixture
def file_db(tmp_path):
    db_path = tmp_path / "intake_audit.duckdb"
    db = DatabaseConnector(str(db_path))
    initialize_schema(db)
    db.run_migrations()
    yield db
    db.close()


def _valid_insurance_bytes(tmp_path: Path) -> bytes:
    return _make_xlsx(tmp_path, "insurance.xlsx", {
        "保险汇总": [
            ["产品名称", "年保费", "保额", "保单状态"],
            ["Term Life", 3000, 1000000, "有效"],
        ],
        "保费记录": [
            ["日期", "保费"],
            ["2026-11-15", 3000],
        ],
    })


def test_item1_record_sync_started_at_never_raises_and_commit_still_200(tmp_path, file_db, monkeypatch):
    # Direct helper call on an unwritable / missing path logs warning and never raises
    asyncio.run(record_sync_started_at(str(tmp_path / "missing_dir" / "bad.duckdb"), "b1", "2026-12-23T00:00:00Z"))

    # Route test: even if record_sync_started_at fails after begin_full_sync, commit returns HTTP 200
    settings = _settings(tmp_path)
    root = tmp_path / "staging"
    monkeypatch.setenv("UIS_GCS_BUCKET", "test-bucket")

    def _override_db():
        yield file_db

    async def _boom(*_args, **_kwargs):
        raise RuntimeError("db temporarily busy")

    app.dependency_overrides[get_db] = _override_db
    try:
        with (
            patch("src.services.intake.staging.default_staging_root", return_value=root),
            patch("src.services.settings_manager.load_settings", return_value=settings),
            patch("src.api.routes.intake.current_sync", return_value={"running": False}),
            patch("src.api.routes.intake.begin_full_sync", return_value="2026-12-23T12:00:00Z"),
            patch("src.api.routes.intake.record_sync_started_at", side_effect=_boom),
            patch("src.services.intake.publish.upload_source_to_gcs", return_value=True),
            patch("src.services.intake.publish.prune_source_blobs", return_value=[]),
        ):
            client = TestClient(app)
            b_id = client.post("/api/intake/batches", json={"target_month": "2026-11"}).json()["batch_id"]
            ins = _valid_insurance_bytes(tmp_path)
            r_up = client.post(
                f"/api/intake/batches/{b_id}/files",
                files={"file": ("insurance.xlsx", ins, "application/octet-stream")},
            )
            assert r_up.status_code == 200
            r_commit = client.post(
                f"/api/intake/batches/{b_id}/commit",
                json={"acknowledge_warnings": True, "trigger_sync": True},
            )
            assert r_commit.status_code == 200
            body = r_commit.json()
            assert body["committed"] is True
            assert body["sync_started_at"] == "2026-12-23T12:00:00Z"
            # Item #8: committed_files omits local filesystem path
            assert body["committed_files"]
            for cf in body["committed_files"]:
                assert set(cf.keys()) == {"reader_key", "role", "filename"}
                assert "path" not in cf
    finally:
        app.dependency_overrides.clear()


def test_item2_missing_single_twr_col_and_missing_usd_rate_fail(tmp_path, file_db):
    root = tmp_path / "staging"
    settings = _settings(tmp_path)
    missing_col = INVESTMENT_VALUE_COLUMNS[0]
    remaining_twr = list(INVESTMENT_VALUE_COLUMNS[1:])
    headers = ["日期", *remaining_twr, "合计流动资产"]
    fs_bytes = _make_xlsx(tmp_path, "Financial_Summary.xlsx", {
        "资产负债": [[], [], [], headers, ["2026-11-01", *([1000] * len(remaining_twr)), 50000]],
        "月度收支": [["日期"], ["2026-11-01"]],
    })
    b = create_batch(target_month="2026-11", staging_root=root)
    add_file_to_batch(b.batch_id, "Financial_Summary.xlsx", fs_bytes, settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)

    rep = run_preflight_validation(batch.files, file_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    assert rep.can_commit is False
    assert any(c.check_id == "PF-01" and c.severity == "fail" and missing_col in c.detail for c in rep.checks)
    assert any(c.check_id == "PF-03b" and c.severity == "fail" for c in rep.checks)
    assert any(c.check_id == "PF-03c" and c.severity == "fail" for c in rep.checks)


def test_item3_committed_file_error_downgraded_does_not_block_unrelated_staged_file(tmp_path, file_db):
    root = tmp_path / "staging"
    settings = _settings(tmp_path)
    file_db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 7.2450, 'FRED:DEXCHUS')", [date(2026, 11, 30)])

    # Already-committed Financial Summary has a PF-03c mismatch (7.5000 vs 7.2450)
    fs_dir = Path(settings["source_registry"]["financial_summary"]["data_dir"])
    bad_fs = _make_xlsx(tmp_path, "committed_fs.xlsx", {
        "资产负债": [
            [], [], [], ["日期", "USD Rate", *INVESTMENT_VALUE_COLUMNS, "合计流动资产"],
            ["2026-11-01", 7.5000, 1000, 1000, 1000, 1000, 0, 1000, 50000],
        ],
        "月度收支": [["日期"], ["2026-11-01"]],
    })
    (fs_dir / "Financial_Summary.xlsx").write_bytes(bad_fs)

    # User stages ONLY Insurance workbook
    b = create_batch(target_month="2026-11", staging_root=root)
    add_file_to_batch(b.batch_id, "insurance.xlsx", _valid_insurance_bytes(tmp_path), settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)

    rep = run_preflight_validation(batch.files, file_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    assert rep.fail_count == 0
    assert rep.can_commit is True
    assert rep.requires_warning_ack is True
    pf03c = [c for c in rep.checks if c.check_id == "PF-03c"]
    assert pf03c and pf03c[0].file_origin == "committed" and pf03c[0].severity == "warn" and not pf03c[0].blocking


def test_item4_mid_publish_sync_race_rolls_back_and_offloads_to_thread(tmp_path, file_db, monkeypatch):
    root = tmp_path / "staging"
    settings = _settings(tmp_path)
    monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)

    ins_dir = Path(settings["source_registry"]["insurance"]["data_dir"])
    old_bytes = b"previous-committed-insurance-bytes"
    (ins_dir / "insurance.xlsx").write_bytes(old_bytes)

    b = create_batch(target_month="2026-11", staging_root=root)
    add_file_to_batch(b.batch_id, "insurance.xlsx", _valid_insurance_bytes(tmp_path), settings, staging_root=root)

    # is_sync_running_fn returns False before Phase 1, then True right after Phase 1 publishes
    calls = {"n": 0}

    def _racing_sync() -> bool:
        calls["n"] += 1
        return calls["n"] >= 3

    offloaded: list[str] = []
    real_to_thread = asyncio.to_thread

    async def _spy_to_thread(func, *args, **kwargs):
        offloaded.append(getattr(func, "__name__", str(func)))
        return await real_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", _spy_to_thread)

    with pytest.raises(SyncInProgressError):
        asyncio.run(commit_intake_batch(
            b.batch_id,
            file_db,
            settings=settings,
            acknowledge_warnings=True,
            is_sync_running_fn=_racing_sync,
            staging_root=root,
        ))

    # Previous file MUST be restored and DB MUST have 0 intake_batch_runs rows
    assert (ins_dir / "insurance.xlsx").read_bytes() == old_bytes
    assert file_db.execute("SELECT COUNT(*) FROM intake_batch_runs").fetchone()[0] == 0
    assert "run_preflight_validation" in offloaded
    assert "publish_files_phase1" in offloaded
    assert "rollback_files" in offloaded


def test_item5_pf08_reads_cn_fund_external_flows(tmp_path, file_db):
    root = tmp_path / "staging"
    settings = _settings(tmp_path)
    cn_bytes = _make_xlsx(tmp_path, "funding_transactions.xlsx", {
        "基金持仓汇总": [
            ["Asset_ID", "Asset_Name", "Quantity", "Market_Price_Unit", "Market_Value_Raw", "Snapshot_Date"],
            ["CN_FUND_900001", "Fund1", 100, 1.1, 110, "2026-11-30"],
        ],
        "基金交易记录": [["交易日期", "基金代码", "基金名称", "操作类型", "交易金额", "交易份额"]],
        "TWR估算口径": [["coverage_end", "2026-11-30"]],
        "TWR外部现金流": [
            ["event_date", "amount_cny_signed", "note"],
            ["2026-10-15", 5000.0, "prior month"],
            ["2026-11-05", 12000.0, "inflow"],
            ["2026-11-22", -2000.0, "outflow"],
        ],
    })
    b = create_batch(target_month="2026-11", staging_root=root)
    add_file_to_batch(b.batch_id, "funding_transactions.xlsx", cn_bytes, settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)

    rep = run_preflight_validation(batch.files, file_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    pf08 = [c for c in rep.checks if c.check_id == "PF-08"][0]
    assert pf08.data["external_flows"] == {"count": 2, "net_sum": 10000.0, "currency": "CNY"}


def test_item7_global_commit_lock_blocks_second_batch(tmp_path, file_db):
    root = tmp_path / "staging"
    settings = _settings(tmp_path)
    b = create_batch(target_month="2026-11", staging_root=root)
    add_file_to_batch(b.batch_id, "insurance.xlsx", _valid_insurance_bytes(tmp_path), settings, staging_root=root)

    with commit_mod._COMMIT_LOCK:
        commit_mod._COMMIT_IN_PROGRESS = True
    try:
        with pytest.raises(BatchCommitInProgressError):
            asyncio.run(commit_intake_batch(b.batch_id, file_db, settings=settings, staging_root=root))
    finally:
        with commit_mod._COMMIT_LOCK:
            commit_mod._COMMIT_IN_PROGRESS = False


def test_items9_and_10_health_fail_closed_and_non_blocking_warnings_preserved(tmp_path, file_db):
    # #9: /settings/sources/health returns 500 when DB connection fails (never silently reports 0 stale)
    with (
        patch("src.api.routes.settings.settings_manager.load_settings", return_value=_settings(tmp_path)),
        patch(
            "src.api.routes.settings.settings_manager.get_source_health",
            return_value={"db_available": True, "by_source_after": {}, "last_sync_at": None},
        ),
        patch("src.api.routes.settings.connect_read_connection", side_effect=RuntimeError("duckdb error")),
    ):
        client = TestClient(app)
        resp = client.get("/api/settings/sources/health")
        assert resp.status_code == 500

    # #10: Staged fx_reference CSV missing month_end emits PF-03c WARN; Gold missing ledger sheet emits PF-06 WARN
    root = tmp_path / "staging"
    settings = _settings(tmp_path)
    file_db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 7.2450, 'FRED:DEXCHUS')", [date(2026, 11, 30)])
    fs_bytes = _make_xlsx(tmp_path, "Financial_Summary.xlsx", {
        "资产负债": [
            [], [], [], ["日期", "USD Rate", *INVESTMENT_VALUE_COLUMNS, "合计流动资产"],
            ["2026-11-01", 7.2450, 1000, 1000, 1000, 1000, 0, 1000, 50000],
        ],
        "月度收支": [["日期"], ["2026-11-01"]],
    })
    gold_no_ledger_path = tmp_path / "gold_no_ledger.xlsx"
    gold_no_ledger_path.write_bytes(_make_xlsx(tmp_path, "gold_tmp.xlsx", {
        "黄金持仓": [["标的名称", "持有数量", "当前市值", "交易账户"], ["纸黄金", 10.0, 5000, "BankA"]],
    }))
    b = create_batch(target_month="2026-11", staging_root=root)
    add_file_to_batch(b.batch_id, "Financial_Summary.xlsx", fs_bytes, settings, staging_root=root)
    add_file_to_batch(b.batch_id, "fx.csv", b"date,usd_cny\n2026-10-31,7.1000\n", settings, staging_root=root)
    batch, bdir = get_batch(b.batch_id, staging_root=root)

    rep = run_preflight_validation(batch.files, file_db, batch_dir=bdir, target_month="2026-11", settings=settings)
    assert any(
        c.check_id == "PF-03c" and c.severity == "warn" and c.data.get("reason") == "fx_csv_month_end_missing"
        for c in rep.checks
    )
    from src.services.intake.preflight_ledgers import run_gold_checks
    gold_checks = run_gold_checks((gold_no_ledger_path, "gold.xlsx", "staged"), date(2026, 11, 30), {}, None)
    assert any(c.check_id == "PF-06" and c.severity == "warn" for c in gold_checks)
