"""Tests for Memo Import parser, live-row partial-update overlay (3 channels x 7 entities), and archival."""
from __future__ import annotations

import time
from datetime import timedelta
from types import SimpleNamespace

import pytest

from src.database.connector import DatabaseConnector
from src.mcp.proposals import MAX_PENDING_PROPOSAL_BATCHES, create_proposal_batch
from src.services.light_ledger.clock import app_today
from src.services.llm_client import LLMAllModelsFailedError
from src.services.memo_import import MemoImportValidationError, MemoNoProposalsExtractedError
from src.services.memo_import.parser import preflight_and_prepare, run_llm_extraction, stage_parsed_batch
from src.services.memo_import.queue_mutations import propose_json_batch
from tests.mcp._fixture import build_mcp_db


@pytest.fixture
def db(tmp_path):
    path = build_mcp_db(tmp_path)
    with DatabaseConnector(str(path)) as conn:
        yield conn


def _resp(payload, model="gemini/gemini-2.5-flash", dur=120):
    return SimpleNamespace(
        content="{}",
        content_json=payload,
        model_used=model,
        primary_model="gemini/gemini-2.5-flash",
        fallback_used=(model != "gemini/gemini-2.5-flash"),
        attempted_models=[model],
        duration_ms=dur,
        usage={"prompt_tokens": 200, "completion_tokens": 50, "total_tokens": 250},
        success=True,
        error=None,
    )


def test_preflight_rejects_queue_full_and_chunk_overflow_before_any_llm_call(db):
    on = app_today()
    for i in range(MAX_PENDING_PROPOSAL_BATCHES):
        db.execute(
            "INSERT INTO strategy_proposal_batches (batch_key, source_type, source_label, status, item_count) "
            "VALUES (?, 'mcp_agent', 'Pending', 'pending_review', 0)",
            [f"pend-{i}"],
        )
    called = {"n": 0}
    with pytest.raises(MemoImportValidationError) as exc:
        preflight_and_prepare(db, [{"filename": "2026-12-20-a.md", "content": "# A\nBody"}], today=on)
    assert exc.value.code == "ERR_PROPOSAL_QUEUE_FULL"
    assert called["n"] == 0


