"""Comprehensive tests for V236 draft-only strategy proposals (all 7 entities, rules, caps, zero live writes)."""
from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest

from src.database.connector import DatabaseConnector
from src.mcp.proposals import (
    MAX_PENDING_PROPOSAL_BATCHES,
    MAX_PROPOSAL_ITEMS_PER_BATCH,
    MAX_TERMINAL_PROPOSAL_BATCHES,
    ProposalLimitError,
    ProposalValidationError,
    create_proposal_batch,
    list_proposal_batches,
)
from src.services.light_ledger.clock import app_today
from tests.mcp._fixture import build_mcp_db

REPO_ROOT = Path(__file__).resolve().parents[2]
LIVE_BUSINESS_TABLES = (
    "holdings",
    "transactions",
    "portfolio_denominator_settings",
    "ratio_groups",
    "valuation_anchors",
    "obligations",
    "cash_earmarks",
    "asset_theses",
    "deviation_exemptions",
    "valuation_reviews",
    "trade_logs",
    "strategy_memos",
)


@pytest.fixture
def db(tmp_path):
    path = build_mcp_db(tmp_path)
    with DatabaseConnector(str(path)) as conn:
        yield conn


def _live_snapshot(conn):
    return {t: conn.execute(f"SELECT * FROM {t}").fetchall() for t in LIVE_BUSINESS_TABLES}


def test_all_seven_entity_types_create_update_duplicate_skip_and_zero_live_writes(db):
    on = app_today()
    before_live = _live_snapshot(db)

    # Create + update + duplicate_skip across all 7 entities
    items = [
        # 1. emergency_fund: update existing fixed_amount 40,000 -> 50,000
        {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 50000, "fixed_currency": "CNY"}},
        # 2. ratio_group: create new + duplicate_skip existing
        {
            "entity_type": "ratio_group",
            "payload": {
                "group_key": "metal_basket", "name": "Metal Basket", "target_pct": 20,
                "buy_below_pct": 15, "sell_above_pct": 25, "match_asset_ids": ["DEMO_FUND_B"],
            },
        },
        # 3. valuation_anchor: create new
        {
            "entity_type": "valuation_anchor",
            "payload": {"ticker": "DEMO-B", "metric": "pb_ratio", "invalidation_threshold": 2.5, "recovery_threshold": 1.2},
        },
        # 4. obligation: duplicate_skip existing (default_remind preserved from existing = 14)
        {
            "entity_type": "obligation",
            "payload": {
                "title": "Quarterly Tax Reserve", "category": "hard_deadline",
                "due_date": (on + timedelta(days=5)).isoformat(), "asset_id": "DEMO_CASH_A",
            },
        },
        # 5. cash_earmark: update existing matched by name (default_status preserved = active)
        {
            "entity_type": "cash_earmark",
            "payload": {
                "name": "Dry Powder Pool", "purpose": "Updated purpose", "category": "deployment_pool",
                "allocation_mode": "fixed_amount", "amount": 30000, "currency": "CNY",
            },
        },
        # 6. asset_thesis: omitted next_review_date with cadence=90 on later day -> duplicate_skip!
        {
            "entity_type": "asset_thesis",
            "payload": {
                "asset_id": "DEMO_EQ_A", "thesis_summary": "Broad index compounding",
                "invalidation_criteria": "Tracking error > 1%", "exit_plan": "Trim above band",
                "review_cadence_days": 90, "anchor_ticker": "ACME",
            },
        },
        # 7. deviation_exemption: renew expired active Equity exemption -> update!
        {
            "entity_type": "deviation_exemption",
            "payload": {
                "asset_class": "Equity", "direction": "overweight", "max_exempt_drift_pp": 10.0,
                "reason_code": "strategic_transition", "reason_note": "Renewed transition",
                "expires_on": (on + timedelta(days=90)).isoformat(),
            },
        },
    ]

    batch = create_proposal_batch(db, source_label="Advisor Session", summary="7-entity check", items=items, today=on)
    assert batch["requires_human_confirmation"] is True
    assert batch["status"] == "pending_review"
    actions = {it["entity_type"]: it["diff_action"] for it in batch["items"]}
    assert actions == {
        "emergency_fund": "update",
        "ratio_group": "create",
        "valuation_anchor": "create",
        "obligation": "duplicate_skip",
        "cash_earmark": "update",
        "asset_thesis": "duplicate_skip",
        "deviation_exemption": "update",
    }
    assert batch["counts"] == {"total": 7, "create": 2, "update": 3, "duplicate_skip": 2, "conflict": 0}
    # duplicate_skip must default to selected=False; create/update selected=True
    for it in batch["items"]:
        assert it["selected"] is (it["diff_action"] in ("create", "update"))

    # ZERO mutations to any live business table!
    assert _live_snapshot(db) == before_live


