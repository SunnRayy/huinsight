"""Tests for P4 AI Run Records (LLMClient, run_meta, Brief retry, pre-V237 guards) & Chain Health Check."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import duckdb
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.ai_advisor.brief_generator import BriefGenerator
from src.services.ai_advisor.run_meta import derive_context_sections, extract_run_meta, merge_run_metas
from src.services.llm_client import LLMClient, _parse_json as client_parse_json
from src.services.llm_health import check_llm_chain_health
from src.services.llm_truncation import _parse_json as trunc_parse_json


def _make_litellm_resp(content: str, model: str = "gemini/gemini-2.5-flash"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")],
        usage=SimpleNamespace(prompt_tokens=12, completion_tokens=18, total_tokens=30),
        model=model,
    )


def test_parse_json_reexported_and_llmclient_db_path_records_v237_usage(tmp_path, monkeypatch):
    assert client_parse_json is trunc_parse_json
    assert client_parse_json('```json\n{"ok": true}\n```') == {"ok": True}

    db_path = tmp_path / "run_meta.duckdb"
    with DatabaseConnector(str(db_path)) as conn:
        initialize_schema(conn)
        conn.run_migrations()

    settings = tmp_path / "settings.yaml"
    settings.write_text(
        'llm:\n  primary_model: "gemini/gemini-2.5-flash"\n  fallback_models:\n    - "deepseek/deepseek-chat"\n'
        '  temperature: 0.7\n  max_output_tokens: 4096\n'
        'database:\n  path: "data/unified.duckdb"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("GEMINI_API_KEY", "k-gem")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k-ds")

    client = LLMClient(settings_path=str(settings), db_path=str(db_path))
    assert client._db_path == str(db_path)

    def _side_effect(**kwargs):
        if kwargs["model"] == "gemini/gemini-2.5-flash":
            raise RuntimeError("RateLimitError")
        return _make_litellm_resp('{"hello": 1}', model="deepseek/deepseek-chat")

    with patch("litellm.completion", side_effect=_side_effect):
        res = client.complete("sys", "user", expect_json=True, report_type="brief")

    assert res.model_used == "deepseek/deepseek-chat"
    assert res.primary_model == "gemini/gemini-2.5-flash"
    assert res.fallback_used is True
    assert res.attempted_models == ["gemini/gemini-2.5-flash", "deepseek/deepseek-chat"]
    assert isinstance(res.duration_ms, int) and res.duration_ms >= 0

    with DatabaseConnector(str(db_path), read_only=True) as conn:
        row = conn.execute(
            "SELECT report_type, model_used, primary_model, fallback_used, duration_ms FROM llm_usage"
        ).fetchone()
    assert row[0] == "brief" and row[1] == "deepseek/deepseek-chat"
    assert row[2] == "gemini/gemini-2.5-flash" and row[3] is True and row[4] >= 0


def test_run_meta_strict_mock_safety_context_sections_and_brief_retry_aggregation(tmp_path):
    # Rejects MagicMock attributes and bool-as-int cleanly
    mock_resp = MagicMock()
    mock_resp.model_used = "fake/model"
    mock_resp.usage = {}
    meta_mock = extract_run_meta(mock_resp)
    assert meta_mock["model_used"] == "fake/model"
    assert meta_mock["primary_model"] is None
    assert meta_mock["fallback_used"] is None
    assert meta_mock["attempted_models"] == []
    assert meta_mock["duration_ms"] is None
    assert meta_mock["usage"] is None

    bool_resp = SimpleNamespace(model_used="m", primary_model="m", fallback_used=False, duration_ms=True, usage={"total_tokens": True})
    meta_bool = extract_run_meta(bool_resp)
    assert meta_bool["duration_ms"] is None and meta_bool["usage"] is None

    # context_sections includes rule_exceptions + owner_edited
    secs = derive_context_sections(
        {
            "include_rule_exceptions": True,
            "tiers": {"identity": {"enabled": True}, "portfolio": {"enabled": True}},
            "include_valuation_context": True,
            "include_technical_context": False,
        },
        reviewed_context_text="Edited prompt",
    )
    assert secs == ["rule_exceptions", "identity", "portfolio", "valuation", "owner_edited"]

    # Brief truncation retry aggregates duration_ms, attempted_models, fallback_used
    m1 = extract_run_meta(SimpleNamespace(
        model_used="gemini/gemini-2.5-flash", primary_model="gemini/gemini-2.5-flash",
        fallback_used=False, attempted_models=["gemini/gemini-2.5-flash"], duration_ms=400,
        usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
    ))
    m2 = extract_run_meta(SimpleNamespace(
        model_used="deepseek/deepseek-chat", primary_model="gemini/gemini-2.5-flash",
        fallback_used=True, attempted_models=["gemini/gemini-2.5-flash", "deepseek/deepseek-chat"], duration_ms=600,
        usage={"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200},
    ))
    merged = merge_run_metas([m1, m2])
    assert merged["duration_ms"] == 1000
    assert merged["fallback_used"] is True
    assert merged["attempted_models"] == ["gemini/gemini-2.5-flash", "deepseek/deepseek-chat"]
    assert merged["usage"]["total_tokens"] == 350

    # End-to-end BriefGenerator retry persists aggregated run_meta into V237 DB
    db_path = tmp_path / "brief_retry.duckdb"
    with DatabaseConnector(str(db_path)) as conn:
        initialize_schema(conn)
        conn.run_migrations()

    partial = SimpleNamespace(
        content='{"macro_outlook": {"narrative": "cut off', content_json={"macro_outlook": {"narrative": "x"}},
        model_used="gemini/gemini-2.5-flash", primary_model="gemini/gemini-2.5-flash",
        fallback_used=False, attempted_models=["gemini/gemini-2.5-flash"], duration_ms=300,
        usage={"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70}, success=True, error=None,
    )
    complete = SimpleNamespace(
        content='{"macro_outlook":{"narrative":"ok"},"holdings_risk":{"narrative":"ok"},"risk_alerts":{"narrative":"ok"},"action_items":{"narrative":"ok"},"watchlist":{"narrative":"ok"}}',
        content_json={k: {"narrative": "ok"} for k in ("macro_outlook", "holdings_risk", "risk_alerts", "action_items", "watchlist")},
        model_used="deepseek/deepseek-chat", primary_model="gemini/gemini-2.5-flash",
        fallback_used=True, attempted_models=["gemini/gemini-2.5-flash", "deepseek/deepseek-chat"], duration_ms=500,
        usage={"prompt_tokens": 60, "completion_tokens": 40, "total_tokens": 100}, success=True, error=None,
    )
    fake_llm = MagicMock()
    fake_llm._max_tokens = 4096
    fake_llm.complete.side_effect = [partial, complete]
    with patch("src.services.ai_advisor.brief_generator.LLMClient", return_value=fake_llm):
        res = BriefGenerator().generate(
            {"tiers": {"portfolio": {"enabled": True}}},
            db_path=str(db_path),
            reviewed_context_text="Owner edited brief prompt",
            language="en",
        )
    assert res.run_meta["duration_ms"] == 800
    assert res.run_meta["fallback_used"] is True
    assert "owner_edited" in res.run_meta["context_sections"]


def test_all_7_ai_advisor_routes_work_on_pre_v237_and_v237_schemas(tmp_path, monkeypatch):
    # Pre-V237 DB: only migration 008 + V6/V7/V10 columns, NO V237 primary_model/fallback_used/duration_ms!
    pre_db = tmp_path / "pre_v237_routes.duckdb"
    conn = duckdb.connect(str(pre_db))
    conn.execute(
        "CREATE SEQUENCE ai_reports_seq START 1;"
        "CREATE TABLE ai_reports ("
        "id INTEGER PRIMARY KEY DEFAULT nextval('ai_reports_seq'),"
        "report_type VARCHAR NOT NULL, title VARCHAR, context_config_json VARCHAR,"
        "content_json VARCHAR NOT NULL, content_markdown VARCHAR, model_used VARCHAR,"
        "period_start DATE, period_end DATE, prompt_text VARCHAR, raw_response_text VARCHAR,"
        "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);"
        "INSERT INTO ai_reports (report_type, title, content_json, content_markdown, model_used) VALUES "
        "('brief', 'Legacy Brief', '{\"macro_outlook\":{\"narrative\":\"ok\"}}', 'md', 'gemini/gemini-2.5-flash'),"
        "('review', 'Legacy Review', '{\"trade_summary\":{\"narrative\":\"ok\"}}', 'md', 'gemini/gemini-2.5-flash');"
    )
    conn.close()

    monkeypatch.setenv("UIS_DB_PATH", str(pre_db))
    app.dependency_overrides[get_db] = lambda: DatabaseConnector(str(pre_db), read_only=True)
    try:
        client = TestClient(app)
        b_latest = client.get("/ai-advisor/brief/latest").json()
        assert b_latest["run_meta"]["primary_model"] is None
        assert b_latest["run_meta"]["fallback_used"] is None
        assert b_latest["run_meta"]["duration_ms"] is None

        assert client.get(f"/ai-advisor/brief/{b_latest['id']}").status_code == 200
        b_hist = client.get("/ai-advisor/brief/history").json()
        assert b_hist[0]["primary_model"] is None and b_hist[0]["duration_ms"] is None

        r_latest = client.get("/ai-advisor/review/latest").json()
        assert r_latest["run_meta"]["primary_model"] is None
        assert client.get(f"/ai-advisor/review/{r_latest['id']}").status_code == 200
        r_hist = client.get("/ai-advisor/review/history").json()
        assert r_hist[0]["fallback_used"] is None

        r_upd = client.put(f"/ai-advisor/review/{r_latest['id']}", json={"title": "Renamed Legacy Review"})
        assert r_upd.status_code == 200
        assert r_upd.json()["run_meta"]["primary_model"] is None
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_llm_health_check_states_example_fallback_excludes_probes_and_marks_dirty(tmp_path, monkeypatch):
    db_path = tmp_path / "health.duckdb"
    with DatabaseConnector(str(db_path)) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        # Seed 1 real run and 2 health_check probes -> probes MUST be excluded from recent_runs!
        conn.execute(
            "INSERT INTO llm_usage (report_type, model_used, total_tokens, success, primary_model, fallback_used, duration_ms) "
            "VALUES ('brief', 'deepseek/deepseek-chat', 900, TRUE, 'gemini/gemini-2.5-flash', TRUE, 1200),"
            "('health_check', 'gemini/gemini-2.5-flash', 5, TRUE, 'gemini/gemini-2.5-flash', FALSE, 150)"
        )

    # 1. Missing llm.channels (settings.example.yaml parity) -> honest ready / missing_key
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini-value-do-not-leak")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    res_example = check_llm_chain_health(
        live_probe=False,
        db_path=str(db_path),
        settings={"llm": {"primary_model": "gemini/gemini-2.5-flash", "fallback_models": ["deepseek/deepseek-chat"]}},
    )
    assert res_example["overall_status"] == "healthy"
    assert res_example["chain"][0]["config_status"] == "ready"
    assert res_example["chain"][1]["config_status"] == "missing_key"
    assert "secret-gemini-value-do-not-leak" not in json.dumps(res_example)
    assert len(res_example["recent_runs"]) == 1
    assert res_example["recent_runs"][0]["report_type"] == "brief"

    # 2. Unavailable when no keys set
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    res_unavail = check_llm_chain_health(
        live_probe=False,
        db_path=str(db_path),
        settings={"llm": {"primary_model": "gemini/gemini-2.5-flash", "fallback_models": []}},
    )
    assert res_unavail["overall_status"] == "unavailable"

    # 3. Live probe degraded via HTTP POST /settings/llm/health-check -> mark_dirty called!
    monkeypatch.setenv("GEMINI_API_KEY", "k-gem")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k-ds")
    monkeypatch.setenv("UIS_DB_PATH", str(db_path))

    def _probe_side_effect(**kwargs):
        if kwargs["model"] == "gemini/gemini-2.5-flash":
            raise RuntimeError("RateLimit")
        return _make_litellm_resp("OK", model="deepseek/deepseek-chat")

    app.dependency_overrides[get_db] = lambda: DatabaseConnector(str(db_path), read_only=True)
    try:
        client = TestClient(app)
        with patch("litellm.completion", side_effect=_probe_side_effect), \
             patch("src.services.llm_health._load_settings_dict", return_value={
                 "llm": {"primary_model": "gemini/gemini-2.5-flash", "fallback_models": ["deepseek/deepseek-chat"]}
             }), \
             patch("src.api.routes.settings_llm_health.mark_dirty") as mock_dirty:
            r_get = client.get("/api/settings/llm/health-check")
            assert r_get.status_code == 200
            assert r_get.json()["live_probe"] is False

            r_post = client.post("/settings/llm/health-check", json={"live_probe": True})
            assert r_post.status_code == 200
            body = r_post.json()
            assert body["live_probe"] is True
            assert body["overall_status"] == "degraded"
            assert body["chain"][0]["probe_status"] == "error"
            assert body["chain"][1]["probe_status"] == "ok"
            assert all(r["report_type"] != "health_check" for r in body["recent_runs"])
            mock_dirty.assert_called_once()
    finally:
        app.dependency_overrides.pop(get_db, None)
