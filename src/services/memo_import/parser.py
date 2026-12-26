"""Markdown memo parser: preflight, bounded-concurrency LLMClient extraction, and single-txn staging."""
from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, as_completed
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from src.mcp._proposal_entities import ENTITY_TYPES
from src.mcp.proposals import (
    MAX_PENDING_PROPOSAL_BATCHES,
    MAX_PROPOSAL_ITEMS_PER_BATCH,
    stage_proposal_batch_in_txn,
)
from src.services.ai_advisor.run_meta import extract_run_meta, merge_run_metas
from src.services.light_ledger.clock import app_today
from src.services.llm_client import LLMAllModelsFailedError, LLMClient
from src.services.memo_import import MemoImportValidationError, MemoNoProposalsExtractedError
from src.services.memo_import._common import (
    PARSE_MAX_CONCURRENCY,
    PARSE_TIMEOUT_SECONDS,
    clamp_text,
    encode_run_meta_storage,
)
from src.services.memo_import._parser_helpers import (
    ExtractedItem,
    archive_memos_in_txn,
    chronological_merge,
    load_live_references,
    sanitize_references,
)
from src.services.memo_import.chunker import (
    MemoChunk,
    MemoFileSpec,
    chunk_all_files,
    normalize_extracted_dates,
    prepare_and_sort_files,
)
from src.services.memo_import.prompts import build_chunk_user_prompt, get_extraction_system_prompt
from src.services.memo_import.queue import get_batch_detail
from src.services.watchers._common import transaction

logger = logging.getLogger(__name__)


@dataclass
class PreparedMemoParse:
    file_specs: List[MemoFileSpec]
    chunks: List[MemoChunk]
    per_file_chunk_counts: Dict[int, int]
    live_refs: Dict[str, Any]
    today: date


@dataclass
class ExtractionResult:
    items: List[ExtractedItem]
    files_processed: List[Dict[str, Any]]
    superseded_count: int
    run_meta: Dict[str, Any]
    warnings: List[str]


def preflight_and_prepare(
    db: Any,
    files: Sequence[Mapping[str, Any]],
    *,
    today: Optional[date] = None,
) -> PreparedMemoParse:
    """Validate file/chunk caps and pending-queue cap BEFORE any LLM spend; capture live refs."""
    on = today or app_today()
    specs = prepare_and_sort_files(files, today=on)
    chunks, per_file_counts = chunk_all_files(specs)
    pending_count = int(
        db.execute("SELECT COUNT(*) FROM strategy_proposal_batches WHERE status = 'pending_review'").fetchone()[0]
    )
    if pending_count >= MAX_PENDING_PROPOSAL_BATCHES:
        raise MemoImportValidationError(
            "ERR_PROPOSAL_QUEUE_FULL",
            f"Pending proposal queue reached limit of {MAX_PENDING_PROPOSAL_BATCHES}",
        )
    live_refs = load_live_references(db)
    return PreparedMemoParse(specs, chunks, per_file_counts, live_refs, on)


def _truncation_rank(item: ExtractedItem, today: date) -> Tuple[int, date, int, int]:
    """Priority tier (higher kept first): structural rules (0) > upcoming obligations (-1) > past obligations (-2)."""
    if item.entity_type != "obligation":
        tier = 0
    else:
        raw_due = str(item.payload.get("due_date") or "").strip()[:10]
        try:
            is_past = date.fromisoformat(raw_due) < today
        except ValueError:
            is_past = False
        tier = -2 if is_past else -1
    return (tier, item.memo_date, item.file_index, item.seq)


def _extract_raw_items(parsed: Any) -> Optional[List[Dict[str, Any]]]:
    if isinstance(parsed, dict):
        items = parsed.get("items")
        if isinstance(items, list):
            return [el for el in items if isinstance(el, dict)]
        return None
    if isinstance(parsed, list):
        return [el for el in parsed if isinstance(el, dict)]
    return None


