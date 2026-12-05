"""Mistakes named by an AI review (docs/api-specs/mistakes-log.md "AI reviews").

A review may list, under ``lessons_learned.mistakes``, actions of the owner in the review period
that went against a written rule, memo or check. They are stored with the review and offered on
the Mistakes tab as suggestions; nothing reaches the mistakes log until the owner accepts one.

Stored shape (after ``normalize_review_mistakes``)::

    {"text": str, "date": "YYYY-MM-DD" | None, "assets": [str, ...]}
"""
from __future__ import annotations

import hashlib
from datetime import date
from typing import Any, Optional

SECTION = "lessons_learned"
LIST_KEY = "mistakes"
MAX_ITEMS = 5          # per review; more than this is a model ignoring the "few, clear" instruction
MAX_TEXT = 500


def _iso_date(value: Any) -> Optional[str]:
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10]).isoformat()
    except ValueError:
        return None


def _clean(item: Any) -> Optional[dict]:
    if isinstance(item, str):
        text, when, assets = item, None, []
    elif isinstance(item, dict):
        text = item.get("text") or item.get("description") or item.get("title") or ""
        when = item.get("date")
        raw = item.get("assets")
        assets = [str(a).strip() for a in raw if str(a).strip()] if isinstance(raw, list) else []
    else:
        return None
    text = " ".join(str(text).split())[:MAX_TEXT].strip()
    if not text:
        return None
    return {"text": text, "date": _iso_date(when), "assets": assets}


def review_mistake_items(content_json: Any) -> list[dict]:
    """The cleaned mistake items of one review's content; [] when it names none."""
    section = content_json.get(SECTION) if isinstance(content_json, dict) else None
    raw = section.get(LIST_KEY) if isinstance(section, dict) else None
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        cleaned = _clean(item)
        if cleaned is None or cleaned["text"] in seen:
            continue
        seen.add(cleaned["text"])
        out.append(cleaned)
        if len(out) == MAX_ITEMS:
            break
    return out


def normalize_review_mistakes(content_json: dict) -> dict:
    """Store the mistakes list in its clean shape (idempotent; absent stays absent)."""
    section = content_json.get(SECTION)
    if isinstance(section, dict) and LIST_KEY in section:
        section[LIST_KEY] = review_mistake_items(content_json)
    return content_json


def mistake_key(report_id: int, text: str) -> str:
    """Stable proposal key: the review id plus a digest of the item's text."""
    return f"{int(report_id)}:{hashlib.sha1(text.encode('utf-8')).hexdigest()[:12]}"
