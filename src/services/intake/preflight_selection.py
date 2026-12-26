"""Alphabetical file-selection simulation (PF-00b) & CN Fund checks (PF-07).

Zero imports from ``src.api`` or ``fastapi``.
"""
from __future__ import annotations

import fnmatch
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.services import source_storage
from src.services.intake.filenames import (
    NON_READER_DIR_KEYS,
    extract_report_date,
    is_single_snapshot_role,
    role_patterns_for,
)
from src.services.intake.preflight_types import PreflightCheck, parse_cell_date, to_decimal
from src.sources.ttfund_cli import parse_cli_pull
from src.validation.source_format_validator import validate_cn_fund_format

_PARTIAL_SNAPSHOT_PREFIX = "基金持仓汇总: the newest snapshot"


def is_cn_partial_snapshot_warning(msg: str) -> bool:
    return isinstance(msg, str) and msg.startswith(_PARTIAL_SNAPSHOT_PREFIX)


def _suggest_higher_filename(
    reader_key: str,
    role: str,
    winner: str,
    staged_date: Optional[str],
    patterns: Optional[List[str]] = None,
) -> Optional[str]:
    iso = staged_date or date.today().isoformat()
    compact = iso.replace("-", "")
    if (reader_key, role) == ("ibkr", "flex_csv"):
        cand = f"IBKR_UIS_Report_{compact}T235959Z.csv"
        return cand if cand > winner else f"IBKR_UIS_Report_{compact}T235959Z_z.csv"
    if (reader_key, role) == ("schwab", "positions"):
        cand = f"Individual-Positions-{iso}.csv"
        return cand if cand > winner else f"Individual-Positions-{iso}-z.csv"
    if role == "workbook" and patterns:
        for pat in patterns:
            if "*" in pat:
                cand = pat.replace("*", iso)
                if not cand.lower().endswith(".xlsx"):
                    cand = f"{Path(cand).stem}.xlsx"
                if cand <= winner:
                    cand = pat.replace("*", f"{iso}_z")
                    if not cand.lower().endswith(".xlsx"):
                        cand = f"{Path(cand).stem}.xlsx"
                if cand > winner and fnmatch.fnmatch(cand, pat):
                    return cand
    return None


def check_alphabetical_selection(
    staged_items: List[Tuple[Any, Path]],
    settings: Optional[Dict[str, Any]],
) -> List[PreflightCheck]:
    """PF-00b: simulate sorted(existing ∪ staged)[-1] per single-snapshot role."""
    checks: List[PreflightCheck] = []
    for staged, path in staged_items:
        if staged.reader_key in NON_READER_DIR_KEYS:
            continue
        if not is_single_snapshot_role(staged.reader_key, staged.role):
            continue
        resolved_dir, _, _, _ = source_storage.resolve_source_file(settings or {}, staged.reader_key)
        if not resolved_dir or not Path(resolved_dir).is_dir():
            continue
        patterns = role_patterns_for(staged.reader_key, staged.role, settings)
        existing = [
            p.name
            for p in Path(resolved_dir).iterdir()
            if p.is_file() and any(fnmatch.fnmatch(p.name, pat) for pat in patterns)
        ]
        if not existing:
            continue
        winner = sorted(set(existing) | {staged.commit_filename})[-1]
        if winner == staged.commit_filename:
            checks.append(PreflightCheck(
                "PF-00b", "file_selection", "intake.checks.alphabeticalSelection", "pass", False,
                file=staged.commit_filename, file_origin="staged",
                detail=f"'{staged.commit_filename}' sorts last and will be picked by Sync.",
            ))
            continue

        staged_date = staged.report_date or extract_report_date(path, staged.reader_key, staged.role)
        existing_date = extract_report_date(Path(resolved_dir) / winner, staged.reader_key, staged.role)
        can_suggest = staged_date is not None and (existing_date is None or staged_date >= existing_date)
        suggestion = (
            _suggest_higher_filename(staged.reader_key, staged.role, winner, staged_date, patterns)
            if can_suggest
            else None
        )
        if can_suggest and suggestion:
            hint = f"Rename commit_filename to '{suggestion}' so Sync picks this newer file."
        elif can_suggest:
            hint = (
                f"Staged file ({staged_date}) is at least as new as '{winner}' ({existing_date or 'unknown'}), "
                f"but '{winner}' sorts alphabetically later; rename commit_filename to sort after '{winner}'."
            )
        else:
            hint = (
                f"Existing file '{winner}' appears newer ({existing_date or 'unknown'}) than staged "
                f"({staged_date or 'unknown'}); verify you intend to upload this file."
            )
        checks.append(PreflightCheck(
            "PF-00b", "file_selection", "intake.checks.alphabeticalSelection", "warn", False,
            file=staged.commit_filename, file_origin="staged",
            detail=f"Existing file '{winner}' sorts alphabetically after '{staged.commit_filename}'; Sync would ignore the staged upload.",
            fix_hint=hint,
            data={
                "existing_winner": winner,
                "existing_date": existing_date,
                "staged_date": staged_date,
                "suggested_commit_filename": suggestion,
            },
        ))
    return checks


