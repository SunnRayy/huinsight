"""Read-only preview endpoint: a dry run of one mapping kind against the uploaded file."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from src.api.dependencies import get_db
from src.api.routes._reader_mappings import facade
from src.api.routes._reader_mappings.schemas import (
    IdFieldMapPreviewItem,
    IdFieldMapPreviewResponse,
    PreviewColumnResult,
    PreviewRequest,
    PreviewResponse,
    UnmappedColumnOut,
    VocabPreviewItem,
    VocabPreviewResponse,
)
from src.database.connector import DatabaseConnector

router = APIRouter()


def _preview_fs_column(reader: str, expected_kind: str, body: Optional[PreviewRequest], db: DatabaseConnector):
    """Dry-run: resolve the reader's currently uploaded file, run the same
    read (header=3) + melt hook the sync path uses, and report per-mapping
    match stats plus unmapped columns. Never writes; read-only DB connection."""
    f = facade()
    merged = f.load_reader_mappings(db, reader, expected_kind)
    if body and body.proposed:
        for item in body.proposed:
            merged[item.map_key] = (item.value.asset_id, item.value.asset_name, item.value.currency)

    file_path = f._resolve_reader_file(reader)
    if not file_path:
        return PreviewResponse(
            reader=reader, mapping_kind=expected_kind, file_path=None, results=[], unmapped_columns=[]
        )

    sheet_df = f._read_fs_sheet(file_path)
    from src.sources.reader_hooks import melt_financial_summary_holdings  # lazy — pandas-heavy module

    holdings_df = melt_financial_summary_holdings(sheet_df, {"fs_asset_mappings": merged})

    results: list[PreviewColumnResult] = []
    for map_key, (asset_id, _asset_name, _currency) in merged.items():
        column_found = map_key in sheet_df.columns
        sub = holdings_df[holdings_df["asset_id"] == asset_id] if not holdings_df.empty else holdings_df
        nonzero_rows = len(sub)
        latest_value: Optional[float] = None
        latest_date: Optional[str] = None
        if nonzero_rows:
            # melt_financial_summary_holdings already filters out NaN/zero
            # market_value rows, so latest_row["market_value"] is guaranteed
            # non-null here.
            sub_sorted = sub.sort_values("snapshot_date")
            latest_row = sub_sorted.iloc[-1]
            latest_value = float(latest_row["market_value"])
            sd = latest_row["snapshot_date"]
            latest_date = sd.strftime("%Y-%m-%d") if hasattr(sd, "strftime") else str(sd)
        results.append(
            PreviewColumnResult(
                map_key=map_key,
                column_found=column_found,
                nonzero_rows=nonzero_rows,
                latest_value=latest_value,
                latest_date=latest_date,
            )
        )

    ignored_keys = f.get_ignored_map_keys(db, reader, expected_kind)
    scanned = f.scan_unmapped_columns(list(sheet_df.columns), merged, ignored_keys=ignored_keys)
    unmapped_columns = [UnmappedColumnOut(**c) for c in scanned]

    return PreviewResponse(
        reader=reader,
        mapping_kind=expected_kind,
        file_path=file_path,
        results=results,
        unmapped_columns=unmapped_columns,
    )


def _preview_ie_column(reader: str, expected_kind: str, db: DatabaseConnector):
    """Dry-run for the 月度收支 column semantics (plan 2026-08-01 WS-A).

    Reads the reader's currently uploaded workbook's 月度收支 sheet the same way
    the sync path does (header=3) and reports, per mapped column, whether the
    column is present and how many months carry a non-zero value plus the
    latest one — the same PreviewColumnResult shape fs_column uses, so the UI
    needs no second response model. Read-only; no `proposed` overlay (mirrors
    the WS-B/WS-C preview scope).

    A column mapped `currency='USD'` still reports its own stats here (that is
    what the sheet contains); those values contribute to no total anywhere —
    see src.services.investment_contributions.
    """
    f = facade()
    merged = f.load_reader_mappings(db, reader, expected_kind)
    file_path = f._resolve_reader_file(reader)
    if not file_path:
        return PreviewResponse(
            reader=reader, mapping_kind=expected_kind, file_path=None, results=[], unmapped_columns=[]
        )

    sheet_df = f._read_fs_sheet(file_path, f._IE_SHEET_NAME)
    import pandas as pd  # noqa: PLC0415 — lazy, pandas-heavy

    columns_by_stripped = {str(c).strip(): c for c in sheet_df.columns}
    date_column = columns_by_stripped.get("日期")

    results: list[PreviewColumnResult] = []
    for map_key in merged:
        column = columns_by_stripped.get(str(map_key).strip())
        if column is None:
            results.append(
                PreviewColumnResult(map_key=map_key, column_found=False, nonzero_rows=0)
            )
            continue
        values = pd.to_numeric(sheet_df[column], errors="coerce").fillna(0.0)
        nonzero_mask = values != 0.0
        nonzero_rows = int(nonzero_mask.sum())
        latest_value: Optional[float] = None
        latest_date: Optional[str] = None
        if nonzero_rows:
            idx = values[nonzero_mask].index[-1]
            latest_value = float(values.loc[idx])
            if date_column is not None:
                raw_date = sheet_df.loc[idx, date_column]
                latest_date = (
                    raw_date.strftime("%Y-%m-%d") if hasattr(raw_date, "strftime") else str(raw_date)
                )
        results.append(
            PreviewColumnResult(
                map_key=map_key,
                column_found=True,
                nonzero_rows=nonzero_rows,
                latest_value=latest_value,
                latest_date=latest_date,
            )
        )

    ignored_keys = f._strip_keys(f.get_ignored_map_keys(db, reader, expected_kind))
    scanned = f.scan_unmapped_columns(
        list(sheet_df.columns), f._strip_keys(merged), ignored_keys=ignored_keys
    )
    unmapped_columns = [UnmappedColumnOut(**c) for c in scanned]

    return PreviewResponse(
        reader=reader,
        mapping_kind=expected_kind,
        file_path=file_path,
        results=results,
        unmapped_columns=unmapped_columns,
    )


def _preview_id_field_map(reader: str, expected_kind: str, db: DatabaseConnector):
    """Dry-run for gold/insurance/rsu (WS-B): scan the reader's currently
    uploaded file for id-source label values and report mapped-vs-unmapped
    against the merged (defaults + DB overrides) id_field_map. Read-only, no
    proposed-override merge (unlike fs_column's preview) — WS-B scope."""
    f = facade()
    merged = f.load_reader_mappings(db, reader, expected_kind)
    file_path = f._resolve_reader_file(reader)
    if not file_path:
        return IdFieldMapPreviewResponse(
            reader=reader, mapping_kind=expected_kind, file_path=None, items=[], unmapped_columns=[]
        )

    reader_cfg = f._load_reader_cfg(reader)
    field_labels = f._extract_field_labels(reader_cfg, file_path)
    scanned = f.scan_unmapped_id_field_map_labels(field_labels, merged)
    items = [IdFieldMapPreviewItem(**item) for item in scanned]
    unmapped_columns = [
        UnmappedColumnOut(column=item.map_key, ignored_native=False, category="candidate", mapping_id=None)
        for item in items
        if not item.mapped
    ]
    return IdFieldMapPreviewResponse(
        reader=reader, mapping_kind=expected_kind, file_path=file_path, items=items, unmapped_columns=unmapped_columns
    )


def _preview_vocab(reader: str, expected_kind: str, db: DatabaseConnector):
    """Dry-run for the WS-C vocab kinds: scan the reader's currently resolved
    file (schwab transactions CSV Symbol/Action columns; cn_fund 基金交易记录
    操作类型 column) and report mapped-vs-unmapped against the merged
    (defaults + DB overrides) vocabulary. Read-only, no proposed-overlay
    support (mirrors the WS-B preview scope). unmapped_columns candidates are
    surfaced only for action_map/type_map — see _scan_vocab_unmapped."""
    f = facade()
    merged = f.load_reader_mappings(db, reader, expected_kind)
    values = f._vocab_file_values(reader, expected_kind)
    if values is None:
        return VocabPreviewResponse(
            reader=reader, mapping_kind=expected_kind, file_path=None, items=[], unmapped_columns=[]
        )

    # Report the actually-resolved file path for the modal subtitle.
    if reader == "schwab":
        settings = f.settings_manager.load_settings()
        _dir, _primary, _fb, resolved_files = f._resolve_source_file(settings, "schwab")
        file_path = resolved_files.get("transactions")
    else:
        file_path = f._resolve_reader_file(reader)

    scanned = f.scan_unmapped_vocab_values(values, merged, expected_kind)
    items = [VocabPreviewItem(**item) for item in scanned]
    if expected_kind in ("action_map", "type_map"):
        unmapped_columns = [
            UnmappedColumnOut(column=item.value, ignored_native=False, category="candidate", mapping_id=None)
            for item in items
            if not item.mapped
        ]
    else:
        # known_etf/symbol_norm: an unmapped symbol is the NORMAL case (most
        # tickers are stocks needing no entry) — no candidates surfaced, only
        # the full mapped/unmapped item list above.
        unmapped_columns = []
    return VocabPreviewResponse(
        reader=reader, mapping_kind=expected_kind, file_path=file_path, items=items, unmapped_columns=unmapped_columns
    )


@router.post("/{reader}/mappings/preview")
async def preview_mappings(
    reader: str,
    kind: Optional[str] = Query(default=None),
    body: Optional[PreviewRequest] = Body(default=None),
    db: DatabaseConnector = Depends(get_db),
):
    """Dry-run preview — response shape depends on mapping_kind:
    PreviewResponse for fs_column and ie_column, IdFieldMapPreviewResponse for
    id_field_map, VocabPreviewResponse for the WS-C vocab kinds (no single
    response_model is declared on the route for this reason). Multi-kind
    readers require kind= unless they declare a default (financial_summary ->
    fs_column)."""
    f = facade()
    expected_kind = f._resolve_kind(reader, kind)
    try:
        if expected_kind == "fs_column":
            return f._preview_fs_column(reader, expected_kind, body, db)
        if expected_kind == "ie_column":
            return f._preview_ie_column(reader, expected_kind, db)
        if expected_kind == "id_field_map":
            return f._preview_id_field_map(reader, expected_kind, db)
        return f._preview_vocab(reader, expected_kind, db)
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("preview_mappings failed")
        return f.api_error_response(e, context="reader_mappings_preview")
