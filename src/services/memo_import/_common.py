"""Shared constants, canonical hashing, review_token, and diff helpers for Memo Import."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

MAX_FILES_PER_PARSE = 10
MAX_FILE_BYTES = 150_000
MAX_TOTAL_MARKDOWN_BYTES = 512_000
CHUNK_TARGET_CHARS = 14_000
CHUNK_MAX_CHARS = 16_000
MAX_CHUNKS_PER_PARSE = 36
PARSE_MAX_CONCURRENCY = 3
PARSE_TIMEOUT_SECONDS = 360

ENTITY_APPLY_ORDER: tuple[str, ...] = (
    "emergency_fund",
    "ratio_group",
    "valuation_anchor",
    "obligation",
    "cash_earmark",
    "asset_thesis",
    "deviation_exemption",
)
ENTITY_ORDER_INDEX: Dict[str, int] = {name: idx for idx, name in enumerate(ENTITY_APPLY_ORDER)}
SURROGATE_KEY_ENTITIES = frozenset({"obligation", "cash_earmark", "deviation_exemption"})

_TARGET_ID_RE = re.compile(r"^id:(\d+)$")

_EARMARK_INCOMPATIBLE: Dict[str, tuple[str, ...]] = {
    "fixed_amount": ("asset_id", "shares"),
    "linked_asset_amount": ("shares",),
    "linked_asset_shares": ("amount", "currency"),
}


def clamp_text(value: Any, max_len: int) -> Optional[str]:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    return cleaned[:max_len].strip() or None


def parse_target_id(target_key: Optional[str]) -> Optional[int]:
    """Rebuild positive integer ``target_id`` from stored ``target_key`` (``id:<N>``)."""
    if not isinstance(target_key, str):
        return None
    m = _TARGET_ID_RE.fullmatch(target_key.strip())
    if not m:
        return None
    val = int(m.group(1))
    return val if val > 0 else None


def decimal_preserving_value(value: Any) -> Any:
    """Serialize DB values losslessly: Decimals as exact strings, dates/datetimes as ISO."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc).isoformat()
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): decimal_preserving_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [decimal_preserving_value(v) for v in value]
    return str(value)


