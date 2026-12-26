"""Unknown LLM cost is stored as NULL (not 0) and surfaced as unknown by the usage API.

Synthetic model names/numbers only; temp DuckDB; no network, no real LLM calls.
"""

import logging

import duckdb
import pytest

from src.api.routes.settings_llm_usage import aggregate_llm_usage

_CREATE = """
    CREATE TABLE llm_usage (
        id INTEGER DEFAULT 1, report_type VARCHAR, model_used VARCHAR,
        prompt_tokens INTEGER, completion_tokens INTEGER, total_tokens INTEGER,
        cost_estimate_usd DOUBLE, success BOOLEAN, error_message VARCHAR,
        created_at TIMESTAMP DEFAULT current_timestamp
    )
"""


@pytest.fixture()
def client(tmp_path):
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        'llm:\n  primary_model: "gemini/gemini-2.5-flash"\n  fallback_models: []\n'
        f'  temperature: 0.7\n  max_output_tokens: 4096\ndatabase:\n  path: "{tmp_path / "t.duckdb"}"\n'
    )
    from src.services.llm_client import LLMClient
    return LLMClient(settings_path=str(settings))


def test_unknown_model_cost_is_none_and_warns_once(client, caplog):
    with caplog.at_level(logging.WARNING, logger="src.services.llm_client"):
        assert client._estimate_cost("nosuch/model-zzz-1", 1000, 500) is None
        assert client._estimate_cost("nosuch/model-zzz-1", 10, 10) is None
    warnings = [r for r in caplog.records if "nosuch/model-zzz-1" in r.getMessage()]
    assert len(warnings) == 1


def test_known_model_cost_positive(client):
    assert client._estimate_cost("gemini/gemini-2.5-flash", 1000, 1000) > 0


def test_zero_tokens_is_a_real_zero(client):
    assert client._estimate_cost("nosuch/model-zzz-2", 0, 0) == 0.0


def test_log_usage_stores_null_for_unknown(client):
    conn = duckdb.connect(client._db_path)
    conn.execute(_CREATE)
    conn.close()
    client._log_usage("brief", "nosuch/model-zzz-3", 100, 50, 150, True, None)
    client._log_usage("brief", "gemini/gemini-2.5-flash", 100, 50, 150, True, None)
    conn = duckdb.connect(client._db_path)
    rows = dict(conn.execute("SELECT model_used, cost_estimate_usd FROM llm_usage").fetchall())
    conn.close()
    assert rows["nosuch/model-zzz-3"] is None
    assert rows["gemini/gemini-2.5-flash"] > 0


def test_usage_endpoint_unknown_partial_and_total(tmp_path, monkeypatch):
    db = tmp_path / "u.duckdb"
    conn = duckdb.connect(str(db))
    conn.execute(_CREATE)
    ins = "INSERT INTO llm_usage (report_type, model_used, prompt_tokens, completion_tokens, total_tokens, cost_estimate_usd, success) VALUES ('b', ?, ?, ?, ?, ?, ?)"
    # all unknown: NULL and historic 0-with-tokens
    conn.execute(ins, ["syn/all-unknown", 100, 10, 110, None, True])
    conn.execute(ins, ["syn/all-unknown", 100, 10, 110, 0.0, True])
    # mixed: one known 0.5, one unknown NULL
    conn.execute(ins, ["syn/mixed", 100, 10, 110, 0.5, True])
    conn.execute(ins, ["syn/mixed", 100, 10, 110, None, True])
    # known
    conn.execute(ins, ["syn/known", 100, 10, 110, 0.25, True])
    # failed call, zero tokens, cost 0 = genuine zero
    conn.execute(ins, ["syn/failed", 0, 0, 0, 0.0, False])
    conn.close()
    monkeypatch.setenv("UIS_DB_PATH", str(db))

    res = aggregate_llm_usage()
    by = {m.model_used: m for m in res.models}
    assert by["syn/all-unknown"].cost_usd is None
    assert by["syn/all-unknown"].unknown_cost_calls == 2
    assert by["syn/mixed"].cost_usd == pytest.approx(0.5)
    assert by["syn/mixed"].unknown_cost_calls == 1
    assert by["syn/known"].cost_usd == pytest.approx(0.25)
    assert by["syn/known"].unknown_cost_calls == 0
    assert by["syn/failed"].cost_usd == 0.0
    assert by["syn/failed"].unknown_cost_calls == 0
    assert res.total_cost_usd == pytest.approx(0.75)
    assert res.total_unknown_cost_calls == 3
