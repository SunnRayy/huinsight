"""Mistakes named by an AI review: prompt contract, stored shape, markdown, and that they never
reach the insights library (docs/api-specs/mistakes-log.md "AI reviews")."""
from __future__ import annotations

from src.services.ai_advisor.insight_reinforcement import insight_items, split_insight_items
from src.services.ai_advisor.prompts import get_review_system_prompt
from src.services.ai_advisor.review_generator import _build_content_markdown
from src.services.ai_advisor.review_mistakes import (
    MAX_ITEMS, MAX_TEXT, mistake_key, normalize_review_mistakes, review_mistake_items,
)


def _content(mistakes):
    return {"lessons_learned": {"narrative": "n", "lessons": [{"text": "A lesson"}],
                                "improvements": [], "mistakes": mistakes}}


def test_prompt_asks_for_mistakes_in_both_languages():
    for lang in ("en", "zh-CN"):
        prompt = get_review_system_prompt(lang)
        assert '"mistakes": [MISTAKE]' in prompt and 'MISTAKE = {"text"' in prompt
        assert '"mistakes": []' in prompt       # the "none is fine" instruction


def test_normalize_cleans_items_and_is_idempotent():
    content = _content([
        {"text": "  Added above\n the cap ", "date": "2026-10-14T00:00:00", "assets": ["FUND_A", " "]},
        "Skipped the checklist",
        {"text": "Bad date", "date": "last week"},
        {"text": "Added above the cap"},          # duplicate text
        {"text": ""}, None, 3,
        {"description": "x" * (MAX_TEXT + 50)},
    ])
    once = normalize_review_mistakes(content)["lessons_learned"]["mistakes"]
    assert once[:3] == [
        {"text": "Added above the cap", "date": "2026-10-14", "assets": ["FUND_A"]},
        {"text": "Skipped the checklist", "date": None, "assets": []},
        {"text": "Bad date", "date": None, "assets": []},
    ]
    assert len(once) == 4 and len(once[3]["text"]) == MAX_TEXT
    assert normalize_review_mistakes(content)["lessons_learned"]["mistakes"] == once


def test_at_most_max_items_and_absent_list_stays_absent():
    many = normalize_review_mistakes(_content([f"m{i}" for i in range(MAX_ITEMS + 3)]))
    assert len(many["lessons_learned"]["mistakes"]) == MAX_ITEMS
    old = {"lessons_learned": {"lessons": ["x"]}}
    assert "mistakes" not in normalize_review_mistakes(old)["lessons_learned"]
    assert review_mistake_items(old) == [] and review_mistake_items({}) == []
    assert review_mistake_items({"lessons_learned": "text only"}) == []


def test_key_is_stable_per_review_and_text():
    assert mistake_key(7, "a") == mistake_key(7, "a")
    assert mistake_key(7, "a") != mistake_key(7, "b") != mistake_key(8, "b")
    assert mistake_key(7, "a").startswith("7:") and len(mistake_key(7, "a")) <= 100


def test_mistakes_are_not_insights_and_appear_in_the_markdown():
    content = normalize_review_mistakes(split_insight_items(
        _content([{"text": "Sold on a headline", "date": "2026-10-20"}])))
    assert [i["text"] for i in insight_items(content)] == ["A lesson"]
    assert "- [mistake] 2026-10-20 Sold on a headline" in _build_content_markdown(content, "en")
    assert "- [失误] 2026-10-20 Sold on a headline" in _build_content_markdown(content, "zh-CN")
