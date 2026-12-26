"""Role-specific filename patterns, safety validation, and report-date extraction (P13).

Zero imports from ``src.api`` or ``fastapi``.
"""
from __future__ import annotations

import csv
import fnmatch
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ALLOWED_EXTENSIONS = frozenset({".xlsx", ".csv", ".json"})

ROLE_ALLOWED_EXTENSIONS: Dict[Tuple[str, str], frozenset[str]] = {
    ("financial_summary", "workbook"): frozenset({".xlsx"}),
    ("cn_fund", "workbook"): frozenset({".xlsx"}),
    ("gold", "workbook"): frozenset({".xlsx"}),
    ("rsu", "workbook"): frozenset({".xlsx"}),
    ("insurance", "workbook"): frozenset({".xlsx"}),
    ("schwab", "positions"): frozenset({".csv"}),
    ("schwab", "transactions"): frozenset({".csv"}),
    ("ibkr", "flex_csv"): frozenset({".csv"}),
    ("ttfund_cli_pull", "ttfund_json"): frozenset({".json"}),
    ("fx_reference", "fx_csv"): frozenset({".csv"}),
}

VALID_READER_ROLES = frozenset(ROLE_ALLOWED_EXTENSIONS.keys())
MULTI_FILE_ROLES = frozenset({("schwab", "transactions")})
NON_READER_DIR_KEYS = frozenset({"ttfund_cli_pull", "fx_reference", "unknown"})

_SCHWAB_DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})|(\d{4})/(\d{1,2})/(\d{1,2})")
_ISO_DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_COMPACT_DATE_RE = re.compile(r"(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])")


def is_single_snapshot_role(reader_key: str, role: str) -> bool:
    if reader_key == "unknown":
        return False
    return (reader_key, role) not in MULTI_FILE_ROLES


def role_patterns_for(reader_key: str, role: str, settings: Optional[Dict[str, Any]]) -> List[str]:
    """Return the exact fnmatch pattern(s) for a specific (reader_key, role)."""
    if (reader_key, role) == ("schwab", "positions"):
        return ["Individual-Positions-*.csv"]
    if (reader_key, role) == ("schwab", "transactions"):
        return ["Individual_*_Transactions_*.csv"]
    if (reader_key, role) == ("ibkr", "flex_csv"):
        return ["IBKR_UIS_Report*.csv"]
    if (reader_key, role) == ("ttfund_cli_pull", "ttfund_json"):
        return ["*.json"]
    if (reader_key, role) == ("fx_reference", "fx_csv"):
        return ["*.csv"]

    src_cfg = ((settings or {}).get("source_registry") or {}).get(reader_key) or {}
    raw_patterns = src_cfg.get("file_patterns") or {}
    if isinstance(raw_patterns, dict):
        vals = [str(v) for v in raw_patterns.values() if v]
    elif isinstance(raw_patterns, list):
        vals = [str(v) for v in raw_patterns if v]
    else:
        vals = []
    return vals if vals else ["*.xlsx"]


def sanitize_basename(name: str) -> str:
    raw = str(name or "").replace("\\", "/")
    base = Path(raw).name
    cleaned = "".join(ch for ch in base if ord(ch) >= 32 and ch not in "/\\\x00")
    return cleaned[:180] or "upload"


def validate_commit_filename(
    filename: str,
    reader_key: str,
    role: str,
    settings: Optional[Dict[str, Any]],
) -> Tuple[bool, Optional[str]]:
    """Strict safety & role-pattern validation for commit_filename (Spec §2.1)."""
    if not isinstance(filename, str) or not (1 <= len(filename) <= 180):
        return False, "commit_filename must be 1..180 characters"
    if "/" in filename or "\\" in filename or ".." in filename or "\x00" in filename:
        return False, "commit_filename must be a plain basename without path separators or '..'"
    if any(ord(ch) < 32 for ch in filename):
        return False, "commit_filename must not contain control characters"
    if Path(filename).name != filename:
        return False, "commit_filename must be a plain basename"
    if (reader_key, role) not in VALID_READER_ROLES:
        return False, f"Unknown reader/role: {reader_key}:{role}"

    ext = Path(filename).suffix.lower()
    allowed = ROLE_ALLOWED_EXTENSIONS[(reader_key, role)]
    if ext not in allowed:
        return False, f"Extension {ext!r} not allowed for {reader_key}:{role} (expected {sorted(allowed)})"

    patterns = role_patterns_for(reader_key, role, settings)
    if patterns and not any(fnmatch.fnmatch(filename, pat) for pat in patterns):
        return False, f"Filename {filename!r} does not match pattern(s) {patterns} for {reader_key}:{role}"
    return True, None


