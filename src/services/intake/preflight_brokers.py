"""FX rate consistency (PF-03c) and Broker balance cross-check (PF-04) pre-flight helpers.

Zero imports from ``src.api`` or ``fastapi``.
"""
from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from src.services.intake.preflight_types import PreflightCheck, parse_cell_date, to_decimal
from src.services.money import fx as fx_service
from src.sources.config_driven_reader import _parse_flex_sections
from src.sources.hooks.ibkr import ibkr_holdings_from_flex
from src.sources.hooks.schwab import schwab_holdings_from_csv

_FX_TOLERANCE = Decimal("0.0001")
_BROKER_TOLERANCE = Decimal("0.01")


def _last_business_day(day: date) -> date:
    cur = day
    while cur.weekday() >= 5:
        cur -= timedelta(days=1)
    return cur


def _read_fx_reference_csv(path: Path, month_end: date) -> Optional[Decimal]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames:
        return None
    lower_map = {f.strip().lower().replace("_", "").replace("-", "").replace("/", ""): f for f in reader.fieldnames if f}
    date_col = lower_map.get("date")
    rate_col = lower_map.get("usdcny") or lower_map.get("rate") or lower_map.get("dexchus")
    if not date_col or not rate_col:
        return None
    target_iso = month_end.isoformat()
    for row in reader:
        d = parse_cell_date(row.get(date_col))
        if d and d.isoformat() == target_iso:
            return to_decimal(row.get(rate_col))
    return None


def check_fx_rate(
    fs_rate: Optional[Decimal],
    fs_name: str,
    fs_origin: str,
    row_r: int,
    rate_cell: str,
    month_end: date,
    db: Any,
    fx_csv_entry: Optional[Tuple[Path, str, str]],
) -> List[PreflightCheck]:
    """PF-03c: compare Financial Summary USD Rate against official CSV or fx_daily."""
    out: List[PreflightCheck] = []
    if fs_rate is None:
        return [PreflightCheck(
            "PF-03c", "fx_consistency", "intake.checks.fxRateMatch", "fail", True,
            file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=rate_cell,
            detail=f"USD Rate cell {rate_cell} is blank.",
            fix_hint=f"Enter the official USDCNY rate for {month_end.isoformat()} in {rate_cell}.",
        )]

    if fx_csv_entry is not None:
        try:
            ref = _read_fx_reference_csv(fx_csv_entry[0], month_end)
        except Exception as exc:
            return [PreflightCheck(
                "PF-03c", "fx_consistency", "intake.checks.fxRateMatch", "fail", True,
                file=fx_csv_entry[1], file_origin=fx_csv_entry[2],
                detail=f"Cannot read FX reference CSV '{fx_csv_entry[1]}' ({type(exc).__name__}).",
                fix_hint="Re-export a valid UTF-8 CSV with 'date' and USDCNY/rate/DEXCHUS columns.",
            )]
        if ref is not None:
            diff = abs(ref - fs_rate)
            if diff <= _FX_TOLERANCE:
                return [PreflightCheck(
                    "PF-03c", "fx_consistency", "intake.checks.fxRateMatch", "pass", False,
                    file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=rate_cell,
                    detail=f"USD Rate {fs_rate} matches staged FX reference {ref} for {month_end.isoformat()}.",
                )]
            return [PreflightCheck(
                "PF-03c", "fx_consistency", "intake.checks.fxRateMatch", "fail", True,
                file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=rate_cell,
                detail=f"USD Rate {fs_rate} differs from official CSV rate {ref} (diff {diff:.6f} > 0.0001).",
                fix_hint=f"Update {rate_cell} to {ref} and re-save in Excel.",
            )]
        out.append(PreflightCheck(
            "PF-03c", "fx_consistency", "intake.checks.fxRateMatch", "warn", False,
            file=fx_csv_entry[1], file_origin=fx_csv_entry[2],
            detail=f"Staged FX reference CSV '{fx_csv_entry[1]}' has no rate row for {month_end.isoformat()}; falling back to fx_daily.",
            fix_hint=f"Ensure the FX reference CSV includes a row for {month_end.isoformat()}.",
            data={"reason": "fx_csv_month_end_missing"},
        ))

    fx_row = fx_service.rate(db, "USDCNY", month_end) if db is not None else None
    if fx_row is None:
        out.append(PreflightCheck(
            "PF-03c", "fx_consistency", "intake.checks.fxRateMatch", "warn", False,
            file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=rate_cell,
            detail=f"No USDCNY reference rate found in fx_daily for {month_end.isoformat()}.",
            fix_hint="Optionally stage an FX reference CSV or verify the rate manually.",
            data={"reason": "fx_reference_unavailable"},
        ))
        return out

    ref_dec = Decimal(str(fx_row.rate))
    diff = abs(ref_dec - fs_rate)
    lbd = _last_business_day(month_end)
    is_official_lbd = (
        (not fx_row.is_live)
        and (fx_row.date >= lbd)
        and ((month_end - fx_row.date).days <= 3)
    )
    if not is_official_lbd:
        reason = "live_fx_source" if fx_row.is_live else "older_than_last_business_day"
        out.append(PreflightCheck(
            "PF-03c", "fx_consistency", "intake.checks.fxRateMatch", "warn", False,
            file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=rate_cell,
            detail=(
                f"Reference rate {ref_dec} ({fx_row.date}, {fx_row.source}) is not an official "
                f"last-business-day row ({lbd}); workbook has {fs_rate} (diff {diff:.6f})."
            ),
            fix_hint="Stage an official FX reference CSV or verify the workbook rate before acknowledging.",
            data={"reason": reason, "fx_source": fx_row.source, "fx_date": fx_row.date.isoformat()},
        ))
        return out

    if diff <= _FX_TOLERANCE:
        out.append(PreflightCheck(
            "PF-03c", "fx_consistency", "intake.checks.fxRateMatch", "pass", False,
            file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=rate_cell,
            detail=f"USD Rate {fs_rate} matches official fx_daily rate {ref_dec} ({fx_row.date}).",
        ))
        return out
    out.append(PreflightCheck(
        "PF-03c", "fx_consistency", "intake.checks.fxRateMatch", "fail", True,
        file=fs_name, file_origin=fs_origin, sheet="资产负债", row=row_r, cell=rate_cell,
        detail=f"USD Rate {fs_rate} differs from official fx_daily rate {ref_dec} ({fx_row.date}, diff {diff:.6f} > 0.0001).",
        fix_hint=f"Update {rate_cell} to {ref_dec:.4f}, recalculate and save in Excel.",
    ))
    return out


