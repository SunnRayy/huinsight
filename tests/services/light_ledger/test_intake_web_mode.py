"""The month-end intake desk while gold and RSU are kept on the web (docs/api-specs/light-web-ledger.md §3.3)."""
from __future__ import annotations

import pytest

from src.services.intake.preflight import run_preflight_validation
from src.services.intake.staging import add_file_to_batch, create_batch, get_batch
from src.services.light_ledger import archive_export
from tests.services.light_ledger import _ledgers as L
from tests.services.test_intake_preflight import _fs_base_sheets, _make_xlsx_bytes, _settings_with_dirs


@pytest.fixture
def desk(db, tmp_path, monkeypatch):
    """``check(files)`` runs the pre-flight of June 2026. An old gold and RSU workbook lie on disk."""
    L.seed_ledgers(db)
    settings = _settings_with_dirs(tmp_path)
    for scope, name in (("gold", "gold.xlsx"), ("rsu", "rsu.xlsx")):
        content, _ = archive_export.build_archive_workbook(db, scope=scope)
        (tmp_path / "sources" / scope / name).write_bytes(content)

    def check(files):
        batch = create_batch(target_month="2026-06", staging_root=tmp_path / "staging")
        for name, content in files:
            add_file_to_batch(batch.batch_id, name, content, settings=settings, staging_root=tmp_path / "staging")
        batch, folder = get_batch(batch.batch_id, staging_root=tmp_path / "staging")
        return run_preflight_validation(batch.files, db, batch_dir=folder, target_month="2026-06", settings=settings)

    check.gold = (tmp_path / "sources" / "gold" / "gold.xlsx").read_bytes()
    return check


def summary(report):
    return next(c for c in report.checks if c.check_id == "PF-08").data


def found(report, check_id):
    return [c for c in report.checks if c.check_id == check_id]


def workbook(tmp_path, grams):
    sheets = _fs_base_sheets()
    sheets["资产负债"] = sheets["资产负债"][:4] + [
        ["2026-06-01", 7.0, 10000, 30000, 15000, 5000, 0, 5000, 4200, 2100, grams, 1000.0, 100000]]
    sheets["月度收支"] = [["日期", "总收入"], ["2026-06-01", 10000]]
    return "Financial_Summary.xlsx", _make_xlsx_bytes(tmp_path, "fs.xlsx", sheets)


def test_a_gold_workbook_is_blocked(desk, db):
    name = "gold.xlsx"
    assert found(desk([(name, desk.gold)]), "PF-00c") == []
    L.to_web(db, L.GOLD)
    report = desk([(name, desk.gold)])
    (check,) = found(report, "PF-00c")
    assert (check.severity, check.blocking, check.file, check.title_key) == (
        "fail", True, name, "intake.checks.webManagedLedger")
    assert check.data == {"reader_key": "gold", "cutover_date": "2026-05-31"}
    assert report.can_commit is False


def test_grams_and_shares_come_from_the_database(desk, db, tmp_path):
    L.to_web(db, L.GOLD, L.RSU)
    L.post(db, L.gold("2026-06-05", qty=8))                     # the workbooks on disk know neither
    L.post(db, L.rsu("2026-06-05", qty=10))
    report = desk([workbook(tmp_path, 80)])
    (grams,) = found(report, "PF-06")
    assert (grams.severity, "80.0000 g" in grams.detail) == ("pass", True)
    data = summary(report)
    assert data["rsu_cumulative_shares"] == {"DEMO": 35, "GONE": 0}
    assert data["web_managed_readers"] == ["gold", "rsu"]
    assert not {"gold", "rsu"} & set(data["projected_readers_present"])
    assert found(report, "PF-05a") == []


def test_a_gram_difference_is_a_warning(desk, db, tmp_path):
    L.to_web(db, L.GOLD)
    (grams,) = found(desk([workbook(tmp_path, 70)]), "PF-06")
    assert (grams.severity, grams.blocking) == ("warn", False) and "diff 2.0000 g" in grams.detail


def test_the_workbooks_are_used_until_the_cut_over(desk, db, tmp_path):
    before = desk([workbook(tmp_path, 72)])
    assert summary(before)["rsu_cumulative_shares"] == {"DEMO": 25, "GONE": 0}
    assert summary(before)["web_managed_readers"] == []
    assert [c.severity for c in found(before, "PF-06")] == ["pass"]