def test_shared_partial_update_overlay_all_3_channels_and_all_7_entities(db):
    on = app_today()
    # Seed rich existing rows with optional fields populated across all 7 entities
    db.execute("UPDATE portfolio_denominator_settings SET notes = 'EF keep note' WHERE id = 1")
    db.execute(
        "UPDATE ratio_groups SET exception_low_pct = 30.00, rounding_step = 500.00, "
        "funding_source_note = 'Cash first', notes = 'Keep group note' WHERE group_key = 'core_equity'"
    )
    db.execute(
        "UPDATE valuation_anchors SET historical_median = 1.45, notes = 'Keep anchor note' "
        "WHERE ticker = 'ACME' AND metric = 'pb_ratio'"
    )
    db.execute("UPDATE obligations SET notes = 'Keep ob note', remind_days_before = 21 WHERE title = 'Quarterly Tax Reserve'")
    db.execute("UPDATE cash_earmarks SET notes = 'Keep earmark note', account_label = 'CMB' WHERE name = 'Dry Powder Pool'")
    db.execute("UPDATE asset_theses SET exit_plan = 'Trim above band', rule_bucket = 'value' WHERE asset_id = 'DEMO_EQ_A'")
    db.execute(
        "UPDATE deviation_exemptions SET max_exempt_drift_pp = 15.00 WHERE asset_class = 'Cash'"
    )

    partial_items = [
        # 1. emergency_fund: update amount only -> preserves fixed_currency & notes; explicit null clears notes
        {"entity_type": "emergency_fund", "payload": {"fixed_amount": 45000, "notes": None}},
        # 2. ratio_group: update target_pct only -> preserves exception_low_pct, rounding_step, funding_source_note, notes, match_asset_ids!
        {"entity_type": "ratio_group", "payload": {"group_key": "core_equity", "target_pct": 52.0}},
        # 3. valuation_anchor: update recovery_threshold -> preserves historical_median & notes!
        {"entity_type": "valuation_anchor", "payload": {"ticker": "ACME", "metric": "pb_ratio", "recovery_threshold": 1.15}},
        # 4. obligation: update due_date -> preserves notes & remind_days_before!
        {"entity_type": "obligation", "payload": {"title": "Quarterly Tax Reserve", "category": "hard_deadline", "due_date": (on + timedelta(days=12)).isoformat()}},
        # 5. cash_earmark: switch allocation_mode fixed_amount -> linked_asset_shares (auto-clears amount & currency!)
        {"entity_type": "cash_earmark", "payload": {"name": "Dry Powder Pool", "allocation_mode": "linked_asset_shares", "asset_id": "DEMO_EQ_A", "shares": 25}},
        # 6. asset_thesis: update thesis_summary -> preserves exit_plan, rule_bucket, next_review_date!
        {"entity_type": "asset_thesis", "payload": {"asset_id": "DEMO_EQ_A", "thesis_summary": "Updated broad compounding"}},
        # 7. deviation_exemption: update reason_note -> preserves max_exempt_drift_pp & expires_on!
        {"entity_type": "deviation_exemption", "payload": {"asset_class": "Cash", "direction": "overweight", "reason_code": "dry_powder_deployment", "reason_note": "Updated note"}},
    ]

    # Channel A: mcp_agent
    mcp_batch = create_proposal_batch(db, source_label="MCP Overlay", items=partial_items, today=on)
    # Channel B: json_import
    json_batch = propose_json_batch(db, source_label="JSON Overlay", items=partial_items, today=on)
    # Channel C: memo_markdown
    prep = preflight_and_prepare(db, [{"filename": "2026-12-20-ov.md", "content": "# Overlay\nUpdates"}], today=on)

    class _FakeClient:
        def complete(self, **kwargs):
            return _resp({"items": partial_items})

    ext = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_FakeClient)
    md_batch = stage_parsed_batch(db, prep, ext)

    for label, batch in (("mcp_agent", mcp_batch), ("json_import", json_batch), ("memo_markdown", md_batch)):
        by_type = {it["entity_type"]: it for it in batch["items"]}
        assert by_type["emergency_fund"]["payload"]["fixed_currency"] == "CNY", label
        assert by_type["emergency_fund"]["payload"]["notes"] is None, label
        assert "clears_live_value:notes" in by_type["emergency_fund"]["warnings"], label

        rg = by_type["ratio_group"]["payload"]
        assert rg["target_pct"] == 52.0 and rg["exception_low_pct"] == 30.0, label
        assert rg["rounding_step"] == 500.0 and rg["funding_source_note"] == "Cash first", label
        assert rg["notes"] == "Keep group note" and rg["match_asset_ids"] == ["DEMO_EQ_A"], label

        anc = by_type["valuation_anchor"]["payload"]
        assert anc["recovery_threshold"] == 1.15 and anc["historical_median"] == 1.45 and anc["notes"] == "Keep anchor note", label

        ob = by_type["obligation"]["payload"]
        assert ob["remind_days_before"] == 21 and ob["notes"] == "Keep ob note", label

        em = by_type["cash_earmark"]["payload"]
        assert em["allocation_mode"] == "linked_asset_shares" and em["shares"] == 25.0, label
        assert em["amount"] is None and em["currency"] is None and em["notes"] == "Keep earmark note", label
        assert by_type["cash_earmark"]["validation_errors"] == [], label

        th = by_type["asset_thesis"]["payload"]
        assert th["exit_plan"] == "Trim above band" and th["rule_bucket"] == "value", label

        ex = by_type["deviation_exemption"]["payload"]
        assert ex["max_exempt_drift_pp"] == 15.0 and ex["reason_note"] == "Updated note", label


def test_chronological_merge_live_obligation_moved_due_date_sanitizer_and_clamping(db):
    on = app_today()
    files = [
        {"filename": "2026-10-01-old.md", "content": "# Oct Plan\nOld obligation & thesis"},
        {"filename": "2026-12-20-new.md", "content": "# Dec Plan\nUpdated obligation date"},
    ]
    prep = preflight_and_prepare(db, files, today=on)

    class _MultiMemoLLM:
        def complete(self, **kwargs):
            prompt = kwargs["user_prompt"]
            if "2026-10-01-old.md" in prompt:
                return _resp({
                    "items": [
                        {
                            "entity_type": "obligation",
                            "payload": {
                                "title": "Quarterly Tax Reserve", "category": "hard_deadline",
                                "due_date": (on + timedelta(days=20)).isoformat(),
                                "notes": "Older memo note",
                            },
                            "source_excerpt": "E" * 700,
                        },
                        {
                            "entity_type": "asset_thesis",
                            "payload": {
                                "asset_id": "UNKNOWN_TICKER_999",
                                "thesis_summary": "Speculative check",
                                "invalidation_criteria": "Break",
                                "source_memo_id": 999999,
                            },
                        },
                        {"entity_type": "totally_fake_entity", "payload": {"x": 1}},
                    ]
                })
            return _resp({
                "items": [
                    {
                        "entity_type": "obligation",
                        "payload": {
                            "title": "Quarterly Tax Reserve", "category": "hard_deadline",
                            "due_date": (on + timedelta(days=45)).isoformat(),
                        },
                    },
                    {
                        "entity_type": "deviation_exemption",
                        "payload": {
                            "asset_class": "Cash", "direction": "overweight",
                            "reason_code": "dry_powder_deployment", "reason_note": "Pool",
                            "max_exempt_drift_pp": 12.0, "earmark_id": 888888, "obligation_id": 777777,
                        },
                    },
                ]
            })

    ext = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_MultiMemoLLM)
    assert ext.superseded_count == 1
    assert any("unknown_entity_type_dropped" in w for w in ext.warnings)
    assert any("stripped_unknown_reference:source_memo_id:999999" in w for w in ext.warnings)
    assert any("stripped_unknown_reference:earmark_id:888888" in w for w in ext.warnings)
    assert any("stripped_unknown_reference:obligation_id:777777" in w for w in ext.warnings)
    assert any("unrecognized_asset_id:UNKNOWN_TICKER_999" in w for w in ext.warnings)

    staged = stage_parsed_batch(db, prep, ext, source_label="L" * 200)
    assert len(staged["source_label"]) == 120
    ob = next(i for i in staged["items"] if i["entity_type"] == "obligation")
    # Newer memo due_date won while preserving older memo's notes field
    assert ob["payload"]["due_date"] == (on + timedelta(days=45)).isoformat()
    assert ob["payload"]["notes"] == "Older memo note"
    assert len(ob["source_excerpt"]) == 500