def run_broker_cross_checks(
    fs_meta: Dict[str, Any],
    fs_entry: Optional[Tuple[Path, str, str]],
    schwab_pos: Optional[Tuple[Path, str, str]],
    ibkr_flex: Optional[Tuple[Path, str, str]],
) -> List[PreflightCheck]:
    """PF-04: Compare Schwab_USD & IBKR_USD against parsed Schwab Positions / IBKR Flex CSV (WARN)."""
    checks: List[PreflightCheck] = []
    if fs_entry is None:
        return checks
    _, fs_name, _ = fs_entry
    row_r = fs_meta.get("fs_row")

    if schwab_pos is not None and fs_meta.get("fs_schwab_usd") is not None:
        s_path, s_name, s_origin = schwab_pos
        try:
            raw_lines = s_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
            skip = next((i for i, ln in enumerate(raw_lines[:10]) if "Symbol" in ln), 2)
            raw_df = pd.read_csv(s_path, skiprows=skip)
            parsed = schwab_holdings_from_csv(raw_df, {})
            schwab_total = Decimal(str(round(float(parsed["market_value_native"].sum()), 4))) if not parsed.empty else Decimal("0")
            fs_val = fs_meta["fs_schwab_usd"]
            diff = abs(schwab_total - fs_val)
            if diff > _BROKER_TOLERANCE:
                checks.append(PreflightCheck(
                    "PF-04", "cross_file_reconciliation", "intake.checks.schwabBalanceMatch", "warn", False,
                    file=s_name, file_origin=s_origin, sheet="资产负债", row=row_r, cell=fs_meta.get("fs_schwab_cell"),
                    detail=f"Schwab Positions total (${schwab_total:.2f}) differs from {fs_name} Schwab_USD (${fs_val:.2f}, diff ${diff:.2f}).",
                    fix_hint="Confirm export date or accruals, or update Schwab_USD in Financial Summary.",
                ))
            else:
                checks.append(PreflightCheck(
                    "PF-04", "cross_file_reconciliation", "intake.checks.schwabBalanceMatch", "pass", False,
                    file=s_name, file_origin=s_origin, sheet="资产负债", row=row_r, cell=fs_meta.get("fs_schwab_cell"),
                    detail=f"Schwab Positions total (${schwab_total:.2f}) matches Financial Summary (${fs_val:.2f}).",
                ))
        except Exception as exc:
            checks.append(PreflightCheck(
                "PF-04", "cross_file_reconciliation", "intake.checks.schwabBalanceMatch", "warn", False,
                file=s_name, file_origin=s_origin,
                detail=f"Could not parse Schwab Positions for balance cross-check ({type(exc).__name__}).",
                fix_hint="Verify the Schwab Positions CSV structure.",
            ))

    if ibkr_flex is not None and fs_meta.get("fs_ibkr_usd") is not None:
        i_path, i_name, i_origin = ibkr_flex
        try:
            sections = _parse_flex_sections(i_path)
            parsed = ibkr_holdings_from_flex(pd.DataFrame(), {"flex_sections": sections})
            ibkr_total = Decimal(str(round(float(parsed["market_value_native"].sum()), 4))) if not parsed.empty else Decimal("0")
            fs_val = fs_meta["fs_ibkr_usd"]
            diff = abs(ibkr_total - fs_val)
            if diff > _BROKER_TOLERANCE:
                checks.append(PreflightCheck(
                    "PF-04", "cross_file_reconciliation", "intake.checks.ibkrBalanceMatch", "warn", False,
                    file=i_name, file_origin=i_origin, sheet="资产负债", row=row_r, cell=fs_meta.get("fs_ibkr_cell"),
                    detail=f"IBKR Flex POST+CRTT total (${ibkr_total:.2f}) differs from {fs_name} IBKR_USD (${fs_val:.2f}, diff ${diff:.2f}).",
                    fix_hint="IBKR statements may include accruals not in Flex CSV; verify or update IBKR_USD.",
                ))
            else:
                checks.append(PreflightCheck(
                    "PF-04", "cross_file_reconciliation", "intake.checks.ibkrBalanceMatch", "pass", False,
                    file=i_name, file_origin=i_origin, sheet="资产负债", row=row_r, cell=fs_meta.get("fs_ibkr_cell"),
                    detail=f"IBKR Flex POST+CRTT total (${ibkr_total:.2f}) matches Financial Summary (${fs_val:.2f}).",
                ))
        except Exception as exc:
            checks.append(PreflightCheck(
                "PF-04", "cross_file_reconciliation", "intake.checks.ibkrBalanceMatch", "warn", False,
                file=i_name, file_origin=i_origin,
                detail=f"Could not parse IBKR Flex CSV for balance cross-check ({type(exc).__name__}).",
                fix_hint="Verify the IBKR Flex CSV contains POST and CRTT sections.",
            ))
    return checks
