"""Unified V236 proposal queue read operations & live re-diffing."""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from src.mcp._proposal_entities import EvaluatedProposalItem
from src.mcp._proposal_fields import read_submitted_keys
from src.mcp.proposals import BATCH_STATUSES, validate_and_diff_items
from src.services.memo_import import MemoImportNotFoundError, MemoImportValidationError
from src.services.memo_import._common import (
    SURROGATE_KEY_ENTITIES,
    compute_batch_counts,
    compute_field_diffs,
    compute_review_token,
    decode_run_meta_storage,
    live_item_warnings,
    parse_target_id,
)
from src.services.memo_import.draft_merge import (
    UNRECORDED_FIELDS,
    effective_selected,
    flag_unrecorded,
    merged_payload,
)
from src.services.watchers._common import iso_utc

_LIST_FILTERS = BATCH_STATUSES | frozenset({"all"})


def _has_col(db: Any, table: str, col: str) -> bool:
    try:
        return any(str(r[1]) == col for r in db.execute(f"PRAGMA table_info('{table}')").fetchall())
    except Exception:
        return False


def _json_load(raw: Any, default: Any = None) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def load_known_asset_ids(db: Any) -> Set[str]:
    known: Set[str] = set()
    for sql in (
        "SELECT canonical_id FROM asset_registry WHERE canonical_id IS NOT NULL",
        "SELECT DISTINCT asset_id FROM holdings WHERE is_shadow = FALSE AND asset_id IS NOT NULL",
    ):
        try:
            for row in db.execute(sql).fetchall():
                if row and row[0]:
                    known.add(str(row[0]).strip())
        except Exception:
            continue
    return known


def load_candidate_assets(db: Any, *, limit: int = 200) -> List[Dict[str, Any]]:
    """Held-first candidate assets ({asset_id, asset_name, asset_class, asset_class_cn, is_held})."""
    try:
        rows = db.execute(
            """
            WITH latest_per_asset AS (
                SELECT asset_id, MAX(snapshot_date) AS max_date
                FROM holdings WHERE is_shadow = FALSE GROUP BY asset_id
            ),
            held AS (
                SELECT h.asset_id, SUM(COALESCE(h.market_value, 0)) AS total_mv, MAX(h.asset_name) AS holding_name
                FROM holdings h
                JOIN latest_per_asset l ON h.asset_id = l.asset_id AND h.snapshot_date = l.max_date
                WHERE h.is_shadow = FALSE
                GROUP BY h.asset_id
                HAVING SUM(COALESCE(h.quantity, 0)) > 1e-6
            ),
            combined AS (
                SELECT COALESCE(r.canonical_id, held.asset_id) AS asset_id,
                       COALESCE(NULLIF(TRIM(r.display_name), ''), NULLIF(TRIM(held.holding_name), ''),
                                COALESCE(r.canonical_id, held.asset_id)) AS asset_name,
                       r.asset_class AS asset_class, tc.name_cn AS asset_class_cn,
                       CASE WHEN held.asset_id IS NOT NULL THEN TRUE ELSE FALSE END AS is_held,
                       COALESCE(held.total_mv, 0) AS sort_mv
                FROM asset_registry r
                FULL OUTER JOIN held ON r.canonical_id = held.asset_id
                LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
                WHERE COALESCE(r.canonical_id, held.asset_id) IS NOT NULL
            )
            SELECT asset_id, asset_name, asset_class, asset_class_cn, is_held
            FROM combined ORDER BY is_held DESC, sort_mv DESC, asset_id ASC
            """
        ).fetchall()
    except Exception:
        return []

    held_list: List[Dict[str, Any]] = []
    unheld_list: List[Dict[str, Any]] = []
    for r in rows:
        if not r or not r[0]:
            continue
        aid = str(r[0]).strip()
        entry = {
            "asset_id": aid,
            "asset_name": str(r[1]).strip() if r[1] else aid,
            "asset_class": str(r[2]) if r[2] is not None else None,
            "asset_class_cn": str(r[3]) if r[3] is not None else None,
            "is_held": bool(r[4]),
        }
        (held_list if entry["is_held"] else unheld_list).append(entry)
    return held_list + unheld_list[: max(0, int(limit) - len(held_list))]


