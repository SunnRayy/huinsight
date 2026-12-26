"""Tests for Confirmation Desk atomic apply, review_token stale-diff guard, and lossless SQL undo."""
from __future__ import annotations

from datetime import timedelta

import pytest

from src.database.connector import DatabaseConnector
from src.services.light_ledger.clock import app_today
from src.services.memo_import import (
    ApplyPreflightError,
    ApplyStaleDiffError,
    UndoConcurrentEditError,
)
from src.services.memo_import.applier import apply_proposal_batch
from src.services.memo_import.queue import get_batch_detail
from src.services.memo_import.queue_mutations import (
    delete_proposal_item,
    discard_proposal_batch,
    patch_proposal_item,
    propose_json_batch,
)
from src.services.memo_import.undo import undo_proposal_batch
from src.services.valuation import d1_store
from src.services.watchers import earmarks, exemptions, obligations
from tests.mcp._fixture import build_mcp_db


@pytest.fixture
def db(tmp_path):
    path = build_mcp_db(tmp_path)
    with DatabaseConnector(str(path)) as conn:
        yield conn


def _seven_entity_mixed_items(on):
    return [
        # 1. emergency_fund update
        {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 55000, "fixed_currency": "CNY", "notes": "Updated EF"}},
        # 2. ratio_group create + update
        {"entity_type": "ratio_group", "payload": {"group_key": "metal_basket", "name": "Metal Basket", "target_pct": 7, "buy_below_pct": 5, "sell_above_pct": 9, "match_asset_ids": ["DEMO_FUND_B"]}},
        {"entity_type": "ratio_group", "payload": {"group_key": "core_equity", "target_pct": 55}},
        # 3. valuation_anchor create + update
        {"entity_type": "valuation_anchor", "payload": {"ticker": "DEMO-Z", "metric": "pb_ratio", "invalidation_threshold": 3.0, "recovery_threshold": 1.2}},
        {"entity_type": "valuation_anchor", "payload": {"ticker": "ACME", "metric": "pb_ratio", "invalidation_threshold": 2.2}},
        # 4. obligation create + update
        {"entity_type": "obligation", "payload": {"title": "Annual Standing Check", "category": "review_calendar", "due_date": (on + timedelta(days=30)).isoformat(), "recurrence_months": 12}},
        {"entity_type": "obligation", "payload": {"title": "Quarterly Tax Reserve", "category": "hard_deadline", "due_date": (on + timedelta(days=15)).isoformat()}},
        # 5. cash_earmark create + update
        {"entity_type": "cash_earmark", "payload": {"name": "Q1 Pool", "purpose": "Deploy", "category": "deployment_pool", "allocation_mode": "fixed_amount", "amount": 10000, "currency": "CNY"}},
        {"entity_type": "cash_earmark", "payload": {"name": "Dry Powder Pool", "amount": 25000}},
        # 6. asset_thesis create + update
        {"entity_type": "asset_thesis", "payload": {"asset_id": "DEMO_FUND_B", "thesis_summary": "CN index", "invalidation_criteria": "Rule break"}},
        {"entity_type": "asset_thesis", "payload": {"asset_id": "DEMO_EQ_A", "thesis_summary": "Updated broad index"}},
        # 7. deviation_exemption create + update
        {"entity_type": "deviation_exemption", "payload": {"asset_class": "Cash", "direction": "underweight", "reason_code": "strategic_transition", "reason_note": "New ex", "max_exempt_drift_pp": 8.0}},
        {"entity_type": "deviation_exemption", "payload": {"asset_class": "Cash", "direction": "overweight", "reason_code": "dry_powder_deployment", "reason_note": "Updated pool ex"}},
    ]


