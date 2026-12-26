"""id_field_map (gold/insurance/rsu, WS-B) label scan, validation, create and patch rules."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional

from fastapi import HTTPException

from src.api.routes._reader_mappings import facade
from src.api.routes._reader_mappings.schemas import UnmappedColumnOut
from src.database.connector import DatabaseConnector


def _load_reader_cfg(reader: str):
    """Load & parse an id_field_map reader's YAML config (gold/insurance/rsu)."""
    f = facade()
    from src.config import resolve_repo_path  # noqa: PLC0415
    from src.sources.reader_config import load_reader_config  # noqa: PLC0415 — lazy, pydantic+yaml

    return load_reader_config(resolve_repo_path(f._READER_YAML_PATH[reader]))


def _id_template_fields(reader: str) -> "set[str]":
    """Union of id_template placeholder names across all of a reader's sheets
    (e.g. gold -> {"asset_name", "account"}; insurance -> {"product_name",
    "policy_name"}; rsu -> {"asset_name"}). Used to validate that a
    create/patch map_key's field component is a real id_template placeholder
    for this reader, not an arbitrary string.
    """
    f = facade()
    cfg = f._load_reader_cfg(reader)
    fields: "set[str]" = set()
    for sheet_cfg in cfg.parsing.sheets if cfg.parsing else []:
        if sheet_cfg.id_template:
            fields.update(re.findall(r"\{(\w+)\}", sheet_cfg.id_template))
    return fields


def _extract_field_labels(reader_cfg, file_path: str) -> "Dict[str, list]":
    """Best-effort: read a reader's currently uploaded file and extract, for
    each id_template placeholder field declared in its YAML, the raw label
    values (or melted column-header labels) currently present.

    Two source shapes are handled, matching how the field reaches the
    id_template in the config-driven engine:
      - rename-based (e.g. gold's asset_name/account, insurance's
        product_name, rsu's asset_name): the field is a `rename` TARGET —
        labels are that column's unique cell values.
      - melt-based (e.g. insurance premiums' policy_name): the field is the
        sheet's `melt.var_name` — labels are the sheet's OTHER column
        headers (the wide-format policy names), excluding the id_var/date
        column and blank/"Unnamed" pandas-default headers.

    Never raises — a sheet this can't read or resolve is silently skipped
    (best-effort scan, not a hard validation).
    """
    f = facade()
    import pandas as pd  # noqa: PLC0415 — lazy, pandas-heavy

    field_labels: "Dict[str, list]" = {}
    parsing = reader_cfg.parsing
    if not parsing:
        return field_labels

    for sheet_cfg in parsing.sheets:
        if not sheet_cfg.id_template:
            continue
        fields = set(re.findall(r"\{(\w+)\}", sheet_cfg.id_template))
        try:
            raw_df = pd.read_excel(
                file_path, sheet_name=sheet_cfg.name, header=sheet_cfg.header_row, engine="openpyxl"
            )
        except Exception as e:  # noqa: BLE001
            f.logger.debug("_extract_field_labels: could not read sheet %r: %s", sheet_cfg.name, e)
            continue

        if sheet_cfg.strip_column_names:
            raw_df.columns = [str(c).strip() for c in raw_df.columns]

        if sheet_cfg.melt and sheet_cfg.melt.var_name in fields:
            var_field = sheet_cfg.melt.var_name
            id_var = sheet_cfg.melt.id_var
            labels = [
                str(c).strip()
                for c in raw_df.columns
                if str(c).strip() and str(c).strip() != id_var and not str(c).startswith("Unnamed")
            ]
            field_labels.setdefault(var_field, []).extend(labels)

        if sheet_cfg.rename:
            for raw_col, mapped_col in sheet_cfg.rename.items():
                if mapped_col in fields and raw_col in raw_df.columns:
                    vals = raw_df[raw_col].dropna().astype(str).str.strip()
                    field_labels.setdefault(mapped_col, []).extend(v for v in vals if v)

    return field_labels


def _scan_id_field_map_unmapped(
    db: DatabaseConnector, reader: str, merged: Optional[Dict[str, Any]] = None
) -> list[UnmappedColumnOut]:
    """Best-effort unmapped-label scan against an id_field_map reader's
    current file. Reuses UnmappedColumnOut's shape (column='field:label',
    category always 'candidate') so the response stays uniform with
    fs_column's list — see scan_unmapped_id_field_map_labels for the
    underlying pandas-free classifier.
    """
    f = facade()
    try:
        file_path = f._resolve_reader_file(reader)
        if not file_path:
            return []
        reader_cfg = f._load_reader_cfg(reader)
        field_labels = f._extract_field_labels(reader_cfg, file_path)
        merged = merged if merged is not None else f.load_reader_mappings(db, reader, "id_field_map")
        scanned = f.scan_unmapped_id_field_map_labels(field_labels, merged)
        return [
            UnmappedColumnOut(column=item["map_key"], ignored_native=False, category="candidate", mapping_id=None)
            for item in scanned
            if not item["mapped"]
        ]
    except Exception as e:  # noqa: BLE001 — best-effort, never blocks the caller
        f.logger.debug("id_field_map unmapped-label scan failed for %s (non-blocking): %s", reader, e)
        return []


