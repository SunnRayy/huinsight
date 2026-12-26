"""V236 proposal queue write mutations: JSON staging, inline PATCH, single-item DELETE, bulk select, discard."""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from src.mcp._proposal_entities import ENTITY_TYPES, EvaluatedProposalItem
from src.mcp._proposal_fields import write_submitted_keys
from src.mcp._serialize import safe_json_dumps
from src.mcp.proposals import (
    MAX_PROPOSAL_ITEMS_PER_BATCH,
    MAX_PROPOSAL_PAYLOAD_BYTES,
    ProposalLimitError,
    ProposalValidationError,
    stage_proposal_batch_in_txn,
)
from src.services.light_ledger.clock import app_today
from src.services.memo_import import (
    MemoImportConflictError,
    MemoImportNotFoundError,
    MemoImportPayloadTooLargeError,
    MemoImportValidationError,
)
from src.services.memo_import._common import clamp_text, parse_target_id
from src.services.memo_import.draft_merge import confirm_shown_differences, edit_payload
from src.services.memo_import.queue import (
    _load_batch_row,
    get_batch_detail,
    load_raw_batch_items,
    rediff_stored_pending_items,
)
from src.services.watchers._common import transaction, utc_now


def propose_json_batch(
    db: Any,
    *,
    source_label: Optional[str] = None,
    summary: Optional[str] = None,
    source_memo_id: Optional[int] = None,
    items: Any,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Zero-LLM-key staging path: strict top-level/entity_type validation, lenient item domain diff."""
    if not isinstance(items, list) or len(items) == 0:
        raise MemoImportValidationError("ERR_PROPOSAL_ITEMS_EMPTY", "items must contain 1..50 entries")
    if len(items) > MAX_PROPOSAL_ITEMS_PER_BATCH:
        raise MemoImportValidationError(
            "ERR_PROPOSAL_ITEMS_INVALID", f"At most {MAX_PROPOSAL_ITEMS_PER_BATCH} items allowed per batch"
        )

    encoded_len = len(safe_json_dumps({"items": items}).encode("utf-8"))
    if encoded_len > MAX_PROPOSAL_PAYLOAD_BYTES:
        raise MemoImportPayloadTooLargeError("ERR_MEMO_PAYLOAD_TOO_LARGE", "JSON payload exceeds 256 KiB limit")

    cleaned_items: List[Dict[str, Any]] = []
    source_files: List[Optional[str]] = []
    for raw in items:
        if not isinstance(raw, Mapping):
            raise MemoImportValidationError("ERR_PROPOSAL_ITEMS_INVALID", "Each item must be an object")
        etype = raw.get("entity_type")
        payload = raw.get("payload")
        if not isinstance(etype, str) or etype not in ENTITY_TYPES or not isinstance(payload, Mapping):
            raise MemoImportValidationError(
                "ERR_PROPOSAL_ITEMS_INVALID", "Each item requires a valid entity_type and payload object"
            )
        entry: Dict[str, Any] = {
            "entity_type": etype,
            "payload": dict(payload),
            "source_excerpt": clamp_text(raw.get("source_excerpt"), 500),
        }
        if raw.get("target_id") is not None:
            entry["target_id"] = raw["target_id"]
        cleaned_items.append(entry)
        source_files.append(clamp_text(raw.get("source_file"), 200))

    label = clamp_text(source_label, 120) or "Structured JSON Import"
    clean_summary = clamp_text(summary, 500)
    try:
        with transaction(db):
            staged = stage_proposal_batch_in_txn(
                db,
                source_type="json_import",
                source_label=label,
                summary=clean_summary,
                source_memo_id=source_memo_id,
                items=cleaned_items,
                today=today or app_today(),
                strict_validation=False,
                item_source_files=source_files,
            )
    except ProposalLimitError as exc:
        if exc.code == "proposal_payload_too_large":
            raise MemoImportPayloadTooLargeError("ERR_MEMO_PAYLOAD_TOO_LARGE", str(exc)) from exc
        if exc.code == "proposal_pending_queue_full":
            raise MemoImportValidationError("ERR_PROPOSAL_QUEUE_FULL", str(exc)) from exc
        raise MemoImportValidationError("ERR_PROPOSAL_ITEMS_INVALID", str(exc)) from exc
    except ProposalValidationError as exc:
        raise MemoImportValidationError("ERR_PROPOSAL_ITEMS_INVALID", str(exc)) from exc

    extra_item_warnings = {it["item_index"]: list(it.get("warnings") or []) for it in staged.get("items", [])}
    return get_batch_detail(db, staged["batch_id"], today=today, extra_item_warnings=extra_item_warnings)


def _persist_rediffed_items(
    db: Any,
    rediffed: Sequence[Tuple[Dict[str, Any], EvaluatedProposalItem]],
    *,
    edited_id: Optional[int],
    edited_selected_override: Optional[bool],
    now: Any,
) -> None:
    for orig, ev in rediffed:
        valid_sel = ev.diff_action in ("create", "update") and not ev.validation_errors
        if orig["id"] == edited_id and edited_selected_override is not None:
            new_sel = bool(edited_selected_override)
        else:
            new_sel = bool(orig["selected"]) and valid_sel
        db.execute(
            "UPDATE strategy_proposal_items SET target_key=?, diff_action=?, existing_snapshot_json=?, "
            "payload_json=?, validation_errors_json=?, selected=?, updated_at=? WHERE id = ?",
            [
                ev.target_key,
                ev.diff_action,
                safe_json_dumps(ev.existing_snapshot) if ev.existing_snapshot is not None else None,
                safe_json_dumps(ev.normalized_payload),
                safe_json_dumps(ev.validation_errors) if ev.validation_errors else None,
                new_sel,
                now,
                orig["id"],
            ],
        )


def patch_proposal_item(
    db: Any,
    batch_id: int,
    item_id: int,
    *,
    fields_set: Set[str],
    selected: Optional[bool] = None,
    payload: Optional[Dict[str, Any]] = None,
    target_id: Optional[int] = None,
    edited_fields: Optional[Sequence[str]] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Inline edit. ``edited_fields`` names the payload fields the owner changed; the others follow the live row."""
    row = _load_batch_row(db, batch_id)
    if row is None:
        raise MemoImportNotFoundError("ERR_BATCH_NOT_FOUND")
    if row["status"] != "pending_review":
        raise MemoImportConflictError("ERR_BATCH_NOT_PENDING")

    stored_items = load_raw_batch_items(db, batch_id)
    target = next((it for it in stored_items if it["id"] == item_id), None)
    if target is None or target["status"] != "pending_review":
        raise MemoImportNotFoundError("ERR_PROPOSAL_ITEM_NOT_FOUND")

    override_tids: Dict[int, Optional[int]] = {}
    if "target_id" in fields_set:
        if target_id is None:
            override_tids[item_id] = None
        elif isinstance(target_id, bool) or not isinstance(target_id, int) or target_id <= 0:
            raise MemoImportValidationError("ERR_PROPOSAL_ITEM_INVALID", "target_id must be a positive integer or null")
        else:
            override_tids[item_id] = target_id

    if "payload" in fields_set:
        if not isinstance(payload, dict):
            raise MemoImportValidationError("ERR_PROPOSAL_ITEM_INVALID", "payload must be an object")
        current = rediff_stored_pending_items(db, [dict(target)], today=today)[0][1]
        edit_payload(
            db, target, shown=current.normalized_payload, new_payload=payload, edited_fields=edited_fields,
            target_id=override_tids.get(item_id, parse_target_id(target["target_key"])),
        )

    rediffed = rediff_stored_pending_items(db, stored_items, today=today, override_target_ids=override_tids)
    edited_ev = next(ev for orig, ev in rediffed if orig["id"] == item_id)

    edited_sel_override: Optional[bool] = None
    if "selected" in fields_set:
        if not isinstance(selected, bool):
            raise MemoImportValidationError("ERR_PROPOSAL_ITEM_INVALID", "selected must be boolean")
        if selected and (edited_ev.validation_errors or edited_ev.diff_action in ("conflict", "duplicate_skip")):
            raise MemoImportValidationError(
                "ERR_PROPOSAL_ITEM_INVALID",
                "Cannot select an item with validation errors, conflict, or duplicate_skip",
            )
        edited_sel_override = selected
        if selected and target.get("fields_unrecorded"):
            confirm_shown_differences(target, edited_ev)
    elif "payload" in fields_set and "downgrades_emergency_fund_to_unset" in edited_ev.warnings:
        edited_sel_override = False

    now = utc_now()
    with transaction(db):
        _persist_rediffed_items(
            db, rediffed, edited_id=item_id, edited_selected_override=edited_sel_override, now=now
        )
        if target["submitted_keys"] is not None:
            write_submitted_keys(db, batch_id, {item_id: target["submitted_keys"]})
        db.execute("UPDATE strategy_proposal_batches SET updated_at = ? WHERE id = ?", [now, batch_id])

    detail = get_batch_detail(db, batch_id, today=today)
    edited_item = next(it for it in detail["items"] if it["id"] == item_id)
    return {"batch_id": batch_id, "counts": detail["counts"], "item": edited_item, "batch": detail}


def delete_proposal_item(db: Any, batch_id: int, item_id: int, *, today: Optional[date] = None) -> Dict[str, Any]:
    row = _load_batch_row(db, batch_id)
    if row is None:
        raise MemoImportNotFoundError("ERR_BATCH_NOT_FOUND")
    if row["status"] != "pending_review":
        raise MemoImportConflictError("ERR_BATCH_NOT_PENDING")

    stored_items = load_raw_batch_items(db, batch_id)
    if not any(it["id"] == item_id and it["status"] == "pending_review" for it in stored_items):
        raise MemoImportNotFoundError("ERR_PROPOSAL_ITEM_NOT_FOUND")

    remaining = [it for it in stored_items if it["id"] != item_id]
    now = utc_now()
    with transaction(db):
        db.execute("DELETE FROM strategy_proposal_items WHERE id = ? AND batch_id = ?", [item_id, batch_id])
        rediffed = rediff_stored_pending_items(db, remaining, today=today)
        _persist_rediffed_items(db, rediffed, edited_id=None, edited_selected_override=None, now=now)
        db.execute(
            "UPDATE strategy_proposal_batches SET item_count = ?, updated_at = ? WHERE id = ?",
            [len(remaining), now, batch_id],
        )

    detail = get_batch_detail(db, batch_id, today=today)
    return {"batch_id": batch_id, "removed_item_id": item_id, "batch": detail}


def bulk_select_items(
    db: Any,
    batch_id: int,
    *,
    selected: bool,
    item_ids: Optional[Sequence[int]] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    row = _load_batch_row(db, batch_id)
    if row is None:
        raise MemoImportNotFoundError("ERR_BATCH_NOT_FOUND")
    if row["status"] != "pending_review":
        raise MemoImportConflictError("ERR_BATCH_NOT_PENDING")

    stored_items = load_raw_batch_items(db, batch_id)
    rediffed = rediff_stored_pending_items(db, stored_items, today=today)
    target_ids = set(item_ids) if item_ids is not None else {orig["id"] for orig, _ in rediffed}
    now = utc_now()
    with transaction(db):
        for orig, ev in rediffed:
            valid = ev.diff_action in ("create", "update") and not ev.validation_errors
            protected_downgrade = "downgrades_emergency_fund_to_unset" in ev.warnings
            if orig.get("fields_unrecorded"):
                new_sel = False  # an old draft is confirmed one item at a time, never by "select all"
            elif orig["id"] in target_ids:
                if selected and item_ids is None and protected_downgrade:
                    new_sel = bool(orig["selected"]) and valid
                else:
                    new_sel = bool(selected) and valid
            else:
                new_sel = bool(orig["selected"]) and valid
            db.execute(
                "UPDATE strategy_proposal_items SET selected = ?, updated_at = ? WHERE id = ?",
                [new_sel, now, orig["id"]],
            )
        db.execute("UPDATE strategy_proposal_batches SET updated_at = ? WHERE id = ?", [now, batch_id])
    return get_batch_detail(db, batch_id, today=today)


def discard_proposal_batch(db: Any, batch_id: int, *, reason: Optional[str] = None) -> Dict[str, Any]:
    row = _load_batch_row(db, batch_id)
    if row is None:
        raise MemoImportNotFoundError("ERR_BATCH_NOT_FOUND")
    if row["status"] != "pending_review":
        raise MemoImportConflictError("ERR_BATCH_NOT_PENDING")

    now = utc_now()
    clean_reason = clamp_text(reason, 200)
    with transaction(db):
        db.execute(
            "UPDATE strategy_proposal_items SET status = 'discarded', selected = FALSE, updated_at = ? "
            "WHERE batch_id = ? AND status = 'pending_review'",
            [now, batch_id],
        )
        db.execute(
            "UPDATE strategy_proposal_batches SET status = 'discarded', discard_reason = ?, "
            "reviewed_at = ?, updated_at = ? WHERE id = ?",
            [clean_reason, now, now, batch_id],
        )
    return get_batch_detail(db, batch_id)
