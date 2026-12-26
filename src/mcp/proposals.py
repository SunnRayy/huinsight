"""V236 draft-only strategy proposal staging service (shared by Phase 3A MCP & Phase 3B Memo Import).

Writes STRICTLY to ``strategy_proposal_batches`` and ``strategy_proposal_items``.
ZERO writes to any live portfolio or strategy table.
"""
from __future__ import annotations

import json
import uuid
from datetime import date
from typing import Any, Dict, List, Optional, Sequence

from src.mcp._proposal_entities import EvaluatedProposalItem, evaluate_entity_item
from src.mcp._proposal_fields import record_staged_items
from src.mcp._proposal_overlay import apply_live_row_overlay
from src.mcp._serialize import safe_json_dumps
from src.services import ratio_store
from src.services.light_ledger.clock import app_today
from src.services.ratio_engine import MAX_GROUPS
from src.services.watchers._common import iso_utc, transaction, utc_now

SOURCE_TYPES = frozenset({"mcp_agent", "memo_markdown", "json_import"})
BATCH_STATUSES = frozenset({"pending_review", "partially_applied", "applied", "discarded", "undone"})
#: Applied batches are never pruned: deleting one would take away its undo.
PRUNABLE_BATCH_STATUSES = ("discarded", "undone")
LIST_STATUS_FILTERS = BATCH_STATUSES | frozenset({"all"})

MAX_PROPOSAL_ITEMS_PER_BATCH = 50
MAX_PROPOSAL_PAYLOAD_BYTES = 262_144
MAX_PENDING_PROPOSAL_BATCHES = 50
MAX_TERMINAL_PROPOSAL_BATCHES = 200


class ProposalError(ValueError):
    """Base error raised before staging writes (safe for write_in_thread refused=)."""

    def __init__(self, code: str, message: Optional[str] = None, details: Optional[List[Dict[str, Any]]] = None) -> None:
        super().__init__(message or code)
        self.code = code
        self.details = details or []


class ProposalValidationError(ProposalError):
    """Schema or envelope validation failure (no rows written)."""


class ProposalLimitError(ProposalError):
    """Rule 25 capacity cap reached (no rows written)."""


def _check_envelope(
    *,
    source_type: Any,
    source_label: Any,
    summary: Any,
    source_memo_id: Any,
    items: Any,
) -> tuple[str, str, Optional[str], Optional[int], List[Any]]:
    if not isinstance(source_type, str) or source_type not in SOURCE_TYPES:
        raise ProposalValidationError("proposal_source_type_invalid", "Invalid proposal source_type")
    if not isinstance(source_label, str) or not (1 <= len(source_label.strip()) <= 120):
        raise ProposalValidationError("proposal_source_label_invalid", "source_label must be 1..120 characters")
    clean_label = source_label.strip()

    clean_summary: Optional[str] = None
    if summary is not None:
        if not isinstance(summary, str) or len(summary.strip()) > 500:
            raise ProposalValidationError("proposal_summary_invalid", "summary must be <= 500 characters")
        clean_summary = summary.strip() or None

    clean_memo_id: Optional[int] = None
    if source_memo_id is not None:
        if isinstance(source_memo_id, bool) or not isinstance(source_memo_id, int) or source_memo_id <= 0:
            raise ProposalValidationError("proposal_source_memo_id_invalid", "source_memo_id must be a positive integer")
        clean_memo_id = source_memo_id

    if not isinstance(items, (list, tuple)) or len(items) == 0:
        raise ProposalValidationError("proposal_items_empty", "items must contain 1..50 entries")
    if len(items) > MAX_PROPOSAL_ITEMS_PER_BATCH:
        raise ProposalLimitError(
            "proposal_batch_too_large",
            f"items exceeds maximum of {MAX_PROPOSAL_ITEMS_PER_BATCH} per batch",
        )

    encoded = safe_json_dumps({
        "source_type": source_type, "source_label": clean_label, "summary": clean_summary,
        "source_memo_id": clean_memo_id, "items": list(items),
    }).encode("utf-8")
    if len(encoded) > MAX_PROPOSAL_PAYLOAD_BYTES:
        raise ProposalLimitError("proposal_payload_too_large", "Proposal batch exceeds 256 KiB payload limit")

    return source_type, clean_label, clean_summary, clean_memo_id, list(items)


