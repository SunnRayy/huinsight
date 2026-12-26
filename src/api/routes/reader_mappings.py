"""Reader Mapping Management API (ADR-023/ADR-023 Reader Mapping Management
plan, Workstream A — Step A3; Workstream B — Gold/Insurance/RSU id_field_map).

UI-managed CRUD over the `reader_mappings` table (migration V75, extended by
V77) — the layer that decides HOW raw reader-file data BECOMES assets (e.g.
Financial Summary Excel column -> asset_id, or a Gold Excel account label ->
an asset_id template segment), as opposed to the classification layer (what
an asset IS), which already has its own UI (taxonomy.py).

mapping_kind shapes managed here:
  - fs_column (financial_summary): map_key = Excel column header (资产负债
    sheet), map_value = {"asset_id", "asset_name", "currency"} — WS-A.
  - ie_column (financial_summary): map_key = Excel column header (月度收支
    sheet), map_value = {"role", "bucket", "currency"} — the column's LEDGER
    SEMANTICS (invested / redemption / income / expense / computed /
    reference / ignored, and for invested/redemption which destination
    bucket), read by src.services.investment_contributions. Plan
    2026-08-01 WS-A, migration V82. financial_summary is therefore the second
    MULTI-KIND reader; unlike schwab it keeps a documented DEFAULT kind
    (fs_column) so every pre-existing caller that omits `kind` keeps working.
  - id_field_map (gold/insurance/rsu): map_key = "field:label" (e.g.
    "account:招行"), map_value = {"code"} — WS-B. A label:code mapping is a
    SEGMENT of a template-built asset_id (e.g. "GOLD_{asset_name}_{account}"),
    not a full asset_id on its own — see docs/api-specs/reader-mappings.md
    for the affected-asset_id LIKE-pattern heuristic this implies for the
    archive/delete guards.
  - known_etf / symbol_norm / action_map (schwab) and type_map (cn_fund) —
    WS-C vocabularies. map_key = ticker / raw symbol / raw action / raw
    操作类型 label; map_value = {"etf": true} / {"to": ...} / {"type": ...}.
    action_map/type_map "type" values are validated against
    src.services.reader_mappings.ALLOWED_TRANSACTION_TYPES (422 otherwise).
    schwab is the first MULTI-KIND reader — the `kind` query/body param is
    REQUIRED where a reader has more than one kind (422 when omitted).
    NOTE: ibkr is deliberately NOT in the allowlist — it is co-authority with
    Schwab and reuses the schwab symbol_norm vocabulary (the orchestrator
    loads reader_key='schwab' for the ibkr run too); giving ibkr its own rows
    would fork the shared vocabulary. Any other reader returns 404.

Rule 12: every route body is wrapped in try/except -> api_error_response, so
an unhandled failure never degrades to a silent [] + 200.

This module is a thin façade: the code lives in ``src/api/routes/_reader_mappings/``.
Submodules look dependencies and helpers up on this module at call time, so
importing or patching ``src.api.routes.reader_mappings.<name>`` works as before.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter

from src.api.dependencies import get_db as get_db
from src.api.routes._errors import api_error_response as api_error_response
from src.api.routes.settings import _resolve_source_file as _resolve_source_file
from src.database.connector import DatabaseConnector as DatabaseConnector
from src.database.mapping_seeds import (
    IE_CURRENCIES as IE_CURRENCIES,
    IE_GROUPS as IE_GROUPS,
    IE_ROLE_BUCKETS as IE_ROLE_BUCKETS,
    IE_ROLES as IE_ROLES,
)
from src.services import settings_manager as settings_manager
from src.services.reader_mappings import (
    ALLOWED_TRANSACTION_TYPES as ALLOWED_TRANSACTION_TYPES,
    get_ignored_map_keys as get_ignored_map_keys,
    load_reader_mappings as load_reader_mappings,
    scan_unmapped_columns as scan_unmapped_columns,
    scan_unmapped_id_field_map_labels as scan_unmapped_id_field_map_labels,
    scan_unmapped_vocab_values as scan_unmapped_vocab_values,
)
from src.storage.gcs_flush import mark_dirty as mark_dirty

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings/sources", tags=["reader-mappings"])

# ---------------------------------------------------------------------------
# Re-exported schemas, helpers & route handlers from domain submodules
# ---------------------------------------------------------------------------
from src.api.routes._reader_mappings.constants import (
    _CN_FUND_TXN_SHEET as _CN_FUND_TXN_SHEET,
    _CN_FUND_TYPE_COLUMN as _CN_FUND_TYPE_COLUMN,
    _FS_HEADER_ROW as _FS_HEADER_ROW,
    _FS_SHEET_NAME as _FS_SHEET_NAME,
    _IE_AGGREGATE_CHECK_MONTHS as _IE_AGGREGATE_CHECK_MONTHS,
    _IE_SHEET_NAME as _IE_SHEET_NAME,
    _MANAGED_READERS as _MANAGED_READERS,
    _MAPPING_SELECT as _MAPPING_SELECT,
    _READER_DEFAULT_KIND as _READER_DEFAULT_KIND,
    _READER_SOURCE_SYSTEM as _READER_SOURCE_SYSTEM,
    _READER_YAML_PATH as _READER_YAML_PATH,
    _SCHWAB_CANONICAL_PREFIXES as _SCHWAB_CANONICAL_PREFIXES,
    _SHEET_COLUMN_KINDS as _SHEET_COLUMN_KINDS,
    _VOCAB_KINDS as _VOCAB_KINDS,
)
from src.api.routes._reader_mappings.schemas import (
    AggregateCheckOut as AggregateCheckOut,
    ArchiveResponse as ArchiveResponse,
    DeleteResponse as DeleteResponse,
    IdFieldMapPreviewItem as IdFieldMapPreviewItem,
    IdFieldMapPreviewResponse as IdFieldMapPreviewResponse,
    IdFieldMapValue as IdFieldMapValue,
    IeColumnValue as IeColumnValue,
    IgnoreColumnRequest as IgnoreColumnRequest,
    MappingCreateRequest as MappingCreateRequest,
    MappingListResponse as MappingListResponse,
    MappingOut as MappingOut,
    MappingPatchRequest as MappingPatchRequest,
    MappingValue as MappingValue,
    PreviewColumnResult as PreviewColumnResult,
    PreviewMappingItem as PreviewMappingItem,
    PreviewRequest as PreviewRequest,
    PreviewResponse as PreviewResponse,
    UnignoreResponse as UnignoreResponse,
    UnmappedColumnOut as UnmappedColumnOut,
    VocabPreviewItem as VocabPreviewItem,
    VocabPreviewResponse as VocabPreviewResponse,
)
from src.api.routes._reader_mappings.common import (
    _asset_row_counts as _asset_row_counts,
    _fetch_mapping_row as _fetch_mapping_row,
    _open_writable as _open_writable,
    _reader_kinds as _reader_kinds,
    _reject_if_ignored as _reject_if_ignored,
    _resolve_kind as _resolve_kind,
    _row_to_out as _row_to_out,
    _write_audit as _write_audit,
)
from src.api.routes._reader_mappings.sheet_scan import (
    _read_fs_sheet as _read_fs_sheet,
    _resolve_reader_file as _resolve_reader_file,
    _scan_ie_aggregate_checks as _scan_ie_aggregate_checks,
    _scan_reader_unmapped_columns as _scan_reader_unmapped_columns,
    _strip_keys as _strip_keys,
)
from src.api.routes._reader_mappings.fs_column import (
    _apply_fs_column_patch as _apply_fs_column_patch,
    _asset_id_conflict as _asset_id_conflict,
    _prepare_fs_column_create as _prepare_fs_column_create,
)
from src.api.routes._reader_mappings.ie_column import (
    _apply_ie_column_patch as _apply_ie_column_patch,
    _ie_column_json as _ie_column_json,
    _prepare_ie_column_create as _prepare_ie_column_create,
    _validate_ie_column_value as _validate_ie_column_value,
    _validate_ie_group as _validate_ie_group,
    _validate_ie_validates as _validate_ie_validates,
)
from src.api.routes._reader_mappings.id_field_map import (
    _apply_id_field_map_patch as _apply_id_field_map_patch,
    _extract_field_labels as _extract_field_labels,
    _id_field_map_affected_count as _id_field_map_affected_count,
    _id_template_fields as _id_template_fields,
    _load_reader_cfg as _load_reader_cfg,
    _prepare_id_field_map_create as _prepare_id_field_map_create,
    _scan_id_field_map_unmapped as _scan_id_field_map_unmapped,
    _validate_id_field_map_code as _validate_id_field_map_code,
    _validate_id_field_map_key as _validate_id_field_map_key,
)
from src.api.routes._reader_mappings.vocab import (
    _apply_vocab_patch as _apply_vocab_patch,
    _prepare_vocab_create as _prepare_vocab_create,
    _read_cn_fund_type_values as _read_cn_fund_type_values,
    _read_schwab_txn_values as _read_schwab_txn_values,
    _scan_vocab_unmapped as _scan_vocab_unmapped,
    _validate_symbol_token as _validate_symbol_token,
    _validate_vocab_value as _validate_vocab_value,
    _vocab_affected_count as _vocab_affected_count,
    _vocab_file_values as _vocab_file_values,
)
from src.api.routes._reader_mappings.crud import (
    create_mapping as create_mapping,
    list_mappings as list_mappings,
    patch_mapping as patch_mapping,
    router as _crud_router,
)
from src.api.routes._reader_mappings.lifecycle import (
    archive_mapping as archive_mapping,
    delete_mapping as delete_mapping,
    restore_mapping as restore_mapping,
    router as _lifecycle_router,
)
from src.api.routes._reader_mappings.preview import (
    _preview_fs_column as _preview_fs_column,
    _preview_id_field_map as _preview_id_field_map,
    _preview_ie_column as _preview_ie_column,
    preview_mappings as preview_mappings,
    _preview_vocab as _preview_vocab,
    router as _preview_router,
)
from src.api.routes._reader_mappings.ignore import (
    ignore_column as ignore_column,
    _require_fs_column as _require_fs_column,
    router as _ignore_router,
    unignore_column as unignore_column,
)

for _sub_router in (
    _crud_router,
    _lifecycle_router,
    _preview_router,
    _ignore_router,
):
    router.include_router(_sub_router)