def suggest_commit_filename(
    original_filename: str,
    reader_key: str,
    role: str,
    report_date: Optional[str],
    settings: Optional[Dict[str, Any]],
) -> Tuple[str, Optional[str]]:
    """Return ``(suggested_filename, primary_pattern)`` matching the role's exact glob."""
    safe_orig = sanitize_basename(original_filename)
    patterns = role_patterns_for(reader_key, role, settings)
    primary = patterns[0] if patterns else None
    iso_day = report_date or date.today().isoformat()
    compact_day = iso_day.replace("-", "")

    if reader_key in NON_READER_DIR_KEYS:
        return safe_orig, primary
    if (reader_key, role) == ("schwab", "positions"):
        return (safe_orig if fnmatch.fnmatch(safe_orig, "Individual-Positions-*.csv")
                else f"Individual-Positions-{iso_day}.csv"), primary
    if (reader_key, role) == ("schwab", "transactions"):
        return (safe_orig if fnmatch.fnmatch(safe_orig, "Individual_*_Transactions_*.csv")
                else f"Individual_XXX_Transactions_{compact_day}-01.csv"), primary
    if (reader_key, role) == ("ibkr", "flex_csv"):
        return (safe_orig if fnmatch.fnmatch(safe_orig, "IBKR_UIS_Report*.csv")
                else f"IBKR_UIS_Report_{compact_day}T235959Z.csv"), primary
    if any(fnmatch.fnmatch(safe_orig, p) for p in patterns):
        return safe_orig, primary
    if primary:
        if "*" not in primary and "?" not in primary:
            return primary, primary
        cand = primary.replace("*", iso_day)
        if not cand.lower().endswith(".xlsx"):
            cand = f"{Path(cand).stem}.xlsx"
        return cand, primary
    return safe_orig, primary


def parse_iso_like(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date().isoformat()
    if isinstance(raw, date):
        return raw.isoformat()
    text = str(raw).strip()
    if not text:
        return None
    m = _ISO_DATE_RE.search(text)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m2 = _COMPACT_DATE_RE.search(text)
    if m2:
        return f"{m2.group(1)}-{m2.group(2)}-{m2.group(3)}"
    return None


def extract_csv_date(lines: List[str], reader_key: str, role: str, filename: str) -> Optional[str]:
    if (reader_key, role) == ("ibkr", "flex_csv"):
        in_post, post_hdr, dates = False, None, []
        for line in lines:
            row = next(csv.reader([line]), [])
            if not row:
                continue
            if row[0] == "BOS" and len(row) > 1 and row[1] == "POST":
                in_post, post_hdr = True, None
            elif row[0] == "EOS":
                in_post = False
            elif in_post:
                if post_hdr is None:
                    post_hdr = row
                elif "ReportDate" in post_hdr:
                    idx = post_hdr.index("ReportDate")
                    if idx < len(row) and (d := parse_iso_like(row[idx])):
                        dates.append(d)
        if dates:
            return max(dates)
        first = next(csv.reader([lines[0]]), []) if lines else []
        if len(first) > 5 and first[0] == "BOF":
            return parse_iso_like(first[5])
        return parse_iso_like(filename)

    if (reader_key, role) == ("schwab", "positions"):
        if lines and (m := _SCHWAB_DATE_RE.search(lines[0])):
            if m.group(1):
                return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
            return f"{m.group(4)}-{int(m.group(5)):02d}-{int(m.group(6)):02d}"
        return parse_iso_like(filename)

    if (reader_key, role) == ("schwab", "transactions"):
        dates = []
        for line in lines[1:]:
            row = next(csv.reader([line]), [])
            if row:
                try:
                    dates.append(datetime.strptime(row[0].strip().split(" ")[0], "%m/%d/%Y").date().isoformat())
                except ValueError:
                    pass
        return max(dates) if dates else parse_iso_like(filename)
    return parse_iso_like(filename)


def extract_xlsx_date(wb: Any, reader_key: str) -> Optional[str]:
    sheet_col = {
        "financial_summary": ("资产负债", 5, None),
        "rsu": ("Transactions", 2, "交易日期"),
        "gold": ("黄金交易记录", 2, "交易日期"),
        "cn_fund": ("基金持仓汇总", 2, "Snapshot_Date"),
        "insurance": ("保费记录", 2, None),
    }.get(reader_key)
    if not sheet_col or sheet_col[0] not in wb.sheetnames:
        return None
    sheet_name, min_row, col_name = sheet_col
    ws = wb[sheet_name]
    col_idx = 0
    if col_name is not None:
        hdr = [c.value for c in next(ws.iter_rows(max_row=1), [])]
        if col_name not in hdr:
            return None
        col_idx = hdr.index(col_name)
    dates = []
    for row in ws.iter_rows(min_row=min_row, values_only=True):
        if row and col_idx < len(row) and (d := parse_iso_like(row[col_idx])):
            dates.append(d)
    return max(dates) if dates else None


def extract_report_date(path: Path, reader_key: str, role: str) -> Optional[str]:
    """Extract the newest data date (YYYY-MM-DD) inside a file, or None."""
    path = Path(path)
    if not path.is_file():
        return None
    ext = path.suffix.lower()
    try:
        if ext == ".json" and reader_key == "ttfund_cli_pull":
            payload = json.loads(path.read_text(encoding="utf-8"))
            return parse_iso_like((payload.get("query") or {}).get("end"))
        if ext == ".csv":
            lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
            return extract_csv_date(lines, reader_key, role, path.name)
        if ext == ".xlsx":
            import openpyxl  # noqa: PLC0415

            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            try:
                return extract_xlsx_date(wb, reader_key)
            finally:
                wb.close()
    except Exception:
        return parse_iso_like(path.name)
    return None
