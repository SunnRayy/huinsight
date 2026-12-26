"""Tests for narrowed 3-Question Process Coach Review flow & non-overrideable 3-pillar scaffold."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.services.ai_advisor import prompts as prompts_module
from src.services.ai_advisor import review_generator as rg
from src.services.ai_advisor.review_generator import Question, ReviewGenerator


def _llm_resp(questions):
    payload = {"questions": questions}
    return SimpleNamespace(
        content=json.dumps(payload),
        content_json=payload,
        model_used="gemini/gemini-2.5-flash",
        usage={"prompt_tokens": 50, "completion_tokens": 50, "total_tokens": 100},
        success=True,
        error=None,
    )


@pytest.mark.parametrize("lang", ["en", "zh-CN"])
@pytest.mark.parametrize("count", [1, 3, 6])
def test_generate_questions_always_returns_strictly_three_questions(monkeypatch, lang, count):
    monkeypatch.setattr(rg, "_load_trades_text", lambda *a, **k: "2026-10-12 | DEMO_EQ_A | Buy | qty=10")
    monkeypatch.setattr(rg, "_load_memos_text", lambda *a, **k: None)

    raw_qs = [{"id": i + 1, "question": f"Process Q{i + 1}?", "context": f"Ctx {i + 1}"} for i in range(count)]
    llm = MagicMock()
    llm.complete.return_value = _llm_resp(raw_qs)

    with patch.object(rg, "LLMClient", return_value=llm):
        result = ReviewGenerator().generate_questions("2026-10-01", "2026-10-31", db_path=":memory:", language=lang)

    assert len(result) == 3
    assert [q.id for q in result] == [1, 2, 3]
    assert all(isinstance(q, Question) and q.question.strip() for q in result)
    assert result[0].question == "Process Q1?"


@pytest.mark.parametrize("lang", ["en", "zh-CN"])
def test_zero_trade_period_and_llm_failure_return_three_process_coach_questions(monkeypatch, lang):
    # 1. Zero-trade period
    monkeypatch.setattr(rg, "_load_trades_text", lambda *a, **k: None)
    monkeypatch.setattr(rg, "_load_memos_text", lambda *a, **k: None)
    no_trade_qs = ReviewGenerator().generate_questions("2026-10-01", "2026-10-31", db_path=":memory:", language=lang)
    assert len(no_trade_qs) == 3
    assert [q.id for q in no_trade_qs] == [1, 2, 3]

    # 2. LLM failure fallback
    monkeypatch.setattr(rg, "_load_trades_text", lambda *a, **k: "2026-10-12 | DEMO_EQ_A | Buy | qty=10")
    llm = MagicMock()
    llm.complete.side_effect = RuntimeError("provider unavailable")
    with patch.object(rg, "LLMClient", return_value=llm):
        fb_qs = ReviewGenerator().generate_questions("2026-10-01", "2026-10-31", db_path=":memory:", language=lang)
    assert len(fb_qs) == 3
    assert [q.id for q in fb_qs] == [1, 2, 3]


def test_three_process_coach_pillars_in_non_overrideable_scaffold_even_with_override(monkeypatch):
    monkeypatch.setattr(
        prompts_module,
        "_get_prompts_config",
        lambda: {"review_questions": {"text": "Owner custom question style."}},
    )
    monkeypatch.setattr(rg, "_load_trades_text", lambda *a, **k: "2026-10-12 | DEMO_EQ_A | Buy | qty=10")
    monkeypatch.setattr(rg, "_load_memos_text", lambda *a, **k: None)

    for lang, expected_markers in (
        ("en", ("EXACTLY 3", "Plan & Rule Adherence", "Unforced Errors & Skipped Checks", "One Concrete Rule / Process Update")),
        ("zh-CN", ("严格生成 3 个", "计划与规则遵循", "非受迫失误与跳过检查", "一条具体规则/流程更新")),
    ):
        llm = MagicMock()
        llm.complete.return_value = _llm_resp([
            {"id": 1, "question": "Q1", "context": "C1"},
            {"id": 2, "question": "Q2", "context": "C2"},
            {"id": 3, "question": "Q3", "context": "C3"},
        ])
        with patch.object(rg, "LLMClient", return_value=llm):
            ReviewGenerator().generate_questions("2026-10-01", "2026-10-31", db_path=":memory:", language=lang)

        sys_prompt = llm.complete.call_args.kwargs["system_prompt"]
        user_prompt = llm.complete.call_args.kwargs["user_prompt"]
        assert "Owner custom question style." in sys_prompt
        for marker in expected_markers:
            assert marker in user_prompt
