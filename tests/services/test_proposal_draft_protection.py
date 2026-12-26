"""A stored draft never undoes a manual edit, and an undo never leaves a link to a deleted row (audit v0.8.0 4.x, H5)."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from src.database.connector import DatabaseConnector
from src.mcp import proposals
from src.mcp._proposal_fields import read_submitted_keys
from src.mcp.proposals import create_proposal_batch
from src.services.light_ledger.clock import app_today
from src.services.memo_import import ApplyPreflightError, ApplyStaleDiffError, UndoConcurrentEditError
from src.services.memo_import._parser_helpers import ExtractedItem
from src.services.memo_import.applier import apply_proposal_batch
from src.services.memo_import.draft_merge import UNRECORDED_FIELDS
from src.services.memo_import.parser import ExtractionResult, preflight_and_prepare, stage_parsed_batch
from src.services.memo_import.queue import get_batch_detail
from src.services.memo_import.queue_mutations import bulk_select_items, patch_proposal_item, propose_json_batch
from src.services.memo_import.undo import undo_proposal_batch
from src.services.watchers import earmarks, exemptions, obligations
from tests.mcp._fixture import build_mcp_db

ON = app_today()


@pytest.fixture
def db(tmp_path):
    with DatabaseConnector(str(build_mcp_db(tmp_path))) as conn:
        conn.execute("UPDATE ratio_groups SET target_pct = 10, buy_below_pct = 8, sell_above_pct = 12, "
                     "exception_low_pct = NULL, exception_high_pct = NULL WHERE group_key = 'core_equity'")
        yield conn


def _band(db):
    return tuple(float(v) for v in db.execute(
        "SELECT target_pct, sell_above_pct FROM ratio_groups WHERE group_key = 'core_equity'").fetchone())


def _json_draft(db, payload, entity_type="ratio_group", **extra):
    return propose_json_batch(db, items=[{"entity_type": entity_type, "payload": payload, **extra}], today=ON)["batch_id"]


def _mcp_draft(db, payload):
    return create_proposal_batch(
        db, source_label="Agent", items=[{"entity_type": "ratio_group", "payload": payload}], today=ON)["batch_id"]


def _memo_draft(db, payload):
    prepared = preflight_and_prepare(db, [{"filename": f"{ON.isoformat()}-a.md", "content": "# A\n\nBody"}], today=ON)
    item = ExtractedItem(entity_type="ratio_group", payload=payload, source_excerpt=None, source_file=prepared.file_specs[0].filename,
                         file_index=0, memo_date=ON, seq=0, warnings=[])
    extracted = ExtractionResult([item], [], 0, {"model_used": "demo"}, [])
    return stage_parsed_batch(db, prepared, extracted)["batch_id"]


def _apply(db, batch_id, **kwargs):
    return apply_proposal_batch(db, batch_id, review_token=get_batch_detail(db, batch_id, today=ON)["review_token"],
                                today=ON, **kwargs)


def _forget_fields(db, batch_id):
    """Turn a batch into one staged by v0.8.0."""
    db.execute("UPDATE strategy_proposal_batches SET run_meta_json = NULL WHERE id = ?", [batch_id])


# ── Submitted fields only ────────────────────────────────────────────────────

@pytest.mark.parametrize("stage", [_json_draft, _mcp_draft, _memo_draft])
def test_reopened_draft_keeps_a_later_manual_edit(db, stage):
    """The audit scenario: draft 10 -> 11, then the owner moves the sell line 12 -> 15, then applies the draft."""
    batch_id = stage(db, {"group_key": "core_equity", "target_pct": 11})
    db.execute("UPDATE ratio_groups SET sell_above_pct = 15 WHERE group_key = 'core_equity'")

    detail = get_batch_detail(db, batch_id, today=ON)
    item = detail["items"][0]
    assert item["field_diffs"] == [{"field": "target_pct", "before": 10.0, "after": 11.0}]
    assert item["payload"]["sell_above_pct"] == 15.0
    assert item["selected"] is True and UNRECORDED_FIELDS not in item["warnings"]

    _apply(db, batch_id, item_ids=[item["id"]])
    assert _band(db) == (11.0, 15.0)


def test_fields_are_recorded_per_item_and_stay_private(db):
    batch_id = _memo_draft(db, {"group_key": "core_equity", "target_pct": 11})
    detail = get_batch_detail(db, batch_id, today=ON)
    assert read_submitted_keys(db, batch_id) == {detail["items"][0]["id"]: ["group_key", "target_pct"]}
    assert detail["run_meta"] == {"model_used": "demo"}
    json_batch = get_batch_detail(db, _json_draft(db, {"group_key": "core_equity", "target_pct": 11}), today=ON)
    assert json_batch["run_meta"] is None
    assert "_item_submitted_keys" not in json.dumps(json_batch) and "submitted_keys" not in json_batch["items"][0]


def test_live_change_after_review_is_refused_then_kept(db):
    batch_id = _json_draft(db, {"group_key": "core_equity", "target_pct": 11})
    token = get_batch_detail(db, batch_id, today=ON)["review_token"]
    db.execute("UPDATE ratio_groups SET sell_above_pct = 15 WHERE group_key = 'core_equity'")
    with pytest.raises(ApplyStaleDiffError):
        apply_proposal_batch(db, batch_id, review_token=token, today=ON)
    assert _band(db) == (10.0, 12.0 + 3.0)
    _apply(db, batch_id)
    assert _band(db) == (11.0, 15.0)


def test_mode_switch_still_clears_the_old_fields_after_a_live_change(db):
    earmark = earmarks.create_cash_earmark(db, {
        "name": "Pool", "purpose": "p", "category": "other", "allocation_mode": "fixed_amount",
        "amount": 100, "currency": "CNY"})
    batch_id = _json_draft(db, {"allocation_mode": "linked_asset_shares", "asset_id": "DEMO_EQ_A", "shares": 1},
                           entity_type="cash_earmark", target_id=earmark["id"])
    db.execute("UPDATE cash_earmarks SET amount = 250, purpose = 'edited by hand' WHERE id = ?", [earmark["id"]])
    payload = get_batch_detail(db, batch_id, today=ON)["items"][0]["payload"]
    assert (payload["amount"], payload["currency"], payload["purpose"]) == (None, None, "edited by hand")


# ── Inline edits ─────────────────────────────────────────────────────────────

def test_inline_edit_adds_only_the_changed_field(db):
    batch_id = _json_draft(db, {"group_key": "core_equity", "target_pct": 11})
    item = get_batch_detail(db, batch_id, today=ON)["items"][0]
    # The review page sends the whole payload it shows, with one field changed.
    patch_proposal_item(db, batch_id, item["id"], fields_set={"payload"},
                        payload={**item["payload"], "buy_below_pct": 7}, today=ON)
    assert read_submitted_keys(db, batch_id)[item["id"]] == ["buy_below_pct", "group_key", "target_pct"]
    db.execute("UPDATE ratio_groups SET sell_above_pct = 15, buy_below_pct = 9 WHERE group_key = 'core_equity'")
    _apply(db, batch_id)
    assert _band(db) == (11.0, 15.0)
    assert float(db.execute("SELECT buy_below_pct FROM ratio_groups WHERE group_key = 'core_equity'").fetchone()[0]) == 7.0


@pytest.mark.parametrize("edited_fields, expected_sell", [(None, 15.0), (["target_pct"], 15.0),
                                                         (["target_pct", "sell_above_pct"], 12.0)])
def test_edit_from_a_page_opened_before_the_live_change(db, edited_fields, expected_sell):
    """An old page echoes sell line 12. Only an explicit ``edited_fields`` entry makes that an edit."""
    batch_id = _json_draft(db, {"group_key": "core_equity", "target_pct": 11})
    old_page = get_batch_detail(db, batch_id, today=ON)["items"][0]
    db.execute("UPDATE ratio_groups SET sell_above_pct = 15 WHERE group_key = 'core_equity'")
    res = patch_proposal_item(db, batch_id, old_page["id"], fields_set={"payload"}, edited_fields=edited_fields,
                              payload={**old_page["payload"], "target_pct": 11.5}, today=ON)
    assert res["item"]["payload"]["sell_above_pct"] == expected_sell
    _apply(db, batch_id)
    assert _band(db) == (11.5, expected_sell)


# ── Drafts from before fields were recorded ──────────────────────────────────

def _legacy_draft(db):
    batch_id = _json_draft(db, {"group_key": "core_equity", "target_pct": 11})
    _forget_fields(db, batch_id)
    db.execute("UPDATE ratio_groups SET sell_above_pct = 15 WHERE group_key = 'core_equity'")
    return batch_id


def test_old_draft_is_flagged_unselected_and_cannot_be_applied(db):
    batch_id = _legacy_draft(db)
    detail = get_batch_detail(db, batch_id, today=ON)
    item = detail["items"][0]
    assert item["selected"] is False and UNRECORDED_FIELDS in item["warnings"]
    assert {d["field"] for d in item["field_diffs"]} == {"target_pct", "sell_above_pct"}

    with pytest.raises(ApplyPreflightError) as refused:
        _apply(db, batch_id, item_ids=[item["id"]])
    assert refused.value.extra["failed_items"][0]["validation_errors"] == [UNRECORDED_FIELDS]
    assert bulk_select_items(db, batch_id, selected=True, today=ON)["items"][0]["selected"] is False
    assert bulk_select_items(db, batch_id, selected=True, item_ids=[item["id"]], today=ON)["items"][0]["selected"] is False
    assert _band(db) == (10.0, 15.0)


def test_ticking_an_old_draft_confirms_exactly_what_is_shown(db):
    batch_id = _legacy_draft(db)
    item = get_batch_detail(db, batch_id, today=ON)["items"][0]
    ticked = patch_proposal_item(db, batch_id, item["id"], fields_set={"selected"}, selected=True, today=ON)["item"]
    assert ticked["selected"] is True and UNRECORDED_FIELDS not in ticked["warnings"]
    db.execute("UPDATE ratio_groups SET notes = 'typed later' WHERE group_key = 'core_equity'")
    _apply(db, batch_id)
    assert _band(db) == (11.0, 12.0)  # both differences were on screen when the owner ticked it
    assert db.execute("SELECT notes FROM ratio_groups WHERE group_key = 'core_equity'").fetchone()[0] == "typed later"


def test_editing_an_old_draft_does_not_confirm_it(db):
    batch_id = _legacy_draft(db)
    item = get_batch_detail(db, batch_id, today=ON)["items"][0]
    edited = patch_proposal_item(db, batch_id, item["id"], fields_set={"payload"},
                                 payload={**item["payload"], "target_pct": 11.5}, today=ON)["item"]
    assert edited["selected"] is False and UNRECORDED_FIELDS in edited["warnings"]
    assert read_submitted_keys(db, batch_id) == {}


def test_old_draft_of_a_new_row_needs_no_confirmation(db):
    batch_id = _json_draft(db, {"group_key": "metal_basket", "name": "Metal", "target_pct": 7, "buy_below_pct": 5,
                                "sell_above_pct": 9, "match_asset_ids": ["DEMO_FUND_B"]})
    _forget_fields(db, batch_id)
    item = get_batch_detail(db, batch_id, today=ON)["items"][0]
    assert item["diff_action"] == "create" and item["selected"] is True and UNRECORDED_FIELDS not in item["warnings"]


# ── review_token covers the ticks ────────────────────────────────────────────

def test_review_token_changes_with_a_tick_from_another_tab(db):
    batch_id = propose_json_batch(db, today=ON, items=[
        {"entity_type": "ratio_group", "payload": {"group_key": "core_equity", "target_pct": 11}},
        {"entity_type": "asset_thesis",
         "payload": {"asset_id": "DEMO_FUND_B", "thesis_summary": "A", "invalidation_criteria": "B"}},
    ])["batch_id"]
    first_tab = get_batch_detail(db, batch_id, today=ON)
    patch_proposal_item(db, batch_id, first_tab["items"][1]["id"], fields_set={"selected"}, selected=False, today=ON)
    with pytest.raises(ApplyStaleDiffError):
        apply_proposal_batch(db, batch_id, review_token=first_tab["review_token"], today=ON)
    assert _band(db)[0] == 10.0


# ── Undo ─────────────────────────────────────────────────────────────────────

def _obligation(db, title="Linked deadline", **extra):
    return obligations.create_obligation(db, {
        "title": title, "category": "review_calendar", "due_date": (ON + timedelta(days=20)).isoformat(), **extra,
    }, today=ON)["id"]


def _conflicts(db, batch_id, kind="restores_missing_reference"):
    with pytest.raises(UndoConcurrentEditError) as refused:
        undo_proposal_batch(db, batch_id)
    return [c for c in refused.value.extra["conflicts"] if c["conflict_kind"] == kind]


def test_undo_refuses_to_restore_a_link_to_a_deleted_obligation(db):
    obligation_id = _obligation(db)
    earmark = earmarks.create_cash_earmark(db, {
        "name": "Linked pool", "purpose": "p", "category": "other", "allocation_mode": "fixed_amount",
        "amount": 100, "currency": "CNY", "obligation_id": obligation_id})
    batch_id = _json_draft(db, {"obligation_id": None, "amount": 200}, entity_type="cash_earmark", target_id=earmark["id"])
    _apply(db, batch_id)
    obligations.delete_obligation(db, obligation_id)

    [conflict] = _conflicts(db, batch_id)
    assert conflict["referencing_entities"] == [f"obligation:{obligation_id}"]

    undone = undo_proposal_batch(db, batch_id, force=True)
    row = db.execute("SELECT amount, obligation_id FROM cash_earmarks WHERE id = ?", [earmark["id"]]).fetchone()
    assert (float(row[0]), row[1]) == (100.0, None)
    assert any(w.startswith("undo_cleared_missing_reference:cash_earmark") for w in undone["warnings"])


def test_undo_restores_a_link_whose_target_still_exists(db):
    obligation_id = _obligation(db)
    earmark = earmarks.create_cash_earmark(db, {
        "name": "Linked pool", "purpose": "p", "category": "other", "allocation_mode": "fixed_amount",
        "amount": 100, "currency": "CNY", "obligation_id": obligation_id})
    batch_id = _json_draft(db, {"obligation_id": None}, entity_type="cash_earmark", target_id=earmark["id"])
    _apply(db, batch_id)
    undo_proposal_batch(db, batch_id)
    assert db.execute("SELECT obligation_id FROM cash_earmarks WHERE id = ?", [earmark["id"]]).fetchone()[0] == obligation_id


def test_undo_of_a_new_ratio_group_an_obligation_still_names(db):
    batch_id = _json_draft(db, {"group_key": "metal_basket", "name": "Metal", "target_pct": 7, "buy_below_pct": 5,
                                "sell_above_pct": 9, "match_asset_ids": ["DEMO_FUND_B"]})
    _apply(db, batch_id)
    obligation_id = _obligation(db, group_key="metal_basket")

    [conflict] = _conflicts(db, batch_id)
    assert conflict["entity_type"] == "ratio_group"
    assert conflict["referencing_entities"] == [f"obligation:{obligation_id}"]

    undo_proposal_batch(db, batch_id, force=True)
    assert db.execute("SELECT COUNT(*) FROM ratio_groups WHERE group_key = 'metal_basket'").fetchone()[0] == 0
    assert db.execute("SELECT group_key FROM obligations WHERE id = ?", [obligation_id]).fetchone()[0] is None


def test_undo_of_a_group_and_the_obligation_created_with_it_has_no_conflict(db):
    batch_id = propose_json_batch(db, today=ON, items=[
        {"entity_type": "ratio_group", "payload": {"group_key": "metal_basket", "name": "Metal", "target_pct": 7,
                                                   "buy_below_pct": 5, "sell_above_pct": 9,
                                                   "match_asset_ids": ["DEMO_FUND_B"]}},
        {"entity_type": "obligation", "payload": {"title": "Metal review", "category": "review_calendar",
                                                  "due_date": (ON + timedelta(days=9)).isoformat(),
                                                  "group_key": "metal_basket"}},
    ])["batch_id"]
    _apply(db, batch_id)
    assert undo_proposal_batch(db, batch_id)["reverted_count"] == 2


def test_forced_undo_switches_off_an_exemption_whose_earmark_is_gone(db):
    """Without its earmark link the exemption would silence drift alerts unconditionally."""
    earmark_id = earmarks.create_cash_earmark(db, {
        "name": "Staging", "purpose": "p", "category": "staging_pool", "allocation_mode": "fixed_amount",
        "amount": 100, "currency": "CNY"})["id"]
    exemption_id = exemptions.create_deviation_exemption(db, {
        "asset_class": "Equity", "direction": "overweight", "reason_code": "earmarked_staging_pool",
        "reason_note": "n", "max_exempt_drift_pp": 5, "earmark_id": earmark_id}, today=ON)["id"]
    batch_id = _json_draft(db, {"earmark_id": None}, entity_type="deviation_exemption", target_id=exemption_id)
    _apply(db, batch_id)
    earmarks.delete_cash_earmark(db, earmark_id)
    assert _conflicts(db, batch_id)
    undo_proposal_batch(db, batch_id, force=True)
    assert db.execute("SELECT earmark_id, is_active FROM deviation_exemptions WHERE id = ?",
                      [exemption_id]).fetchone() == (None, False)


def test_applied_batches_are_never_pruned(db, monkeypatch):
    monkeypatch.setattr(proposals, "MAX_TERMINAL_PROPOSAL_BATCHES", 1)
    batch_id = _json_draft(db, {"group_key": "core_equity", "target_pct": 11})
    _apply(db, batch_id)
    db.execute("UPDATE strategy_proposal_batches SET created_at = TIMESTAMP '2020-01-01 00:00:00' WHERE id = ?", [batch_id])
    for n in range(4):
        db.execute("INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, status, item_count) "
                   "VALUES (?, 'mcp_agent', 'Old', ?, 0)", [f"old-{n}", "discarded" if n % 2 else "undone"])
    _json_draft(db, {"group_key": "core_equity", "target_pct": 11.5})
    left = dict(db.execute("SELECT status, COUNT(*) FROM strategy_proposal_batches GROUP BY status").fetchall())
    assert left == {"applied": 1, "pending_review": 1, **{s: 1 for s in ("discarded", "undone") if s in left}}
    assert left.get("discarded", 0) + left.get("undone", 0) == 1
    assert undo_proposal_batch(db, batch_id)["reverted_count"] == 1
    assert _band(db)[0] == 10.0