def run_llm_extraction(
    prepared: PreparedMemoParse,
    *,
    db_path: str,
    language: Optional[str] = None,
    llm_client_factory: Optional[Callable[[], Any]] = None,
    timeout_seconds: float = PARSE_TIMEOUT_SECONDS,
    max_workers: int = PARSE_MAX_CONCURRENCY,
) -> ExtractionResult:
    """Run bounded-concurrency LLM extraction across chunks with ZERO DB lock held."""
    sys_prompt = get_extraction_system_prompt(language)
    client = llm_client_factory() if llm_client_factory is not None else LLMClient(db_path=db_path)

    def _run_one(chunk: MemoChunk) -> Tuple[MemoChunk, Any]:
        resp = client.complete(
            system_prompt=sys_prompt,
            user_prompt=build_chunk_user_prompt(chunk, prepared.live_refs),
            expect_json=True,
            report_type="memo_import",
        )
        return chunk, resp

    started = time.monotonic()
    deadline = started + float(timeout_seconds)
    responses: Dict[Tuple[int, int], Any] = {}
    warnings: List[str] = [
        f"memo_date_fallback_today:{spec.filename}"
        for spec in prepared.file_specs
        if spec.date_fallback_today
    ]
    failed_chunks = 0

    executor = ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(prepared.chunks))))
    try:
        future_map = {executor.submit(_run_one, ch): ch for ch in prepared.chunks}
        try:
            for fut in as_completed(future_map, timeout=max(0.01, deadline - time.monotonic())):
                ch = future_map[fut]
                try:
                    _, resp = fut.result()
                    responses[(ch.file_index, ch.chunk_index)] = resp
                except Exception as exc:  # noqa: BLE001
                    failed_chunks += 1
                    logger.warning("Memo parse chunk %s#%d failed: %s", ch.filename, ch.chunk_index, exc)
                    warnings.append(f"chunk_failed:{ch.filename}#{ch.chunk_index}")
        except (TimeoutError, FuturesTimeoutError):
            for fut, ch in future_map.items():
                if not fut.done():
                    failed_chunks += 1
                    warnings.append(f"chunk_timeout:{ch.filename}#{ch.chunk_index}")
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    metas: List[Dict[str, Any]] = []
    extracted: List[ExtractedItem] = []
    per_file_extracted: Dict[int, int] = {idx: 0 for idx in range(len(prepared.file_specs))}
    seq = 0

    for ch in prepared.chunks:
        resp = responses.get((ch.file_index, ch.chunk_index))
        if resp is None:
            continue
        metas.append(extract_run_meta(resp))
        raw_list = _extract_raw_items(getattr(resp, "content_json", None))
        if raw_list is None:
            failed_chunks += 1
            warnings.append(f"chunk_malformed_json:{ch.filename}#{ch.chunk_index}")
            continue
        for entry in raw_list:
            raw_type = entry.get("entity_type")
            raw_payload = entry.get("payload")
            if not isinstance(raw_type, str) or raw_type not in ENTITY_TYPES:
                warnings.append(f"unknown_entity_type_dropped:{ch.filename}:{raw_type}")
                continue
            if not isinstance(raw_payload, Mapping):
                warnings.append(f"dropped_non_object_payload:{ch.filename}:{raw_type}")
                continue
            if (
                raw_type == "emergency_fund"
                and isinstance(raw_payload.get("mode"), str)
                and raw_payload.get("mode").strip() == "unset"
            ):
                if "ignored_unset_emergency_fund" not in warnings:
                    warnings.append("ignored_unset_emergency_fund")
                continue
            norm_payload, date_warns = normalize_extracted_dates(
                raw_type, raw_payload, ch.memo_date, today=prepared.today
            )
            clean_payload, ref_warns = sanitize_references(raw_type, norm_payload, prepared.live_refs)
            item_warns = [*date_warns, *ref_warns]
            warnings.extend(w for w in item_warns if w not in warnings)
            extracted.append(
                ExtractedItem(
                    entity_type=raw_type,
                    payload=clean_payload,
                    source_excerpt=clamp_text(entry.get("source_excerpt"), 500),
                    source_file=ch.filename,
                    file_index=ch.file_index,
                    memo_date=ch.memo_date,
                    seq=seq,
                    warnings=item_warns,
                )
            )
            per_file_extracted[ch.file_index] += 1
            seq += 1

    wall_ms = max(0, int((time.monotonic() - started) * 1000))
    run_meta = merge_run_metas(
        metas,
        context_sections=[
            "candidate_assets", "candidate_classes", "existing_rules", f"chunks:{len(prepared.chunks)}"
        ],
        chunk_count=len(prepared.chunks),
        failed_chunks=failed_chunks,
    )
    # Parallel chunk execution: always report wall-clock duration, never sum of parallel thread times.
    run_meta["duration_ms"] = wall_ms

    if failed_chunks >= len(prepared.chunks) and not extracted:
        raise LLMAllModelsFailedError("All memo parse chunks failed")

    merged, superseded_count = chronological_merge(extracted, prepared.live_refs)
    if not merged:
        raise MemoNoProposalsExtractedError(run_meta=run_meta, warnings=warnings)

    if len(merged) > MAX_PROPOSAL_ITEMS_PER_BATCH:
        orig_len = len(merged)
        prioritized = sorted(
            merged, key=lambda x: _truncation_rank(x, prepared.today), reverse=True
        )[:MAX_PROPOSAL_ITEMS_PER_BATCH]
        merged = sorted(prioritized, key=lambda x: (x.memo_date, x.file_index, x.seq))
        warnings.append(f"items_truncated_to_limit:{orig_len}:{MAX_PROPOSAL_ITEMS_PER_BATCH}")

    files_processed = [
        {
            "filename": spec.filename,
            "memo_date": spec.memo_date.isoformat(),
            "title": spec.title,
            "chunk_count": prepared.per_file_chunk_counts.get(idx, 0),
            "extracted_count": per_file_extracted.get(idx, 0),
        }
        for idx, spec in enumerate(prepared.file_specs)
    ]
    return ExtractionResult(merged, files_processed, superseded_count, run_meta, warnings)


