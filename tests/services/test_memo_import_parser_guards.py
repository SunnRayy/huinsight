"""Regression tests for Bugs 2B, 2C, and 2D in Memo Import parser, resolver, truncation, and queue detail."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from src.database.connector import DatabaseConnector
from src.services.light_ledger.clock import app_today
from src.services.memo_import._common import live_item_warnings
from src.services.memo_import._parser_helpers import load_live_references, sanitize_references
from src.services.memo_import.parser import preflight_and_prepare, run_llm_extraction, stage_parsed_batch
from src.services.memo_import.prompts import build_chunk_user_prompt
from src.services.memo_import.queue import get_batch_detail
from tests.mcp._fixture import FX_RATE, build_mcp_db


@pytest.fixture
def db(tmp_path):
    path = build_mcp_db(tmp_path)
    with DatabaseConnector(str(path)) as conn:
        yield conn


def _resp(items):
    return SimpleNamespace(
        content="{}",
        content_json={"items": items},
        model_used="gemini/gemini-2.5-flash",
        primary_model="gemini/gemini-2.5-flash",
        fallback_used=False,
        attempted_models=["gemini/gemini-2.5-flash"],
        duration_ms=50,
        usage={"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
        success=True,
        error=None,
    )


def test_bug2b_memo_parser_drops_unset_ef_always_and_redacts_live_ef_details(db):
    on = app_today()
    refs = load_live_references(db)
    ef_ref = refs["existing_rules"]["emergency_fund"]
    # Privacy: only mode & configured sent to external LLM — never fixed_amount or linked_asset_ids!
    assert ef_ref == {"mode": "fixed_amount", "configured": True}
    assert "fixed_amount" not in ef_ref and "linked_asset_ids" not in ef_ref

    class _FakeLLM:
        def complete(self, **kwargs):
            return _resp([
                {"entity_type": "emergency_fund", "payload": {"mode": "unset", "linked_asset_ids": []}},
                {
                    "entity_type": "obligation",
                    "payload": {"title": "Annual Review", "category": "review_calendar", "due_date": (on + timedelta(days=30)).isoformat()},
                },
            ])

    # 1. Dropped when live EF is configured
    prep = preflight_and_prepare(
        db, [{"filename": f"{on.isoformat()}-memo.md", "content": "# Plan\nEF TBD, check task"}], today=on
    )
    ext = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_FakeLLM)
    assert [i.entity_type for i in ext.items] == ["obligation"]
    assert "ignored_unset_emergency_fund" in ext.warnings

    # 2. ALSO dropped when live EF is currently unset!
    db.execute(
        "UPDATE portfolio_denominator_settings SET mode = 'unset', fixed_amount = NULL, "
        "fixed_currency = NULL, linked_asset_ids_json = '[]' WHERE id = 1"
    )
    refs_unset = load_live_references(db)
    assert refs_unset["existing_rules"]["emergency_fund"] == {"mode": "unset", "configured": False}
    prep2 = preflight_and_prepare(
        db, [{"filename": f"{on.isoformat()}-memo2.md", "content": "# Plan\nEF TBD, check task"}], today=on
    )
    ext2 = run_llm_extraction(prep2, db_path=db.db_path, llm_client_factory=_FakeLLM)
    assert [i.entity_type for i in ext2.items] == ["obligation"]
    assert "ignored_unset_emergency_fund" in ext2.warnings


def test_bug2b_staged_unset_becomes_downgrade_after_live_ef_configured_and_patch_unticks(db):
    from src.services import ratio_store
    from src.services.memo_import.applier import apply_proposal_batch
    from src.services.memo_import.queue_mutations import bulk_select_items, patch_proposal_item, propose_json_batch

    on = app_today()
    # Step 1: live EF starts as unset
    db.execute(
        "UPDATE portfolio_denominator_settings SET mode = 'unset', fixed_amount = NULL, "
        "fixed_currency = NULL, linked_asset_ids_json = '[]', notes = 'Old note' WHERE id = 1"
    )
    # Step 2: stage mode='unset' (with note change -> selected=True!) + a valid obligation
    staged_items = [
        {"entity_type": "emergency_fund", "payload": {"mode": "unset", "notes": "TBD"}},
        {"entity_type": "obligation", "payload": {"title": "Post-EF Check", "category": "review_calendar", "due_date": (on + timedelta(days=20)).isoformat()}},
    ]
    b1 = propose_json_batch(db, source_label="Pre-Config Batch 1", items=staged_items, today=on)
    b2 = propose_json_batch(db, source_label="Pre-Config Batch 2", items=[staged_items[0]], today=on)
    assert b1["items"][0]["selected"] is True
    assert b2["items"][0]["selected"] is True

    # Step 3: live EF gets configured to linked_assets AFTER staging!
    db.execute(
        "UPDATE portfolio_denominator_settings SET mode = 'linked_assets', "
        "linked_asset_ids_json = '[\"DEMO_CASH_A\"]', notes = 'Configured live' WHERE id = 1"
    )

    # Step 4a: GET/re-diff forces selected=False, Select All Valid keeps it unchecked, Apply skips it!
    d1 = get_batch_detail(db, b1["batch_id"], today=on)
    assert d1["items"][0]["selected"] is False
    assert "downgrades_emergency_fund_to_unset" in d1["items"][0]["warnings"]
    after_bulk = bulk_select_items(db, b1["batch_id"], selected=True, today=on)
    assert after_bulk["items"][0]["selected"] is False
    applied = apply_proposal_batch(db, b1["batch_id"], review_token=after_bulk["review_token"], today=on)
    assert applied["applied_count"] == 1 and applied["skipped_count"] == 1
    assert ratio_store.load_denominator(db).settings.mode == "linked_assets"

    # Step 4b: explicit single-item checkbox opt-in still works and sticks through GET & Apply!
    d2 = get_batch_detail(db, b2["batch_id"], today=on)
    assert d2["items"][0]["selected"] is False
    opted = patch_proposal_item(
        db, b2["batch_id"], d2["items"][0]["id"], fields_set={"selected"}, selected=True, today=on
    )
    assert opted["item"]["selected"] is True
    d2_reloaded = get_batch_detail(db, b2["batch_id"], today=on)
    assert d2_reloaded["items"][0]["selected"] is True
    applied2 = apply_proposal_batch(db, b2["batch_id"], review_token=d2_reloaded["review_token"], today=on)
    assert applied2["applied_count"] == 1
    assert ratio_store.load_denominator(db).settings.mode == "unset"

    # Polish #4: PATCH editing a ticked EF item into a downgrade unticks it unless selected=True is explicit
    db.execute(
        "UPDATE portfolio_denominator_settings SET mode = 'fixed_amount', fixed_amount = 40000, "
        "fixed_currency = 'CNY', linked_asset_ids_json = '[]' WHERE id = 1"
    )
    b3 = propose_json_batch(
        db,
        source_label="Edit To Downgrade",
        items=[{"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 50000, "fixed_currency": "CNY"}}],
        today=on,
    )
    assert b3["items"][0]["selected"] is True
    patched = patch_proposal_item(
        db, b3["batch_id"], b3["items"][0]["id"], fields_set={"payload"}, payload={"mode": "unset"}, today=on
    )
    assert patched["item"]["selected"] is False
    assert "downgrades_emergency_fund_to_unset" in patched["item"]["warnings"]


def test_bug2c_priority_truncation_never_evicts_structural_rules_for_obligations(db):
    on = app_today()
    prep = preflight_and_prepare(
        db,
        [
            {"filename": f"{(on - timedelta(days=10)).isoformat()}-rules.md", "content": "# Rules\nCore structural rules"},
            {"filename": f"{on.isoformat()}-checklist.md", "content": "# Checklist\nMany tasks"},
        ],
        today=on,
    )

    structural = [
        {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 55000, "fixed_currency": "CNY"}},
        {"entity_type": "ratio_group", "payload": {"group_key": "gold_grp", "name": "Gold", "target_pct": 7, "buy_below_pct": 5, "sell_above_pct": 9, "match_asset_ids": ["DEMO_EQ_A"]}},
        {"entity_type": "cash_earmark", "payload": {"name": "Tax Pool", "purpose": "Tax", "category": "tax_reserve", "allocation_mode": "fixed_amount", "amount": 10000, "currency": "CNY"}},
        {"entity_type": "valuation_anchor", "payload": {"ticker": "DEMO-Z", "metric": "pb_ratio", "invalidation_threshold": 2.5, "recovery_threshold": 1.2}},
        {"entity_type": "asset_thesis", "payload": {"asset_id": "DEMO_FUND_B", "thesis_summary": "Core", "invalidation_criteria": "Break"}},
        {"entity_type": "deviation_exemption", "payload": {"asset_class": "Cash", "direction": "overweight", "reason_code": "dry_powder_deployment", "reason_note": "Pool", "max_exempt_drift_pp": 12}},
    ]
    upcoming_obs = [
        {"entity_type": "obligation", "payload": {"title": f"Upcoming {i}", "category": "review_calendar", "due_date": (on + timedelta(days=i + 1)).isoformat()}}
        for i in range(10)
    ]
    past_obs = [
        {"entity_type": "obligation", "payload": {"title": f"Past Step {i}", "category": "system_task", "due_date": (on - timedelta(days=i + 1)).isoformat()}}
        for i in range(45)
    ]

    class _ChecklistLLM:
        def complete(self, **kwargs):
            if "rules.md" in kwargs["user_prompt"]:
                return _resp(structural)
            return _resp([*past_obs, *upcoming_obs])

    ext = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_ChecklistLLM)
    assert len(ext.items) == 50
    assert any("items_truncated_to_limit:61:50" in w for w in ext.warnings)
    kept_types = {i.entity_type for i in ext.items}
    assert {"emergency_fund", "ratio_group", "cash_earmark", "valuation_anchor", "asset_thesis", "deviation_exemption"} <= kept_types
    kept_titles = {i.payload.get("title") for i in ext.items if i.entity_type == "obligation"}
    # All 10 upcoming obligations survive ahead of the 45 past-dated obligations!
    assert all(f"Upcoming {i}" in kept_titles for i in range(10))


def test_bug2d_held_first_candidates_prompt_no_80_cutoff_and_ticker_resolver(db):
    on = app_today()
    now_dt = datetime(on.year, on.month, on.day, 10, 0, 0)
    # Seed 95 alphabetically-early unheld registry entries so old [:80] would slice off US_STK_*!
    for i in range(95):
        db.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
            "VALUES (?, ?, 'CN Equity', TRUE)",
            [f"AAA_UNHELD_{i:03d}", f"Unheld Fund {i}"],
        )
    # Seed held US_STK_SGOV, US_STK_IBIT, US_STK_DUAL + unheld US_ETF_DUAL + two ambiguous unheld entries
    for cid, name in (
        ("US_STK_SGOV", "T-Bill ETF"),
        ("US_STK_IBIT", "Spot BTC ETF"),
        ("US_STK_DUAL", "Dual Held Stock"),
        ("US_ETF_DUAL", "Dual Unheld ETF"),
        ("US_STK_AMB", "Ambiguous Stock"),
        ("US_ETF_AMB", "Ambiguous ETF"),
    ):
        db.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
            "VALUES (?, ?, 'US Equity', TRUE)",
            [cid, name],
        )
    for cid, name, mv in (
        ("US_STK_SGOV", "T-Bill ETF", 68000.0),
        ("US_STK_IBIT", "Spot BTC ETF", 40800.0),
        ("US_STK_DUAL", "Dual Held Stock", 20400.0),
    ):
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
            "market_price_unit, market_value, currency, account, source_system, is_shadow, "
            "market_value_native, fx_rate, price_source, price_updated_at) "
            "VALUES (?, ?, ?, 100.0, 90.0, 100.0, ?, 'USD', 'Schwab', 'Schwab_CSV', FALSE, ?, ?, 'live', ?)",
            [on, cid, name, mv, mv / FX_RATE, FX_RATE, now_dt],
        )

    refs = load_live_references(db)
    cands = refs["candidate_assets"]
    # All currently held assets appear FIRST with is_held=True before any unheld AAA_UNHELD_*
    first_unheld_idx = next(i for i, c in enumerate(cands) if not c["is_held"])
    held_ids_in_prefix = {c["asset_id"] for c in cands[:first_unheld_idx]}
    assert {"US_STK_SGOV", "US_STK_IBIT", "US_STK_DUAL", "DEMO_EQ_A"} <= held_ids_in_prefix
    assert len(cands) > 80

    # Prompt includes ALL held US_STK_* assets (no [:80] truncation!)
    prep = preflight_and_prepare(db, [{"filename": f"{on.isoformat()}-t.md", "content": "# T\nBody"}], today=on)
    prompt = build_chunk_user_prompt(prep.chunks[0], refs)
    assert "US_STK_SGOV" in prompt and "US_STK_IBIT" in prompt and '"is_held": true' in prompt

    # Deterministic ticker -> canonical asset_id resolver across all 5 entity types
    p_em, w_em = sanitize_references("cash_earmark", {"name": "Pool", "asset_id": "sgov"}, refs)
    assert p_em["asset_id"] == "US_STK_SGOV" and "resolved_asset_id:sgov->US_STK_SGOV" in w_em

    p_th, w_th = sanitize_references("asset_thesis", {"asset_id": "DUAL"}, refs)
    assert p_th["asset_id"] == "US_STK_DUAL" and "resolved_asset_id:DUAL->US_STK_DUAL" in w_th

    p_ob, w_ob = sanitize_references("obligation", {"title": "Check", "asset_id": "IBIT"}, refs)
    assert p_ob["asset_id"] == "US_STK_IBIT" and "resolved_asset_id:IBIT->US_STK_IBIT" in w_ob

    p_rg, w_rg = sanitize_references("ratio_group", {"match_asset_ids": ["IBIT", "US_STK_IBIT"]}, refs)
    assert p_rg["match_asset_ids"] == ["US_STK_IBIT"] and "resolved_asset_id:IBIT->US_STK_IBIT" in w_rg

    p_ef, w_ef = sanitize_references("emergency_fund", {"mode": "linked_assets", "linked_asset_ids": ["SGOV"]}, refs)
    assert p_ef["linked_asset_ids"] == ["US_STK_SGOV"] and "resolved_asset_id:SGOV->US_STK_SGOV" in w_ef

    # Truly ambiguous unheld suffix is NOT guessed; emits unrecognized_asset_id
    p_amb, w_amb = sanitize_references("asset_thesis", {"asset_id": "AMB"}, refs)
    assert p_amb["asset_id"] == "AMB" and "unrecognized_asset_id:AMB" in w_amb

    # live_item_warnings covers unrecognized_asset_id on all 5 asset-referencing entities
    known = refs["known_asset_ids"]
    for etype, payload in (
        ("cash_earmark", {"asset_id": "NO_SUCH_1"}),
        ("obligation", {"asset_id": "NO_SUCH_2"}),
        ("ratio_group", {"match_asset_ids": ["NO_SUCH_3"]}),
        ("emergency_fund", {"linked_asset_ids": ["NO_SUCH_4"]}),
        ("asset_thesis", {"asset_id": "NO_SUCH_5"}),
    ):
        ws = live_item_warnings(etype, None, payload, known_assets=known)
        assert any(w.startswith("unrecognized_asset_id:NO_SUCH_") for w in ws), etype

    # Staged batch detail returns held-first candidate_assets with full schema
    class _OneItemLLM:
        def complete(self, **kwargs):
            return _resp([
                {
                    "entity_type": "cash_earmark",
                    "payload": {
                        "name": "SGOV Pool", "purpose": "Dry powder", "category": "deployment_pool",
                        "allocation_mode": "linked_asset_amount", "asset_id": "SGOV",
                        "amount": 5000, "currency": "USD",
                    },
                }
            ])

    ext = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_OneItemLLM)
    staged = stage_parsed_batch(db, prep, ext)
    detail = get_batch_detail(db, staged["batch_id"], today=on)
    assert detail["items"][0]["payload"]["asset_id"] == "US_STK_SGOV"
    assert "resolved_asset_id:SGOV->US_STK_SGOV" in detail["items"][0]["warnings"]
    assert detail["candidate_assets"][0]["is_held"] is True
    assert set(detail["candidate_assets"][0].keys()) == {
        "asset_id", "asset_name", "asset_class", "asset_class_cn", "is_held"
    }

    # Polish #5: live warnings (unrecognized_asset_id:*) are filtered out of persisted batch_warnings
    from src.services.memo_import.queue_mutations import patch_proposal_item

    class _UnknownAssetLLM:
        def complete(self, **kwargs):
            return _resp([{
                "entity_type": "asset_thesis",
                "payload": {"asset_id": "NO_SUCH_XYZ", "thesis_summary": "Idea", "invalidation_criteria": "Break"},
            }])

    ext_u = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_UnknownAssetLLM)
    st_u = stage_parsed_batch(db, prep, ext_u)
    assert not any(w.startswith("unrecognized_asset_id:") for w in st_u["warnings"])
    assert "unrecognized_asset_id:NO_SUCH_XYZ" in st_u["items"][0]["warnings"]
    fixed = patch_proposal_item(
        db, st_u["batch_id"], st_u["items"][0]["id"],
        fields_set={"payload"},
        payload={**st_u["items"][0]["payload"], "asset_id": "US_STK_SGOV"},
        today=on,
    )
    assert not any(w.startswith("unrecognized_asset_id:") for w in fixed["batch"]["warnings"])
    assert not any(w.startswith("unrecognized_asset_id:") for w in fixed["item"]["warnings"])
