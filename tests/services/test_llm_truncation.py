"""A model answer cut off at the output-token cap must never be saved as a finished document
(2026-11-16: a review stored three placeholder sections because json_repair closed the braces)."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.services.llm_client import LLMAllModelsFailedError, LLMClient, TRUNCATION_RETRY_CAP

FULL = '{"a": 1}'


def _resp(content: str, finish: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish)],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=20, total_tokens=30),
    )


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        'llm:\n  primary_model: "gemini/gemini-2.5-flash"\n  fallback_models: []\n'
        f'  temperature: 0.7\n  max_output_tokens: 4096\ndatabase:\n  path: "{tmp_path / "t.duckdb"}"\n'
    )
    return LLMClient(settings_path=str(settings))


def test_thinking_providers_get_a_larger_cap(client):
    assert client._max_tokens_for("gemini/gemini-2.5-flash") == 16000
    assert client._max_tokens_for("anthropic/claude-sonnet-5") == 16000
    assert client._max_tokens_for("deepseek/deepseek-chat") == 4096


def test_cut_off_json_is_retried_once_with_a_larger_cap(client):
    with patch("litellm.completion", side_effect=[_resp('{"a": 1, "b": "hal', "length"),
                                                  _resp(FULL, "stop")]) as call:
        out = client.complete("s", "u", expect_json=True, report_type="review")
    assert out.content_json == {"a": 1}
    assert [c.kwargs["max_tokens"] for c in call.call_args_list] == [16000, TRUNCATION_RETRY_CAP]


def test_cut_off_twice_fails_instead_of_returning_a_half_answer(client):
    with patch("litellm.completion", side_effect=[_resp('{"a": 1, "b": "hal', "length")] * 2) as call:
        with pytest.raises(LLMAllModelsFailedError, match="output limit"):
            client.complete("s", "u", expect_json=True, report_type="review")
    assert call.call_count == 2


def test_plain_text_and_normal_stops_are_untouched(client):
    with patch("litellm.completion", side_effect=[_resp("some text", "length")]) as call:
        assert client.complete("s", "u", expect_json=False).content == "some text"
    assert call.call_count == 1
    with patch("litellm.completion", side_effect=[_resp(FULL, "stop")]) as call:
        assert client.complete("s", "u", expect_json=True).content_json == {"a": 1}
    assert call.call_count == 1


def test_the_route_tells_the_owner_the_answer_was_cut_off():
    import json

    from src.api.routes.ai_advisor import _ai_advisor_error_response
    from src.services.llm_client import LLMTruncatedError

    exc = LLMAllModelsFailedError(f"All LLM models failed. Last error: {LLMTruncatedError('m', 32000)}")
    body = json.loads(_ai_advisor_error_response(exc).body)
    assert body["error"]["code"] == "llm_output_cut_off" and "nothing was saved" in body["error"]["message"]
    other = json.loads(_ai_advisor_error_response(LLMAllModelsFailedError("boom")).body)
    assert other["error"]["code"] == "llm_unavailable"
