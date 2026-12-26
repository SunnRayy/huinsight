#!/usr/bin/env python3
"""Re-save a workbook in Excel so every formula has its result stored.

A ledger saved by a script (openpyxl and similar) keeps its formulas but stores no
results. The readers read results, so the upload and the sync refuse such a file
(docs/known-issues.md §uncached-formulas). This does the fix in one command:

    .venv/bin/python scripts/resave_workbook.py "<path to workbook.xlsx>"

Steps: check the file needs it; copy it to a backup; have Excel open, recalculate,
save and close it; then prove that (a) no formula is left without a result and
(b) no formula text or typed-in value changed. If either proof fails, the backup is
put back and the command exits non-zero.

macOS + Microsoft Excel only. Excel can only open files it is allowed to reach
(the Finance folder works; /tmp makes Excel wait on a permission prompt, which
shows up here as a timeout). Nothing is written with openpyxl: it is used
read-only, to compare the file before and after.

Exit codes: 0 done or nothing to do · 1 verification failed, original restored ·
2 could not run (bad path, Excel missing, file open in Excel, Excel timed out).
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.sources.workbook_formulas import EXCEL_SUFFIXES, uncached_formula_cells  # noqa: E402

ARCHIVE_DIR_NAME = "90_Archive"   # the Finance folder's archive, used when the file sits under it
FALLBACK_BACKUP_DIR = "pre-resave-backups"
EXCEL_TIMEOUT_S = 120

CellMap = Dict[Tuple[str, str], str]


def backup_path_for(workbook: Path, now: Optional[datetime] = None, backup_dir: Optional[Path] = None) -> Path:
    """Where the pre-resave copy goes: --backup-dir, else the nearest 90_Archive, else beside the file."""
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    if backup_dir is None:
        for parent in workbook.resolve().parents:
            if (parent / ARCHIVE_DIR_NAME).is_dir():
                backup_dir = parent / ARCHIVE_DIR_NAME / f"pre-resave-{stamp[:8]}"
                break
        else:
            backup_dir = workbook.resolve().parent / FALLBACK_BACKUP_DIR
    return backup_dir / f"{workbook.stem}.{stamp}{workbook.suffix}"


def typed_cells(path: Path) -> CellMap:
    """Every formula's text and every typed-in value, by (sheet, cell). Read-only; results are ignored."""
    import openpyxl  # noqa: PLC0415 — read-only use; never saved

    wb = openpyxl.load_workbook(path, read_only=True, data_only=False)
    out: CellMap = {}
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    value = cell.value
                    if value is None:
                        continue
                    # ArrayFormula / DataTableFormula objects: compare their text.
                    text = getattr(value, "text", None) if not isinstance(value, (str, int, float, bool)) else None
                    out[(ws.title, cell.coordinate)] = repr(text if text is not None else value)
    finally:
        wb.close()
    return out


def diff_cells(before: CellMap, after: CellMap) -> List[str]:
    """Human-readable differences between two typed_cells() maps (empty when identical)."""
    problems: List[str] = []
    for key in sorted(set(before) | set(after)):
        b, a = before.get(key), after.get(key)
        if b != a:
            problems.append(f"{key[0]}!{key[1]}: {b if b is not None else '(empty)'} → {a if a is not None else '(empty)'}")
    return problems


def count_uncached(path: Path) -> int:
    return sum(len(cells) for cells in uncached_formula_cells(path).values())


def _osascript(script: str, timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)


def excel_available() -> bool:
    return sys.platform == "darwin" and Path("/Applications/Microsoft Excel.app").exists()


def excel_has_open(name: str) -> bool:
    """True if Excel is running with a workbook of this file name open."""
    script = (
        'if application "Microsoft Excel" is running then\n'
        '  tell application "Microsoft Excel" to return (name of every workbook) as text\n'
        'else\n  return ""\nend if'
    )
    try:
        res = _osascript(script, 20)
    except subprocess.TimeoutExpired:
        return False
    return name in (res.stdout or "")


def resave_in_excel(path: Path, timeout: int = EXCEL_TIMEOUT_S) -> None:
    """Open → recalculate → save → close, in Excel. Raises RuntimeError with the reason on failure."""
    posix = str(path.resolve()).replace('"', '\\"')
    script = f'''
tell application "Microsoft Excel"
  set wasRunning to running
  open (POSIX file "{posix}")
  set wb to active workbook
  calculate
  save wb
  close wb saving no
  if not wasRunning and (count of workbooks) is 0 then quit
end tell'''
    try:
        res = _osascript(script, timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Excel did not finish within {timeout}s. It is probably waiting on a dialog "
            "(file-access permission or a repair prompt): look at Excel, then run this again."
        ) from exc
    if res.returncode != 0:
        raise RuntimeError(f"Excel reported an error: {res.stderr.strip() or res.stdout.strip()}")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("workbook", type=Path)
    ap.add_argument("--backup-dir", type=Path, help="where to copy the original first")
    ap.add_argument("--force", action="store_true", help="re-save even if no formula lacks a result")
    ap.add_argument("--check", action="store_true", help="only report; change nothing")
    args = ap.parse_args(argv)
    wb: Path = args.workbook.expanduser()

    if not wb.is_file() or wb.suffix.lower() not in EXCEL_SUFFIXES:
        print(f"Not an Excel workbook: {wb}")
        return 2
    missing = count_uncached(wb)
    if args.check:
        print(f"{wb.name}: {missing} formula cell(s) without a saved result.")
        return 0 if missing == 0 else 1
    if missing == 0 and not args.force:
        print(f"{wb.name}: every formula already has a saved result. Nothing to do.")
        return 0
    if not excel_available():
        print("This needs macOS with Microsoft Excel. Open the file in Excel and save it by hand.")
        return 2
    if excel_has_open(wb.name):
        print(f"{wb.name} is open in Excel. Save and close it there (that alone fixes it), then check again with --check.")
        return 2

    before = typed_cells(wb)
    backup = backup_path_for(wb, backup_dir=args.backup_dir)
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(wb, backup)
    print(f"{wb.name}: {missing} formula cell(s) without a result. Backup: {backup}")

    try:
        resave_in_excel(wb)
    except RuntimeError as exc:
        print(str(exc))
        print("The original was not replaced by this script; the backup is still there.")
        return 2

    left = count_uncached(wb)
    changes = diff_cells(before, typed_cells(wb))
    if left or changes:
        shutil.copy2(backup, wb)
        print("Verification FAILED; the original has been restored from the backup.")
        if left:
            print(f"  {left} formula cell(s) still have no saved result.")
        for line in changes[:10]:
            print(f"  changed: {line}")
        if len(changes) > 10:
            print(f"  … and {len(changes) - 10} more")
        return 1
    print(f"Done: 0 formulas without a result; {len(before)} formulas and typed values unchanged. Ready to upload.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