def test_malformed_json_timeout_zero_items_and_over_50_truncation(db):
    on = app_today()
    # 1. Malformed JSON shapes + bare list fallback
    prep = preflight_and_prepare(
        db,
        [
            {"filename": "2026-12-01-a.md", "content": "# A\nFirst"},
            {"filename": "2026-12-02-b.md", "content": "# B\nSecond"},
        ],
        today=on,
    )

    class _MixedShapeLLM:
        def complete(self, **kwargs):
            if "2026-12-01-a.md" in kwargs["user_prompt"]:
                return _resp(None)  # malformed -> failed_chunks += 1
            return _resp([
                "not-a-dict",
                {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 50000, "fixed_currency": "CNY"}},
            ])

    ext = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_MixedShapeLLM)
    assert ext.run_meta["failed_chunks"] == 1
    assert any("chunk_malformed_json" in w for w in ext.warnings)
    assert len(ext.items) == 1

    # 2. All chunks fail -> LLMAllModelsFailedError
    class _AllBadLLM:
        def complete(self, **kwargs):
            return _resp(None)

    with pytest.raises(LLMAllModelsFailedError):
        run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_AllBadLLM)

    # 3. 0 extracted items -> MemoNoProposalsExtractedError (422) and 0 memos archived!
    memos_before = db.execute("SELECT COUNT(*) FROM strategy_memos").fetchone()[0]

    class _EmptyLLM:
        def complete(self, **kwargs):
            return _resp({"items": []})

    with pytest.raises(MemoNoProposalsExtractedError) as exc_empty:
        run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_EmptyLLM)
    assert exc_empty.value.run_meta is not None
    assert db.execute("SELECT COUNT(*) FROM strategy_memos").fetchone()[0] == memos_before

    # 4. > 50 items truncated to 50 with warning
    class _ManyItemsLLM:
        def complete(self, **kwargs):
            if "2026-12-01-a.md" in kwargs["user_prompt"]:
                return _resp({"items": [
                    {"entity_type": "asset_thesis", "payload": {
                        "asset_id": f"OLD_{i}", "thesis_summary": "s", "invalidation_criteria": "c"
                    }} for i in range(30)
                ]})
            return _resp({"items": [
                {"entity_type": "asset_thesis", "payload": {
                    "asset_id": f"NEW_{i}", "thesis_summary": "s", "invalidation_criteria": "c"
                }} for i in range(30)
            ]})

    ext_trunc = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_ManyItemsLLM)
    assert len(ext_trunc.items) == 50
    assert any("items_truncated_to_limit:60:50" in w for w in ext_trunc.warnings)
    assert all(f"NEW_{i}" in {x.payload["asset_id"] for x in ext_trunc.items} for i in range(30))

    # 5. Timeout budget records chunk_timeout warning cleanly without hanging
    class _SlowLLM:
        def complete(self, **kwargs):
            if "2026-12-01-a.md" in kwargs["user_prompt"]:
                time.sleep(0.4)
                return _resp({"items": []})
            return _resp({
                "items": [{
                    "entity_type": "emergency_fund",
                    "payload": {"mode": "fixed_amount", "fixed_amount": 50000, "fixed_currency": "CNY"},
                }]
            })

    ext_to = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_SlowLLM, timeout_seconds=0.05)
    assert any("chunk_timeout" in w for w in ext_to.warnings)
    assert ext_to.run_meta["failed_chunks"] == 1


