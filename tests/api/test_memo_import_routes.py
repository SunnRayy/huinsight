"""HTTP API tests for all 10 /memo-import/* Confirmation Desk routes."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from src.services.light_ledger.clock import app_today
from tests.mcp._fixture import build_mcp_db


@pytest.fixture
def env(tmp_path):
    db_path = build_mcp_db(tmp_path)

    def _override_db():
        with DatabaseConnector(str(db_path), read_only=True) as conn:
            yield conn

    app.dependency_overrides[get_db] = _override_db
    try:
        yield TestClient(app), db_path
    finally:
        app.dependency_overrides.pop(get_db, None)


def _fake_llm_resp(items):
    return SimpleNamespace(
        content="{}",
        content_json={"items": items},
        model_used="gemini/gemini-2.5-flash",
        primary_model="gemini/gemini-2.5-flash",
        fallback_used=False,
        attempted_models=["gemini/gemini-2.5-flash"],
        duration_ms=85,
        usage={"prompt_tokens": 100, "completion_tokens": 40, "total_tokens": 140},
        success=True,
        error=None,
    )


def test_propose_json_works_without_llm_keys_and_enforces_strict_envelope(env, monkeypatch):
    client, _ = env
    for var in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    # /parse returns 503 llm_not_configured when keyless
    r_no_key = client.post(
        "/memo-import/parse",
        json={"files": [{"filename": "2026-12-20-a.md", "content": "# A\nBody"}]},
    )
    assert r_no_key.status_code == 503
    assert r_no_key.json()["error"]["code"] == "llm_not_configured"

    # /propose-json strict rejections -> 422
    assert client.post("/memo-import/propose-json", json={"items": []}).status_code == 422
    r_bad_type = client.post(
        "/memo-import/propose-json",
        json={"items": [{"entity_type": "invalid_entity", "payload": {}}]},
    )
    assert r_bad_type.status_code == 422
    assert r_bad_type.json()["error"]["code"] == "ERR_PROPOSAL_ITEMS_INVALID"

    # /propose-json works keyless, staging domain-invalid item leniently as conflict
    r_ok = client.post(
        "/memo-import/propose-json",
        json={
            "source_label": "Keyless JSON",
            "items": [
                {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 52000, "fixed_currency": "CNY"}},
                {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": -10, "fixed_currency": "CNY"}},
            ],
        },
    )
    assert r_ok.status_code == 201
    body = r_ok.json()
    assert body["review_token"].startswith("sha256:")
    assert body["items"][1]["diff_action"] == "conflict"
    assert body["items"][1]["selected"] is False


def test_parse_list_detail_patch_delete_select_apply_undo_discard_and_mark_dirty(env, monkeypatch):
    client, db_path = env
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    on = app_today()

    class _FakeLLM:
        def __init__(self, *a, **k):
            pass

        def complete(self, **kwargs):
            return _fake_llm_resp([
                {
                    "entity_type": "ratio_group",
                    "payload": {
                        "group_key": "metal_basket", "name": "Metal Basket",
                        "target_pct": 7, "buy_below_pct": 5, "sell_above_pct": 9,
                        "match_asset_ids": ["DEMO_FUND_B"],
                    },
                    "source_excerpt": "Metal Basket 7%",
                },
                {
                    "entity_type": "obligation",
                    "payload": {
                        "title": "Year-End Check", "category": "review_calendar",
                        "due_date": (on + timedelta(days=20)).isoformat(),
                    },
                },
            ])

    with patch("src.services.memo_import.parser.LLMClient", _FakeLLM), \
         patch("src.services.db_write.mark_dirty") as mock_dirty:
        r_parse = client.post(
            "/memo-import/parse",
            json={
                "files": [{"filename": f"{on.isoformat()}-plan.md", "content": "# Plan\nMetal basket 7%"}],
                "archive_memos": True,
            },
        )
        assert r_parse.status_code == 201
        parsed = r_parse.json()
        bid = parsed["batch_id"]
        assert parsed["counts"]["create"] == 2
        assert parsed["run_meta"]["chunk_count"] == 1
        assert len(parsed["archived_memos"]) == 1

        # GET /batches and /api/memo-import/batches (Cloud Run prefix parity!)
        r_list = client.get("/api/memo-import/batches?status=pending_review")
        assert r_list.status_code == 200
        assert r_list.json()["pending_count"] >= 1

        # PATCH item: omitted target_id keeps pin; explicit payload edit updates whole payload
        ob_item = next(i for i in parsed["items"] if i["entity_type"] == "obligation")
        r_patch = client.patch(
            f"/memo-import/batches/{bid}/items/{ob_item['id']}",
            json={"payload": {**ob_item["payload"], "remind_days_before": 7}},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["item"]["payload"]["remind_days_before"] == 7

        # Bulk selection toggle
        r_sel = client.patch(f"/memo-import/batches/{bid}/selection", json={"selected": True})
        assert r_sel.status_code == 200
        assert r_sel.json()["counts"]["selected"] == 2

        # DELETE one item
        r_del = client.delete(f"/memo-import/batches/{bid}/items/{ob_item['id']}")
        assert r_del.status_code == 200
        assert r_del.json()["removed_item_id"] == ob_item["id"]
        fresh_token = r_del.json()["batch"]["review_token"]

        # Stale review_token -> 409 ERR_APPLY_STALE_DIFF
        r_stale = client.post(f"/memo-import/batches/{bid}/apply", json={"review_token": "sha256:stale"})
        assert r_stale.status_code == 409
        assert r_stale.json()["error"]["code"] == "ERR_APPLY_STALE_DIFF"

        # Valid apply -> 200 & mark_dirty()
        dirty_before = mock_dirty.call_count
        r_apply = client.post(f"/memo-import/batches/{bid}/apply", json={"review_token": fresh_token})
        assert r_apply.status_code == 200
        assert r_apply.json()["applied_count"] == 1
        assert mock_dirty.call_count > dirty_before

        # Undo -> 200
        r_undo = client.post(f"/memo-import/batches/{bid}/undo", json={"force": False})
        assert r_undo.status_code == 200
        assert r_undo.json()["reverted_count"] == 1
        assert r_undo.json()["batch"]["status"] == "undone"

        # Second undo -> 409 ERR_BATCH_ALREADY_UNDONE
        r_undo2 = client.post(f"/memo-import/batches/{bid}/undo", json={"force": False})
        assert r_undo2.status_code == 409
        assert r_undo2.json()["error"]["code"] == "ERR_BATCH_ALREADY_UNDONE"


def test_patch_target_id_omitted_vs_explicit_null_and_discard_and_rule12_safe_errors(env):
    client, db_path = env
    on = app_today()
    with DatabaseConnector(str(db_path), read_only=True) as rdb:
        ob_id = rdb.execute("SELECT id FROM obligations WHERE title = 'Quarterly Tax Reserve'").fetchone()[0]

    r_stage = client.post(
        "/memo-import/propose-json",
        json={
            "source_label": "Pin Test",
            "items": [{
                "entity_type": "obligation",
                "target_id": ob_id,
                "payload": {"title": "Quarterly Tax Reserve", "category": "hard_deadline", "due_date": (on + timedelta(days=9)).isoformat()},
            }],
        },
    )
    assert r_stage.status_code == 201
    bid = r_stage.json()["batch_id"]
    iid = r_stage.json()["items"][0]["id"]
    assert r_stage.json()["items"][0]["target_key"] == f"id:{ob_id}"

    # Omitted target_id keeps pin!
    r_keep = client.patch(
        f"/memo-import/batches/{bid}/items/{iid}",
        json={"payload": {"title": "Renamed Tax Reserve", "category": "hard_deadline", "due_date": (on + timedelta(days=9)).isoformat()}},
    )
    assert r_keep.status_code == 200
    assert r_keep.json()["item"]["target_key"] == f"id:{ob_id}"
    assert r_keep.json()["item"]["diff_action"] == "update"

    # Explicit target_id: null clears pin -> becomes create under natural key!
    r_clear = client.patch(
        f"/memo-import/batches/{bid}/items/{iid}",
        json={"target_id": None},
    )
    assert r_clear.status_code == 200
    assert r_clear.json()["item"]["diff_action"] == "create"
    assert r_clear.json()["item"]["target_key"].startswith("natural:")

    # Discard route
    r_disc = client.post(f"/memo-import/batches/{bid}/discard", json={"reason": "Done"})
    assert r_disc.status_code == 200
    assert r_disc.json()["status"] == "discarded"

    # 404 safe error (no filesystem paths leaked)
    r_404 = client.get("/memo-import/batches/999999")
    assert r_404.status_code == 404
    assert r_404.json()["error"]["code"] == "ERR_BATCH_NOT_FOUND"
    assert str(db_path) not in r_404.text


def test_parse_handles_concurrent_proposal_limit_error_as_422(env, monkeypatch):
    from src.mcp.proposals import ProposalLimitError

    client, _ = env
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    on = app_today()

    class _FakeLLM:
        def __init__(self, *a, **k):
            pass

        def complete(self, **kwargs):
            return _fake_llm_resp([
                {"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": 50000, "fixed_currency": "CNY"}},
            ])

    with patch("src.services.memo_import.parser.LLMClient", _FakeLLM), \
         patch("src.api.routes.memo_import.stage_parsed_batch", side_effect=ProposalLimitError("proposal_pending_queue_full", "full")):
        resp = client.post(
            "/memo-import/parse",
            json={"files": [{"filename": f"{on.isoformat()}-a.md", "content": "# A\nBody"}]},
        )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "ERR_PROPOSAL_QUEUE_FULL"
