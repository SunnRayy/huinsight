"""Content-first file classifier for Month-End Intake (P13).

Zero imports from ``src.api`` or ``fastapi``.
Spec: ``docs/api-specs/month-end-intake.md`` §2.1.
"""
from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from src.services.intake.filenames import (
    ALLOWED_EXTENSIONS,
    MULTI_FILE_ROLES,
    NON_READER_DIR_KEYS,
    ROLE_ALLOWED_EXTENSIONS,
    VALID_READER_ROLES,
    extract_csv_date,
    extract_report_date,
    extract_xlsx_date,
    is_single_snapshot_role,
    parse_iso_like,
    role_patterns_for,
    sanitize_basename,
    suggest_commit_filename,
    validate_commit_filename,
)
from src.validation.source_format_validator import COLUMN_ALIASES

__all__ = [
    "ALLOWED_EXTENSIONS",
    "FileClassification",
    "MULTI_FILE_ROLES",
    "NON_READER_DIR_KEYS",
    "ROLE_ALLOWED_EXTENSIONS",
    "VALID_READER_ROLES",
    "classify_file",
    "extract_report_date",
    "is_single_snapshot_role",
    "role_patterns_for",
    "suggest_commit_filename",
    "validate_commit_filename",
]

_SCHWAB_POS_REQUIRED = frozenset(
    {"Symbol", "Qty (Quantity)", "Mkt Val (Market Value)", "Cost Basis"}
)
_SCHWAB_TXN_REQUIRED = frozenset({"Date", "Action", "Symbol", "Description", "Amount"})
_RSU_REQUIRED_HEADERS = frozenset({"交易日期", "交易类型", "数量", "单位价格_USD"})
_FX_RATE_COLS = frozenset({"usdcny", "rate", "dexchus"})


@dataclass(frozen=True)
class FileClassification:
    reader_key: str
    role: str
    confidence: str  # "high" | "medium" | "none"
    detected_by: str  # "content" | "manual" | "unsupported"
    report_date: Optional[str]
    suggested_filename: str
    commit_filename: str
    target_pattern: Optional[str]
    reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _unknown(filename: str, reason: str) -> FileClassification:
    safe = sanitize_basename(filename)
    return FileClassification(
        "unknown", "unsupported", "none", "unsupported", None, safe, safe, None, reason=reason
    )


def _classify_xlsx(path: Path, filename: str, settings: Optional[Dict[str, Any]]) -> FileClassification:
    import openpyxl  # noqa: PLC0415

    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        return _unknown(filename, f"Cannot open .xlsx workbook: {type(exc).__name__}")
    try:
        sheets = set(wb.sheetnames)
        detected: Optional[Tuple[str, str]] = None
        if {"资产负债", "月度收支"} <= sheets:
            detected = ("financial_summary", "workbook")
        elif {"基金持仓汇总", "基金交易记录"} <= sheets:
            detected = ("cn_fund", "workbook")
        elif {"黄金持仓", "黄金交易记录"} <= sheets:
            detected = ("gold", "workbook")
        elif {"保险汇总", "保费记录"} <= sheets:
            detected = ("insurance", "workbook")
        elif "Transactions" in sheets:
            ws = wb["Transactions"]
            first_row = next(ws.iter_rows(max_row=1, values_only=True), ())
            headers = {str(c).strip() for c in first_row if c is not None}
            if _RSU_REQUIRED_HEADERS <= headers:
                detected = ("rsu", "workbook")

        if detected is None:
            return _unknown(filename, "Excel sheets did not match any known Huinsight reader")

        reader_key, role = detected
        rep_date = extract_xlsx_date(wb, reader_key)
        suggested, pattern = suggest_commit_filename(filename, reader_key, role, rep_date, settings)
        return FileClassification(reader_key, role, "high", "content", rep_date, suggested, suggested, pattern)
    finally:
        wb.close()


def _classify_csv(path: Path, filename: str, settings: Optional[Dict[str, Any]]) -> FileClassification:
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except Exception as exc:
        return _unknown(filename, f"Cannot read CSV: {type(exc).__name__}")

    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return _unknown(filename, "CSV file is empty")

    # 1. IBKR Flex CSV: line 1 starts with BOF + contains BOS,POST or BOS,CRTT
    first_cell = (next(csv.reader([lines[0]]), [""])[0] or "").strip()
    if first_cell.startswith("BOF") and any(
        '"BOS","POST"' in ln or '"BOS","CRTT"' in ln or '"BOS", "POST"' in ln or '"BOS", "CRTT"' in ln
        for ln in lines
    ):
        rep_date = extract_csv_date(lines, "ibkr", "flex_csv", filename)
        suggested, pat = suggest_commit_filename(filename, "ibkr", "flex_csv", rep_date, settings)
        return FileClassification("ibkr", "flex_csv", "high", "content", rep_date, suggested, suggested, pat)

    # 2. Schwab Transactions CSV: row 1 contains Date, Action, Symbol, Description, Amount
    row1 = {c.strip() for c in next(csv.reader([lines[0]]), [])}
    if _SCHWAB_TXN_REQUIRED <= row1:
        rep_date = extract_csv_date(lines, "schwab", "transactions", filename)
        suggested, pat = suggest_commit_filename(filename, "schwab", "transactions", rep_date, settings)
        return FileClassification("schwab", "transactions", "high", "content", rep_date, suggested, suggested, pat)

    # 3. Schwab Positions CSV: header row within first 10 lines
    for ln in lines[:10]:
        cols = {COLUMN_ALIASES.get(c.strip(), c.strip()) for c in next(csv.reader([ln]), [])}
        if _SCHWAB_POS_REQUIRED <= cols:
            rep_date = extract_csv_date(lines, "schwab", "positions", filename)
            suggested, pat = suggest_commit_filename(filename, "schwab", "positions", rep_date, settings)
            return FileClassification("schwab", "positions", "high", "content", rep_date, suggested, suggested, pat)

    # 4. FX Reference CSV: row 1 has date + (usdcny/usd_cny | rate | dexchus)
    row1_norm = {c.lower().replace("_", "").replace("-", "").replace("/", "") for c in row1}
    if "date" in row1_norm and (row1_norm & _FX_RATE_COLS):
        safe = sanitize_basename(filename)
        return FileClassification("fx_reference", "fx_csv", "high", "content", None, safe, safe, "*.csv")

    return _unknown(filename, "CSV header did not match Schwab, IBKR Flex, or FX reference format")


def _classify_json(path: Path, filename: str) -> FileClassification:
    safe = sanitize_basename(filename)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return _unknown(filename, f"Invalid JSON: {type(exc).__name__}")
    if isinstance(payload, dict) and payload.get("format") == "huinsight.ttfund_cli_pull.v1":
        rep_date = parse_iso_like((payload.get("query") or {}).get("end"))
        return FileClassification("ttfund_cli_pull", "ttfund_json", "high", "content", rep_date, safe, safe, "*.json")
    return _unknown(filename, "JSON file is not a huinsight.ttfund_cli_pull.v1 export")


def classify_file(path: Path, filename: str, settings: Optional[Dict[str, Any]] = None) -> FileClassification:
    """Classify an uploaded file by content signature first (Spec §2.1)."""
    path = Path(path)
    ext = Path(filename or path.name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return _unknown(filename or path.name, f"Unsupported file extension {ext!r}; allowed: .xlsx, .csv, .json")
    if ext == ".xlsx":
        return _classify_xlsx(path, filename, settings)
    if ext == ".csv":
        return _classify_csv(path, filename, settings)
    return _classify_json(path, filename)
