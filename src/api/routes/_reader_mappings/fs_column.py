"""fs_column (资产负债 column -> asset_id) create and patch rules."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import HTTPException

from src.api.routes._reader_mappings import facade
from src.database.connector import DatabaseConnector


def _asset_id_conflict(db: DatabaseConnector, reader: str, asset_id: str) -> Optional[str]:
    """Return the conflicting source_system name if asset_id is already used by
    holdings/transactions rows from a DIFFERENT reader's source_system, else None.

    (asset_registry has no source_system column — canonical_id is its PK — so
    the actual cross-reader authority signal lives on holdings/transactions.)
    fs_column only (id_field_map has no single-asset_id create path to guard).
    """
    f = facade()
    own_source_system = f._READER_SOURCE_SYSTEM[reader]
    row = db.execute(
        """
        SELECT source_system FROM holdings
         WHERE asset_id = ? AND source_system IS NOT NULL AND source_system != ?
        UNION
        SELECT source_system FROM transactions
         WHERE asset_id = ? AND source_system IS NOT NULL AND source_system != ?
        LIMIT 1
        """,
        [asset_id, own_source_system, asset_id, own_source_system],
    ).fetchone()
    return row[0] if row else None


def _prepare_fs_column_create(
    writable: DatabaseConnector, reader: str, expected_kind: str, map_key: str, value: Dict[str, Any]
) -> str:
    f = facade()
    asset_id = str(value.get("asset_id", "")).strip()
    asset_name = value.get("asset_name")
    currency = value.get("currency")
    if not asset_id:
        raise HTTPException(status_code=422, detail="value.asset_id must not be empty")
    if asset_name is None or currency is None:
        raise HTTPException(
            status_code=422, detail="value.asset_name and value.currency are required for fs_column"
        )
    if currency != "CNY":
        raise HTTPException(
            status_code=422,
            detail=(
                "fs_column currency must be 'CNY' — the Financial Summary Excel stores "
                "owner-converted CNY values in every column (the asset_id _USD/_HKD suffix "
                "is traceability only, not the stored currency)."
            ),
        )
    merged = f.load_reader_mappings(writable, reader, expected_kind)
    if map_key in merged:
        raise HTTPException(
            status_code=422,
            detail=f"map_key '{map_key}' already has an active mapping for reader '{reader}'",
        )
    existing_asset_ids = {v[0] for v in merged.values()}
    if asset_id in existing_asset_ids:
        raise HTTPException(
            status_code=422,
            detail=f"asset_id '{asset_id}' is already used by another active mapping",
        )
    conflict_source = f._asset_id_conflict(writable, reader, asset_id)
    if conflict_source:
        raise HTTPException(
            status_code=409,
            detail=(
                f"asset_id '{asset_id}' already has holdings/transactions from a "
                f"different source_system ('{conflict_source}') — choose a different asset_id."
            ),
        )
    return json.dumps({"asset_id": asset_id, "asset_name": asset_name, "currency": currency}, ensure_ascii=False)


def _apply_fs_column_patch(
    writable: DatabaseConnector, reader: str, row: tuple, old_value: dict, new_value: dict, value: Dict[str, Any]
) -> dict:
    f = facade()
    if "asset_id" in value and value["asset_id"] is not None:
        new_asset_id = str(value["asset_id"]).strip()
        if not new_asset_id:
            raise HTTPException(status_code=422, detail="value.asset_id must not be empty")
        if new_asset_id != old_value["asset_id"]:
            holdings_count, _tx_count = f._asset_row_counts(writable, old_value["asset_id"])
            if holdings_count > 0:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"asset_id '{old_value['asset_id']}' has {holdings_count} holdings rows — "
                        "archive this mapping and create a new one instead of renaming asset_id."
                    ),
                )
            merged = f.load_reader_mappings(writable, reader, "fs_column")
            existing_asset_ids = {v[0] for k, v in merged.items() if k != row[3]}
            if new_asset_id in existing_asset_ids:
                raise HTTPException(
                    status_code=422,
                    detail=f"asset_id '{new_asset_id}' is already used by another active mapping",
                )
            conflict_source = f._asset_id_conflict(writable, reader, new_asset_id)
            if conflict_source:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"asset_id '{new_asset_id}' already has holdings/transactions from a "
                        f"different source_system ('{conflict_source}')."
                    ),
                )
            new_value["asset_id"] = new_asset_id

    if "asset_name" in value and value["asset_name"] is not None:
        new_value["asset_name"] = value["asset_name"]
    return new_value