def test_atomic_apply_and_lossless_direct_sql_undo_all_7_entities_and_anchor_price_refresh(db):
    on = app_today()
    # Set recurrence_anchor_day and non-null next_review_date so lossless restore is proved
    db.execute("UPDATE obligations SET recurrence_anchor_day = 28 WHERE title = 'Quarterly Tax Reserve'")
    db.execute("UPDATE asset_theses SET next_review_date = NULL WHERE asset_id = 'DEMO_EQ_A'")

    def _snap_live():
        return {
            "ef": db.execute("SELECT mode, fixed_amount, fixed_currency, notes FROM portfolio_denominator_settings WHERE id = 1").fetchone(),
            "rg": db.execute("SELECT group_key, target_pct, buy_below_pct, sell_above_pct FROM ratio_groups ORDER BY group_key").fetchall(),
            "anc": db.execute("SELECT ticker, metric, invalidation_threshold, recovery_threshold, notes FROM valuation_anchors ORDER BY ticker").fetchall(),
            "ob": db.execute("SELECT title, due_date, recurrence_anchor_day FROM obligations ORDER BY id").fetchall(),
            "em": db.execute("SELECT name, amount, currency FROM cash_earmarks ORDER BY id").fetchall(),
            "th": db.execute("SELECT asset_id, thesis_summary, next_review_date FROM asset_theses ORDER BY asset_id").fetchall(),
            "ex": db.execute("SELECT asset_class, direction, reason_note FROM deviation_exemptions ORDER BY id").fetchall(),
        }

    before = _snap_live()
    batch = propose_json_batch(db, source_label="7-Entity Apply/Undo", items=_seven_entity_mixed_items(on), today=on)
    assert batch["counts"]["total"] == 13

    applied = apply_proposal_batch(db, batch["batch_id"], review_token=batch["review_token"], today=on)
    assert applied["applied_count"] == 13
    assert applied["batch"]["status"] == "applied"
    assert applied["batch"]["can_undo"] is True

    # Simulate valuation_anchor price refresh (writes auto_* only) -> MUST NOT trigger false undo conflict!
    d1_store.write_anchor_observation(
        db, "ACME", "pb_ratio", {"auto_price": 123.45, "auto_price_date": on},
        status="ok", error_code=None, attempted_at=d1_store.utc_now(),
    )

    undone = undo_proposal_batch(db, batch["batch_id"])
    assert undone["reverted_count"] == 13
    assert undone["batch"]["status"] == "undone"
    assert undone["batch"]["can_undo"] is False
    assert _snap_live() == before
    # Auto price column stayed intact after anchor settings undo!
    auto_px = db.execute("SELECT auto_price FROM valuation_anchors WHERE ticker = 'ACME'").fetchone()[0]
    assert float(auto_px) == pytest.approx(123.45)


def test_review_token_stale_diff_refresh_retry_and_monotonic_selected_and_whole_payload_patch(db):
    on = app_today()
    batch = propose_json_batch(
        db,
        source_label="Stale Diff Test",
        items=[
            {"entity_type": "ratio_group", "payload": {"group_key": "core_equity", "target_pct": 52}},
            {"entity_type": "asset_thesis", "payload": {"asset_id": "DEMO_FUND_B", "thesis_summary": "A", "invalidation_criteria": "B"}},
        ],
        today=on,
    )
    bid = batch["batch_id"]
    item0, item1 = batch["items"][0], batch["items"][1]

    # Owner deliberately unchecks item1
    patched = patch_proposal_item(db, bid, item1["id"], fields_set={"selected"}, selected=False, today=on)
    assert patched["item"]["selected"] is False
    token_before = patched["batch"]["review_token"]

    # Live DB changes behind the owner's back -> apply MUST refuse with 409 ERR_APPLY_STALE_DIFF!
    db.execute("UPDATE ratio_groups SET target_pct = 51.00 WHERE group_key = 'core_equity'")
    with pytest.raises(ApplyStaleDiffError):
        apply_proposal_batch(db, bid, review_token=token_before, today=on)

    # Refresh GET returns fresh review_token AND preserves monotonic selected=False on item1!
    refreshed = get_batch_detail(db, bid, today=on)
    assert refreshed["review_token"] != token_before
    assert refreshed["items"][1]["selected"] is False

    # Retry apply with fresh review_token succeeds; item1 stays skipped -> partially_applied
    res = apply_proposal_batch(db, bid, review_token=refreshed["review_token"], today=on)
    assert res["applied_count"] == 1 and res["skipped_count"] == 1
    assert res["batch"]["status"] == "partially_applied"

    # Undo of partially_applied batch reverts ONLY status='applied' items (item1 stays skipped)
    undone = undo_proposal_batch(db, bid)
    assert undone["reverted_count"] == 1
    statuses = {it["id"]: it["status"] for it in undone["batch"]["items"]}
    assert statuses[item0["id"]] == "undone"
    assert statuses[item1["id"]] == "skipped"


