"""Heading-aware Markdown chunker, chronological sorter, and year-less date normalizer."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.services.light_ledger.clock import app_today
from src.services.memo_import import MemoImportPayloadTooLargeError, MemoImportValidationError
from src.services.memo_import._common import (
    CHUNK_MAX_CHARS,
    CHUNK_TARGET_CHARS,
    MAX_CHUNKS_PER_PARSE,
    MAX_FILE_BYTES,
    MAX_FILES_PER_PARSE,
    MAX_TOTAL_MARKDOWN_BYTES,
)
from src.services.memo_import.dates import (  # noqa: F401 — re-exported
    BACKWARD_DATE_FIELDS,
    FORWARD_DATE_FIELDS,
    normalize_extracted_dates,
)
from src.services.memo_metadata import extract_memo_title

_ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)")
_SLASH_DATE_RE = re.compile(r"(?<!\d)(\d{4})/(\d{1,2})/(\d{1,2})(?!\d)")
_CN_FULL_DATE_RE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})[日号]?")
_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


@dataclass(frozen=True)
class MemoFileSpec:
    original_index: int
    filename: str
    content: str
    memo_date: date
    title: str
    date_fallback_today: bool = False


@dataclass(frozen=True)
class MemoChunk:
    file_index: int
    chunk_index: int
    filename: str
    memo_date: date
    title: str
    section_path: str
    text: str


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def extract_memo_date_with_source(
    filename: str,
    content: str,
    explicit_date: Optional[str] = None,
    *,
    today: Optional[date] = None,
) -> Tuple[date, bool]:
    """Resolve (memo_date, fell_back_to_today): explicit -> filename -> header -> today."""
    on = today or app_today()
    if explicit_date is not None and str(explicit_date).strip():
        raw = str(explicit_date).strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            raise MemoImportValidationError("ERR_MEMO_DATE_INVALID", f"Invalid memo_date: {raw}")
        try:
            return date.fromisoformat(raw), False
        except ValueError as exc:
            raise MemoImportValidationError("ERR_MEMO_DATE_INVALID", f"Invalid memo_date: {raw}") from exc

    m_file = _ISO_DATE_RE.search(filename or "")
    if m_file:
        d = _safe_date(*map(int, m_file.group(1).split("-")))
        if d is not None:
            return d, False

    head = (content or "")[:500]
    m_iso = _ISO_DATE_RE.search(head)
    if m_iso:
        d = _safe_date(*map(int, m_iso.group(1).split("-")))
        if d is not None:
            return d, False
    m_slash = _SLASH_DATE_RE.search(head)
    if m_slash:
        d = _safe_date(int(m_slash.group(1)), int(m_slash.group(2)), int(m_slash.group(3)))
        if d is not None:
            return d, False
    m_cn = _CN_FULL_DATE_RE.search(head)
    if m_cn:
        d = _safe_date(int(m_cn.group(1)), int(m_cn.group(2)), int(m_cn.group(3)))
        if d is not None:
            return d, False
    return on, True


def extract_memo_date(
    filename: str,
    content: str,
    explicit_date: Optional[str] = None,
    *,
    today: Optional[date] = None,
) -> date:
    """Resolve memo_date: explicit -> filename YYYY-MM-DD -> header date -> today."""
    resolved, _fell_back = extract_memo_date_with_source(filename, content, explicit_date, today=today)
    return resolved


def prepare_and_sort_files(
    files: Sequence[Mapping[str, Any]],
    *,
    today: Optional[date] = None,
) -> List[MemoFileSpec]:
    """Validate file count/bytes, extract date+title, and sort oldest -> newest."""
    if not files:
        raise MemoImportValidationError("ERR_MEMO_FILES_EMPTY", "At least one memo file is required")
    if len(files) > MAX_FILES_PER_PARSE:
        raise MemoImportValidationError(
            "ERR_MEMO_FILE_LIMIT", f"At most {MAX_FILES_PER_PARSE} files are allowed per parse"
        )

    on = today or app_today()
    total_bytes = 0
    specs: List[MemoFileSpec] = []
    for idx, entry in enumerate(files):
        raw_name = str(entry.get("filename") or f"memo-{idx + 1}.md").strip() or f"memo-{idx + 1}.md"
        raw_content = entry.get("content")
        if not isinstance(raw_content, str) or not raw_content.strip():
            raise MemoImportValidationError("ERR_MEMO_FILES_EMPTY", f"Memo '{raw_name}' is empty")
        byte_len = len(raw_content.encode("utf-8"))
        if byte_len > MAX_FILE_BYTES:
            raise MemoImportPayloadTooLargeError(
                "ERR_MEMO_PAYLOAD_TOO_LARGE",
                f"File '{raw_name}' exceeds {MAX_FILE_BYTES} byte limit",
            )
        total_bytes += byte_len
        if total_bytes > MAX_TOTAL_MARKDOWN_BYTES:
            raise MemoImportPayloadTooLargeError(
                "ERR_MEMO_PAYLOAD_TOO_LARGE",
                f"Combined Markdown exceeds {MAX_TOTAL_MARKDOWN_BYTES} byte limit",
            )
        mdate, fell_back = extract_memo_date_with_source(raw_name, raw_content, entry.get("memo_date"), today=on)
        title = extract_memo_title(raw_content) or raw_name.rsplit(".", 1)[0][:60]
        specs.append(MemoFileSpec(idx, raw_name, raw_content.strip(), mdate, title, date_fallback_today=fell_back))

    specs.sort(key=lambda s: (s.memo_date, s.original_index))
    return specs


def _atomic_blocks(content: str) -> List[Tuple[str, str]]:
    """Split Markdown into heading-scoped atomic blocks (never breaking tables or code fences)."""
    lines = content.splitlines()
    blocks: List[Tuple[str, str]] = []
    headings: Dict[int, str] = {}
    buf: List[str] = []
    buf_len = 0  # running size of buf; summing it on every blank line made a file of blank lines quadratic
    in_fence = False
    fence_marker = ""
    in_table = False

    def _path() -> str:
        parts = [headings[lvl] for lvl in (1, 2, 3) if lvl in headings]
        return " > ".join(parts) if parts else "Document"

    def _add(text_line: str) -> None:
        nonlocal buf_len
        buf.append(text_line)
        buf_len += len(text_line) + 1

    def _flush() -> None:
        nonlocal buf_len
        buf_len = 0
        if buf:
            text = "\n".join(buf).strip()
            if text:
                blocks.append((_path(), text))
            buf.clear()

    for line in lines:
        m_fence = _FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            _add(line)
            continue

        if in_fence:
            _add(line)
            continue

        is_table_line = line.lstrip().startswith("|")
        if is_table_line:
            in_table = True
            _add(line)
            continue
        if in_table:
            in_table = False

        m_head = _HEADING_RE.match(line)
        if m_head:
            lvl = len(m_head.group(1))
            if lvl >= 2:
                _flush()
            headings[lvl] = m_head.group(2).strip()
            for deeper in (2, 3):
                if deeper > lvl:
                    headings.pop(deeper, None)
            _add(line)
            continue

        if not line.strip():
            # Blank line ends a paragraph outside fence/table; allow splitting if buffer is big.
            _add(line)
            if buf_len >= CHUNK_TARGET_CHARS // 2:
                _flush()
            continue

        _add(line)

    _flush()
    return blocks


def _split_oversized_block(section_path: str, text: str, max_chars: int) -> List[Tuple[str, str]]:
    """Fallback split only when a single block exceeds max_chars, keeping fences/tables atomic."""
    if len(text) <= max_chars:
        return [(section_path, text)]

    # Split into atomic units: fenced blocks, contiguous table lines, or single paragraphs.
    units: List[str] = []
    cur: List[str] = []
    in_fence = False
    fence_marker = ""
    in_table = False
    for line in text.splitlines():
        m_fence = _FENCE_RE.match(line)
        if m_fence:
            if not in_fence:
                if cur:
                    units.append("\n".join(cur))
                    cur = []
                in_fence, fence_marker = True, m_fence.group(1)
                cur.append(line)
            elif m_fence.group(1) == fence_marker:
                cur.append(line)
                units.append("\n".join(cur))
                cur = []
                in_fence, fence_marker = False, ""
            else:
                cur.append(line)
            continue
        if in_fence:
            cur.append(line)
            continue
        if line.lstrip().startswith("|"):
            if not in_table and cur:
                units.append("\n".join(cur))
                cur = []
            in_table = True
            cur.append(line)
            continue
        if in_table:
            units.append("\n".join(cur))
            cur = []
            in_table = False
        if not line.strip():
            if cur:
                units.append("\n".join(cur))
                cur = []
        else:
            cur.append(line)
    if cur:
        units.append("\n".join(cur))

    # Expand any single non-fence, non-table unit > max_chars on single '\n' line boundaries.
    bounded_units: List[str] = []
    for unit in units:
        first_line = unit.splitlines()[0] if unit else ""
        is_atomic_special = bool(_FENCE_RE.match(first_line)) or first_line.lstrip().startswith("|")
        if len(unit) <= max_chars or is_atomic_special:
            bounded_units.append(unit)
            continue
        line_acc: List[str] = []
        line_len = 0
        for ln in unit.splitlines():
            if line_acc and line_len + len(ln) + 1 > max_chars:
                bounded_units.append("\n".join(line_acc))
                line_acc, line_len = [], 0
            line_acc.append(ln)
            line_len += len(ln) + 1
        if line_acc:
            bounded_units.append("\n".join(line_acc))

    pieces: List[Tuple[str, str]] = []
    acc: List[str] = []
    acc_len = 0
    for unit in bounded_units:
        if acc and acc_len + len(unit) + 2 > max_chars:
            pieces.append((section_path, "\n\n".join(acc)))
            acc, acc_len = [], 0
        acc.append(unit)
        acc_len += len(unit) + 2
    if acc:
        pieces.append((section_path, "\n\n".join(acc)))
    return pieces


def chunk_memo_file(
    spec: MemoFileSpec,
    *,
    file_index: int = 0,
    target_chars: int = CHUNK_TARGET_CHARS,
    max_chars: int = CHUNK_MAX_CHARS,
) -> List[MemoChunk]:
    """Chunk one memo file on heading boundaries with breadcrumb headers."""
    raw_blocks = _atomic_blocks(spec.content)
    expanded: List[Tuple[str, str]] = []
    for path, blk in raw_blocks:
        expanded.extend(_split_oversized_block(path, blk, max_chars))

    chunks: List[MemoChunk] = []
    cur_parts: List[str] = []
    cur_section = "Document"
    cur_len = 0

    def _emit() -> None:
        if not cur_parts:
            return
        header = (
            f"[Document: {spec.title} | Memo Date: {spec.memo_date.isoformat()} "
            f"| File: {spec.filename} | Section: {cur_section}]"
        )
        body = "\n\n".join(cur_parts).strip()
        chunks.append(
            MemoChunk(
                file_index=file_index,
                chunk_index=len(chunks),
                filename=spec.filename,
                memo_date=spec.memo_date,
                title=spec.title,
                section_path=cur_section,
                text=f"{header}\n\n{body}",
            )
        )
        cur_parts.clear()

    for sec, blk in expanded:
        blk_len = len(blk)
        if not cur_parts:
            cur_section = sec
            cur_parts.append(blk)
            cur_len = blk_len
            continue
        if cur_len + blk_len + 2 <= target_chars or (sec == cur_section and cur_len + blk_len + 2 <= max_chars):
            cur_parts.append(blk)
            cur_len += blk_len + 2
        else:
            _emit()
            cur_section = sec
            cur_parts.append(blk)
            cur_len = blk_len
    _emit()
    return chunks


def chunk_all_files(specs: Sequence[MemoFileSpec]) -> Tuple[List[MemoChunk], Dict[int, int]]:
    """Chunk all sorted files and enforce MAX_CHUNKS_PER_PARSE before any LLM call."""
    all_chunks: List[MemoChunk] = []
    per_file_counts: Dict[int, int] = {}
    for file_idx, spec in enumerate(specs):
        file_chunks = chunk_memo_file(spec, file_index=file_idx)
        per_file_counts[file_idx] = len(file_chunks)
        all_chunks.extend(file_chunks)
    if len(all_chunks) > MAX_CHUNKS_PER_PARSE:
        raise MemoImportValidationError(
            "ERR_MEMO_TOO_MANY_CHUNKS",
            f"Input splits into {len(all_chunks)} chunks (max {MAX_CHUNKS_PER_PARSE})",
        )
    return all_chunks, per_file_counts
