"""Atomic review_token-guarded Confirmation Desk apply & 100%-column live snapshots (all 7 entity types)."""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.mcp._serialize import safe_json_dumps
from src.services import ratio_management, ratio_store
from src.services.light_ledger.clock import app_today
from src.services.memo_import import (
    ApplyPreflightError,
    ApplyStaleDiffError,
    MemoImportConflictError,
    MemoImportNotFoundError,
    MemoImportValidationError,
)
from src.services.memo_import._common import (
    ENTITY_ORDER_INDEX,
    compute_review_token,
    decimal_preserving_value,
    parse_target_id,
    sha256_canonical,
)
from src.services.memo_import.draft_merge import UNRECORDED_FIELDS, effective_selected
from src.services.memo_import.queue import (
    _load_batch_row,
    get_batch_detail,
    load_raw_batch_items,
    rediff_stored_pending_items,
)
from src.services.ratio_engine import MAX_GROUPS
from src.services.valuation import anchors as anchors_svc, d1_store
from src.services.watchers import earmarks, exemptions, obligations, theses
from src.services.watchers._common import iso_utc, transaction, utc_now

# Complete mutable-column map for lossless snapshots, post-apply hashes, and direct-SQL undo.
# For valuation_anchor: ONLY ANCHOR_SETTING_COLUMNS — NEVER auto_* observation columns!
ENTITY_TABLE_SPEC: Dict[str, Tuple[str, Tuple[str, ...], Tuple[str, ...]]] = {
    "emergency_fund": (
        "portfolio_denominator_settings",
        ("id",),
        ("mode", "fixed_amount", "fixed_currency", "linked_asset_ids_json", "notes"),
    ),
    "ratio_group": (
        "ratio_groups",
        ("group_key",),
        (
            "name", "name_cn", "match_asset_ids_json", "match_classes_json",
            "target_pct", "buy_below_pct", "sell_above_pct", "exception_low_pct",
            "exception_high_pct", "rounding_step", "funding_source_note", "notes",
        ),
    ),
    "valuation_anchor": (
        "valuation_anchors",
        ("ticker", "metric"),
        d1_store.ANCHOR_SETTING_COLUMNS,
    ),
    "obligation": (
        "obligations",
        ("id",),
        (
            "title", "category", "due_date", "remind_days_before", "status", "snoozed_until",
            "recurrence_months", "recurrence_anchor_day", "parent_obligation_id",
            "asset_id", "group_key", "rule_bucket", "target_quantity", "notes", "completed_at",
        ),
    ),
    "cash_earmark": (
        "cash_earmarks",
        ("id",),
        (
            "name", "purpose", "category", "allocation_mode", "asset_id", "account_label",
            "amount", "currency", "shares", "status", "deadline_date", "obligation_id", "notes",
        ),
    ),
    "asset_thesis": (
        "asset_theses",
        ("asset_id",),
        (
            "thesis_summary", "invalidation_criteria", "exit_plan", "rule_bucket",
            "next_review_date", "review_cadence_days", "anchor_ticker", "source_memo_id",
            "status", "last_reviewed_at",
        ),
    ),
    "deviation_exemption": (
        "deviation_exemptions",
        ("id",),
        (
            "asset_class", "direction", "max_exempt_drift_pp", "reason_code", "reason_note",
            "expires_on", "earmark_id", "obligation_id", "is_active",
        ),
    ),
}


def capture_live_row_snapshot(
    db: Any,
    entity_type: str,
    primary_key: Mapping[str, Any],
) -> Optional[Tuple[Dict[str, Any], Optional[str]]]:
    """Read 100% of mutable columns (Decimals as exact strings) + ``updated_at`` from live table."""
    table, pk_cols, mut_cols = ENTITY_TABLE_SPEC[entity_type]
    where = " AND ".join(f"{c} = ?" for c in pk_cols)
    params = [primary_key[c] for c in pk_cols]
    row = db.execute(
        f"SELECT {', '.join(mut_cols)}, updated_at FROM {table} WHERE {where}",
        params,
    ).fetchone()
    if row is None:
        return None
    snap = {col: decimal_preserving_value(val) for col, val in zip(mut_cols, row[:-1])}
    updated_at = iso_utc(row[-1])
    return snap, updated_at


def _pk_for_update(entity_type: str, target_key: Optional[str], payload: Mapping[str, Any]) -> Dict[str, Any]:
    if entity_type == "emergency_fund":
        return {"id": 1}
    if entity_type == "ratio_group":
        return {"group_key": str(payload["group_key"])}
    if entity_type == "valuation_anchor":
        return {"ticker": str(payload["ticker"]), "metric": str(payload["metric"])}
    if entity_type == "asset_thesis":
        return {"asset_id": str(payload["asset_id"])}
    tid = parse_target_id(target_key)
    assert tid is not None, f"Missing id target_key for {entity_type}"
    return {"id": tid}


