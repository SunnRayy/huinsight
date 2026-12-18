"""scripts/resave_workbook.py — the parts that do not need Excel.

The Excel step itself is replaced by a stub; what is tested is the safety net around
it: backup first, prove nothing but stored results changed, restore on any doubt.
Synthetic values only.
"""
import importlib.util
import shutil
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "resave_workbook", Path(__file__).resolve().parents[2] / "scripts" / "resave_workbook.py"
)
rw = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(rw)


def _make(path: Path, qty=3, formula="=A2*B2") -> Path:
    """An openpyxl-saved workbook: the formula is kept, its result is not."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ledger"
    ws.append(["qty", "price", "amount"])
    ws.append([qty, 10, formula])
    wb.save(path)
    return path


@pytest.fixture
def as_mac(monkeypatch):
    monkeypatch.setattr(rw, "excel_available", lambda: True)
    monkeypatch.setattr(rw, "excel_has_open", lambda name: False)


def test_openpyxl_saved_workbook_is_detected(tmp_path):
    assert rw.count_uncached(_make(tmp_path / "a.xlsx")) == 1


def test_backup_goes_to_nearest_archive_folder(tmp_path):
    (tmp_path / "90_Archive").mkdir()
    (tmp_path / "20_Ledger").mkdir()
    wb = tmp_path / "20_Ledger" / "a.xlsx"
    wb.touch()
    got = rw.backup_path_for(wb, now=datetime(2026, 11, 14, 9, 30, 5))
    assert got == (tmp_path / "90_Archive" / "pre-resave-20261114" / "a.20261114-093005.xlsx").resolve()


def test_backup_falls_back_beside_the_file_and_honours_override(tmp_path):
    wb = tmp_path / "a.xlsx"
    wb.touch()
    assert rw.backup_path_for(wb).parent == wb.resolve().parent / "pre-resave-backups"
    assert rw.backup_path_for(wb, backup_dir=tmp_path / "x").parent == tmp_path / "x"


def test_diff_reports_changed_formula_changed_value_and_missing_cell(tmp_path):
    before = rw.typed_cells(_make(tmp_path / "a.xlsx"))
    after = rw.typed_cells(_make(tmp_path / "b.xlsx", qty=4, formula="=A2+B2"))
    problems = rw.diff_cells(before, after)
    assert any("Ledger!A2" in p for p in problems)
    assert any("Ledger!C2" in p and "A2+B2" in p for p in problems)
    assert rw.diff_cells(before, before) == []
    assert rw.diff_cells(before, {}) and all("(empty)" in p for p in rw.diff_cells(before, {}))


def test_check_mode_changes_nothing(tmp_path, capsys):
    wb = _make(tmp_path / "a.xlsx")
    stamp = wb.stat().st_mtime_ns
    assert rw.main([str(wb), "--check"]) == 1
    assert wb.stat().st_mtime_ns == stamp
    assert not (tmp_path / "pre-resave-backups").exists()


def test_not_a_workbook_exits_2(tmp_path):
    assert rw.main([str(tmp_path / "missing.xlsx")]) == 2


def test_open_in_excel_is_refused_before_any_backup(tmp_path, as_mac, monkeypatch):
    wb = _make(tmp_path / "a.xlsx")
    monkeypatch.setattr(rw, "excel_has_open", lambda name: True)
    monkeypatch.setattr(rw, "resave_in_excel", lambda p: pytest.fail("must not reach Excel"))
    assert rw.main([str(wb)]) == 2
    assert not (tmp_path / "pre-resave-backups").exists()


def test_restores_original_when_formulas_are_still_uncached(tmp_path, as_mac, monkeypatch):
    wb = _make(tmp_path / "a.xlsx")
    original = wb.read_bytes()
    monkeypatch.setattr(rw, "resave_in_excel", lambda p: None)  # Excel "saved" but fixed nothing
    assert rw.main([str(wb)]) == 1
    assert wb.read_bytes() == original
    assert len(list((tmp_path / "pre-resave-backups").iterdir())) == 1


def test_restores_original_when_a_typed_value_changed(tmp_path, as_mac, monkeypatch):
    wb = _make(tmp_path / "a.xlsx")
    original = wb.read_bytes()
    other = _make(tmp_path / "other.xlsx", qty=99)
    monkeypatch.setattr(rw, "count_uncached", lambda p: 1 if p.read_bytes() == original else 0)
    monkeypatch.setattr(rw, "resave_in_excel", lambda p: shutil.copy2(other, p))
    assert rw.main([str(wb)]) == 1
    assert wb.read_bytes() == original


def test_excel_timeout_leaves_the_file_alone(tmp_path, as_mac, monkeypatch):
    wb = _make(tmp_path / "a.xlsx")
    original = wb.read_bytes()

    def boom(p):
        raise RuntimeError("Excel did not finish within 120s.")

    monkeypatch.setattr(rw, "resave_in_excel", boom)
    assert rw.main([str(wb)]) == 2
    assert wb.read_bytes() == original