def test_obligation_snooze_guard_and_target_not_found_conflict(db):
    on = app_today()
    ob_id = db.execute("SELECT id FROM obligations WHERE title = 'Quarterly Tax Reserve'").fetchone()[0]
    db.execute(
        "UPDATE obligations SET status = 'snoozed', snoozed_until = ? WHERE id = ?",
        [on + timedelta(days=10), ob_id],
    )
    with pytest.raises(ProposalValidationError) as exc_info:
        create_proposal_batch(
            db,
            source_label="Snooze Guard Test",
            items=[{
                "entity_type": "obligation",
                "target_id": ob_id,
                "payload": {
                    "title": "Quarterly Tax Reserve", "category": "hard_deadline",
                    "due_date": (on + timedelta(days=5)).isoformat(),
                },
            }],
            today=on,
        )
    assert exc_info.value.details[0]["error_codes"] == ["obligation_snooze_past_deadline"]
    assert db.execute("SELECT COUNT(*) FROM strategy_proposal_batches").fetchone()[0] == 0

    # Non-existent target_id stages as conflict (target_not_found) with selected=False
    conflict_batch = create_proposal_batch(
        db,
        source_label="Conflict Test",
        items=[{
            "entity_type": "cash_earmark",
            "target_id": 999999,
            "payload": {
                "name": "Missing", "purpose": "Test", "category": "other",
                "allocation_mode": "fixed_amount", "amount": 5000, "currency": "CNY",
            },
        }],
        today=on,
    )
    assert conflict_batch["items"][0]["diff_action"] == "conflict"
    assert conflict_batch["items"][0]["selected"] is False
    assert "target_not_found" in conflict_batch["items"][0]["validation_errors"]


def test_intra_batch_duplicates_and_conflicts_and_ratio_group_cap(db):
    on = app_today()
    # Identical copies -> first create, second duplicate_skip
    same = {
        "entity_type": "asset_thesis",
        "payload": {"asset_id": "DEMO_FUND_B", "thesis_summary": "Core CN", "invalidation_criteria": "Break"},
    }
    b1 = create_proposal_batch(db, source_label="Dup Same", items=[same, same], today=on)
    assert [it["diff_action"] for it in b1["items"]] == ["create", "duplicate_skip"]
    assert [it["selected"] for it in b1["items"]] == [True, False]

    # Conflicting copies -> BOTH conflict + duplicate_in_batch
    b2 = create_proposal_batch(
        db,
        source_label="Dup Conflict",
        items=[
            {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 50000, "fixed_currency": "CNY"}},
            {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 60000, "fixed_currency": "CNY"}},
        ],
        today=on,
    )
    assert all(it["diff_action"] == "conflict" and not it["selected"] for it in b2["items"])
    assert all("duplicate_in_batch" in it["validation_errors"] for it in b2["items"])

    # Fill up to 20 ratio groups -> 20th creates, 21st conflicts with ratio_group_limit_reached
    # Seed already has 1 group ('core_equity'), so 19 new fit and 20th new exceeds MAX_GROUPS=20
    rg_items = [
        {
            "entity_type": "ratio_group",
            "payload": {
                "group_key": f"grp_{i}", "name": f"Group {i}", "target_pct": 5,
                "buy_below_pct": 4, "sell_above_pct": 6, "match_asset_ids": ["DEMO_EQ_A"],
            },
        }
        for i in range(20)
    ]
    b3 = create_proposal_batch(db, source_label="Group Cap", items=rg_items, today=on)
    assert sum(1 for it in b3["items"] if it["diff_action"] == "create") == 19
    assert b3["items"][-1]["diff_action"] == "conflict"
    assert "ratio_group_limit_reached" in b3["items"][-1]["validation_errors"]


