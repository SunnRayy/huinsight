"""Safe concurrent-edit & cross-reference guarded lossless direct-SQL undo (all 7 entity types)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from src.services import ratio_management
from src.services.memo_import import (
    MemoImportConflictError,
    MemoImportNotFoundError,
    UndoConcurrentEditError,
)
from src.services.memo_import._common import (
    ENTITY_ORDER_INDEX,
    clamp_text,
    sha256_canonical,
)
from src.services.memo_import.applier import ENTITY_TABLE_SPEC, capture_live_row_snapshot
from src.services.memo_import.queue import _load_batch_row, get_batch_detail, load_raw_batch_items
from src.services.memo_import.undo_references import (
    CONFLICT_KIND as MISSING_REFERENCE,
    clear_group_links,
    created_keys,
    missing_links,
    obligations_naming_group,
    without_links,
)
from src.services.valuation import anchors as anchors_svc
from src.services.watchers import earmarks, exemptions, obligations, theses
from src.services.watchers._common import transaction, utc_now

_DECIMAL_COLS: Dict[str, Set[str]] = {
    "emergency_fund": {"fixed_amount"},
    "ratio_group": {
        "target_pct", "buy_below_pct", "sell_above_pct",
        "exception_low_pct", "exception_high_pct", "rounding_step",
    },
    "valuation_anchor": {
        "invalidation_threshold", "recovery_threshold", "historical_median", "manual_denominator",
    },
    "obligation": {"target_quantity"},
    "cash_earmark": {"amount", "shares"},
    "asset_thesis": set(),
    "deviation_exemption": {"max_exempt_drift_pp"},
}

_DATE_COLS: Dict[str, Set[str]] = {
    "valuation_anchor": {"denominator_as_of"},
    "obligation": {"due_date", "snoozed_until"},
    "cash_earmark": {"deadline_date"},
    "asset_thesis": {"next_review_date"},
    "deviation_exemption": {"expires_on"},
}

_TS_COLS: Dict[str, Set[str]] = {
    "obligation": {"completed_at"},
    "asset_thesis": {"last_reviewed_at"},
}


def _coerce_restore_val(entity_type: str, col: str, val: Any) -> Any:
    if val is None:
        return None
    if col in _DECIMAL_COLS.get(entity_type, set()):
        return Decimal(str(val))
    if col in _DATE_COLS.get(entity_type, set()):
        return date.fromisoformat(str(val)[:10]) if not isinstance(val, date) else val
    if col in _TS_COLS.get(entity_type, set()):
        if isinstance(val, datetime):
            return val.replace(tzinfo=None)
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo is not None else dt
    return val


def _restore_live_row_sql(
    db: Any,
    entity_type: str,
    primary_key: Mapping[str, Any],
    snapshot: Mapping[str, Any],
    now: datetime,
) -> None:
    """Lossless direct parameterized SQL restore across all 7 entity types."""
    table, pk_cols, mut_cols = ENTITY_TABLE_SPEC[entity_type]
    set_clauses = [f"{col} = ?" for col in mut_cols] + ["updated_at = ?"]
    params: List[Any] = [_coerce_restore_val(entity_type, col, snapshot.get(col)) for col in mut_cols]
    params.append(now)
    where = " AND ".join(f"{c} = ?" for c in pk_cols)
    params.extend(primary_key[c] for c in pk_cols)
    db.execute(f"UPDATE {table} SET {', '.join(set_clauses)} WHERE {where}", params)


def _delete_created_row(
    db: Any,
    entity_type: str,
    primary_key: Mapping[str, Any],
    pre_snapshot: Optional[Mapping[str, Any]],
    now: datetime,
) -> None:
    if entity_type == "emergency_fund":
        if pre_snapshot and pre_snapshot.get("__existed__") is False:
            db.execute("DELETE FROM portfolio_denominator_settings WHERE id = 1")
        else:
            db.execute(
                "UPDATE portfolio_denominator_settings "
                "SET mode='unset', fixed_amount=NULL, fixed_currency=NULL, "
                "linked_asset_ids_json=NULL, notes=NULL, updated_at=? WHERE id = 1",
                [now],
            )
    elif entity_type == "ratio_group":
        ratio_management.delete_ratio_group(db, str(primary_key["group_key"]))
    elif entity_type == "valuation_anchor":
        anchors_svc.delete_anchor(db, str(primary_key["ticker"]), str(primary_key["metric"]))
    elif entity_type == "obligation":
        obligations.delete_obligation(db, int(primary_key["id"]))
    elif entity_type == "cash_earmark":
        earmarks.delete_cash_earmark(db, int(primary_key["id"]))
    elif entity_type == "asset_thesis":
        theses.delete_asset_thesis(db, str(primary_key["asset_id"]))
    elif entity_type == "deviation_exemption":
        exemptions.delete_deviation_exemption(db, int(primary_key["id"]))


def _find_external_references(
    db: Any,
    entity_type: str,
    primary_key: Mapping[str, Any],
    *,
    deleting_earmarks: Set[int],
    deleting_obligations: Set[int],
    deleting_exemptions: Set[int],
) -> List[str]:
    """Find live rules referencing a created earmark or obligation outside this undo batch."""
    refs: List[str] = []
    if entity_type == "cash_earmark":
        eid = int(primary_key["id"])
        ex_rows = db.execute(
            "SELECT id FROM deviation_exemptions WHERE earmark_id = ? ORDER BY id ASC", [eid]
        ).fetchall()
        for r in ex_rows:
            xid = int(r[0])
            if xid not in deleting_exemptions:
                refs.append(f"deviation_exemption:{xid}")
    elif entity_type == "obligation":
        oid = int(primary_key["id"])
        for tbl, col, prefix, excl in (
            ("cash_earmarks", "obligation_id", "cash_earmark", deleting_earmarks),
            ("deviation_exemptions", "obligation_id", "deviation_exemption", deleting_exemptions),
            ("obligations", "parent_obligation_id", "obligation", deleting_obligations),
        ):
            rows = db.execute(f"SELECT id FROM {tbl} WHERE {col} = ? ORDER BY id ASC", [oid]).fetchall()
            for r in rows:
                rid = int(r[0])
                if rid not in excl:
                    refs.append(f"{prefix}:{rid}")
    return refs


def undo_proposal_batch(
    db: Any,
    batch_id: int,
    *,
    force: bool = False,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Revert an applied / partially_applied batch in reverse dependency order 7 -> 1."""
    with transaction(db):
        row = _load_batch_row(db, batch_id)
        if row is None:
            raise MemoImportNotFoundError("ERR_BATCH_NOT_FOUND")
        if row["status"] == "undone":
            raise MemoImportConflictError("ERR_BATCH_ALREADY_UNDONE", "Batch has already been undone")
        if row["status"] not in ("applied", "partially_applied"):
            raise MemoImportConflictError("ERR_BATCH_NOT_APPLIED", "Only applied batches can be undone")

        stored_items = load_raw_batch_items(db, batch_id)
        applied_items = [it for it in stored_items if it["status"] == "applied"]
        applied_items.sort(
            key=lambda it: (ENTITY_ORDER_INDEX[it["entity_type"]], it["item_index"]),
            reverse=True,
        )

        # Created IDs being deleted in THIS undo batch do not block each other.
        deleting_earmarks: Set[int] = set()
        deleting_obligations: Set[int] = set()
        deleting_exemptions: Set[int] = set()
        for it in applied_items:
            ref = it.get("applied_entity_ref") or {}
            if ref.get("action") == "create":
                pk = ref.get("primary_key") or {}
                if it["entity_type"] == "cash_earmark" and "id" in pk:
                    deleting_earmarks.add(int(pk["id"]))
                elif it["entity_type"] == "obligation" and "id" in pk:
                    deleting_obligations.add(int(pk["id"]))
                elif it["entity_type"] == "deviation_exemption" and "id" in pk:
                    deleting_exemptions.add(int(pk["id"]))

        conflicts: List[Dict[str, Any]] = []
        ref_map: Dict[int, List[str]] = {}
        deleting = created_keys(applied_items)
        broken_links: Dict[int, Dict[str, str]] = {}  # update items: links to clear in the restored row
        group_refs: Dict[int, List[str]] = {}  # created ratio groups: obligations that name them
        live_state: Dict[int, Optional[Tuple[Dict[str, Any], Optional[str]]]] = {}

        for it in applied_items:
            ref = it.get("applied_entity_ref") or {}
            etype = it["entity_type"]
            pk = ref.get("primary_key") or {}
            live = capture_live_row_snapshot(db, etype, pk)
            live_state[it["id"]] = live

            if live is None:
                conflicts.append({
                    "item_id": it["id"],
                    "entity_type": etype,
                    "target_key": it["target_key"],
                    "conflict_kind": "deleted_since_apply",
                    "applied_updated_at": ref.get("applied_updated_at"),
                    "live_updated_at": None,
                })
                continue

            live_snap, live_updated_at = live
            live_hash = sha256_canonical(live_snap)
            if (
                live_updated_at != ref.get("applied_updated_at")
                or live_hash != ref.get("post_apply_hash")
            ):
                conflicts.append({
                    "item_id": it["id"],
                    "entity_type": etype,
                    "target_key": it["target_key"],
                    "conflict_kind": "modified_since_apply",
                    "applied_updated_at": ref.get("applied_updated_at"),
                    "live_updated_at": live_updated_at,
                })

            if ref.get("action") == "create" and etype in ("cash_earmark", "obligation"):
                ext_refs = _find_external_references(
                    db,
                    etype,
                    pk,
                    deleting_earmarks=deleting_earmarks,
                    deleting_obligations=deleting_obligations,
                    deleting_exemptions=deleting_exemptions,
                )
                if ext_refs:
                    ref_map[it["id"]] = ext_refs
                    conflicts.append({
                        "item_id": it["id"],
                        "entity_type": etype,
                        "target_key": it["target_key"],
                        "conflict_kind": "referenced_by_live_rule",
                        "applied_updated_at": ref.get("applied_updated_at"),
                        "live_updated_at": live_updated_at,
                        "referencing_entities": ext_refs,
                    })

            dangling: List[str] = []
            if ref.get("action") == "create" and etype == "ratio_group":
                dangling = obligations_naming_group(db, str(pk["group_key"]), applied_items, deleting)
                group_refs[it["id"]] = dangling
            elif ref.get("action") == "update":
                broken_links[it["id"]] = missing_links(db, etype, it.get("existing_snapshot") or {}, deleting)
                dangling = list(broken_links[it["id"]].values())
            if dangling:
                conflicts.append({
                    "item_id": it["id"],
                    "entity_type": etype,
                    "target_key": it["target_key"],
                    "conflict_kind": MISSING_REFERENCE,
                    "applied_updated_at": ref.get("applied_updated_at"),
                    "live_updated_at": live_updated_at,
                    "referencing_entities": dangling,
                })

        if conflicts and not force:
            raise UndoConcurrentEditError(conflicts)

        now = utc_now()
        reverted_count = 0
        skipped_deleted_count = 0
        warnings: List[str] = []

        for it in applied_items:
            ref = it.get("applied_entity_ref") or {}
            etype = it["entity_type"]
            action = ref.get("action")
            pk = ref.get("primary_key") or {}
            live = live_state.get(it["id"])

            if action == "create":
                if live is None:
                    warnings.append(f"undo_already_deleted_create:{etype}:{it['target_key']}")
                else:
                    if it["id"] in ref_map:
                        warnings.append(
                            f"undo_forced_delete_with_references:{etype}:{it['target_key']}:"
                            f"{','.join(ref_map[it['id']])}"
                        )
                    if group_refs.get(it["id"]):
                        clear_group_links(db, str(pk["group_key"]), now)
                        warnings.append(
                            f"undo_cleared_missing_reference:{etype}:{it['target_key']}:"
                            f"{','.join(group_refs[it['id']])}"
                        )
                    _delete_created_row(db, etype, pk, it.get("existing_snapshot"), now)
                    reverted_count += 1
            else:
                if live is None:
                    skipped_deleted_count += 1
                    warnings.append(f"undo_skipped_deleted_row:{etype}:{it['target_key']}")
                else:
                    pre_snap = it.get("existing_snapshot") or {}
                    broken = broken_links.get(it["id"])
                    if broken:
                        pre_snap = without_links(etype, pre_snap, broken)
                        warnings.append(
                            f"undo_cleared_missing_reference:{etype}:{it['target_key']}:{','.join(broken.values())}"
                        )
                    _restore_live_row_sql(db, etype, pk, pre_snap, now)
                    reverted_count += 1

            db.execute(
                "UPDATE strategy_proposal_items SET status='undone', undone_at=?, updated_at=? WHERE id = ?",
                [now, now, it["id"]],
            )

        clean_reason = clamp_text(reason, 200)
        db.execute(
            "UPDATE strategy_proposal_batches SET status='undone', undone_at=?, updated_at=?, "
            "discard_reason = COALESCE(?, discard_reason) WHERE id = ?",
            [now, now, clean_reason, batch_id],
        )

    detail = get_batch_detail(db, batch_id)
    return {
        "batch": detail,
        "reverted_count": reverted_count,
        "skipped_deleted_count": skipped_deleted_count,
        "warnings": warnings,
    }
