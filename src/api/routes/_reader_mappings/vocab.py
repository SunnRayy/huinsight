"""WS-C vocabularies (schwab known_etf/symbol_norm/action_map, cn_fund type_map): scan and value rules."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import HTTPException

from src.api.routes._reader_mappings import facade
from src.api.routes._reader_mappings.schemas import UnmappedColumnOut
from src.database.connector import DatabaseConnector


def _validate_symbol_token(raw: Any, what: str) -> str:
    """A ticker/symbol token: non-empty, ASCII, no whitespace (it becomes part
    of a canonical asset_id, e.g. US_ETF_{ticker})."""
    token = str(raw if raw is not None else "").strip()
    if not token:
        raise HTTPException(status_code=422, detail=f"{what} must not be empty")
    if not token.isascii() or any(ch.isspace() for ch in token):
        raise HTTPException(
            status_code=422,
            detail=f"{what} must be ASCII-safe with no whitespace (it becomes part of a canonical asset_id)",
        )
    return token


def _validate_vocab_value(kind: str, value: Dict[str, Any]) -> str:
    """Validate a vocab kind's map_value payload; return the canonical JSON to
    store.

    - known_etf: value is FIXED at {"etf": true} — anything else 422s (there
      is no "etf: false" state; removing a ticker is archive, not a value).
    - symbol_norm: {"to": <non-empty ASCII no-whitespace symbol>}.
    - action_map / type_map: {"type": <member of ALLOWED_TRANSACTION_TYPES>} —
      the WS-C guardrail (highest blast radius per the plan): a typo'd type
      would silently corrupt cash-flow classification downstream, so it hard
      422s listing the allowed values.
    - 'transfer' (Attribution & Flows WS-3.1, V79) is a kind-scoped exception:
      it is a Schwab-only pseudo-type — resolved to transfer_out/transfer_in
      by quantity sign inside schwab_transactions_from_csv — so it is a valid
      action_map target but NOT a valid type_map target: no other reader hook
      resolves it, so a literal 'transfer' would persist on (e.g.) CN-fund
      rows and no downstream consumer understands it. The enum itself stays
      unchanged (it correctly describes action_map's domain); the restriction
      is applied here per kind.
    """
    f = facade()
    if kind == "known_etf":
        if value.get("etf") is not True or set(value.keys()) != {"etf"}:
            raise HTTPException(
                status_code=422,
                detail='known_etf value is fixed: {"etf": true} (archive the row to un-classify a ticker)',
            )
        return json.dumps({"etf": True})
    if kind == "symbol_norm":
        to = f._validate_symbol_token(value.get("to"), "value.to")
        return json.dumps({"to": to})
    # action_map / type_map
    tx_type = str(value.get("type", "") or "").strip()
    if tx_type == "transfer" and kind != "action_map":
        raise HTTPException(
            status_code=422,
            detail=(
                "value.type 'transfer' is a Schwab-only pseudo-type (resolved to "
                "transfer_out/transfer_in by quantity sign in the Schwab transactions "
                "hook) — it is only valid for action_map, not type_map; use "
                "'transfer_in' or 'transfer_out' directly"
            ),
        )
    if tx_type not in f.ALLOWED_TRANSACTION_TYPES:
        raise HTTPException(
            status_code=422,
            detail=(
                f"value.type '{tx_type}' is not an allowed transaction_type — "
                f"allowed: {sorted(f.ALLOWED_TRANSACTION_TYPES)}"
            ),
        )
    return json.dumps({"type": tx_type})


def _vocab_affected_count(
    db: DatabaseConnector, kind: str, map_key: str, row_value: dict
) -> "tuple[int, int]":
    """Conservative reference-count guard for archive/patch/delete on a WS-C
    vocab row (same design intent as _id_field_map_affected_count — err toward
    a false 409 rather than silently breaking live rows):

    - known_etf ticker T (the map_key): exact check on asset_id 'US_ETF_{T}' —
      archiving/deleting means future transactions classify T as US_STK_{T}
      (the unknown-ticker default), splitting identity from historical
      US_ETF_ rows.
    - symbol_norm K -> {"to": V}: exact checks on '{prefix}{V}' for every
      canonical Schwab prefix — the normalized target V is what appears in
      stored asset_ids. (Exact equality, not LIKE, so the underscore-wildcard
      caveat from the id_field_map heuristic doesn't apply here.)
    - action_map / type_map: (0, 0) — raw action/type labels are NOT persisted
      on transaction rows (only the mapped transaction_type is), so no
      reference check is possible; archiving is inherently safe (future rows
      fall back to 'other', the documented unknown-label behavior) and delete
      has nothing to guard. Documented in docs/api-specs/reader-mappings.md C3.
    """
    f = facade()
    if kind == "known_etf":
        target_ids = [f"US_ETF_{map_key}"] if map_key else []
    elif kind == "symbol_norm":
        to = str(row_value.get("to", "") or "")
        if not to:
            return (0, 0)
        target_ids = [f"{prefix}{to}" for prefix in f._SCHWAB_CANONICAL_PREFIXES]
    else:  # action_map / type_map — no asset_id derivation, nothing to check
        return (0, 0)

    holdings_count = 0
    tx_count = 0
    for asset_id in target_ids:
        h, t = f._asset_row_counts(db, asset_id)
        holdings_count += h
        tx_count += t
    return holdings_count, tx_count


def _read_schwab_txn_values(column: str) -> "Optional[list]":
    """Read the schwab reader's currently resolved LATEST transactions CSV
    and return the raw values of `column` ('Symbol' or 'Action'), or None if
    no transactions file is resolved. Best-effort: the sync path concatenates
    ALL matching transactions CSVs (select: all), but the scan only needs a
    representative sample of current vocabulary usage — the latest file
    (`_resolve_source_file`'s resolved_files['transactions'], the same
    resolution GET /settings/sources shows) is sufficient and cheap. Never
    raises past the caller's fail-safe wrapper."""
    f = facade()
    import pandas as pd  # noqa: PLC0415 — lazy

    settings = f.settings_manager.load_settings()
    _dir, _primary, _fb, resolved_files = f._resolve_source_file(settings, "schwab")
    txn_path = resolved_files.get("transactions")
    if not txn_path or not Path(txn_path).exists():
        return None
    df = pd.read_csv(txn_path)
    if column not in df.columns:
        return []
    return list(df[column].dropna())


def _read_cn_fund_type_values() -> "Optional[list]":
    """Read the cn_fund workbook's 基金交易记录 sheet and return the raw
    操作类型 values, or None if no file is resolved."""
    f = facade()
    import pandas as pd  # noqa: PLC0415 — lazy

    file_path = f._resolve_reader_file("cn_fund")
    if not file_path:
        return None
    df = pd.read_excel(file_path, sheet_name=f._CN_FUND_TXN_SHEET, engine="openpyxl")
    if f._CN_FUND_TYPE_COLUMN not in df.columns:
        return []
    return list(df[f._CN_FUND_TYPE_COLUMN].dropna())


def _vocab_file_values(reader: str, kind: str) -> "Optional[list]":
    """Raw file values a vocab kind maps over: schwab Symbol (known_etf,
    symbol_norm), schwab Action (action_map), cn_fund 操作类型 (type_map)."""
    f = facade()
    if reader == "schwab":
        column = "Action" if kind == "action_map" else "Symbol"
        return f._read_schwab_txn_values(column)
    if reader == "cn_fund":
        return f._read_cn_fund_type_values()
    return None


def _scan_vocab_unmapped(
    db: DatabaseConnector, reader: str, kind: str, merged: Optional[Dict[str, Any]] = None
) -> "list[UnmappedColumnOut]":
    """Best-effort unmapped-value scan for the GET-list amber strip. Candidates
    are surfaced ONLY for action_map/type_map (an unmapped action/label melts
    to 'other' — a genuine gap worth surfacing). known_etf/symbol_norm return
    [] here: an unmapped symbol is the NORMAL case (most tickers are stocks
    and need no normalization), and listing every ticker would recreate the
    cries-wolf problem A4.1 fixed for fs_column. The preview endpoint still
    shows the full mapped/unmapped scan for every vocab kind. Never raises.
    """
    f = facade()
    if kind not in ("action_map", "type_map"):
        return []
    try:
        values = f._vocab_file_values(reader, kind)
        if values is None:
            return []
        merged = merged if merged is not None else f.load_reader_mappings(db, reader, kind)
        scanned = f.scan_unmapped_vocab_values(values, merged, kind)
        return [
            UnmappedColumnOut(column=item["value"], ignored_native=False, category="candidate", mapping_id=None)
            for item in scanned
            if not item["mapped"]
        ]
    except Exception as e:  # noqa: BLE001 — best-effort, never blocks the caller
        f.logger.debug("vocab unmapped scan failed for %s/%s (non-blocking): %s", reader, kind, e)
        return []


def _prepare_vocab_create(
    writable: DatabaseConnector, reader: str, expected_kind: str, map_key: str, value: Dict[str, Any]
) -> "tuple[str, str]":
    """WS-C vocab create validation: kind-specific value schema (incl. the
    action_map/type_map ALLOWED_TRANSACTION_TYPES enum guardrail) + the
    standard active-duplicate check. Ticker/symbol map_keys must be
    asset_id-safe and are UPPERCASED (the schwab symbol normalizer uppercases
    before lookup — a lowercase key would silently never match); action/type
    raw labels are free text (Schwab actions have spaces, CN Fund labels are
    Chinese). Returns (normalized_map_key, map_value_json)."""
    f = facade()
    if expected_kind in ("known_etf", "symbol_norm"):
        map_key = f._validate_symbol_token(map_key, "map_key").upper()
    map_value_json = f._validate_vocab_value(expected_kind, value)
    merged = f.load_reader_mappings(writable, reader, expected_kind)
    if map_key in merged:
        raise HTTPException(
            status_code=422,
            detail=f"map_key '{map_key}' already has an active mapping for reader '{reader}'",
        )
    return map_key, map_value_json


def _apply_vocab_patch(
    writable: DatabaseConnector, row_kind: str, row: tuple, old_value: dict, new_value: dict, value: Dict[str, Any]
) -> dict:
    """WS-C vocab patch:
    - known_etf: value is fixed {"etf": true} — any value payload other than
      exactly that 422s (there is nothing to edit; archive to remove).
    - symbol_norm: changing `to` when the OLD normalized target already has
      holdings/transactions rows -> 409 (mirrors the C2 code-rename guard) —
      archive + create instead.
    - action_map/type_map: `type` freely editable, validated against
      ALLOWED_TRANSACTION_TYPES (no reference guard possible — raw labels
      aren't persisted; see _vocab_affected_count).
    """
    f = facade()
    if not value:
        return new_value
    if row_kind == "known_etf":
        # Only a no-op {"etf": true} payload is accepted (idempotent patch);
        # anything else has no meaning for this kind.
        f._validate_vocab_value("known_etf", value)
        return new_value
    if row_kind == "symbol_norm":
        if "to" in value and value["to"] is not None:
            new_to = f._validate_symbol_token(value["to"], "value.to").upper()
            old_to = str(old_value.get("to", "") or "")
            if new_to != old_to:
                holdings_count, tx_count = f._vocab_affected_count(writable, "symbol_norm", row[3], old_value)
                if holdings_count > 0 or tx_count > 0:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Cannot change normalization target: {holdings_count} holdings / "
                            f"{tx_count} transaction rows reference asset_ids built from '{old_to}' — "
                            "archive this mapping and create a new one instead."
                        ),
                    )
                new_value["to"] = new_to
        return new_value
    # action_map / type_map
    if "type" in value and value["type"] is not None:
        validated_json = f._validate_vocab_value(row_kind, {"type": value["type"]})
        new_value["type"] = json.loads(validated_json)["type"]
    return new_value
