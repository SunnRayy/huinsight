"""Pydantic request and response models of the reader-mappings endpoints."""

from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel


class MappingValue(BaseModel):
    """fs_column map_value payload shape (financial_summary only)."""

    asset_id: str
    asset_name: str
    currency: str


class IeColumnValue(BaseModel):
    """ie_column map_value payload shape (financial_summary 月度收支, V82).

    Documentation of the wire shape only — the create/patch bodies stay loosely
    typed dicts (see MappingCreateRequest) and are validated by
    _validate_ie_column_value against the src.database.mapping_seeds
    vocabulary, which is also what the V82 seed and the ledger service read.
    """

    role: str
    bucket: Optional[str] = None
    currency: str


class IdFieldMapValue(BaseModel):
    """id_field_map map_value payload shape (gold/insurance/rsu, WS-B)."""

    code: str


class MappingOut(BaseModel):
    id: int
    reader_key: str
    mapping_kind: str
    map_key: str
    # Loosely typed: fs_column carries {asset_id, asset_name, currency};
    # ie_column carries {role, bucket, currency}; id_field_map carries {code};
    # the WS-C vocab kinds carry {etf}/{to}/{type}. All are decoded straight
    # from the stored JSON — see MappingValue / IeColumnValue / IdFieldMapValue
    # for the kind-specific shapes.
    map_value: Dict[str, Any]
    status: str
    sort_order: Optional[int] = None
    updated_at: Optional[str] = None


class UnmappedColumnOut(BaseModel):
    column: str
    ignored_native: bool = False
    # ADR-023 A4.1 — 'ignored' | 'native' | 'computed' | 'liability' | 'candidate'.
    # Only 'candidate' is genuinely actionable; see scan_unmapped_columns.
    # id_field_map labels (WS-B) are always 'candidate' — no structural
    # native/computed/liability/ignored categories apply to label scanning.
    category: str = "candidate"
    # Only set for category='ignored' — the reader_mappings row id, so the UI
    # can call POST .../mappings/{mapping_id}/unignore. fs_column only.
    mapping_id: Optional[int] = None


class AggregateCheckOut(BaseModel):
    """One month where an Excel aggregate column disagrees with Huinsight's own sum
    of the leaf columns that aggregate declares (`validates`).

    ie_column only. Huinsight never uses these aggregates as calculation inputs
    (owner ruling 2026-08-01) — this is the cross-check that keeps that
    honest: a divergence means either a leaf column is unmapped (Huinsight is short)
    or the workbook's SUM range is broken / reaches a `_USD` sibling. Warn
    only; nothing here gates anything.
    """

    month: str
    column: str
    excel_value: float
    derived_value: float
    delta: float


class MappingListResponse(BaseModel):
    reader: str
    mapping_kind: str
    mappings: list[MappingOut]
    defaults_only: bool
    unmapped_columns: list[UnmappedColumnOut] = []
    # ie_column only; [] for every other kind and whenever everything reconciles.
    aggregate_checks: list[AggregateCheckOut] = []


class MappingCreateRequest(BaseModel):
    kind: str
    map_key: str
    # fs_column: {asset_id, asset_name, currency}. ie_column: {role, bucket,
    # currency}. id_field_map: {code}. vocab kinds: {etf}/{to}/{type}.
    value: Dict[str, Any]


class MappingPatchRequest(BaseModel):
    # fs_column: {asset_name?, asset_id?}. ie_column: {role?, bucket?,
    # currency?} — re-validated as a whole. id_field_map: {code?}.
    value: Optional[Dict[str, Any]] = None
    sort_order: Optional[int] = None


class ArchiveResponse(BaseModel):
    mapping: MappingOut
    asset_has_holdings: bool
    deactivate_hint: Optional[dict] = None


class DeleteResponse(BaseModel):
    deleted: int
    # fs_column: the asset_id that was mapped. id_field_map: not a single
    # asset_id (a label:code mapping is a template segment) — see `code`.
    asset_id: Optional[str] = None
    # id_field_map only: the code that was mapped.
    code: Optional[str] = None


class PreviewMappingItem(BaseModel):
    map_key: str
    value: MappingValue


class PreviewRequest(BaseModel):
    proposed: Optional[list[PreviewMappingItem]] = None


class IgnoreColumnRequest(BaseModel):
    map_key: str


class UnignoreResponse(BaseModel):
    unignored: int
    map_key: str


class PreviewColumnResult(BaseModel):
    map_key: str
    column_found: bool
    nonzero_rows: int
    latest_value: Optional[float] = None
    latest_date: Optional[str] = None


class PreviewResponse(BaseModel):
    reader: str
    mapping_kind: str
    file_path: Optional[str] = None
    results: list[PreviewColumnResult]
    unmapped_columns: list[UnmappedColumnOut]


class IdFieldMapPreviewItem(BaseModel):
    field: str
    label: str
    map_key: str
    mapped: bool
    code: Optional[str] = None


class IdFieldMapPreviewResponse(BaseModel):
    reader: str
    mapping_kind: str
    file_path: Optional[str] = None
    items: list[IdFieldMapPreviewItem]
    unmapped_columns: list[UnmappedColumnOut]


class VocabPreviewItem(BaseModel):
    """WS-C — one raw file value (ticker/action/操作类型) scanned against the
    merged vocabulary. mapped_value echoes the kind's map_value shape."""

    value: str
    mapped: bool
    mapped_value: Optional[Dict[str, Any]] = None


class VocabPreviewResponse(BaseModel):
    reader: str
    mapping_kind: str
    file_path: Optional[str] = None
    items: list[VocabPreviewItem]
    unmapped_columns: list[UnmappedColumnOut]
