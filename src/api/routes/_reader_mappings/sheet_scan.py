"""Reads of the uploaded Financial Summary workbook: unmapped columns and aggregate cross-checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from src.api.routes._reader_mappings import facade
from src.api.routes._reader_mappings.constants import _FS_SHEET_NAME, _IE_AGGREGATE_CHECK_MONTHS
from src.api.routes._reader_mappings.schemas import AggregateCheckOut, UnmappedColumnOut
from src.database.connector import DatabaseConnector


def _resolve_reader_file(reader: str) -> Optional[str]:
    """Resolve the reader's currently uploaded file path, or None if absent."""
    f = facade()
    settings = f.settings_manager.load_settings()
    _resolved_dir, file_path, _fallback, _resolved_files = f._resolve_source_file(settings, reader)
    if not file_path or not Path(file_path).exists():
        return None
    return file_path


def _read_fs_sheet(file_path: str, sheet_name: str = _FS_SHEET_NAME):
    """Read a Financial Summary sheet exactly as the reader does (header=3).

    sheet_name defaults to 资产负债 (fs_column); the ie_column scan/preview
    passes 月度收支 (see _SHEET_COLUMN_KINDS).
    """
    f = facade()
    import pandas as pd  # noqa: PLC0415 — lazy, avoids a module-level pandas import

    return pd.read_excel(file_path, sheet_name=sheet_name, header=f._FS_HEADER_ROW, engine="openpyxl")


def _strip_keys(merged: Dict[str, Any]) -> Dict[str, Any]:
    """Strip-normalize a merged mapping's keys for column-header comparison.

    The 月度收支 header row has at least one column with a trailing space
    ('参考_美元汇率 ' — visible in the live payload), and a hand-edited Excel
    header can gain or lose whitespace at any time. The scan strips the sheet
    header before comparing, so the mapping side must be stripped too or an
    already-mapped column would be reported as an actionable candidate.
    Mirrors src.services.investment_contributions.load_ie_column_mapping.
    """
    return {str(k).strip(): v for k, v in merged.items()}


def _scan_ie_aggregate_checks(
    db: DatabaseConnector, merged: Optional[Dict[str, Any]] = None, months: int = _IE_AGGREGATE_CHECK_MONTHS
) -> "list[AggregateCheckOut]":
    """Best-effort Excel-aggregate cross-check for the ie_column list response.

    Delegates to src.services.ie_ledger.validate_ie_totals (which also logs each
    divergence at WARNING, so it is visible without the UI). Bounded to the most
    recent `months` ledger rows to keep the list endpoint cheap. Never raises —
    a health signal, never a gate.
    """
    f = facade()
    try:
        from src.services.ie_ledger import validate_ie_totals  # noqa: PLC0415 — lazy

        divergences = validate_ie_totals(db, months=months, mapping=merged)
        return [
            AggregateCheckOut(
                month=d["month"], column=d["column"], excel_value=d["excel_value"],
                derived_value=d["derived_value"], delta=d["delta"],
            )
            for d in divergences
        ]
    except Exception as e:  # noqa: BLE001 — best-effort, never blocks the list
        f.logger.debug("ie_column aggregate cross-check failed (non-blocking): %s", e)
        return []


def _scan_reader_unmapped_columns(
    db: DatabaseConnector, reader: str, kind: str, merged: Optional[Dict[str, Any]] = None
) -> list[UnmappedColumnOut]:
    """Best-effort unmapped-column scan against the reader's current file.

    Sheet-column kinds only (fs_column -> 资产负债, ie_column -> 月度收支; see
    _SHEET_COLUMN_KINDS). Never raises — returns [] if the file is missing/
    unreadable, matching the "never break the list" contract used by the
    /settings/sources unmapped_count chip this reuses
    (src.services.reader_mappings.scan_unmapped_columns).

    For ie_column this is the Rule-12 half of the workstream: a 月度收支 column
    the owner adds and nobody maps used to vanish out of gross_invested
    silently; now it comes back as `category='candidate'`.
    """
    f = facade()
    try:
        sheet_name = f._SHEET_COLUMN_KINDS.get(kind)
        if sheet_name is None:
            return []
        file_path = f._resolve_reader_file(reader)
        if not file_path:
            return []
        sheet_df = f._read_fs_sheet(file_path, sheet_name)
        merged = merged if merged is not None else f.load_reader_mappings(db, reader, kind)
        ignored_keys = f._strip_keys(f.get_ignored_map_keys(db, reader, kind))
        scanned = f.scan_unmapped_columns(
            list(sheet_df.columns), f._strip_keys(merged), ignored_keys=ignored_keys
        )
        return [UnmappedColumnOut(**c) for c in scanned]
    except Exception as e:  # noqa: BLE001 — best-effort, never blocks the caller
        f.logger.debug("Unmapped-column scan failed for %s/%s (non-blocking): %s", reader, kind, e)
        return []