def test_same_second_edit_hash_detection_cross_refs_and_force_undo(db):
    on = app_today()
    batch = propose_json_batch(
        db,
        source_label="Undo Guards",
        items=[
            {"entity_type": "obligation", "payload": {"title": "Parent Ob", "category": "review_calendar", "due_date": (on + timedelta(days=20)).isoformat()}},
            {"entity_type": "cash_earmark", "payload": {"name": "New Earmark", "purpose": "Pool", "category": "deployment_pool", "allocation_mode": "fixed_amount", "amount": 5000, "currency": "CNY"}},
            {"entity_type": "ratio_group", "payload": {"group_key": "core_equity", "target_pct": 53}},
        ],
        today=on,
    )
    applied = apply_proposal_batch(db, batch["batch_id"], review_token=batch["review_token"], today=on)
    refs = {r["entity_type"]: r for r in applied["applied_refs"]}
    ob_id = refs["obligation"]["primary_key"]["id"]
    em_id = refs["cash_earmark"]["primary_key"]["id"]

    # 1. Same-second edit without changing updated_at -> post_apply_hash STILL detects modification!
    db.execute("UPDATE ratio_groups SET notes = 'Sneaky same-second edit' WHERE group_key = 'core_equity'")
    # 2. Cross-entity references: child obligation, earmark->obligation, exemption->earmark & obligation
    child_ob = obligations.create_obligation(
        db, {"title": "Child Ob", "category": "review_calendar", "due_date": (on + timedelta(days=40)).isoformat()}, today=on
    )
    db.execute("UPDATE obligations SET parent_obligation_id = ? WHERE id = ?", [ob_id, child_ob["id"]])
    ext_em = earmarks.create_cash_earmark(
        db, {"name": "Ext Em", "purpose": "P", "category": "other", "allocation_mode": "fixed_amount", "amount": 1000, "currency": "CNY", "obligation_id": ob_id}
    )
    ext_ex = exemptions.create_deviation_exemption(
        db, {"asset_class": "Cash", "direction": "any", "reason_code": "other", "reason_note": "Ref", "max_exempt_drift_pp": 5, "earmark_id": em_id, "obligation_id": ob_id}, today=on
    )

    with pytest.raises(UndoConcurrentEditError) as exc:
        undo_proposal_batch(db, batch["batch_id"], force=False)
    kinds = {(c["entity_type"], c["conflict_kind"]) for c in exc.value.conflicts}
    assert ("ratio_group", "modified_since_apply") in kinds
    assert ("obligation", "referenced_by_live_rule") in kinds
    assert ("cash_earmark", "referenced_by_live_rule") in kinds
    ob_conflict = next(c for c in exc.value.conflicts if c["entity_type"] == "obligation" and c["conflict_kind"] == "referenced_by_live_rule")
    assert f"obligation:{child_ob['id']}" in ob_conflict["referencing_entities"]
    assert f"cash_earmark:{ext_em['id']}" in ob_conflict["referencing_entities"]
    assert f"deviation_exemption:{ext_ex['id']}" in ob_conflict["referencing_entities"]

    # Delete core_equity to also test skipped_deleted_count under force=True
    db.execute("DELETE FROM ratio_groups WHERE group_key = 'core_equity'")
    forced = undo_proposal_batch(db, batch["batch_id"], force=True, reason="Owner override")
    assert forced["skipped_deleted_count"] == 1
    assert forced["reverted_count"] == 2
    assert any("undo_forced_delete_with_references" in w for w in forced["warnings"])
    assert any("undo_skipped_deleted_row" in w for w in forced["warnings"])