def _load_batch_row(db: Any, batch_id: int) -> Optional[Dict[str, Any]]:
    has_v237 = _has_col(db, "strategy_proposal_batches", "run_meta_json")
    v237_cols = ", run_meta_json, source_memo_ids_json, undone_at" if has_v237 else ""
    row = db.execute(
        f"SELECT id, batch_key, source_type, source_label, source_memo_id, summary, status, "
        f"item_count, created_at, updated_at, reviewed_at, applied_at, discard_reason{v237_cols} "
        "FROM strategy_proposal_batches WHERE id = ?",
        [batch_id],
    ).fetchone()
    if row is None:
        return None
    v237 = row[13:] if has_v237 else (None, None, None)
    clean_run_meta, persisted_warnings, persisted_item_warnings = decode_run_meta_storage(v237[0])
    return {
        "batch_id": int(row[0]),
        "batch_key": str(row[1]),
        "source_type": str(row[2]),
        "source_label": str(row[3]),
        "source_memo_id": int(row[4]) if row[4] is not None else None,
        "summary": row[5],
        "status": str(row[6]),
        "item_count": int(row[7] or 0),
        "created_at": iso_utc(row[8]),
        "updated_at": iso_utc(row[9]),
        "reviewed_at": iso_utc(row[10]),
        "applied_at": iso_utc(row[11]),
        "discard_reason": row[12],
        "run_meta": clean_run_meta,
        "persisted_warnings": persisted_warnings,
        "persisted_item_warnings": persisted_item_warnings,
        "source_memo_ids": [int(x) for x in (_json_load(v237[1], []) or [])],
        "undone_at": iso_utc(v237[2]),
    }


def load_raw_batch_items(db: Any, batch_id: int) -> List[Dict[str, Any]]:
    has_v237 = _has_col(db, "strategy_proposal_items", "source_file")
    v237_cols = ", source_file, undone_at" if has_v237 else ""
    rows = db.execute(
        f"SELECT id, item_index, entity_type, target_key, diff_action, existing_snapshot_json, "
        f"payload_json, validation_errors_json, source_excerpt, selected, status, "
        f"applied_entity_ref_json, error_code, applied_at{v237_cols} "
        "FROM strategy_proposal_items WHERE batch_id = ? ORDER BY item_index ASC, id ASC",
        [batch_id],
    ).fetchall()
    submitted = read_submitted_keys(db, batch_id)
    items: List[Dict[str, Any]] = []
    for r in rows:
        v237 = r[14:] if has_v237 else (None, None)
        items.append({
            "id": int(r[0]),
            "item_index": int(r[1]),
            "entity_type": str(r[2]),
            "target_key": r[3],
            "diff_action": str(r[4]),
            "existing_snapshot": _json_load(r[5], None),
            "payload": _json_load(r[6], {}),
            "submitted_keys": submitted.get(int(r[0])),
            "validation_errors": _json_load(r[7], []) or [],
            "source_excerpt": r[8],
            "selected": bool(r[9]),
            "status": str(r[10]),
            "applied_entity_ref": _json_load(r[11], None),
            "error_code": r[12],
            "applied_at": iso_utc(r[13]),
            "source_file": v237[0],
            "undone_at": iso_utc(v237[1]),
        })
    return items


