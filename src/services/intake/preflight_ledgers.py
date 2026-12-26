"""RSU (PF-05a, PF-05b) and Gold (PF-06) ledger pre-flight checks (P13).

Zero imports from ``src.api`` or ``fastapi``.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from src.services.intake.preflight_types import PreflightCheck, parse_cell_date, to_decimal
from src.sources.hooks.rsu import _assert_signs_match_types

_RSU_TYPE_MAP = {"RSU Vest": "vest", "Sell": "sell"}
_NEG_TOL = Decimal("-1e-9")
_GOLD_DIFF_TOL = Decimal("0.01")


def run_rsu_checks(
    rsu_entry: Tuple[Path, str, str],
    month_end: date,
) -> Tuple[List[PreflightCheck], Dict[str, float]]:
    """PF-05a & PF-05b: RSU Transactions validation + cumulative shares through month_end."""
    import openpyxl  # noqa: PLC0415
    from openpyxl.utils import get_column_letter  # noqa: PLC0415

    rsu_path, rsu_name, rsu_origin = rsu_entry
    checks: List[PreflightCheck] = []
    cumulative: Dict[str, Decimal] = {}

    try:
        wb = openpyxl.load_workbook(rsu_path, read_only=True, data_only=True)
    except Exception as exc:
        checks.append(PreflightCheck(
            "PF-05a", "ledger_integrity", "intake.checks.rsuTransactions", "fail", True,
            file=rsu_name, file_origin=rsu_origin,
            detail=f"Cannot open RSU workbook '{rsu_name}' ({type(exc).__name__}).",
            fix_hint="Re-save the RSU workbook as a valid .xlsx file in Excel and re-upload.",
        ))
        return checks, {}
    try:
        if "Transactions" not in wb.sheetnames:
            checks.append(PreflightCheck(
                "PF-05a", "ledger_integrity", "intake.checks.rsuTransactions", "fail", True,
                file=rsu_name, file_origin=rsu_origin, sheet="Transactions",
                detail="RSU workbook is missing required 'Transactions' sheet.",
                fix_hint="Restore the 'Transactions' sheet and re-upload.",
            ))
            return checks, {}

        ws = wb["Transactions"]
        rows_iter = ws.iter_rows(values_only=True)
        header_raw = next(rows_iter, None)
        if not header_raw:
            checks.append(PreflightCheck(
                "PF-05a", "ledger_integrity", "intake.checks.rsuTransactions", "fail", True,
                file=rsu_name, file_origin=rsu_origin, sheet="Transactions",
                detail="RSU 'Transactions' sheet is empty.",
                fix_hint="Add header and transaction rows to 'Transactions'.",
            ))
            return checks, {}

        headers = {str(v).strip(): idx for idx, v in enumerate(header_raw) if v is not None}
        required = ("交易日期", "交易类型", "数量", "单位价格_USD")
        missing = [c for c in required if c not in headers]
        if missing:
            checks.append(PreflightCheck(
                "PF-05a", "ledger_integrity", "intake.checks.rsuTransactions", "fail", True,
                file=rsu_name, file_origin=rsu_origin, sheet="Transactions", row=1,
                detail=f"Missing required columns in 'Transactions': {missing}.",
                fix_hint="Ensure columns 交易日期, 交易类型, 数量, 单位价格_USD are present.",
            ))
            return checks, {}

        date_i, type_i, qty_i = headers["交易日期"], headers["交易类型"], headers["数量"]
        ticker_i = headers.get("资产名称", headers.get("Ticker", headers.get("Asset")))

        pf05a_errors = 0
        df_records: List[Dict[str, Any]] = []
        for row_num, vals in enumerate(rows_iter, start=2):
            if not vals or all(v is None or str(v).strip() == "" for v in vals):
                continue
            raw_date = vals[date_i] if date_i < len(vals) else None
            raw_type = str(vals[type_i]).strip() if type_i < len(vals) and vals[type_i] is not None else ""
            raw_qty = vals[qty_i] if qty_i < len(vals) else None
            ticker = (
                str(vals[ticker_i]).strip()
                if ticker_i is not None and ticker_i < len(vals) and vals[ticker_i] is not None
                else "RSU"
            )
            qty_cell = f"{get_column_letter(qty_i + 1)}{row_num}"
            type_cell = f"{get_column_letter(type_i + 1)}{row_num}"

            mapped_type = _RSU_TYPE_MAP.get(raw_type)
            if mapped_type is None:
                pf05a_errors += 1
                checks.append(PreflightCheck(
                    "PF-05a", "ledger_integrity", "intake.checks.rsuTransactions", "fail", True,
                    file=rsu_name, file_origin=rsu_origin, sheet="Transactions", row=row_num, cell=type_cell,
                    detail=f"Unrecognized RSU transaction type {raw_type!r} (expected 'RSU Vest' or 'Sell').",
                    fix_hint="Change 交易类型 to 'RSU Vest' or 'Sell' so the reader recognizes the row.",
                ))
                continue

            qty_dec = to_decimal(raw_qty)
            if qty_dec is None:
                pf05a_errors += 1
                checks.append(PreflightCheck(
                    "PF-05a", "ledger_integrity", "intake.checks.rsuTransactions", "fail", True,
                    file=rsu_name, file_origin=rsu_origin, sheet="Transactions", row=row_num, cell=qty_cell,
                    detail=f"Blank or non-numeric RSU quantity ({raw_qty!r}) in row {row_num}.",
                    fix_hint="Enter a numeric share quantity (positive for RSU Vest, negative for Sell).",
                ))
                continue

            if mapped_type == "vest" and qty_dec < 0:
                pf05a_errors += 1
                checks.append(PreflightCheck(
                    "PF-05a", "ledger_integrity", "intake.checks.rsuTransactions", "fail", True,
                    file=rsu_name, file_origin=rsu_origin, sheet="Transactions", row=row_num, cell=qty_cell,
                    detail=f"RSU Vest row {row_num} has negative quantity ({qty_dec}).",
                    fix_hint="Vest quantities must be positive.",
                ))
            elif mapped_type == "sell" and qty_dec > 0:
                pf05a_errors += 1
                checks.append(PreflightCheck(
                    "PF-05a", "ledger_integrity", "intake.checks.rsuTransactions", "fail", True,
                    file=rsu_name, file_origin=rsu_origin, sheet="Transactions", row=row_num, cell=qty_cell,
                    detail=f"RSU Sell row {row_num} has positive quantity ({qty_dec}).",
                    fix_hint="Sell quantities must be negative.",
                ))

            tx_date = parse_cell_date(raw_date)
            df_records.append({
                "transaction_date": tx_date.isoformat() if tx_date else str(raw_date),
                "transaction_type": mapped_type,
                "quantity": float(qty_dec),
            })
            if tx_date is None or tx_date <= month_end:
                cumulative[ticker] = cumulative.get(ticker, Decimal("0")) + qty_dec

        if pf05a_errors == 0:
            if df_records:
                _assert_signs_match_types(pd.DataFrame(df_records))
            checks.append(PreflightCheck(
                "PF-05a", "ledger_integrity", "intake.checks.rsuTransactions", "pass", False,
                file=rsu_name, file_origin=rsu_origin, sheet="Transactions",
                detail="All RSU transaction types, quantities, and signs are valid.",
            ))

        neg_tickers = {t: q for t, q in cumulative.items() if q < _NEG_TOL}
        if neg_tickers:
            for t, q in sorted(neg_tickers.items()):
                checks.append(PreflightCheck(
                    "PF-05b", "ledger_integrity", "intake.checks.rsuCumulativeShares", "fail", True,
                    file=rsu_name, file_origin=rsu_origin, sheet="Transactions",
                    detail=f"RSU ticker '{t}' has negative cumulative shares ({q}) through {month_end.isoformat()}.",
                    fix_hint="Check missing vest rows or wrong sell signs in 'Transactions'.",
                ))
        else:
            checks.append(PreflightCheck(
                "PF-05b", "ledger_integrity", "intake.checks.rsuCumulativeShares", "pass", False,
                file=rsu_name, file_origin=rsu_origin, sheet="Transactions",
                detail=f"Cumulative RSU shares non-negative for all tickers through {month_end.isoformat()}.",
            ))
    finally:
        wb.close()

    return checks, {t: float(q) for t, q in sorted(cumulative.items())}


def run_gold_checks(
    gold_entry: Tuple[Path, str, str],
    month_end: date,
    fs_meta: Dict[str, Any],
    fs_entry: Optional[Tuple[Path, str, str]],
) -> List[PreflightCheck]:
    """PF-06: Gold paper-gold cumulative grams check vs Financial Summary and 黄金持仓."""
    import openpyxl  # noqa: PLC0415

    gold_path, gold_name, gold_origin = gold_entry
    checks: List[PreflightCheck] = []
    try:
        wb = openpyxl.load_workbook(gold_path, read_only=True, data_only=True)
    except Exception as exc:
        checks.append(PreflightCheck(
            "PF-06", "ledger_integrity", "intake.checks.goldGrams", "fail", True,
            file=gold_name, file_origin=gold_origin,
            detail=f"Cannot open Gold workbook '{gold_name}' ({type(exc).__name__}).",
            fix_hint="Re-save the Gold workbook as a valid .xlsx file in Excel and re-upload.",
        ))
        return checks
    try:
        if "黄金交易记录" not in wb.sheetnames:
            checks.append(PreflightCheck(
                "PF-06", "ledger_integrity", "intake.checks.goldGrams", "warn", False,
                file=gold_name, file_origin=gold_origin, sheet="黄金交易记录",
                detail="Gold workbook is missing '黄金交易记录'; skipped cumulative grams reconciliation.",
                fix_hint="Ensure '黄金交易记录' sheet is present in the Gold workbook.",
            ))
            return checks
        ws_t = wb["黄金交易记录"]
        t_iter = ws_t.iter_rows(values_only=True)
        t_hdr_raw = next(t_iter, None)
        if not t_hdr_raw:
            checks.append(PreflightCheck(
                "PF-06", "ledger_integrity", "intake.checks.goldGrams", "warn", False,
                file=gold_name, file_origin=gold_origin, sheet="黄金交易记录",
                detail="'黄金交易记录' sheet is empty; skipped cumulative grams reconciliation.",
                fix_hint="Add header and transaction rows to '黄金交易记录'.",
            ))
            return checks
        t_hdr = {str(v).strip(): i for i, v in enumerate(t_hdr_raw) if v is not None}
        if not {"交易日期", "交易类型", "数量"} <= set(t_hdr):
            checks.append(PreflightCheck(
                "PF-06", "ledger_integrity", "intake.checks.goldGrams", "warn", False,
                file=gold_name, file_origin=gold_origin, sheet="黄金交易记录", row=1,
                detail="'黄金交易记录' is missing required columns (交易日期, 交易类型, 数量).",
                fix_hint="Verify column headers in '黄金交易记录'.",
            ))
            return checks

        d_i, ty_i, q_i = t_hdr["交易日期"], t_hdr["交易类型"], t_hdr["数量"]
        prod_i = t_hdr.get("标的名称", t_hdr.get("资产名称"))

        ledger_grams = Decimal("0")
        for row in t_iter:
            if not row or max(d_i, ty_i, q_i) >= len(row):
                continue
            if prod_i is not None and prod_i < len(row):
                prod = str(row[prod_i] or "").strip()
                if prod and "纸黄金" not in prod:
                    continue
            tx_date = parse_cell_date(row[d_i])
            if tx_date is not None and tx_date > month_end:
                continue
            qty = to_decimal(row[q_i])
            if qty is None:
                continue
            tx_type = str(row[ty_i] or "").strip()
            ledger_grams += -abs(qty) if tx_type == "卖出" else qty

        if ledger_grams < _NEG_TOL:
            checks.append(PreflightCheck(
                "PF-06", "ledger_integrity", "intake.checks.goldGrams", "fail", True,
                file=gold_name, file_origin=gold_origin, sheet="黄金交易记录",
                detail=f"Paper gold cumulative grams is negative ({ledger_grams:.4f} g) through {month_end.isoformat()}.",
                fix_hint="Check buy/sell rows in '黄金交易记录' for missing buys or duplicate sells.",
            ))
            return checks

        warned = False
        fs_grams = fs_meta.get("fs_gold_grams")
        if fs_entry is not None and fs_grams is not None and abs(ledger_grams - fs_grams) >= _GOLD_DIFF_TOL:
            warned = True
            checks.append(PreflightCheck(
                "PF-06", "cross_file_reconciliation", "intake.checks.goldGrams", "warn", False,
                file=gold_name, file_origin=gold_origin, sheet="黄金交易记录",
                detail=f"Paper gold ledger ({ledger_grams:.4f} g) differs from {fs_entry[1]} 纸黄金(克) ({fs_grams:.4f} g, diff {abs(ledger_grams - fs_grams):.4f} g).",
                fix_hint="Reconcile '黄金交易记录' against Financial Summary '纸黄金(克)'.",
            ))

        if "黄金持仓" in wb.sheetnames:
            ws_h = wb["黄金持仓"]
            h_iter = ws_h.iter_rows(values_only=True)
            h_hdr_raw = next(h_iter, None)
            if h_hdr_raw:
                h_hdr = {str(v).strip(): i for i, v in enumerate(h_hdr_raw) if v is not None}
                hq_i, hp_i = h_hdr.get("持有数量"), h_hdr.get("标的名称")
                if hq_i is not None:
                    summary_grams = Decimal("0")
                    for row in h_iter:
                        if not row or hq_i >= len(row):
                            continue
                        if hp_i is not None and hp_i < len(row):
                            prod = str(row[hp_i] or "").strip()
                            if prod and "纸黄金" not in prod:
                                continue
                        if (val := to_decimal(row[hq_i])) is not None:
                            summary_grams += val
                    if abs(ledger_grams - summary_grams) >= _GOLD_DIFF_TOL:
                        warned = True
                        checks.append(PreflightCheck(
                            "PF-06", "ledger_integrity", "intake.checks.goldGrams", "warn", False,
                            file=gold_name, file_origin=gold_origin, sheet="黄金持仓",
                            detail=f"Paper gold ledger ({ledger_grams:.4f} g) differs from '黄金持仓' summary ({summary_grams:.4f} g, diff {abs(ledger_grams - summary_grams):.4f} g).",
                            fix_hint="Update '黄金持仓' so it matches '黄金交易记录' (R17 sheet drift).",
                        ))

        if not warned:
            checks.append(PreflightCheck(
                "PF-06", "ledger_integrity", "intake.checks.goldGrams", "pass", False,
                file=gold_name, file_origin=gold_origin, sheet="黄金交易记录",
                detail=f"Paper gold cumulative balance ({ledger_grams:.4f} g) is consistent.",
            ))
    finally:
        wb.close()
    return checks