def canonical_json(obj: Any) -> str:
    return json.dumps(
        decimal_preserving_value(obj),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def sha256_canonical(obj: Any) -> str:
    digest = hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def values_equal(a: Any, b: Any) -> bool:
    if a == b:
        return True
    if isinstance(a, bool) or isinstance(b, bool):
        return False
    if isinstance(a, (int, float, Decimal, str)) and isinstance(b, (int, float, Decimal, str)):
        if isinstance(a, str) and isinstance(b, str):
            return False
        try:
            return Decimal(str(a)) == Decimal(str(b))
        except Exception:
            return False
    return False


def compute_field_diffs(
    existing_snapshot: Optional[Mapping[str, Any]],
    payload: Mapping[str, Any],
    *,
    diff_action: str,
) -> List[Dict[str, Any]]:
    """Compute field-level before -> after diffs for ``update`` items."""
    if diff_action != "update" or not isinstance(existing_snapshot, Mapping):
        return []
    diffs: List[Dict[str, Any]] = []
    for key in sorted(payload.keys()):
        if key in ("id", "__existed__") or key not in existing_snapshot:
            continue
        before = existing_snapshot.get(key)
        after = payload.get(key)
        if not values_equal(before, after):
            diffs.append({"field": key, "before": before, "after": after})
    return diffs


def compute_review_token(items: Sequence[Mapping[str, Any]]) -> str:
    """Canonical SHA-256 over pending items' (id, payload, diff_action, existing_snapshot, selected)."""
    pending = sorted(
        (it for it in items if it.get("status") == "pending_review"),
        key=lambda it: (int(it.get("id", 0)), int(it.get("item_index", 0))),
    )
    material = [
        [
            int(it["id"]),
            it.get("payload") or {},
            str(it.get("diff_action") or ""),
            it.get("existing_snapshot"),
            bool(it.get("selected")),
        ]
        for it in pending
    ]
    return sha256_canonical(material)


def compute_batch_counts(items: Sequence[Mapping[str, Any]]) -> Dict[str, int]:
    return {
        "total": len(items),
        "create": sum(1 for i in items if i.get("diff_action") == "create"),
        "update": sum(1 for i in items if i.get("diff_action") == "update"),
        "duplicate_skip": sum(1 for i in items if i.get("diff_action") == "duplicate_skip"),
        "conflict": sum(1 for i in items if i.get("diff_action") == "conflict"),
        "invalid": sum(1 for i in items if bool(i.get("validation_errors"))),
        "selected": sum(1 for i in items if bool(i.get("selected"))),
    }


def live_item_warnings(
    entity_type: str,
    existing_snapshot: Optional[Mapping[str, Any]],
    payload: Mapping[str, Any],
    *,
    known_assets: Optional[Set[str]] = None,
) -> List[str]:
    """Compute deterministic per-item live warnings (downgrade, clears_live_value, unrecognized_asset_id)."""
    warns: List[str] = []
    if isinstance(existing_snapshot, Mapping):
        skip_fields: Set[str] = set()
        downgrading_ef = False
        if entity_type == "cash_earmark":
            old_mode = existing_snapshot.get("allocation_mode")
            new_mode = payload.get("allocation_mode")
            if isinstance(new_mode, str) and new_mode != old_mode:
                skip_fields.update(_EARMARK_INCOMPATIBLE.get(new_mode, ()))
        elif entity_type == "emergency_fund":
            old_mode = existing_snapshot.get("mode")
            new_mode = payload.get("mode")
            downgrading_ef = isinstance(old_mode, str) and old_mode != "unset" and new_mode == "unset"
            if new_mode != old_mode and not downgrading_ef:
                skip_fields.update(("fixed_amount", "fixed_currency", "linked_asset_ids"))
            if downgrading_ef:
                warns.append("downgrades_emergency_fund_to_unset")
        for key, after in payload.items():
            if key in skip_fields or key in ("id", "__existed__"):
                continue
            before = existing_snapshot.get(key)
            if after is None and key in existing_snapshot and before is not None:
                warns.append(f"clears_live_value:{key}")
            elif (
                downgrading_ef
                and key == "linked_asset_ids"
                and after == []
                and isinstance(before, list)
                and len(before) > 0
            ):
                warns.append("clears_live_value:linked_asset_ids")
    if known_assets is not None:
        if entity_type in ("asset_thesis", "cash_earmark", "obligation"):
            aid = payload.get("asset_id")
            if isinstance(aid, str) and aid.strip() and aid.strip() not in known_assets:
                warns.append(f"unrecognized_asset_id:{aid.strip()}")
        elif entity_type in ("ratio_group", "emergency_fund"):
            list_key = "match_asset_ids" if entity_type == "ratio_group" else "linked_asset_ids"
            raw_ids = payload.get(list_key)
            if isinstance(raw_ids, list):
                for raw_id in raw_ids:
                    if isinstance(raw_id, str) and raw_id.strip() and raw_id.strip() not in known_assets:
                        code = f"unrecognized_asset_id:{raw_id.strip()}"
                        if code not in warns:
                            warns.append(code)
    return warns


_LIVE_WARNING_PREFIXES = (
    "clears_live_value:",
    "unrecognized_asset_id:",
    "downgrades_emergency_fund_to_unset",
)


def encode_run_meta_storage(
    run_meta: Optional[Mapping[str, Any]],
    *,
    batch_warnings: Sequence[str] = (),
    item_warnings: Optional[Mapping[int, Sequence[str]]] = None,
) -> Optional[str]:
    """Encode AIRunMeta + persisted parse/staging warnings into ``run_meta_json``.

    Live-recomputed warnings (``clears_live_value:*``, ``unrecognized_asset_id:*``) are
    excluded from storage so fixing them via inline PATCH immediately clears them.
    """
    clean_batch_w = list(
        dict.fromkeys(
            str(w) for w in batch_warnings
            if isinstance(w, str) and w and not str(w).startswith(_LIVE_WARNING_PREFIXES)
        )
    )
    clean_item_w: Dict[str, List[str]] = {}
    for idx, warns in (item_warnings or {}).items():
        kept = [
            str(w) for w in warns
            if isinstance(w, str) and w and not str(w).startswith(_LIVE_WARNING_PREFIXES)
        ]
        if kept:
            clean_item_w[str(int(idx))] = list(dict.fromkeys(kept))

    if run_meta is None and not clean_batch_w and not clean_item_w:
        return None
    blob: Dict[str, Any] = dict(run_meta) if run_meta is not None else {"_no_run_meta": True}
    if clean_batch_w:
        blob["_batch_warnings"] = clean_batch_w
    if clean_item_w:
        blob["_item_warnings"] = clean_item_w
    return json.dumps(blob, ensure_ascii=False)


def decode_run_meta_storage(raw: Any) -> tuple[Optional[Dict[str, Any]], List[str], Dict[int, List[str]]]:
    """Decode ``run_meta_json`` into (clean AIRunMeta or None, batch_warnings, item_warnings_by_index)."""
    if raw is None:
        return None, [], {}
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return None, [], {}
    elif isinstance(raw, Mapping):
        parsed = dict(raw)
    else:
        return None, [], {}
    if not isinstance(parsed, dict):
        return None, [], {}

    batch_w = [str(w) for w in (parsed.get("_batch_warnings") or []) if isinstance(w, str) and w]
    item_w: Dict[int, List[str]] = {}
    raw_iw = parsed.get("_item_warnings")
    if isinstance(raw_iw, Mapping):
        for k, v in raw_iw.items():
            try:
                idx = int(k)
            except (TypeError, ValueError):
                continue
            if isinstance(v, list):
                cleaned = [str(w) for w in v if isinstance(w, str) and w]
                if cleaned:
                    item_w[idx] = cleaned

    if parsed.get("_no_run_meta") is True:
        return None, batch_w, item_w
    clean_meta = {k: v for k, v in parsed.items() if not str(k).startswith("_")}
    return (clean_meta or None), batch_w, item_w