def rediff_stored_pending_items(
    db: Any,
    stored_items: Sequence[Dict[str, Any]],
    *,
    today: Optional[date] = None,
    override_target_ids: Optional[Mapping[int, Optional[int]]] = None,
) -> List[Tuple[Dict[str, Any], EvaluatedProposalItem]]:
    """Merge stored pending items with the live rows of now, then validate and diff them (``draft_merge``)."""
    pending = [it for it in stored_items if it["status"] == "pending_review"]
    if not pending:
        return []
    raw_inputs: List[Dict[str, Any]] = []
    for it in pending:
        entry: Dict[str, Any] = {"entity_type": it["entity_type"], "source_excerpt": it["source_excerpt"]}
        if it["entity_type"] in SURROGATE_KEY_ENTITIES:
            if override_target_ids is not None and it["id"] in override_target_ids:
                tid = override_target_ids[it["id"]]
            else:
                tid = parse_target_id(it["target_key"])
            if tid is not None:
                entry["target_id"] = tid
        entry["payload"] = merged_payload(db, it, entry.get("target_id"))
        raw_inputs.append(entry)
    evaluated = validate_and_diff_items(db, raw_inputs, today=today, strict_validation=False)
    pairs = list(zip(pending, evaluated))
    for orig, ev in pairs:
        flag_unrecorded(orig, ev)
        if "downgrades_emergency_fund_to_unset" in ev.warnings:
            stored_snap = orig.get("existing_snapshot")
            stored_mode = stored_snap.get("mode") if isinstance(stored_snap, Mapping) else None
            if stored_mode in (None, "unset"):
                orig["selected"] = False
    return pairs


def _format_detail_items(
    db: Any,
    batch_status: str,
    stored_items: List[Dict[str, Any]],
    *,
    today: Optional[date] = None,
    extra_item_warnings: Optional[Mapping[int, List[str]]] = None,
) -> List[Dict[str, Any]]:
    known_assets = load_known_asset_ids(db)
    rediff_by_id: Dict[int, EvaluatedProposalItem] = {}
    if batch_status == "pending_review":
        for orig, ev in rediff_stored_pending_items(db, stored_items, today=today):
            rediff_by_id[orig["id"]] = ev

    out: List[Dict[str, Any]] = []
    for it in stored_items:
        ev = rediff_by_id.get(it["id"])
        if ev is not None:
            target_key = ev.target_key
            diff_action = ev.diff_action
            existing_snap = ev.existing_snapshot
            payload = ev.normalized_payload
            val_errors = list(ev.validation_errors)
            selected = effective_selected(it, ev)
        else:
            target_key = it["target_key"]
            diff_action = it["diff_action"]
            existing_snap = it["existing_snapshot"]
            payload = it["payload"]
            val_errors = list(it["validation_errors"])
            selected = bool(it["selected"])

        warns = live_item_warnings(it["entity_type"], existing_snap, payload, known_assets=known_assets)
        if it.get("fields_unrecorded"):
            warns.append(UNRECORDED_FIELDS)
        for extra_w in (extra_item_warnings or {}).get(it["item_index"], []):
            if extra_w not in warns:
                warns.append(extra_w)

        out.append({
            "id": it["id"],
            "item_index": it["item_index"],
            "entity_type": it["entity_type"],
            "target_key": target_key,
            "diff_action": diff_action,
            "existing_snapshot": existing_snap,
            "field_diffs": compute_field_diffs(existing_snap, payload, diff_action=diff_action),
            "payload": payload,
            "validation_errors": val_errors,
            "warnings": warns,
            "source_excerpt": it["source_excerpt"],
            "source_file": it["source_file"],
            "selected": selected,
            "status": it["status"],
            "applied_entity_ref": it["applied_entity_ref"],
            "error_code": it["error_code"],
            "applied_at": it["applied_at"],
            "undone_at": it["undone_at"],
        })
    return out


def _can_undo(batch_status: str, items: Sequence[Mapping[str, Any]]) -> bool:
    return batch_status in ("applied", "partially_applied") and any(i.get("status") == "applied" for i in items)