def _apply_intra_batch_rules(db: Any, evaluated: List[EvaluatedProposalItem]) -> None:
    """Resolve intra-batch duplicates/conflicts uniformly and check ratio_group MAX_GROUPS cap."""
    groups: Dict[tuple[str, str], List[EvaluatedProposalItem]] = {}
    for item in evaluated:
        if item.schema_valid and item.target_key is not None:
            groups.setdefault((item.entity_type, item.target_key), []).append(item)

    for bucket in groups.values():
        if len(bucket) <= 1:
            continue
        distinct = {json.dumps(it.normalized_payload, sort_keys=True, ensure_ascii=False) for it in bucket}
        if len(distinct) == 1:
            for dup in bucket[1:]:
                dup.diff_action = "duplicate_skip"
                dup.selected = False
        else:
            for item in bucket:
                item.diff_action = "conflict"
                item.selected = False
                if "duplicate_in_batch" not in item.validation_errors:
                    item.validation_errors.append("duplicate_in_batch")

    existing_group_count = len(ratio_store.load_groups(db))
    new_groups_planned = 0
    for item in evaluated:
        if item.entity_type == "ratio_group" and item.schema_valid and item.diff_action == "create":
            if existing_group_count + new_groups_planned >= MAX_GROUPS:
                item.diff_action = "conflict"
                item.selected = False
                if "ratio_group_limit_reached" not in item.validation_errors:
                    item.validation_errors.append("ratio_group_limit_reached")
            else:
                new_groups_planned += 1


def validate_and_diff_items(
    db: Any,
    raw_items: Sequence[Any],
    *,
    today: Optional[date] = None,
    strict_validation: bool = True,
) -> List[EvaluatedProposalItem]:
    """Validate all items against live validators and classify diffs without writing."""
    on = today if today is not None else app_today()
    evaluated = [
        evaluate_entity_item(db, item_index=idx, raw_item=raw, today=on)
        for idx, raw in enumerate(raw_items)
    ]
    _apply_intra_batch_rules(db, evaluated)

    if strict_validation:
        invalid_details = [
            {"index": it.item_index, "entity_type": it.entity_type, "error_codes": list(it.validation_errors)}
            for it in evaluated
            if not it.schema_valid
        ]
        if invalid_details:
            raise ProposalValidationError(
                "proposal_items_invalid",
                "One or more proposal items failed domain validation",
                details=invalid_details,
            )
    return evaluated


def _counts(items: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    return {
        "total": len(items),
        "create": sum(1 for i in items if i["diff_action"] == "create"),
        "update": sum(1 for i in items if i["diff_action"] == "update"),
        "duplicate_skip": sum(1 for i in items if i["diff_action"] == "duplicate_skip"),
        "conflict": sum(1 for i in items if i["diff_action"] == "conflict"),
    }


def _parse_json(raw: Optional[str], default: Any = None) -> Any:
    return default if raw is None else json.loads(raw)


def _serialize_item(row: tuple) -> Dict[str, Any]:
    return {
        "id": int(row[0]), "item_index": int(row[1]), "entity_type": str(row[2]),
        "target_key": row[3], "diff_action": str(row[4]),
        "existing_snapshot": _parse_json(row[5], None), "payload": _parse_json(row[6], {}),
        "validation_errors": _parse_json(row[7], []), "source_excerpt": row[8],
        "selected": bool(row[9]), "status": str(row[10]),
    }


def _load_batch_items(db: Any, batch_ids: Sequence[int]) -> Dict[int, List[Dict[str, Any]]]:
    if not batch_ids:
        return {}
    marks = ", ".join("?" for _ in batch_ids)
    rows = db.execute(
        f"SELECT batch_id, id, item_index, entity_type, target_key, diff_action, "
        f"existing_snapshot_json, payload_json, validation_errors_json, source_excerpt, "
        f"selected, status FROM strategy_proposal_items WHERE batch_id IN ({marks}) "
        f"ORDER BY batch_id ASC, item_index ASC",
        list(batch_ids),
    ).fetchall()
    by_batch: Dict[int, List[Dict[str, Any]]] = {int(b): [] for b in batch_ids}
    for r in rows:
        by_batch[int(r[0])].append(_serialize_item(r[1:]))
    return by_batch


def _serialize_batch(row: tuple, items: List[Dict[str, Any]], *, include_items: bool) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "batch_id": int(row[0]), "batch_key": str(row[1]), "source_type": str(row[2]),
        "source_label": str(row[3]), "source_memo_id": int(row[4]) if row[4] is not None else None,
        "summary": row[5], "status": str(row[6]), "counts": _counts(items),
        "requires_human_confirmation": True, "created_at": iso_utc(row[8]),
    }
    if include_items:
        out["items"] = items
    return out