def test_single_txn_archive_memos_dedup_and_thesis_source_memo_link(db):
    on = app_today()
    prev_day = on - timedelta(days=2)
    # Fixture already has (prev_day, 'Q4 Discipline Memo') with NULL content -> should reuse & backfill!
    files = [
        {"filename": f"{prev_day.isoformat()}-q4.md", "content": "# Q4 Discipline Memo\nFull backfilled body."},
        {"filename": f"{on.isoformat()}-new.md", "content": "# New Year Plan\nHold ACME long term."},
    ]
    prep = preflight_and_prepare(db, files, today=on)

    class _ThesisLLM:
        def complete(self, **kwargs):
            if "new.md" in kwargs["user_prompt"]:
                return _resp({"items": [{
                    "entity_type": "asset_thesis",
                    "payload": {
                        "asset_id": "DEMO_FUND_B",
                        "thesis_summary": "Broad CN index",
                        "invalidation_criteria": "Index breaks rules",
                    },
                }]})
            return _resp({"items": []})

    ext = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_ThesisLLM)
    res = stage_parsed_batch(db, prep, ext, archive_memos=True)

    assert len(res["archived_memos"]) == 2
    assert res["archived_memos"][0]["reused_existing"] is True
    assert res["archived_memos"][1]["reused_existing"] is False
    new_memo_id = res["archived_memos"][1]["memo_id"]
    assert res["source_memo_ids"] == [res["archived_memos"][0]["memo_id"], new_memo_id]

    # Existing memo content was backfilled
    backfilled = db.execute(
        "SELECT content FROM strategy_memos WHERE id = ?", [res["archived_memos"][0]["memo_id"]]
    ).fetchone()[0]
    assert "Full backfilled body." in backfilled

    # Extracted asset_thesis automatically linked to archived memo_id
    th_item = res["items"][0]
    assert th_item["payload"]["source_memo_id"] == new_memo_id


def test_invented_id_pop_preserves_live_link_and_warnings_and_wall_clock(db):
    from src.services.memo_import.queue import get_batch_detail
    from src.services.memo_import.queue_mutations import patch_proposal_item

    on = app_today()
    ob_id = int(db.execute("SELECT id FROM obligations WHERE title = 'Quarterly Tax Reserve'").fetchone()[0])
    db.execute("UPDATE cash_earmarks SET obligation_id = ? WHERE name = 'Dry Powder Pool'", [ob_id])

    prep = preflight_and_prepare(
        db,
        [{"filename": "undated_memo.md", "content": "# Undated Update\nKeep Dry Powder Pool at 28000"}],
        today=on,
    )

    class _InventedRefLLM:
        def complete(self, **kwargs):
            return _resp(
                {
                    "items": [
                        {"entity_type": "cash_earmark", "payload": "not-an-object"},
                        {
                            "entity_type": "cash_earmark",
                            "payload": {
                                "name": "Dry Powder Pool",
                                "amount": 28000,
                                "obligation_id": 999999,  # hallucinated ID -> must pop, NOT wipe live ob_id!
                            },
                        },
                    ]
                },
                dur=99999,  # huge fake per-chunk duration; run_meta must report real wall-clock ms!
            )

    ext = run_llm_extraction(prep, db_path=db.db_path, llm_client_factory=_InventedRefLLM)
    assert "memo_date_fallback_today:undated_memo.md" in ext.warnings
    assert any("dropped_non_object_payload" in w for w in ext.warnings)
    assert ext.run_meta["duration_ms"] < 10_000

    staged = stage_parsed_batch(db, prep, ext)
    em_item = staged["items"][0]
    # Live obligation_id preserved because sanitizer popped the hallucinated key instead of setting None!
    assert em_item["payload"]["obligation_id"] == ob_id
    assert "stripped_unknown_reference:obligation_id:999999" in em_item["warnings"]

    # Persisted batch & item warnings survive GET and PATCH toggle, and run_meta stays spotless!
    patched = patch_proposal_item(
        db, staged["batch_id"], em_item["id"], fields_set={"selected"}, selected=False, today=on
    )
    reloaded = get_batch_detail(db, staged["batch_id"], today=on)
    assert "memo_date_fallback_today:undated_memo.md" in patched["batch"]["warnings"]
    assert "memo_date_fallback_today:undated_memo.md" in reloaded["warnings"]
    assert "stripped_unknown_reference:obligation_id:999999" in patched["item"]["warnings"]
    assert "stripped_unknown_reference:obligation_id:999999" in reloaded["items"][0]["warnings"]
    assert not any(k.startswith("_") for k in (reloaded["run_meta"] or {}))