def _validate_id_field_map_key(reader: str, map_key: str) -> None:
    """map_key must be 'field:label' with field a real id_template placeholder
    for this reader (e.g. gold: asset_name/account)."""
    f = facade()
    field, sep, label = map_key.partition(":")
    if not sep or not field or not label:
        raise HTTPException(
            status_code=422,
            detail=f"map_key must be 'field:label' for reader '{reader}', got '{map_key}'",
        )
    valid_fields = f._id_template_fields(reader)
    if field not in valid_fields:
        raise HTTPException(
            status_code=422,
            detail=(
                f"field '{field}' is not a declared id_template field for reader '{reader}' "
                f"(valid: {sorted(valid_fields)})"
            ),
        )


def _validate_id_field_map_code(raw_code: Any) -> str:
    """code must be a non-empty ASCII-safe string with no whitespace — it
    becomes a literal segment of a template-built asset_id."""
    code = str(raw_code if raw_code is not None else "").strip()
    if not code:
        raise HTTPException(status_code=422, detail="value.code must not be empty")
    if not code.isascii() or any(ch.isspace() for ch in code):
        raise HTTPException(
            status_code=422,
            detail="value.code must be ASCII-safe with no whitespace (it becomes an asset_id path segment)",
        )
    return code


def _id_field_map_affected_count(db: DatabaseConnector, reader: str, code: str) -> "tuple[int, int]":
    """Conservative heuristic guard for archive/patch/delete on an
    id_field_map row: count holdings/transactions rows whose asset_id starts
    with one of the reader's declared asset_prefixes AND contains `code` as a
    substring.

    A label:code mapping is a SEGMENT of a template-built asset_id (e.g.
    "GOLD_{asset_name}_{account}"), not a full asset_id on its own — there is
    no single asset_id to look up the way fs_column's rename/archive/delete
    guards do. This LIKE-pattern heuristic may over-count if `code` happens
    to appear inside an unrelated segment of another asset_id under the same
    prefix (e.g. a coincidental substring match) — an accepted, documented
    trade-off (see docs/api-specs/reader-mappings.md), erring toward a false
    409 (forcing an owner to double-check) rather than silently allowing an
    archive/delete that breaks live holdings.
    """
    f = facade()
    if not code:
        return (0, 0)
    reader_cfg = f._load_reader_cfg(reader)
    prefixes = reader_cfg.identity.asset_prefixes or [""]
    holdings_count = 0
    tx_count = 0
    for prefix in prefixes:
        like_pattern = f"{prefix}%{code}%"
        holdings_count += db.execute(
            "SELECT COUNT(*) FROM holdings WHERE asset_id LIKE ?", [like_pattern]
        ).fetchone()[0]
        tx_count += db.execute(
            "SELECT COUNT(*) FROM transactions WHERE asset_id LIKE ?", [like_pattern]
        ).fetchone()[0]
    return holdings_count, tx_count


def _prepare_id_field_map_create(
    writable: DatabaseConnector, reader: str, expected_kind: str, map_key: str, value: Dict[str, Any]
) -> str:
    f = facade()
    f._validate_id_field_map_key(reader, map_key)
    code = f._validate_id_field_map_code(value.get("code"))
    merged = f.load_reader_mappings(writable, reader, expected_kind)
    if map_key in merged:
        raise HTTPException(
            status_code=422,
            detail=f"map_key '{map_key}' already has an active mapping for reader '{reader}'",
        )
    return json.dumps({"code": code}, ensure_ascii=False)


def _apply_id_field_map_patch(
    writable: DatabaseConnector, reader: str, row: tuple, old_value: dict, new_value: dict, value: Dict[str, Any]
) -> dict:
    f = facade()
    if "code" in value and value["code"] is not None:
        new_code = f._validate_id_field_map_code(value["code"])
        old_code = old_value.get("code", "")
        if new_code != old_code:
            holdings_count, tx_count = f._id_field_map_affected_count(writable, reader, old_code)
            if holdings_count > 0 or tx_count > 0:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Cannot change code: {holdings_count} holdings / {tx_count} transaction "
                        f"asset_ids for reader '{reader}' contain the current code '{old_code}' — "
                        "archive this mapping and create a new one instead."
                    ),
                )
            new_value["code"] = new_code
    return new_value