def _extract_cn_external_flows(wb: Any, target_month: str) -> Optional[Dict[str, Any]]:
    """Extract month external flow count & net sum from cn_fund sheet 'TWR外部现金流'."""
    if "TWR外部现金流" not in wb.sheetnames:
        return None
    ws_fl = wb["TWR外部现金流"]
    first_row = next(ws_fl.iter_rows(max_row=1), None)
    if not first_row:
        return None
    fl_hdr = [str(c.value).strip() if c.value is not None else "" for c in first_row]
    hdr_lower = [h.lower() for h in fl_hdr]
    d_i = (
        hdr_lower.index("event_date")
        if "event_date" in hdr_lower
        else next((i for i, h in enumerate(fl_hdr) if "日期" in h or "date" in h.lower()), None)
    )
    a_i = (
        hdr_lower.index("amount_cny_signed")
        if "amount_cny_signed" in hdr_lower
        else next((i for i, h in enumerate(fl_hdr) if "金额" in h or "amount" in h.lower()), None)
    )
    if d_i is None or a_i is None:
        return None
    fl_count, fl_sum = 0, Decimal("0")
    for rvals in ws_fl.iter_rows(min_row=2, values_only=True):
        if not rvals or max(d_i, a_i) >= len(rvals):
            continue
        dt = parse_cell_date(rvals[d_i])
        if dt and dt.strftime("%Y-%m") == target_month:
            amt = to_decimal(rvals[a_i])
            if amt is not None:
                fl_count += 1
                fl_sum += amt
    return {"count": fl_count, "net_sum": float(fl_sum), "currency": "CNY"}


def run_cn_fund_checks(
    cn_entry: Tuple[Path, str, str],
    month_end: date,
    ttfund_entry: Optional[Tuple[Path, str, str]],
    *,
    target_month: Optional[str] = None,
) -> Tuple[List[PreflightCheck], Optional[Dict[str, Any]]]:
    """PF-07: CN Fund format/partial-snapshot + TWR估算口径 coverage + TWR外部现金流 extraction."""
    import openpyxl  # noqa: PLC0415

    cn_path, cn_name, cn_origin = cn_entry
    checks: List[PreflightCheck] = []
    ext_flows: Optional[Dict[str, Any]] = None

    res = validate_cn_fund_format(cn_path)
    partial_warns = [w for w in res.warnings if is_cn_partial_snapshot_warning(w)]
    structural_errs = [w for w in res.warnings if not is_cn_partial_snapshot_warning(w)]

    if structural_errs or (not res.is_valid and not partial_warns):
        checks.append(PreflightCheck(
            "PF-07", "cn_fund_integrity", "intake.checks.cnFundFormat", "fail", True,
            file=cn_name, file_origin=cn_origin,
            detail="; ".join(structural_errs) or "CN Fund workbook format validation failed.",
            fix_hint="Fix missing sheets or columns in the CN Funds workbook and re-upload.",
        ))
        return checks, None

    warned = False
    for pw in partial_warns:
        warned = True
        checks.append(PreflightCheck(
            "PF-07", "cn_fund_integrity", "intake.checks.cnFundPartialSnapshot", "warn", False,
            file=cn_name, file_origin=cn_origin, sheet="基金持仓汇总",
            detail=pw,
            fix_hint="Paste a full holdings snapshot (every fund) or acknowledge if intentional.",
        ))

    ttfund_end: Optional[date] = None
    if ttfund_entry is not None:
        try:
            parsed = parse_cli_pull(json.loads(ttfund_entry[0].read_text(encoding="utf-8")))
            ttfund_end = parsed["end"]
        except Exception:
            ttfund_end = None

    try:
        wb = openpyxl.load_workbook(cn_path, read_only=True, data_only=True)
    except Exception as exc:
        checks.append(PreflightCheck(
            "PF-07", "cn_fund_integrity", "intake.checks.cnFundFormat", "fail", True,
            file=cn_name, file_origin=cn_origin,
            detail=f"Cannot open CN Funds workbook '{cn_name}' ({type(exc).__name__}).",
            fix_hint="Re-save the CN Funds workbook as a valid .xlsx file in Excel and re-upload.",
        ))
        return checks, None
    try:
        if "TWR估算口径" in wb.sheetnames:
            ws = wb["TWR估算口径"]
            cov_end: Optional[date] = None
            for row in ws.iter_rows(values_only=True):
                if not row:
                    continue
                for idx, val in enumerate(row):
                    label = str(val or "").strip().lower()
                    if "coverage_end" in label or "覆盖截至" in label or "截止日期" in label:
                        for cand in row[idx + 1 :]:
                            d = parse_cell_date(cand)
                            if d is not None:
                                cov_end = d
                                break
            if cov_end is not None and cov_end < month_end:
                if ttfund_end is None or ttfund_end < month_end:
                    warned = True
                    checks.append(PreflightCheck(
                        "PF-07", "cn_fund_integrity", "intake.checks.cnFundCoverage", "warn", False,
                        file=cn_name, file_origin=cn_origin, sheet="TWR估算口径",
                        detail=f"TWR估算口径 coverage_end ({cov_end.isoformat()}) is before {month_end.isoformat()} and no staged TTFund CLI pull covers it.",
                        fix_hint="Stage a TTFund CLI pull JSON covering through month-end, or acknowledge if Sync will reprocess pasted rows.",
                    ))
        ext_flows = _extract_cn_external_flows(wb, target_month or month_end.strftime("%Y-%m"))
    finally:
        wb.close()

    if not warned:
        checks.append(PreflightCheck(
            "PF-07", "cn_fund_integrity", "intake.checks.cnFundFormat", "pass", False,
            file=cn_name, file_origin=cn_origin,
            detail="CN Funds workbook passed format and coverage checks.",
        ))
    return checks, ext_flows
