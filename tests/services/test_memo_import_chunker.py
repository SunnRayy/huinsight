"""Tests for Markdown memo chunker, chronological sorting, and field-direction-aware date normalizer."""
from __future__ import annotations

import time
from datetime import date

import pytest

from src.services.memo_import import MemoImportPayloadTooLargeError, MemoImportValidationError
from src.services.memo_import.chunker import (
    MAX_CHUNKS_PER_PARSE,
    MAX_FILE_BYTES,
    MAX_FILES_PER_PARSE,
    MAX_TOTAL_MARKDOWN_BYTES,
    _atomic_blocks,
    chunk_all_files,
    chunk_memo_file,
    extract_memo_date,
    normalize_extracted_dates,
    prepare_and_sort_files,
)
from src.services.memo_metadata import extract_bias, extract_directives, extract_memo_title


def test_date_and_title_extraction_parity_with_memo_metadata():
    today = date(2026, 12, 24)
    md = "# Q4 Portfolio Discipline Plan\n\nDate: 2026-10-15\n- Keep cash isolated\n- Trim Metal Basket above 9%"
    assert extract_memo_title(md) == "Q4 Portfolio Discipline Plan"
    assert extract_bias("保持防御与避险策略") == "defensive"
    assert extract_directives(md) == ["Keep cash isolated", "Trim Metal Basket above 9%"]

    # Priority: explicit -> filename YYYY-MM-DD (incl. underscore & CJK neighbors) -> header -> today
    assert extract_memo_date("2026-09-01-plan.md", md, "2026-11-01", today=today) == date(2026, 11, 1)
    assert extract_memo_date("2026-09-01-plan.md", md, None, today=today) == date(2026, 9, 1)
    assert extract_memo_date("2026-10-15_q4.md", "# No Date\nBody", None, today=today) == date(2026, 10, 15)
    assert extract_memo_date("Memo_2026-10-15.md", "# No Date\nBody", None, today=today) == date(2026, 10, 15)
    assert extract_memo_date("2026-10-15策略更新.md", "# No Date\nBody", None, today=today) == date(2026, 10, 15)
    assert extract_memo_date("plan.md", md, None, today=today) == date(2026, 10, 15)
    assert extract_memo_date("plan.md", "制定日期：2026年8月5日\n正文", None, today=today) == date(2026, 8, 5)
    assert extract_memo_date("plan.md", "# Undated Memo\nBody text", None, today=today) == today

    undated_spec = prepare_and_sort_files(
        [{"filename": "undated.md", "content": "# Undated\nBody"}], today=today
    )[0]
    assert undated_spec.date_fallback_today is True
    dated_spec = prepare_and_sort_files(
        [{"filename": "2026-10-15_q4.md", "content": "# Q4\nBody"}], today=today
    )[0]
    assert dated_spec.date_fallback_today is False


def test_chronological_sort_oldest_to_newest_with_stable_tiebreak():
    specs = prepare_and_sort_files(
        [
            {"filename": "2026-12-20-newer.md", "content": "# Newer\ncontent"},
            {"filename": "2026-10-15-older-b.md", "content": "# Older B\ncontent"},
            {"filename": "2026-10-15-older-a.md", "content": "# Older A\ncontent"},
        ],
        today=date(2026, 12, 24),
    )
    assert [s.filename for s in specs] == [
        "2026-10-15-older-b.md",
        "2026-10-15-older-a.md",
        "2026-12-20-newer.md",
    ]


def test_heading_aware_chunking_60kb_handbook_keeps_tables_and_fences_intact():
    table_block = "\n".join(
        ["| Asset | Target | Buy | Sell |", "|---|---|---|---|"]
        + [f"| DEMO_{i} | 7.0% | 5.0% | 9.0% |" for i in range(40)]
    )
    fence_block = "```yaml\n" + "\n".join(f"rule_{i}: 100000" for i in range(60)) + "\n```"
    sections = ["# Annual Investment Handbook\n\nDate: 2026-12-20\n"]
    for idx in range(12):
        sections.append(
            f"## Section {idx + 1}: Portfolio Rules\n\n"
            f"### {idx + 1}.1 Details\n\n"
            + ("Synthetic portfolio discipline paragraph describing band thresholds. " * 70)
            + f"\n\n{table_block if idx == 3 else ''}\n\n{fence_block if idx == 7 else ''}\n"
        )
    handbook = "\n".join(sections)
    assert len(handbook.encode("utf-8")) > 55_000

    specs = prepare_and_sort_files([{"filename": "2026-12-20-handbook.md", "content": handbook}])
    chunks = chunk_memo_file(specs[0])
    assert 4 <= len(chunks) <= 12

    for ch in chunks:
        assert ch.text.startswith(
            "[Document: Annual Investment Handbook | Memo Date: 2026-12-20 | File: 2026-12-20-handbook.md | Section:"
        )
        # Code fences must stay balanced inside every chunk
        assert ch.text.count("```") % 2 == 0

    # Full table appears unbroken inside a single chunk
    table_chunks = [c for c in chunks if "| DEMO_0 |" in c.text]
    assert len(table_chunks) == 1
    assert "| DEMO_39 |" in table_chunks[0].text