def _apply_one_live_write(
    db: Any,
    *,
    entity_type: str,
    diff_action: str,
    target_key: Optional[str],
    payload: Mapping[str, Any],
    today: date,
) -> Dict[str, Any]:
    """Invoke the canonical Phase 1A/1B/2A domain writer (never nested-BEGIN) and return primary_key."""
    if entity_type == "emergency_fund":
        ratio_management.update_denominator_settings(db, payload)
        return {"id": 1}
    if entity_type == "ratio_group":
        gk = str(payload["group_key"])
        if diff_action == "create":
            ratio_management.create_ratio_group(db, payload)
        else:
            ratio_management.update_ratio_group(db, gk, payload)
        return {"group_key": gk}
    if entity_type == "valuation_anchor":
        res = anchors_svc.upsert_anchor(db, str(payload["ticker"]), str(payload["metric"]), payload, today=today)
        return {"ticker": str(res["ticker"]), "metric": str(res["metric"])}
    if entity_type == "obligation":
        if diff_action == "create":
            res = obligations.create_obligation(db, payload, today=today)
            return {"id": int(res["id"])}
        oid = parse_target_id(target_key)
        assert oid is not None
        obligations.update_obligation(db, oid, payload, today=today)
        return {"id": oid}
    if entity_type == "cash_earmark":
        if diff_action == "create":
            res = earmarks.create_cash_earmark(db, payload)
            return {"id": int(res["id"])}
        eid = parse_target_id(target_key)
        assert eid is not None
        earmarks.update_cash_earmark(db, eid, payload)
        return {"id": eid}
    if entity_type == "asset_thesis":
        res = theses.upsert_asset_thesis(db, str(payload["asset_id"]), payload, today=today)
        return {"asset_id": str(res["asset_id"])}
    if entity_type == "deviation_exemption":
        if diff_action == "create":
            res = exemptions.create_deviation_exemption(db, payload, today=today)
            return {"id": int(res["id"])}
        xid = parse_target_id(target_key)
        assert xid is not None
        exemptions.update_deviation_exemption(db, xid, payload, today=today)
        return {"id": xid}
    raise MemoImportValidationError("ERR_PROPOSAL_ITEM_INVALID", f"Unsupported entity_type: {entity_type}")