def test_strict_validation_writes_zero_rows_and_rule25_caps_and_retention(db):
    on = app_today()
    with pytest.raises(ProposalValidationError):
        create_proposal_batch(
            db,
            source_label="Invalid",
            items=[{"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": -100, "fixed_currency": "CNY"}}],
            today=on,
        )
    assert db.execute("SELECT COUNT(*) FROM strategy_proposal_batches").fetchone()[0] == 0

    # > 50 items cap
    one = {"entity_type": "emergency_fund", "payload": {"mode": "unset"}}
    with pytest.raises(ProposalLimitError, match="50"):
        create_proposal_batch(db, source_label="Too Many", items=[one] * (MAX_PROPOSAL_ITEMS_PER_BATCH + 1), today=on)

    # > 256 KiB payload cap
    big_items = [
        {
            "entity_type": "asset_thesis",
            "payload": {"asset_id": f"DEMO_{i}", "thesis_summary": "x" * 900, "invalidation_criteria": "y" * 900, "exit_plan": "z" * 900},
            "source_excerpt": "q" * 400,
        }
        for i in range(50)
    ]
    # Ensure oversized payload (> 256 KiB) fails ProposalLimitError
    big_items[0]["payload"]["extra_padding"] = "p" * 200_000
    with pytest.raises(ProposalLimitError) as lim_exc:
        create_proposal_batch(db, source_label="Oversized", items=big_items, today=on)
    assert lim_exc.value.code == "proposal_payload_too_large"

    # Retention pruning: seed 205 terminal batches (including 'undone') -> pruned to 200 on insert!
    for i in range(MAX_TERMINAL_PROPOSAL_BATCHES + 5):
        st = "undone" if i % 2 == 0 else "discarded"
        bid = db.execute(
            "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, status, item_count) "
            "VALUES (?, 'mcp_agent', 'Old', ?, 1) RETURNING id",
            [f"term-{i}", st],
        ).fetchone()[0]
        db.execute(
            "INSERT INTO strategy_proposal_items (batch_id, item_index, entity_type, diff_action, payload_json, status) "
            "VALUES (?, 0, 'emergency_fund', 'create', '{}', ?)",
            [bid, st],
        )

    # Older than all of them, but applied: an applied batch must stay undoable, so pruning never touches it.
    for st in ("applied", "partially_applied"):
        db.execute(
            "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, status, item_count, created_at) "
            "VALUES (?, 'mcp_agent', 'Applied', ?, 0, TIMESTAMP '2020-01-01 00:00:00')",
            [f"kept-{st}", st],
        )

    create_proposal_batch(db, source_label="Trigger Prune", items=[one], today=on)
    terminal_left = db.execute(
        "SELECT COUNT(*) FROM strategy_proposal_batches WHERE status IN ('discarded', 'undone')"
    ).fetchone()[0]
    assert terminal_left == MAX_TERMINAL_PROPOSAL_BATCHES
    kept = db.execute("SELECT COUNT(*) FROM strategy_proposal_batches WHERE batch_key LIKE 'kept-%'").fetchone()[0]
    assert kept == 2
    # list_proposal_batches supports 'undone' status filter
    undone_list = list_proposal_batches(db, status="undone", limit=100, include_items=False)
    assert undone_list["count"] > 0 and all(b["status"] == "undone" for b in undone_list["batches"])

    # Pending queue cap: 50 pending batches -> 51st rejected with proposal_pending_queue_full
    for i in range(MAX_PENDING_PROPOSAL_BATCHES - 1):
        db.execute(
            "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, status, item_count) "
            "VALUES (?, 'mcp_agent', 'Pending', 'pending_review', 0)",
            [f"pend-{i}"],
        )
    with pytest.raises(ProposalLimitError) as q_exc:
        create_proposal_batch(db, source_label="Overflow", items=[one], today=on)
    assert q_exc.value.code == "proposal_pending_queue_full"