def test_field_direction_aware_yearless_date_normalization_and_leap_day():
    memo_date = date(2026, 12, 20)
    today = date(2026, 12, 24)

    # Forward-looking deadline: 01-28 rolls forward to 2027-01-28
    p1, w1 = normalize_extracted_dates("obligation", {"due_date": "01-28"}, memo_date, today=today)
    assert p1["due_date"] == "2027-01-28"
    assert w1 == []

    # Forward-looking deadline with CN format on/after memo_date stays in same year; warns if < today
    p2, w2 = normalize_extracted_dates("cash_earmark", {"deadline_date": "12月22日"}, memo_date, today=today)
    assert p2["deadline_date"] == "2026-12-22"
    assert "extracted_date_in_past:cash_earmark:2026-12-22" in w2

    # Backward-looking valuation_anchor.denominator_as_of: 12-31 relative to 2026-03-10 -> 2025-12-31!
    p3, w3 = normalize_extracted_dates(
        "valuation_anchor", {"denominator_as_of": "12/31"}, date(2026, 3, 10), today=today
    )
    assert p3["denominator_as_of"] == "2025-12-31"
    assert w3 == []

    # Backward-looking 02-15 relative to 2026-03-10 stays 2026-02-15
    p4, _ = normalize_extracted_dates(
        "valuation_anchor", {"denominator_as_of": "02-15"}, date(2026, 3, 10), today=today
    )
    assert p4["denominator_as_of"] == "2026-02-15"

    # Leap-day 02-29 rolled forward from 2026-12-20 into non-leap 2027 clamps to 2027-02-28 with warning
    p5, w5 = normalize_extracted_dates("deviation_exemption", {"expires_on": "02-29"}, memo_date, today=today)
    assert p5["expires_on"] == "2027-02-28"
    assert "leap_day_clamped:expires_on:2027-02-28" in w5

    # Full slash date normalizes to ISO YYYY-MM-DD
    p6, w6 = normalize_extracted_dates("obligation", {"due_date": "2027/01/28"}, memo_date, today=today)
    assert p6["due_date"] == "2027-01-28" and w6 == []


def test_oversized_single_newline_bullet_list_splits_within_chunk_limit():
    # Single paragraph/list > 30 KB with zero blank lines (\n\n) must still split <= ~16 KB per chunk
    big_list = "# Long Rules\nDate: 2026-12-20\n" + "\n".join(
        f"- Rule {i:03d}: maintain strict band discipline across portfolio sleeve {i}" for i in range(450)
    )
    assert len(big_list) > 30_000
    spec = prepare_and_sort_files([{"filename": "2026-12-20-list.md", "content": big_list}])[0]
    chunks = chunk_memo_file(spec)
    assert len(chunks) >= 2
    assert all(len(c.text) <= 16_500 for c in chunks)


def test_file_size_file_count_and_chunk_caps():
    with pytest.raises(MemoImportValidationError) as exc_empty:
        prepare_and_sort_files([])
    assert exc_empty.value.code == "ERR_MEMO_FILES_EMPTY"

    with pytest.raises(MemoImportValidationError) as exc_limit:
        prepare_and_sort_files(
            [{"filename": f"f{i}.md", "content": "# T\nbody"} for i in range(MAX_FILES_PER_PARSE + 1)]
        )
    assert exc_limit.value.code == "ERR_MEMO_FILE_LIMIT"

    with pytest.raises(MemoImportPayloadTooLargeError):
        prepare_and_sort_files([{"filename": "big.md", "content": "a" * (MAX_FILE_BYTES + 1)}])

    with pytest.raises(MemoImportPayloadTooLargeError):
        prepare_and_sort_files(
            [{"filename": f"m{i}.md", "content": "x" * 120_000} for i in range(5)]
        )  # 600 KB > 512 KB

    # > 36 chunks rejected before any LLM call
    many_heading_files = [
        {
            "filename": f"2026-12-0{i + 1}-m.md",
            "content": "\n\n".join(f"## Sec {j}\n" + ("word " * 2500) for j in range(10)),
        }
        for i in range(4)
    ]
    specs = prepare_and_sort_files(many_heading_files)
    assert sum(len(s.content.encode("utf-8")) for s in specs) <= MAX_TOTAL_MARKDOWN_BYTES
    with pytest.raises(MemoImportValidationError) as exc_chunks:
        chunk_all_files(specs)
    assert exc_chunks.value.code == "ERR_MEMO_TOO_MANY_CHUNKS"
    assert MAX_CHUNKS_PER_PARSE == 36


def _reference_blocks(content):
    """The block splitter as it was before the running length: re-adds the whole buffer on every blank line."""
    from src.services.memo_import import chunker

    lines, blocks, buf = content.splitlines(), [], []
    for line in lines:
        buf.append(line)
        if not line.strip() and sum(len(x) + 1 for x in buf) >= chunker.CHUNK_TARGET_CHARS // 2:
            blocks.append("\n".join(buf).strip())
            buf = []
    blocks.append("\n".join(buf).strip())
    return [b for b in blocks if b]


def test_block_boundaries_are_unchanged_by_the_running_length():
    content = "\n\n".join(f"Paragraph {n}: " + "synthetic wording " * (n % 40) for n in range(400))
    blocks = [text for _heading, text in _atomic_blocks(content)]
    assert len(blocks) > 5
    assert blocks == _reference_blocks(content)


def test_a_file_of_blank_lines_is_split_in_linear_time():
    """250 000 blank lines took minutes: every one summed the whole buffer again."""
    started = time.perf_counter()
    _atomic_blocks("x\n" + "\n" * 250_000)
    assert time.perf_counter() - started < 5.0