def stage_parsed_batch(
    db: Any,
    prepared: PreparedMemoParse,
    extracted: ExtractionResult,
    *,
    source_label: Optional[str] = None,
    archive_memos: bool = False,
) -> Dict[str, Any]:
    """Single non-nested transaction: optional memo archival -> source_memo_id link -> V236 staging."""
    default_label = (
        prepared.file_specs[0].filename
        if len(prepared.file_specs) == 1
        else f"{prepared.file_specs[0].filename} (+{len(prepared.file_specs) - 1} more)"
    )
    clean_label = clamp_text(source_label, 120) or clamp_text(default_label, 120) or "Memo Import"
    d_start = prepared.file_specs[0].memo_date.isoformat()
    d_end = prepared.file_specs[-1].memo_date.isoformat()
    date_span = d_start if d_start == d_end else f"{d_start} to {d_end}"
    clean_summary = clamp_text(
        f"Extracted {len(extracted.items)} strategy update(s) from {len(prepared.file_specs)} memo(s) ({date_span}).",
        500,
    )

    with transaction(db):
        archived_memos = archive_memos_in_txn(db, prepared.file_specs) if archive_memos else []
        memo_by_file = {a["filename"]: a["memo_id"] for a in archived_memos}
        memo_ids = [a["memo_id"] for a in archived_memos]
        latest_memo_id = memo_ids[-1] if memo_ids else None

        staged_inputs: List[Dict[str, Any]] = []
        source_files: List[Optional[str]] = []
        for it in extracted.items:
            payload = dict(it.payload)
            if it.entity_type == "asset_thesis" and payload.get("source_memo_id") is None:
                linked_id = memo_by_file.get(it.source_file)
                if linked_id is not None:
                    payload["source_memo_id"] = linked_id
            staged_inputs.append({
                "entity_type": it.entity_type,
                "payload": payload,
                "source_excerpt": clamp_text(it.source_excerpt, 500),
            })
            source_files.append(clamp_text(it.source_file, 200))

        persisted_item_warns = {
            idx: list(it.warnings) for idx, it in enumerate(extracted.items) if it.warnings
        }
        staged = stage_proposal_batch_in_txn(
            db,
            source_type="memo_markdown",
            source_label=clean_label,
            summary=clean_summary,
            source_memo_id=latest_memo_id,
            items=staged_inputs,
            today=prepared.today,
            strict_validation=False,
            run_meta_json=encode_run_meta_storage(
                extracted.run_meta,
                batch_warnings=extracted.warnings,
                item_warnings=persisted_item_warns,
            ),
            source_memo_ids_json=json.dumps(memo_ids) if memo_ids else None,
            item_source_files=source_files,
        )

    extra_item_warns: Dict[int, List[str]] = {}
    for idx, (ext_it, st_it) in enumerate(zip(extracted.items, staged.get("items", []))):
        extra_item_warns[idx] = list(dict.fromkeys([*ext_it.warnings, *(st_it.get("warnings") or [])]))

    detail = get_batch_detail(
        db,
        staged["batch_id"],
        today=prepared.today,
        extra_item_warnings=extra_item_warns,
    )
    return {
        **detail,
        "archived_memos": archived_memos,
        "files_processed": extracted.files_processed,
        "superseded_count": extracted.superseded_count,
    }