def _prune_terminal_batches(db: Any) -> None:
    """Retention (Rule 25): keep the newest MAX_TERMINAL_PROPOSAL_BATCHES discarded or undone batches."""
    marks = ", ".join("?" for _ in PRUNABLE_BATCH_STATUSES)
    rows = db.execute(
        f"SELECT id FROM strategy_proposal_batches WHERE status IN ({marks}) "
        f"ORDER BY created_at DESC, id DESC OFFSET ?",
        [*PRUNABLE_BATCH_STATUSES, MAX_TERMINAL_PROPOSAL_BATCHES],
    ).fetchall()
    old_ids = [int(r[0]) for r in rows]
    if not old_ids:
        return
    id_marks = ", ".join("?" for _ in old_ids)
    db.execute(f"DELETE FROM strategy_proposal_items WHERE batch_id IN ({id_marks})", old_ids)
    db.execute(f"DELETE FROM strategy_proposal_batches WHERE id IN ({id_marks})", old_ids)


def _has_col(db: Any, table: str, col: str) -> bool:
    try:
        return any(str(r[1]) == col for r in db.execute(f"PRAGMA table_info('{table}')").fetchall())
    except Exception:
        return False


def stage_proposal_batch_in_txn(
    db: Any,
    *,
    source_type: str = "mcp_agent",
    source_label: Any,
    items: Any,
    summary: Any = None,
    source_memo_id: Any = None,
    today: Optional[date] = None,
    strict_validation: bool = True,
    run_meta_json: Optional[str] = None,
    source_memo_ids_json: Optional[str] = None,
    item_source_files: Optional[Sequence[Optional[str]]] = None,
) -> Dict[str, Any]:
    """Validate, merge omitted live fields, diff, and stage draft rows.

    Transactionless helper — caller MUST wrap in ``with transaction(db):`` so multi-step
    flows (e.g. memo archival + staging) share ONE non-nested DuckDB transaction.
    """
    s_type, s_label, clean_summary, clean_memo_id, raw_items = _check_envelope(
        source_type=source_type, source_label=source_label, summary=summary,
        source_memo_id=source_memo_id, items=items,
    )
    pending_count = int(
        db.execute("SELECT COUNT(*) FROM strategy_proposal_batches WHERE status = 'pending_review'").fetchone()[0]
    )
    if pending_count >= MAX_PENDING_PROPOSAL_BATCHES:
        raise ProposalLimitError(
            "proposal_pending_queue_full",
            f"Pending proposal queue reached limit of {MAX_PENDING_PROPOSAL_BATCHES}; review or discard existing drafts first",
        )

    overlaid_items, overlay_warnings = apply_live_row_overlay(db, raw_items)
    evaluated = validate_and_diff_items(db, overlaid_items, today=today, strict_validation=strict_validation)
    for item, warns in zip(evaluated, overlay_warnings):
        if warns:
            item.warnings.extend(w for w in warns if w not in item.warnings)

    now = utc_now()
    on = today if today is not None else app_today()
    prefix = {"memo_markdown": "memo", "json_import": "json"}.get(s_type)
    batch_key = f"{prefix}-{on.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8]}" if prefix else f"prop_{uuid.uuid4().hex[:16]}"

    b_cols = ["batch_key", "source_type", "source_label", "source_memo_id", "summary", "status", "item_count"]
    b_vals: List[Any] = [batch_key, s_type, s_label, clean_memo_id, clean_summary, "pending_review", len(evaluated)]
    if _has_col(db, "strategy_proposal_batches", "run_meta_json"):
        b_cols.extend(["run_meta_json", "source_memo_ids_json"])
        b_vals.extend([run_meta_json, source_memo_ids_json])
    b_cols.extend(["created_at", "updated_at"])
    b_vals.extend([now, now])
    batch_id = int(db.execute(
        f"INSERT INTO strategy_proposal_batches ({', '.join(b_cols)}) "
        f"VALUES ({', '.join('?' for _ in b_cols)}) RETURNING id",
        b_vals,
    ).fetchone()[0])

    has_source_file = _has_col(db, "strategy_proposal_items", "source_file")
    i_cols = [
        "batch_id", "item_index", "entity_type", "target_key", "diff_action", "existing_snapshot_json",
        "payload_json", "validation_errors_json", "source_excerpt",
        *(["source_file"] if has_source_file else []),
        "selected", "status", "created_at", "updated_at",
    ]
    i_sql = (
        f"INSERT INTO strategy_proposal_items ({', '.join(i_cols)}) "
        f"VALUES ({', '.join('?' for _ in i_cols)})"
    )
    for idx, item in enumerate(evaluated):
        src_file: Optional[str] = None
        if item_source_files is not None and idx < len(item_source_files):
            src_file = item_source_files[idx]
        elif isinstance(raw_items[idx], dict) and isinstance(raw_items[idx].get("source_file"), str):
            src_file = raw_items[idx]["source_file"].strip()[:200] or None
        vals: List[Any] = [
            batch_id, item.item_index, item.entity_type, item.target_key, item.diff_action,
            safe_json_dumps(item.existing_snapshot) if item.existing_snapshot is not None else None,
            safe_json_dumps(item.normalized_payload),
            safe_json_dumps(item.validation_errors) if item.validation_errors else None,
            item.source_excerpt,
            *([src_file] if has_source_file else []),
            bool(item.selected), "pending_review", now, now,
        ]
        db.execute(i_sql, vals)
    _prune_terminal_batches(db)

    result = get_proposal_batch(db, batch_id)
    assert result is not None
    record_staged_items(db, batch_id, raw_items, result["items"])
    for serialized, ev in zip(result["items"], evaluated):
        serialized["warnings"] = list(ev.warnings)
    return result