def test_preflight_cap_rollback_single_item_delete_and_discard(db):
    on = app_today()
    # Conflicting duplicate pair -> delete one item resolves conflict on the surviving sibling!
    b = propose_json_batch(
        db,
        source_label="Conflict Pair",
        items=[
            {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 50000, "fixed_currency": "CNY"}},
            {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 60000, "fixed_currency": "CNY"}},
        ],
        today=on,
    )
    assert all(it["diff_action"] == "conflict" for it in b["items"])
    del_res = delete_proposal_item(db, b["batch_id"], b["items"][0]["id"], today=on)
    assert len(del_res["batch"]["items"]) == 1
    assert del_res["batch"]["items"][0]["diff_action"] == "update"
    assert del_res["batch"]["items"][0]["validation_errors"] == []
    # Monotonic: surviving item was False when conflicted, stays False until owner checks it
    assert del_res["batch"]["items"][0]["selected"] is False

    # Discard touches zero live tables
    disc = discard_proposal_batch(db, b["batch_id"], reason="Not needed")
    assert disc["status"] == "discarded" and disc["discard_reason"] == "Not needed"

    # MAX_GROUPS=20 preflight rollback: 1 group exists -> 20 creates must fail preflight with 0 live rows added
    rg_items = [
        {"entity_type": "ratio_group", "payload": {
            "group_key": f"g_{i}", "name": f"G {i}", "target_pct": 4, "buy_below_pct": 3, "sell_above_pct": 5, "match_asset_ids": ["DEMO_EQ_A"]
        }} for i in range(20)
    ]
    b_cap = propose_json_batch(db, source_label="Cap", items=rg_items, today=on)
    all_ids = [it["id"] for it in b_cap["items"]]
    with pytest.raises(ApplyPreflightError):
        apply_proposal_batch(db, b_cap["batch_id"], review_token=b_cap["review_token"], item_ids=all_ids, today=on)
    assert db.execute("SELECT COUNT(*) FROM ratio_groups").fetchone()[0] == 1


def test_blocker1_invalid_patch_and_json_staging_preserve_surrogate_target_id_pin_and_applied_filter(db):
    from src.services.memo_import.queue import list_batches

    on = app_today()
    ob_id = int(db.execute("SELECT id FROM obligations WHERE title = 'Quarterly Tax Reserve'").fetchone()[0])

    # 1. JSON item staged with target_id and invalid field preserves target_key = id:<ob_id>
    b_inv = propose_json_batch(
        db,
        source_label="Invalid Pin Stage",
        items=[{
            "entity_type": "obligation",
            "target_id": ob_id,
            "payload": {"title": "Renamed Tax", "category": "hard_deadline", "due_date": "not-a-date"},
        }],
        today=on,
    )
    it = b_inv["items"][0]
    assert it["diff_action"] == "conflict" and it["target_key"] == f"id:{ob_id}"

    # 2. Invalid PATCH on a pinned obligation keeps id:<ob_id>, then fixed PATCH stays update (NOT create)!
    bad_patch = patch_proposal_item(
        db, b_inv["batch_id"], it["id"],
        fields_set={"payload"},
        payload={"title": "", "category": "hard_deadline", "due_date": (on + timedelta(days=10)).isoformat()},
        today=on,
    )
    assert bad_patch["item"]["diff_action"] == "conflict"
    assert bad_patch["item"]["target_key"] == f"id:{ob_id}"

    fixed_patch = patch_proposal_item(
        db, b_inv["batch_id"], it["id"],
        fields_set={"payload", "selected"},
        payload={"title": "Completely Renamed Tax", "category": "hard_deadline", "due_date": (on + timedelta(days=10)).isoformat()},
        selected=True,
        today=on,
    )
    assert fixed_patch["item"]["target_key"] == f"id:{ob_id}"
    assert fixed_patch["item"]["diff_action"] == "update"

    # 3. list_batches(status="applied") includes partially_applied batches so Undo is reachable
    b_part = propose_json_batch(
        db,
        source_label="Partial",
        items=[
            {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 42000, "fixed_currency": "CNY"}},
            {"entity_type": "asset_thesis", "payload": {"asset_id": "DEMO_FUND_B", "thesis_summary": "A", "invalidation_criteria": "B"}},
        ],
        today=on,
    )
    patch_proposal_item(db, b_part["batch_id"], b_part["items"][1]["id"], fields_set={"selected"}, selected=False, today=on)
    fresh_part = get_batch_detail(db, b_part["batch_id"], today=on)
    apply_proposal_batch(db, b_part["batch_id"], review_token=fresh_part["review_token"], today=on)

    applied_list = list_batches(db, status="applied")
    assert any(x["batch_id"] == b_part["batch_id"] and x["status"] == "partially_applied" for x in applied_list["batches"])