def list_batches(db: Any, *, status: str = "pending_review", limit: int = 50) -> Dict[str, Any]:
    clean_status = (status or "pending_review").strip()
    if clean_status not in _LIST_FILTERS:
        raise MemoImportValidationError("ERR_PROPOSAL_STATUS_INVALID", "Invalid batch status filter")
    limit = max(1, min(int(limit), 100))

    pending_count = int(
        db.execute("SELECT COUNT(*) FROM strategy_proposal_batches WHERE status = 'pending_review'").fetchone()[0]
    )
    if clean_status == "all":
        ids = [
            int(r[0])
            for r in db.execute(
                "SELECT id FROM strategy_proposal_batches ORDER BY created_at DESC, id DESC LIMIT ?", [limit]
            ).fetchall()
        ]
    elif clean_status == "applied":
        ids = [
            int(r[0])
            for r in db.execute(
                "SELECT id FROM strategy_proposal_batches WHERE status IN ('applied', 'partially_applied') "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                [limit],
            ).fetchall()
        ]
    else:
        ids = [
            int(r[0])
            for r in db.execute(
                "SELECT id FROM strategy_proposal_batches WHERE status = ? ORDER BY created_at DESC, id DESC LIMIT ?",
                [clean_status, limit],
            ).fetchall()
        ]

    summaries: List[Dict[str, Any]] = []
    for bid in ids:
        row = _load_batch_row(db, bid)
        if row is None:
            continue
        stored_items = load_raw_batch_items(db, bid)
        summaries.append({
            "batch_id": row["batch_id"],
            "batch_key": row["batch_key"],
            "source_type": row["source_type"],
            "source_label": row["source_label"],
            "source_memo_id": row["source_memo_id"],
            "source_memo_ids": row["source_memo_ids"],
            "summary": row["summary"],
            "status": row["status"],
            "counts": compute_batch_counts(stored_items),
            "run_meta": row["run_meta"],
            "can_undo": _can_undo(row["status"], stored_items),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "reviewed_at": row["reviewed_at"],
            "applied_at": row["applied_at"],
            "undone_at": row["undone_at"],
            "discard_reason": row["discard_reason"],
        })
    return {"pending_count": pending_count, "batches": summaries}


def get_batch_detail(
    db: Any,
    batch_id: int,
    *,
    today: Optional[date] = None,
    extra_warnings: Optional[Sequence[str]] = None,
    extra_item_warnings: Optional[Mapping[int, List[str]]] = None,
) -> Dict[str, Any]:
    row = _load_batch_row(db, batch_id)
    if row is None:
        raise MemoImportNotFoundError("ERR_BATCH_NOT_FOUND", f"Proposal batch {batch_id} not found")
    stored_items = load_raw_batch_items(db, batch_id)
    merged_item_warns: Dict[int, List[str]] = {
        idx: list(ws) for idx, ws in (row.get("persisted_item_warnings") or {}).items()
    }
    for idx, ws in (extra_item_warnings or {}).items():
        bucket = merged_item_warns.setdefault(idx, [])
        for w in ws:
            if w not in bucket:
                bucket.append(w)
    items = _format_detail_items(
        db, row["status"], stored_items, today=today, extra_item_warnings=merged_item_warns
    )
    merged_batch_warns = list(dict.fromkeys([*(row.get("persisted_warnings") or []), *(extra_warnings or [])]))
    return {
        "batch_id": row["batch_id"],
        "batch_key": row["batch_key"],
        "source_type": row["source_type"],
        "source_label": row["source_label"],
        "source_memo_id": row["source_memo_id"],
        "source_memo_ids": row["source_memo_ids"],
        "summary": row["summary"],
        "status": row["status"],
        "counts": compute_batch_counts(items),
        "run_meta": row["run_meta"],
        "can_undo": _can_undo(row["status"], items),
        "review_token": compute_review_token(items),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "reviewed_at": row["reviewed_at"],
        "applied_at": row["applied_at"],
        "undone_at": row["undone_at"],
        "discard_reason": row["discard_reason"],
        "items": items,
        "warnings": merged_batch_warns,
        "candidate_assets": load_candidate_assets(db),
    }
