"""FastAPI-free strategy memo metadata extraction helpers.

Shared by ``src/api/routes/strategy.py`` and ``src/services/memo_import/`` so
``(memo_date, title)`` deduplication, bias detection, and directive extraction
match stored ``strategy_memos`` rows identically.
"""
from __future__ import annotations

import re
from typing import List, Optional

_SECTION_MARKERS = (
    r"(?:"
    r"制定日期|目标资产|核心思想|会议时间|审查触发|讨论时间|决策背景|执行背景"
    r"|[一二三四五六七八九十]、"
    r"|\n|。"
    r")"
)


def _extract_memo_title(content: str) -> Optional[str]:
    h1_match = re.search(r"^#\s+(.+)", content, re.MULTILINE)
    if h1_match:
        candidate = h1_match.group(1).strip()
        if len(re.sub(r"[^\w\u4e00-\u9fff]", "", candidate)) >= 2:
            return candidate[:60].strip()

    meta_parts = re.split(_SECTION_MARKERS, content[:400], maxsplit=1)
    candidate = meta_parts[0].strip() if meta_parts else ""
    if 5 < len(candidate) <= 80:
        return candidate.strip()

    for line in content.splitlines():
        line = line.strip()
        if not line or line == "---" or not re.sub(r"[^\w\u4e00-\u9fff]", "", line):
            continue
        return line[:60].strip()

    fallback = content[:60].strip()
    return fallback or None


def _extract_bias(content: str) -> str:
    if any(kw in content for kw in ["防御", "保守", "减仓", "降低风险", "避险"]):
        if any(kw in content for kw in ["进攻", "加仓", "扩张"]):
            return "neutral"
        return "defensive"
    if any(kw in content for kw in ["进攻", "加仓", "买入", "扩张"]):
        return "offensive"
    return "neutral"


def _extract_directives(content: str) -> List[str]:
    directives: List[str] = []
    for line in content.splitlines():
        line = line.strip()
        match = re.match(r"^[0-9]+\.\s+(.+)", line) or re.match(r"^[*-]\s+(.+)", line)
        if not match:
            continue
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", match.group(1)).strip()
        if len(text) < 6:
            continue
        directives.append(text[:200])
        if len(directives) >= 5:
            break
    return directives


extract_memo_title = _extract_memo_title
extract_bias = _extract_bias
extract_directives = _extract_directives
