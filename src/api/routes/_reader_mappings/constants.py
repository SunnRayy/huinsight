"""Reader registry, sheet names and other constants of the reader-mappings API."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

# reader_key -> tuple of managed mapping_kinds (WS-C generalization: schwab is
# the first reader with more than one). Order matters only for display.
_MANAGED_READERS: Dict[str, "tuple[str, ...]"] = {
    "financial_summary": ("fs_column", "ie_column"),
    "gold": ("id_field_map",),
    "insurance": ("id_field_map",),
    "rsu": ("id_field_map",),
    "schwab": ("known_etf", "symbol_norm", "action_map"),
    "cn_fund": ("type_map",),
}

# Multi-kind readers that keep a DEFAULT kind when `kind` is omitted.
# financial_summary shipped as a single-kind reader (fs_column) long before
# ie_column existed (plan 2026-08-01 WS-A), and its callers — the frontend
# panel, docs/api-specs/reader-mappings.md, the existing API tests — rely on
# the omitted-kind default. schwab is deliberately NOT here: it was multi-kind
# from birth and 422s so the caller must disambiguate.
_READER_DEFAULT_KIND: Dict[str, str] = {
    "financial_summary": "fs_column",
}

# The WS-C vocabulary kinds (validation/guard/preview logic dispatches on this).
_VOCAB_KINDS = frozenset({"known_etf", "symbol_norm", "action_map", "type_map"})

# reader_key -> the source_system value its own holdings/transactions rows carry
# (used for the fs_column asset_id cross-reader collision check).
_READER_SOURCE_SYSTEM: Dict[str, str] = {
    "financial_summary": "Financial_Summary_Excel",
}

_FS_SHEET_NAME = "资产负债"
_IE_SHEET_NAME = "月度收支"
_FS_HEADER_ROW = 3

# The two financial_summary sheet-column kinds and the sheet each one scans.
# Both sheets are read with header=3, exactly as the sync path reads them
# (src/sync/financial_summary_sync.py::_read_fs_sheet).
_SHEET_COLUMN_KINDS: Dict[str, str] = {
    "fs_column": _FS_SHEET_NAME,
    "ie_column": _IE_SHEET_NAME,
}

# How many recent ledger months the ie_column list endpoint cross-checks against
# the Excel's own aggregate columns. Bounded so the list stays cheap; the full
# history is available via src.services.ie_ledger.validate_ie_totals(months=N).
_IE_AGGREGATE_CHECK_MONTHS = 24

_CN_FUND_TXN_SHEET = "基金交易记录"
_CN_FUND_TYPE_COLUMN = "操作类型"

# id_field_map readers (WS-B) — YAML config path, used to validate map_key
# fields and to scan the currently uploaded file for label values.
_READER_YAML_PATH: Dict[str, Path] = {
    "gold": Path("config/readers/gold.yaml"),
    "insurance": Path("config/readers/insurance.yaml"),
    "rsu": Path("config/readers/rsu.yaml"),
}

# WS-C known_etf/symbol_norm affected-asset_id guard: the canonical prefixes
# Schwab's normalizers can produce (schwab.yaml identity.asset_prefixes only
# lists US_STK_/US_ETF_/CASH_USD; the normalizer can also emit US_BND_/
# US_FUND_/US_OPT_ — include them all so the guard never under-counts).
_SCHWAB_CANONICAL_PREFIXES = ("US_STK_", "US_ETF_", "US_BND_", "US_FUND_", "US_OPT_")

_MAPPING_SELECT = (
    "SELECT id, reader_key, mapping_kind, map_key, map_value, status, sort_order, updated_at "
    "FROM reader_mappings"
)