def test_structural_guard_src_mcp_never_writes_live_business_tables():
    """Structural proof that no module in src/mcp/ contains write SQL targeting any live business table."""
    mcp_dir = REPO_ROOT / "src" / "mcp"
    write_re = re.compile(
        r"(INSERT\s+(OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM|CREATE\s+OR\s+REPLACE\s+TABLE)\s+([a-zA-Z0-9_]+)",
        re.IGNORECASE,
    )
    allowed_tables = {"strategy_proposal_batches", "strategy_proposal_items"}
    offenders = []
    for path in sorted(mcp_dir.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in write_re.finditer(text):
            target = match.group(3).lower()
            if target not in allowed_tables:
                offenders.append(f"{path.relative_to(REPO_ROOT)}: writes {target}")
    assert not offenders, f"src/mcp/ must ONLY write V236 proposal tables; found: {offenders}"


def test_bug2b_emergency_fund_downgrade_to_unset_warns_and_unselects(db):
    from src.services.memo_import.queue import get_batch_detail
    from src.services.memo_import.queue_mutations import bulk_select_items, patch_proposal_item

    on = app_today()
    batch = create_proposal_batch(
        db, source_label="EF Downgrade Check",
        items=[{"entity_type": "emergency_fund", "payload": {"mode": "unset"}}], today=on,
    )
    it = batch["items"][0]
    assert it["diff_action"] == "update" and it["selected"] is False
    assert {"downgrades_emergency_fund_to_unset", "clears_live_value:fixed_amount", "clears_live_value:fixed_currency"} <= set(it["warnings"])

    detail = get_batch_detail(db, batch["batch_id"], today=on)
    assert detail["items"][0]["selected"] is False
    assert "downgrades_emergency_fund_to_unset" in detail["items"][0]["warnings"]
    assert bulk_select_items(db, batch["batch_id"], selected=True, today=on)["items"][0]["selected"] is False
    opted = patch_proposal_item(
        db, batch["batch_id"], detail["items"][0]["id"], fields_set={"selected"}, selected=True, today=on
    )
    assert opted["item"]["selected"] is True


def test_bug2c_ratio_group_actionable_band_diagnostics_and_engine_unchanged(db):
    from src.services import ratio_engine

    on = app_today()
    cases = [
        ({"group_key": "tgt_g", "name": "NoTarget", "buy_below_pct": 5, "sell_above_pct": 9, "match_asset_ids": ["DEMO_EQ_A"]}, "ratio_group_target_required"),
        ({"group_key": "gold_g", "name": "Gold", "target_pct": 7, "buy_below_pct": 5, "match_asset_ids": ["DEMO_EQ_A"]}, "ratio_group_sell_above_required"),
        ({"group_key": "bond_g", "name": "Bond", "target_pct": 10, "sell_above_pct": 15, "match_asset_ids": ["DEMO_EQ_A"]}, "ratio_group_buy_below_required"),
        ({"group_key": "crypto_g", "name": "Crypto", "target_pct": 5, "buy_below_pct": 3, "sell_above_pct": 10, "exception_high_pct": 8, "match_asset_ids": ["DEMO_EQ_A"]}, "ratio_group_exception_high_below_sell"),
        ({"group_key": "alt_g", "name": "Alt", "target_pct": 5, "buy_below_pct": 3, "sell_above_pct": 10, "exception_low_pct": 4, "match_asset_ids": ["DEMO_EQ_A"]}, "ratio_group_exception_low_above_buy"),
        ({"group_key": "bad_g", "name": "Bad", "target_pct": 12, "buy_below_pct": 5, "sell_above_pct": 9, "match_asset_ids": ["DEMO_EQ_A"]}, "ratio_group_bands_invalid"),
    ]
    batch = create_proposal_batch(
        db, source_label="Band Diagnostics",
        items=[{"entity_type": "ratio_group", "payload": p} for p, _ in cases],
        today=on, strict_validation=False,
    )
    for item, (_, expected_code) in zip(batch["items"], cases):
        assert item["diff_action"] == "conflict" and item["selected"] is False
        assert item["validation_errors"] == [expected_code]

    with pytest.raises(ratio_engine.RatioValidationError) as exc:
        ratio_engine.validate_group("gold_g", cases[0][0])
    assert exc.value.code == "ratio_group_bands_invalid"


def test_bug2d_active_linked_earmark_requires_held_asset_but_released_allowed(db):
    on = app_today()
    batch = create_proposal_batch(
        db, source_label="Earmark Held Check",
        items=[
            {"entity_type": "cash_earmark", "payload": {"name": "Sold Pool", "purpose": "Test", "category": "deployment_pool", "allocation_mode": "linked_asset_amount", "asset_id": "DEMO_SOLD_C", "amount": 5000, "currency": "CNY", "status": "active"}},
            {"entity_type": "cash_earmark", "payload": {"name": "Held Pool", "purpose": "Test", "category": "staging_pool", "allocation_mode": "linked_asset_shares", "asset_id": "DEMO_EQ_A", "shares": 10, "status": "active"}},
            {"entity_type": "cash_earmark", "payload": {"name": "Released Pool", "purpose": "Old", "category": "other", "allocation_mode": "linked_asset_amount", "asset_id": "DEMO_SOLD_C", "amount": 5000, "currency": "CNY", "status": "released"}},
        ],
        today=on, strict_validation=False,
    )
    unheld, held, released = batch["items"]
    assert unheld["diff_action"] == "conflict" and unheld["selected"] is False
    assert unheld["validation_errors"] == ["earmark_asset_not_held"]
    assert held["diff_action"] == "create" and held["selected"] is True and held["validation_errors"] == []
    assert released["diff_action"] == "create" and released["selected"] is True and released["validation_errors"] == []
