"""Cross-file pre-flight validation orchestrator for Month-End Intake (P13).

Zero imports from ``src.api`` or ``fastapi``.
Spec: ``docs/api-specs/month-end-intake.md`` §2.2.
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.services import source_storage
from src.services.intake.filenames import (
    NON_READER_DIR_KEYS,
    is_single_snapshot_role,
    validate_commit_filename,
)
from src.services.intake.preflight_brokers import run_broker_cross_checks
from src.services.intake.preflight_financial import run_financial_summary_checks
from src.services.intake.preflight_ledgers import run_gold_checks, run_rsu_checks
from src.services.intake.preflight_selection import (
    check_alphabetical_selection,
    is_cn_partial_snapshot_warning,
    run_cn_fund_checks,
)
from src.services.intake.preflight_types import (
    PreflightCheck,
    parse_cell_date,
    resolve_target_month,
    to_decimal,
)
from src.services.intake.preflight_web_ledger import run_web_ledger_checks
from src.services.intake.staging import StagedFile, staged_file_path
from src.services.light_ledger.authority import web_readers
from src.sources.ttfund_cli import parse_cli_pull
from src.sources.workbook_formulas import describe as describe_uncached, uncached_formula_cells
from src.validation import source_format_validator as sfv


@dataclass
class PreflightReport:
    target_month: str
    month_end: str
    checks: List[PreflightCheck]
    pass_count: int
    info_count: int
    warn_count: int
    fail_count: int
    can_commit: bool
    requires_warning_ack: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target_month": self.target_month,
            "month_end": self.month_end,
            "pass_count": self.pass_count,
            "info_count": self.info_count,
            "warn_count": self.warn_count,
            "fail_count": self.fail_count,
            "can_commit": self.can_commit,
            "requires_warning_ack": self.requires_warning_ack,
            "checks": [c.to_dict() for c in self.checks],
        }


def _validate_single_staged_format(staged: StagedFile, path: Path) -> Tuple[bool, List[str]]:
    rk, role = staged.reader_key, staged.role
    if rk == "ttfund_cli_pull":
        try:
            parse_cli_pull(json.loads(path.read_text(encoding="utf-8")))
            return True, []
        except Exception as exc:
            return False, [f"Invalid TTFund CLI pull JSON: {exc}"]

    if rk == "fx_reference":
        try:
            lines = [ln for ln in path.read_text(encoding="utf-8-sig", errors="replace").splitlines() if ln.strip()]
            reader = csv.DictReader(lines)
            if not reader.fieldnames:
                return False, ["FX reference CSV has no header row"]
            lmap = {f.strip().lower().replace("_", "").replace("-", "").replace("/", ""): f for f in reader.fieldnames if f}
            dcol = lmap.get("date")
            rcol = lmap.get("usdcny") or lmap.get("rate") or lmap.get("dexchus")
            if not dcol or not rcol:
                return False, ["FX reference CSV must have 'date' and a USDCNY/rate/DEXCHUS column"]
            has_row = any(parse_cell_date(r.get(dcol)) and to_decimal(r.get(rcol)) for r in reader)
            return (True, []) if has_row else (False, ["FX reference CSV has no valid date/rate rows"])
        except Exception as exc:
            return False, [f"Cannot read FX reference CSV: {exc}"]

    if rk == "schwab":
        try:
            lines = [ln for ln in path.read_text(encoding="utf-8-sig", errors="replace").splitlines() if ln.strip()]
        except Exception as exc:
            return False, [f"Cannot read Schwab CSV: {exc}"]
        res = (
            sfv._validate_positions_format(lines, "positions")
            if role == "positions"
            else sfv._validate_transactions_format(lines, "transactions")
        )
        return res.is_valid, list(res.warnings)

    if rk == "cn_fund":
        res = sfv.validate_cn_fund_format(path)
        # Exempt partial_snapshot_warning from PF-00a; PF-07 emits it as WARN instead.
        structural = [w for w in res.warnings if not is_cn_partial_snapshot_warning(w)]
        if structural:
            return False, structural
        return True, []

    is_valid, warnings, _ = source_storage.validate_file_at_path(rk, path)
    return bool(is_valid), list(warnings)


def _run_pf00a(
    staged_items: List[Tuple[StagedFile, Path]],
    settings: Optional[Dict[str, Any]],
) -> Tuple[List[PreflightCheck], set[Tuple[str, str]]]:
    checks: List[PreflightCheck] = []
    failed_roles: set[Tuple[str, str]] = set()
    if not staged_items:
        checks.append(PreflightCheck(
            "PF-00a", "batch_hygiene", "intake.checks.nonEmptyBatch", "fail", True,
            detail="No files staged in this intake batch.",
            fix_hint="Drop at least one source file before validating or committing.",
        ))
        return checks, failed_roles

    role_counts: Dict[Tuple[str, str], List[str]] = {}
    dest_counts: Dict[Tuple[str, str], List[str]] = {}
    for staged, path in staged_items:
        if staged.reader_key == "unknown":
            checks.append(PreflightCheck(
                "PF-00a", "batch_hygiene", "intake.checks.unknownFile", "fail", True,
                file=staged.original_filename, file_origin="staged",
                detail=staged.reason or f"Unrecognized file '{staged.original_filename}'.",
                fix_hint="Remove this file from the batch or assign a valid reader/role.",
            ))
            continue

        key = (staged.reader_key, staged.role)
        role_counts.setdefault(key, []).append(staged.original_filename)
        if staged.reader_key not in NON_READER_DIR_KEYS:
            dest_counts.setdefault((staged.reader_key, staged.commit_filename), []).append(staged.original_filename)

        ok_name, err_name = validate_commit_filename(
            staged.commit_filename, staged.reader_key, staged.role, settings
        )
        if not ok_name:
            checks.append(PreflightCheck(
                "PF-00a", "batch_hygiene", "intake.checks.commitFilename", "fail", True,
                file=staged.commit_filename, file_origin="staged",
                detail=err_name or "Invalid commit_filename.",
                fix_hint="Update commit_filename to a safe basename matching the reader's pattern.",
            ))

        fmt_ok, fmt_warns = _validate_single_staged_format(staged, path)
        if not fmt_ok:
            failed_roles.add(key)
            checks.append(PreflightCheck(
                "PF-00a", "format_validation", "intake.checks.fileFormat", "fail", True,
                file=staged.original_filename, file_origin="staged",
                detail="; ".join(fmt_warns) or f"Format validation failed for {staged.reader_key}:{staged.role}.",
                fix_hint="Check the file structure or re-export from the source platform.",
            ))
        elif fmt_warns:
            checks.append(PreflightCheck(
                "PF-00a", "format_validation", "intake.checks.fileFormat", "warn", False,
                file=staged.original_filename, file_origin="staged",
                detail="; ".join(fmt_warns),
                fix_hint="Review the format warning(s) before committing.",
            ))
        else:
            checks.append(PreflightCheck(
                "PF-00a", "format_validation", "intake.checks.fileFormat", "pass", False,
                file=staged.original_filename, file_origin="staged",
                detail=f"Format valid for {staged.reader_key}:{staged.role}.",
            ))

    for (rk, role), names in role_counts.items():
        if is_single_snapshot_role(rk, role) and len(names) > 1:
            checks.append(PreflightCheck(
                "PF-00a", "batch_hygiene", "intake.checks.duplicateRole", "fail", True,
                file=", ".join(names), file_origin="staged",
                detail=f"Duplicate single-snapshot role '{rk}:{role}' ({len(names)} files: {', '.join(names)}).",
                fix_hint="Remove the duplicate file so only one file exists for this role.",
            ))

    for (rk, commit_name), names in dest_counts.items():
        if len(names) > 1:
            checks.append(PreflightCheck(
                "PF-00a", "batch_hygiene", "intake.checks.commitFilename", "fail", True,
                file=commit_name, file_origin="staged",
                detail=(
                    f"Multiple staged files target the same destination '{rk}/{commit_name}' "
                    f"({', '.join(names)}), which would silently overwrite one another."
                ),
                fix_hint="Rename commit_filename on one of the duplicate files so every file writes to a unique name.",
            ))
    return checks, failed_roles


def _run_pf01_uncached_formulas(staged_items: List[Tuple[StagedFile, Path]]) -> List[PreflightCheck]:
    checks: List[PreflightCheck] = []
    for staged, path in staged_items:
        if path.suffix.lower() != ".xlsx":
            continue
        found = uncached_formula_cells(path)
        if found:
            first_sheet = next(iter(found))
            first_cell = found[first_sheet][0] if found[first_sheet] else None
            checks.append(PreflightCheck(
                "PF-01", "workbook_integrity", "intake.checks.cachedFormulas", "fail", True,
                file=staged.original_filename, file_origin="staged",
                sheet=first_sheet, cell=first_cell,
                detail=describe_uncached(staged.original_filename, found),
                fix_hint="Open the workbook in Excel, recalculate (Cmd+= / F9), save, and re-upload.",
            ))
        else:
            checks.append(PreflightCheck(
                "PF-01", "workbook_integrity", "intake.checks.cachedFormulas", "pass", False,
                file=staged.original_filename, file_origin="staged",
                detail=f"All formulas in '{staged.original_filename}' have cached values.",
            ))
    return checks


def _resolve_merged_context(
    staged_items: List[Tuple[StagedFile, Path]],
    settings: Optional[Dict[str, Any]],
    db: Any,
) -> Dict[Tuple[str, str], Tuple[Path, str, str]]:
    """Staged files overlaid on currently active committed files in each reader's directory. A ledger kept
    on the web has no workbook: neither the old one on disk nor a staged one (PF-00c) counts."""
    merged: Dict[Tuple[str, str], Tuple[Path, str, str]] = {}
    web = web_readers(db)

    # 1. Currently committed files (baseline)
    for rk, role, pat_key in (
        ("financial_summary", "workbook", None),
        ("cn_fund", "workbook", None),
        ("gold", "workbook", None),
        ("rsu", "workbook", None),
        ("insurance", "workbook", None),
        ("schwab", "positions", "positions"),
        ("ibkr", "flex_csv", None),
    ):
        if rk in web:
            continue
        _, primary, _, resolved = source_storage.resolve_source_file(settings or {}, rk)
        chosen = resolved.get(pat_key) if pat_key is not None else primary
        if chosen and Path(chosen).is_file():
            p = Path(chosen)
            merged[(rk, role)] = (p, p.name, "committed")

    # 2. Overlay staged files (override committed files for matching roles)
    for staged, path in staged_items:
        if staged.reader_key == "unknown" or staged.reader_key in web:
            continue
        merged[(staged.reader_key, staged.role)] = (path, staged.commit_filename, "staged")
    return merged


def run_preflight_validation(
    staged_files: List[StagedFile],
    db: Any,
    *,
    batch_dir: Optional[Path] = None,
    file_paths: Optional[Dict[str, Path]] = None,
    target_month: Optional[str] = None,
    settings: Optional[Dict[str, Any]] = None,
    today: Optional[date] = None,
) -> PreflightReport:
    """Run all PF-00a..PF-08 checks on staged files merged with committed files."""
    staged_items: List[Tuple[StagedFile, Path]] = []
    for sf in staged_files:
        if file_paths and sf.file_id in file_paths:
            p = Path(file_paths[sf.file_id])
        elif batch_dir is not None:
            p = staged_file_path(batch_dir, sf)
        else:
            p = Path(sf.stored_name)
        staged_items.append((sf, p))

    merged = _resolve_merged_context(staged_items, settings, db)
    fs_entry = merged.get(("financial_summary", "workbook"))
    resolved_ym, month_end = resolve_target_month(
        fs_entry[0] if fs_entry else None, target_month, today=today
    )

    checks: List[PreflightCheck] = []
    pf00a_checks, failed_roles = _run_pf00a(staged_items, settings)
    checks.extend(pf00a_checks)
    checks.extend(check_alphabetical_selection(staged_items, settings))
    checks.extend(_run_pf01_uncached_formulas(staged_items))

    fs_meta: Dict[str, Any] = {}
    if fs_entry is not None and ("financial_summary", "workbook") not in failed_roles:
        fx_entry = (
            None
            if ("fx_reference", "fx_csv") in failed_roles
            else merged.get(("fx_reference", "fx_csv"))
        )
        fs_checks, fs_meta = run_financial_summary_checks(
            fs_entry, resolved_ym, month_end, db, settings, fx_entry
        )
        checks.extend(fs_checks)

    schwab_pos = None if ("schwab", "positions") in failed_roles else merged.get(("schwab", "positions"))
    ibkr_flex = None if ("ibkr", "flex_csv") in failed_roles else merged.get(("ibkr", "flex_csv"))
    if ("financial_summary", "workbook") not in failed_roles:
        checks.extend(run_broker_cross_checks(fs_meta, fs_entry, schwab_pos, ibkr_flex))

    fs_good = None if ("financial_summary", "workbook") in failed_roles else fs_entry
    rsu_shares: Dict[str, float] = {}
    if ("rsu", "workbook") in merged and ("rsu", "workbook") not in failed_roles:
        rsu_checks, rsu_shares = run_rsu_checks(merged[("rsu", "workbook")], month_end)
        checks.extend(rsu_checks)

    if ("gold", "workbook") in merged and ("gold", "workbook") not in failed_roles:
        checks.extend(run_gold_checks(merged[("gold", "workbook")], month_end, fs_meta, fs_good))

    web_checks, web_shares = run_web_ledger_checks(db, staged_items, month_end, fs_meta, fs_good)
    checks.extend(web_checks)
    rsu_shares.update(web_shares)

    external_flows: Optional[Dict[str, Any]] = None
    if ("cn_fund", "workbook") in merged and ("cn_fund", "workbook") not in failed_roles:
        ttfund_entry = (
            None
            if ("ttfund_cli_pull", "ttfund_json") in failed_roles
            else merged.get(("ttfund_cli_pull", "ttfund_json"))
        )
        cn_checks, external_flows = run_cn_fund_checks(
            merged[("cn_fund", "workbook")], month_end, ttfund_entry, target_month=resolved_ym
        )
        checks.extend(cn_checks)

    # Downgrade any failure originating on an already-committed file to non-blocking WARN
    # so uploading an unrelated staged file (e.g. Insurance only) is never blocked by a prior file.
    checks = [
        PreflightCheck(**{**c.to_dict(), "severity": "warn", "blocking": False})
        if c.file_origin == "committed" and (c.severity == "fail" or c.blocking)
        else c
        for c in checks
    ]

    # PF-08: INFO batch summary with explicit CNY / raw_workbook labels
    renames = [
        {"original": sf.original_filename, "commit": sf.commit_filename, "reader_key": sf.reader_key, "role": sf.role}
        for sf, _ in staged_items
        if sf.reader_key not in NON_READER_DIR_KEYS and sf.original_filename != sf.commit_filename
    ]
    covered_readers = sorted({rk for (rk, _role) in merged if rk not in NON_READER_DIR_KEYS})
    summary_data: Dict[str, Any] = {
        "currency": "CNY",
        "basis": "raw_workbook",
        "target_month": resolved_ym,
        "month_end": month_end.isoformat(),
        "twr_scope_total": fs_meta.get("twr_scope_total"),
        "twr_scope_share_of_liquid_pct": fs_meta.get("twr_scope_share_pct"),
        "external_flows": external_flows,
        "rsu_cumulative_shares": rsu_shares,
        "filename_renames": renames,
        "projected_readers_present": covered_readers,
        "web_managed_readers": sorted(web_readers(db)),
        "ttfund_cli_staged": ("ttfund_cli_pull", "ttfund_json") in merged,
    }
    checks.append(PreflightCheck(
        "PF-08", "summary", "intake.checks.batchSummary", "info", False,
        detail=(
            f"Target month {resolved_ym} (raw workbook CNY): "
            f"{len(staged_items)} file(s) staged, {len(covered_readers)} reader(s) in merged context."
        ),
        data=summary_data,
    ))

    pass_count = sum(1 for c in checks if c.severity == "pass")
    info_count = sum(1 for c in checks if c.severity == "info")
    warn_count = sum(1 for c in checks if c.severity == "warn")
    fail_count = sum(1 for c in checks if c.severity == "fail" or c.blocking)

    return PreflightReport(
        target_month=resolved_ym,
        month_end=month_end.isoformat(),
        checks=checks,
        pass_count=pass_count,
        info_count=info_count,
        warn_count=warn_count,
        fail_count=fail_count,
        can_commit=(fail_count == 0),
        requires_warning_ack=(fail_count == 0 and warn_count > 0),
    )
