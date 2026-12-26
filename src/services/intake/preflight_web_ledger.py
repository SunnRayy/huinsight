"""Pre-flight for a gold or RSU ledger the owner keeps on the web (light-web-ledger.md §3.3 item 4).

PF-00c refuses its workbook. PF-06 (grams against the Financial Summary) and the share totals of PF-08 are then
read from the database, not from the old workbook left on disk.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.services.intake.preflight_ledgers import _GOLD_DIFF_TOL
from src.services.intake.preflight_types import PreflightCheck
from src.services.intake.staging import StagedFile
from src.services.light_ledger.archive_export import rsu_names
from src.services.light_ledger.authority import READER_SOURCES, web_readers
from src.services.light_ledger.ledger import held, ledger

_LABELS = {"gold": "Paper gold", "rsu": "RSU"}


def run_web_ledger_checks(
    db: Any,
    staged_items: List[Tuple[StagedFile, Path]],
    month_end: date,
    fs_meta: Dict[str, Any],
    fs_entry: Optional[Tuple[Path, str, str]],
) -> Tuple[List[PreflightCheck], Dict[str, float]]:
    """``(checks, rsu shares by name)``; both empty while the workbooks are the source."""
    web = web_readers(db)
    checks = [PreflightCheck(
        "PF-00c", "batch_hygiene", "intake.checks.webManagedLedger", "fail", True,
        file=staged.original_filename, file_origin="staged",
        detail=(f"{_LABELS[staged.reader_key]} is kept on the web since {web[staged.reader_key].isoformat()}; "
                f"the sync would not read '{staged.original_filename}'."),
        fix_hint="Remove this file and record the trades on the web, or switch the ledger back to its workbook first.",
        data={"reader_key": staged.reader_key, "cutover_date": web[staged.reader_key].isoformat()},
    ) for staged, _ in staged_items if staged.reader_key in web]

    if "gold" in web:
        checks.append(_gold_grams(db, month_end, fs_meta, fs_entry))
    shares: Dict[str, float] = {}
    if "rsu" in web:
        names = rsu_names(db)
        shares = {names(asset): held(r for r in rows if r.day <= month_end)
                  for asset, rows in sorted(ledger(db, READER_SOURCES["rsu"]).items())}
    return checks, shares


def _gold_grams(db: Any, month_end: date, fs_meta: Dict[str, Any],
                fs_entry: Optional[Tuple[Path, str, str]]) -> PreflightCheck:
    grams = Decimal(str(sum(held(r for r in rows if r.day <= month_end)
                            for rows in ledger(db, READER_SOURCES["gold"]).values())))
    stated = fs_meta.get("fs_gold_grams")
    if fs_entry is not None and stated is not None and abs(grams - stated) >= _GOLD_DIFF_TOL:
        return PreflightCheck(
            "PF-06", "cross_file_reconciliation", "intake.checks.goldGrams", "warn", False,
            file=fs_entry[1], file_origin=fs_entry[2],
            detail=(f"Paper gold web ledger ({grams:.4f} g) differs from {fs_entry[1]} 纸黄金(克) ({stated:.4f} g, "
                    f"diff {abs(grams - stated):.4f} g)."),
            fix_hint="Record the missing gold trade on the web, or correct '纸黄金(克)' in the Financial Summary.",
        )
    return PreflightCheck(
        "PF-06", "ledger_integrity", "intake.checks.goldGrams", "pass", False,
        detail=f"Paper gold web ledger balance ({grams:.4f} g) is consistent.",
    )