def create_proposal_batch(
    db: Any,
    *,
    source_type: str = "mcp_agent",
    source_label: Any,
    items: Any,
    summary: Any = None,
    source_memo_id: Any = None,
    today: Optional[date] = None,
    strict_validation: bool = True,
) -> Dict[str, Any]:
    """Validate, diff against live DB, and stage a draft proposal batch strictly in V236 tables."""
    with transaction(db):
        return stage_proposal_batch_in_txn(
            db, source_type=source_type, source_label=source_label, items=items,
            summary=summary, source_memo_id=source_memo_id, today=today,
            strict_validation=strict_validation,
        )


def get_proposal_batch(db: Any, batch_id: int) -> Optional[Dict[str, Any]]:
    row = db.execute(
        "SELECT id, batch_key, source_type, source_label, source_memo_id, summary, status, item_count, created_at "
        "FROM strategy_proposal_batches WHERE id = ?",
        [batch_id],
    ).fetchone()
    if row is None:
        return None
    items = _load_batch_items(db, [int(row[0])]).get(int(row[0]), [])
    return _serialize_batch(row, items, include_items=True)


def list_proposal_batches(
    db: Any,
    *,
    status: str = "pending_review",
    limit: int = 20,
    include_items: bool = True,
) -> Dict[str, Any]:
    if not isinstance(status, str) or status.strip() not in LIST_STATUS_FILTERS:
        raise ValueError("proposal_status_invalid")
    clean_status = status.strip()
    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 100):
        raise ValueError("proposal_limit_invalid")
    if not isinstance(include_items, bool):
        raise ValueError("proposal_include_items_invalid")

    if clean_status == "all":
        rows = db.execute(
            "SELECT id, batch_key, source_type, source_label, source_memo_id, summary, status, item_count, created_at "
            "FROM strategy_proposal_batches ORDER BY created_at DESC, id DESC LIMIT ?",
            [limit],
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT id, batch_key, source_type, source_label, source_memo_id, summary, status, item_count, created_at "
            "FROM strategy_proposal_batches WHERE status = ? ORDER BY created_at DESC, id DESC LIMIT ?",
            [clean_status, limit],
        ).fetchall()

    ids = [int(r[0]) for r in rows]
    items_map = _load_batch_items(db, ids)
    batches = [_serialize_batch(r, items_map.get(int(r[0]), []), include_items=include_items) for r in rows]
    return {"status_filter": clean_status, "count": len(batches), "batches": batches}
