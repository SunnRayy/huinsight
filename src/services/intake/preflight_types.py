"""Shared types, numeric/date parsers, and target-month resolution for Intake pre-flight.

Zero imports from ``src.api`` or ``fastapi``.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.financial_analysis.twr import _month_end


@dataclass(frozen=True)
class PreflightCheck:
    check_id: str
    category: str
    title_key: str
    severity: str  # "pass" | "info" | "warn" | "fail"
    blocking: bool
    file: Optional[str] = None
    file_origin: Optional[str] = None  # "staged" | "committed" | None
    sheet: Optional[str] = None
    row: Optional[int] = None
    cell: Optional[str] = None
    detail: str = ""
    fix_hint: Optional[str] = None
    data: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def to_decimal(val: Any) -> Optional[Decimal]:
    if val is None or isinstance(val, bool):
        return None
    text = str(val).strip().replace(",", "")
    if not text or text in ("-", "--"):
        return None
    try:
        dec = Decimal(text)
    except InvalidOperation:
        return None
    return dec if dec.is_finite() else None


def parse_cell_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    text = str(val).strip()
    if not text:
        return None
    for fmt, length in (("%Y-%m-%d", 10), ("%Y/%m/%d", 10), ("%Y-%m", 7)):
        try:
            return datetime.strptime(text[:length], fmt).date()
        except ValueError:
            continue
    return None


def last_finished_month(today: Optional[date] = None) -> Tuple[str, date]:
    ref = today or date.today()
    prev_end = ref.replace(day=1) - timedelta(days=1)
    return prev_end.strftime("%Y-%m"), prev_end


def resolve_target_month(
    fs_path: Optional[Path],
    explicit_target_month: Optional[str],
    *,
    today: Optional[date] = None,
) -> Tuple[str, date]:
    """Resolve target_month (YYYY-MM) and its month_end date (capped at last finished month)."""
    if explicit_target_month:
        y, m = explicit_target_month.split("-")
        first = date(int(y), int(m), 1)
        return explicit_target_month, _month_end(first)

    cap_ym, cap_end = last_finished_month(today)
    if fs_path and fs_path.is_file():
        import openpyxl  # noqa: PLC0415

        try:
            wb = openpyxl.load_workbook(fs_path, read_only=True, data_only=True)
            try:
                if "资产负债" in wb.sheetnames:
                    ws = wb["资产负债"]
                    eligible: List[str] = []
                    for row in ws.iter_rows(min_row=5, max_col=1, values_only=True):
                        d = parse_cell_date(row[0] if row else None)
                        if d:
                            ym = d.strftime("%Y-%m")
                            if ym <= cap_ym:
                                eligible.append(ym)
                    if eligible:
                        best = max(eligible)
                        y, m = best.split("-")
                        return best, _month_end(date(int(y), int(m), 1))
            finally:
                wb.close()
        except Exception:
            pass
    return cap_ym, cap_end