def apply_proposal_batch(
    db: Any,
    batch_id: int,
    *,
    review_token: str,
    item_ids: Optional[Sequence[int]] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Atomically apply checked valid items inside ONE BEGIN/COMMIT with stale-diff & preflight guards."""
    on = today or app_today()
    if not isinstance(review_token, str) or not review_token.strip():
        raise ApplyStaleDiffError("review_token is required")

    with transaction(db):
        row = _load_batch_row(db, batch_id)
        if row is None:
            raise MemoImportNotFoundError("ERR_BATCH_NOT_FOUND")
        if row["status"] != "pending_review":
            raise MemoImportConflictError("ERR_BATCH_NOT_PENDING")

        stored_items = load_raw_batch_items(db, batch_id)
        rediffed = rediff_stored_pending_items(db, stored_items, today=on)
        live_for_token = [
            {
                "id": orig["id"],
                "item_index": orig["item_index"],
                "status": orig["status"],
                "payload": ev.normalized_payload,
                "diff_action": ev.diff_action,
                "existing_snapshot": ev.existing_snapshot,
                "selected": effective_selected(orig, ev),
            }
            for orig, ev in rediffed
        ]
        live_token = compute_review_token(live_for_token)
        if review_token.strip() != live_token:
            raise ApplyStaleDiffError()

        if item_ids is not None:
            known_ids = {orig["id"] for orig, _ in rediffed}
            bad_ids = [i for i in item_ids if i not in known_ids]
            if bad_ids:
                raise MemoImportValidationError("ERR_PROPOSAL_ITEM_NOT_FOUND", "Unknown item_id in item_ids")
            selected_id_set = set(item_ids)
        else:
            selected_id_set = {orig["id"] for orig, _ in rediffed if bool(orig["selected"])}

        if not selected_id_set:
            raise MemoImportValidationError("ERR_NO_ITEMS_SELECTED", "Select at least one valid item to apply")

        selected_pairs = [(orig, ev) for orig, ev in rediffed if orig["id"] in selected_id_set]
        failed_items: List[Dict[str, Any]] = []
        for orig, ev in selected_pairs:
            errors = list(ev.validation_errors)
            if orig.get("fields_unrecorded"):  # sent by id without the tick that confirms its differences
                errors.append(UNRECORDED_FIELDS)
            if errors or ev.diff_action == "conflict":
                failed_items.append({
                    "item_id": orig["id"],
                    "entity_type": ev.entity_type,
                    "diff_action": ev.diff_action,
                    "validation_errors": errors,
                })

        live_groups_count = len(ratio_store.load_groups(db))
        rg_creates = [
            (orig, ev)
            for orig, ev in selected_pairs
            if ev.entity_type == "ratio_group" and ev.diff_action == "create" and not ev.validation_errors
        ]
        if live_groups_count + len(rg_creates) > MAX_GROUPS:
            for orig, ev in rg_creates:
                failed_items.append({
                    "item_id": orig["id"],
                    "entity_type": ev.entity_type,
                    "diff_action": "conflict",
                    "validation_errors": ["ratio_group_limit_reached"],
                })
        if failed_items:
            raise ApplyPreflightError(failed_items)

        now = utc_now()
        to_apply = [
            (orig, ev) for orig, ev in selected_pairs if ev.diff_action in ("create", "update")
        ]
        if not to_apply:
            raise MemoImportValidationError("ERR_NO_ITEMS_SELECTED", "No actionable create or update items selected")
        to_apply.sort(key=lambda pair: (ENTITY_ORDER_INDEX[pair[1].entity_type], pair[0]["item_index"]))
        applied_id_set = {orig["id"] for orig, _ in to_apply}

        skipped_count = 0
        for orig, ev in rediffed:
            if orig["id"] not in applied_id_set:
                skipped_count += 1
                db.execute(
                    "UPDATE strategy_proposal_items SET target_key=?, diff_action=?, status='skipped', "
                    "selected=FALSE, updated_at=? WHERE id = ?",
                    [ev.target_key, ev.diff_action, now, orig["id"]],
                )

        applied_refs: List[Dict[str, Any]] = []
        for orig, ev in to_apply:
            etype = ev.entity_type
            action = ev.diff_action
            pre_snap: Optional[Dict[str, Any]] = None
            if action == "update":
                pk = _pk_for_update(etype, ev.target_key, ev.normalized_payload)
                captured = capture_live_row_snapshot(db, etype, pk)
                pre_snap = captured[0] if captured is not None else None
            elif etype == "emergency_fund":
                existing_ef = capture_live_row_snapshot(db, "emergency_fund", {"id": 1})
                pre_snap = existing_ef[0] if existing_ef is not None else {"__existed__": False}

            pk = _apply_one_live_write(
                db,
                entity_type=etype,
                diff_action=action,
                target_key=ev.target_key,
                payload=ev.normalized_payload,
                today=on,
            )
            post_captured = capture_live_row_snapshot(db, etype, pk)
            assert post_captured is not None
            post_snap, post_updated_at = post_captured
            ref = {
                "entity_type": etype,
                "action": action,
                "primary_key": pk,
                "applied_updated_at": post_updated_at,
                "post_apply_hash": sha256_canonical(post_snap),
                "post_apply_snapshot": post_snap,
            }
            applied_refs.append(ref)
            new_target_key = f"id:{pk['id']}" if "id" in pk and etype != "emergency_fund" else ev.target_key
            db.execute(
                "UPDATE strategy_proposal_items SET target_key=?, diff_action=?, existing_snapshot_json=?, "
                "payload_json=?, validation_errors_json=NULL, selected=TRUE, status='applied', "
                "applied_entity_ref_json=?, error_code=NULL, applied_at=?, updated_at=? WHERE id = ?",
                [
                    new_target_key,
                    action,
                    json.dumps(pre_snap, ensure_ascii=False) if pre_snap is not None else None,
                    safe_json_dumps(ev.normalized_payload),
                    json.dumps(ref, ensure_ascii=False),
                    now,
                    now,
                    orig["id"],
                ],
            )

        batch_status = "partially_applied" if skipped_count > 0 else "applied"
        db.execute(
            "UPDATE strategy_proposal_batches SET status=?, reviewed_at=?, applied_at=?, updated_at=? WHERE id = ?",
            [batch_status, now, now, now, batch_id],
        )

    detail = get_batch_detail(db, batch_id, today=on)
    return {
        "batch": detail,
        "applied_count": len(applied_refs),
        "skipped_count": skipped_count,
        "applied_refs": applied_refs,
    }
