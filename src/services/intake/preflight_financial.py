"""Financial Summary workbook pre-flight checks (P13: PF-01 cols, PF-02, PF-03a/b/c).

Zero imports from ``src.api`` or ``fastapi``.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from src.financial_analysis.twr import INVESTMENT_VALUE_COLUMNS
from src.services.intake.preflight_brokers import check_fx_rate
from src.services.intake.preflight_types import PreflightCheck, parse_cell_date, to_decimal

_LITERAL_FX_RE = re.compile(
    r"(?:\$?[A-Z]+\$?\d+\s*\*\s*\d+\.\d{3,}|\d+\.\d{3,}\s*\*\s*\$?[A-Z]+\$?\d+)"
)
_EXCLUDED_RAW_KEYWORDS = ("日期", "Rate", "合计", "总计", "小计", "比例", "占比", "率", "备注")


def _load_fs_preflight_config(settings: Optional[Dict[str, Any]]) -> Tuple[List[str], set[str]]:
    raw_cols: List[str] = []
    opt_twr: set[str] = set()
    yaml_path = Path(__file__).resolve().parents[3] / "config" / "readers" / "financial_summary.yaml"
    if yaml_path.is_file():
        try:
            cfg = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
            pf = cfg.get("preflight") or {}
            if isinstance(pf.get("raw_input_columns"), list):
                raw_cols = [str(c) for c in pf["raw_input_columns"]]
            if isinstance(pf.get("optional_twr_columns"), list):
                opt_twr = {str(c) for c in pf["optional_twr_columns"]}
        except Exception:
            pass
    if settings:
        pf_override = settings.get("preflight") or {}
        if isinstance(pf_override.get("raw_input_columns"), list):
            raw_cols = [str(c) for c in pf_override["raw_input_columns"]]
        if isinstance(pf_override.get("optional_twr_columns"), list):
            opt_twr = {str(c) for c in pf_override["optional_twr_columns"]}
    return raw_cols, opt_twr


def _find_fs_row(ws: Any, target_month: str) -> Optional[int]:
    for row_idx in range(5, ws.max_row + 1):
        d = parse_cell_date(ws.cell(row=row_idx, column=1).value)
        if d and d.strftime("%Y-%m") == target_month:
            return row_idx
    return None


def _col_headers(ws: Any, header_row: int = 4) -> Dict[str, int]:
    headers: Dict[str, int] = {}
    for col_idx in range(1, ws.max_column + 1):
        val = ws.cell(row=header_row, column=col_idx).value
        if val is not None:
            name = str(val).strip()
            if name and name not in headers:
                headers[name] = col_idx
    return headers


def _find_col(headers: Dict[str, int], exact: str, suffix: Optional[str] = None) -> Optional[int]:
    if exact in headers:
        return headers[exact]
    if suffix:
        for name, idx in headers.items():
            if name.endswith(suffix):
                return idx
    return None


def run_financial_summary_checks(
    fs_entry: Tuple[Path, str, str],
    target_month: str,
    month_end: date,
    db: Any,
    settings: Optional[Dict[str, Any]],
    fx_csv_entry: Optional[Tuple[Path, str, str]],
) -> Tuple[List[PreflightCheck], Dict[str, Any]]:
    """Run PF-01 (FS cols), PF-02, PF-03a, PF-03b, PF-03c; return checks + extracted FS values."""
    import openpyxl  # noqa: PLC0415
    from openpyxl.utils import get_column_letter  # noqa: PLC0415

    fs_path, fs_name, fs_origin = fs_entry
    checks: List[PreflightCheck] = []
    meta: Dict[str, Any] = {}

    wb_val = None
    wb_frm = None
    try:
        wb_val = openpyxl.load_workbook(fs_path, data_only=True)
        wb_frm = openpyxl.load_workbook(fs_path, data_only=False)
    except Exception as exc:
        if wb_val is not None:
            wb_val.close()
        checks.append(PreflightCheck(
            "PF-01", "workbook_integrity", "intake.checks.fileFormat", "fail", True,
            file=fs_name, file_origin=fs_origin,
            detail=f"Cannot open Financial Summary workbook '{fs_name}' ({type(exc).__name__}).",
            fix_hint="Re-save the workbook as a valid .xlsx file in Excel and re-upload.",
        ))
        return checks, meta
    try:
        if "资产负债" not in wb_val.sheetnames:
            checks.append(PreflightCheck(
                "PF-01", "workbook_integrity", "intake.checks.fsSheetMissing", "fail", True,
                file=fs_name, file_origin=fs_origin, sheet="资产负债",
                detail="Financial Summary is missing required sheet '资产负债'.",
                fix_hint="Restore the '资产负债' sheet in Excel and re-upload.",
            ))
            return checks, meta

        ws_val, ws_frm = wb_val["资产负债"], wb_frm["资产负债"]
        headers = _col_headers(ws_val, 4)
        row_r = _find_fs_row(ws_val, target_month)
        if row_r is None:
            checks.append(PreflightCheck(
                "PF-01", "workbook_integrity", "intake.checks.fsRowMissing", "fail", True,
                file=fs_name, file_origin=fs_origin, sheet="资产负债",
                detail=f"No row found for target month {target_month} in '资产负债'.",
                fix_hint=f"Add the {target_month} row in '资产负债', save in Excel, and re-upload.",
            ))
            return checks, meta

        meta["fs_row"] = row_r
        raw_input_cols, opt_twr = _load_fs_preflight_config(settings)

        # PF-01 (part 2): every non-optional TWR_SCOPE_COLS must exist in row 4 AND be non-null in row r
        missing_headers: List[str] = []
        missing_twr: List[Tuple[str, str]] = []
        scope_total = Decimal("0")
        for col_name in INVESTMENT_VALUE_COLUMNS:
            if col_name in opt_twr:
                continue
            if col_name not in headers:
                missing_headers.append(col_name)
                continue
            col_idx = headers[col_name]
            dec = to_decimal(ws_val.cell(row=row_r, column=col_idx).value)
            if dec is None:
                missing_twr.append((col_name, f"{get_column_letter(col_idx)}{row_r}"))
            else:
                scope_total += dec
        if missing_headers or missing_twr:
            for col_name in missing_headers:
                checks.append(PreflightCheck(
                    "PF-01", "workbook_integrity", "intake.checks.twrScopeNonNull", "fail", True,
                    file=fs_name, file_origin=fs_origin, sheet="资产负债", row=4,
                    detail=f"Required TWR scope column '{col_name}' is missing from '资产负债' header row 4.",
                    fix_hint="Restore the missing column header in row 4 of '资产负债' and re-upload.",
                ))
            for col_name, cell_ref in missing_twr:
                checks.append(PreflightCheck(
                    "PF-01", "workbook_integrity", "intake.checks.twrScopeNonNull", "fail", True,
                    file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=cell_ref,
                    detail=f"TWR scope column '{col_name}' is blank in row {row_r} ({cell_ref}).",
                    fix_hint="Fill the value (or 0 if liquidated), recalculate and save in Excel.",
                ))
        else:
            checks.append(PreflightCheck(
                "PF-01", "workbook_integrity", "intake.checks.twrScopeNonNull", "pass", False,
                file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r,
                detail=f"All TWR scope columns are populated in row {row_r}.",
            ))

        meta["twr_scope_total"] = float(scope_total)
        if (liquid_idx := headers.get("合计流动资产")):
            liq_dec = to_decimal(ws_val.cell(row=row_r, column=liquid_idx).value)
            if liq_dec and liq_dec > 0:
                meta["liquid_assets"] = float(liq_dec)
                meta["twr_scope_share_pct"] = round(float(scope_total / liq_dec * 100), 2)

        for key, exact, suffix in (
            ("fs_schwab", "Schwab_USD", "_Schwab_USD"),
            ("fs_ibkr", "IBKR_USD", "_IBKR_USD"),
            ("fs_gold", "纸黄金(克)", "纸黄金(克)"),
        ):
            cidx = _find_col(headers, exact, suffix)
            if cidx:
                val_key = f"{key}_grams" if key == "fs_gold" else f"{key}_usd"
                meta[val_key] = to_decimal(ws_val.cell(row=row_r, column=cidx).value)
                meta[f"{key}_cell"] = f"{get_column_letter(cidx)}{row_r}"

        # PF-02: previous-month copy-paste detector across config-driven RAW_INPUT_COLS
        if raw_input_cols:
            cols_to_check = [(c, headers[c]) for c in raw_input_cols if c in headers]
        else:
            cols_to_check = [
                (cname, cidx)
                for cname, cidx in headers.items()
                if not any(kw in cname for kw in _EXCLUDED_RAW_KEYWORDS)
                and not (isinstance(ws_frm.cell(row=row_r, column=cidx).value, str)
                         and ws_frm.cell(row=row_r, column=cidx).value.strip().startswith("="))
                and to_decimal(ws_val.cell(row=row_r, column=cidx).value) is not None
            ]

        copy_hits = 0
        if row_r > 5:
            for cname, cidx in cols_to_check:
                cur_d = to_decimal(ws_val.cell(row=row_r, column=cidx).value)
                prev_d = to_decimal(ws_val.cell(row=row_r - 1, column=cidx).value)
                if cur_d is not None and cur_d != Decimal("0") and prev_d is not None and cur_d == prev_d:
                    copy_hits += 1
                    cell_ref = f"{get_column_letter(cidx)}{row_r}"
                    checks.append(PreflightCheck(
                        "PF-02", "value_hygiene", "intake.checks.unchangedRawInput", "warn", False,
                        file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=cell_ref,
                        detail=f"Column '{cname}' ({cell_ref}) equals previous month row {row_r - 1}.",
                        fix_hint="Verify this balance was updated rather than drag-copied, or acknowledge if genuinely unchanged.",
                    ))
        if copy_hits == 0:
            checks.append(PreflightCheck(
                "PF-02", "value_hygiene", "intake.checks.unchangedRawInput", "pass", False,
                file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r,
                detail="No suspicious unchanged raw input columns detected vs previous month.",
            ))

        # PF-03a & PF-03b: formula audit on row r
        usd_rate_col = headers.get("USD Rate")
        bh = get_column_letter(usd_rate_col) if usd_rate_col else None
        stale_ref_re = re.compile(rf"(?<![A-Z0-9_])\$?{bh}\$?(\d+)\b") if bh else None
        fx_lit_hits, stale_ref_hits = 0, 0
        for cidx in range(1, ws_frm.max_column + 1):
            raw_f = ws_frm.cell(row=row_r, column=cidx).value
            if not (isinstance(raw_f, str) and raw_f.strip().startswith("=")):
                continue
            cell_ref = f"{get_column_letter(cidx)}{row_r}"
            if _LITERAL_FX_RE.search(raw_f):
                fx_lit_hits += 1
                checks.append(PreflightCheck(
                    "PF-03a", "formula_integrity", "intake.checks.noHardcodedFx", "fail", True,
                    file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=cell_ref,
                    detail=f"Formula '{raw_f}' multiplies by a literal FX rate instead of referencing USD Rate.",
                    fix_hint=f"Replace the literal multiplier with a reference to USD Rate in row {row_r}, save in Excel, and re-upload.",
                ))
            if stale_ref_re is not None:
                for m in stale_ref_re.finditer(raw_f):
                    if int(m.group(1)) != row_r:
                        stale_ref_hits += 1
                        checks.append(PreflightCheck(
                            "PF-03b", "formula_integrity", "intake.checks.usdRateSameRow", "fail", True,
                            file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=cell_ref,
                            detail=f"Formula '{raw_f}' references USD Rate row {m.group(1)} instead of row {row_r}.",
                            fix_hint=f"Update the USD Rate reference in {cell_ref} to {bh}{row_r}, save in Excel, and re-upload.",
                        ))
        if fx_lit_hits == 0:
            checks.append(PreflightCheck(
                "PF-03a", "formula_integrity", "intake.checks.noHardcodedFx", "pass", False,
                file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r,
                detail="No hardcoded literal FX multipliers found in row formulas.",
            ))
        if usd_rate_col is None:
            checks.append(PreflightCheck(
                "PF-03b", "formula_integrity", "intake.checks.usdRateSameRow", "fail", True,
                file=fs_name, file_origin=fs_origin, sheet="资产负债", row=4,
                detail="Required column 'USD Rate' is missing from '资产负债' header row 4.",
                fix_hint="Restore the 'USD Rate' column header in row 4 of '资产负债' and re-upload.",
            ))
            checks.append(PreflightCheck(
                "PF-03c", "fx_consistency", "intake.checks.fxRateMatch", "fail", True,
                file=fs_name, file_origin=fs_origin, sheet="资产负债", row=4,
                detail="Cannot verify FX rate because 'USD Rate' column is missing from '资产负债' header row 4.",
                fix_hint="Restore the 'USD Rate' column header in row 4 of '资产负债' and re-upload.",
            ))
        else:
            if stale_ref_hits == 0:
                checks.append(PreflightCheck(
                    "PF-03b", "formula_integrity", "intake.checks.usdRateSameRow", "pass", False,
                    file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r,
                    detail="All USD Rate references point to the current row.",
                ))
            rate_cell = f"{bh}{row_r}"
            fs_rate = to_decimal(ws_val.cell(row=row_r, column=usd_rate_col).value)
            checks.extend(check_fx_rate(fs_rate, fs_name, fs_origin, row_r, rate_cell, month_end, db, fx_csv_entry))
    finally:
        wb_val.close()
        wb_frm.close()

    return checks, meta
