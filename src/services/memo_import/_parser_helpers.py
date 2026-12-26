"""Helper functions for memo parsing: live reference loader, sanitizer, chronological merge, archival."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from src.services import ratio_store
from src.services.memo_import.chunker import MemoFileSpec
from src.services.memo_import.queue import load_candidate_assets, load_known_asset_ids
from src.services.memo_metadata import extract_bias, extract_directives
from src.services.valuation import d1_store
from src.services.valuation.fetchers.book_value import normalize_ticker
from src.services.watchers._common import load_top_level_rebalanceable_classes

_KNOWN_ASSET_PREFIXES: Tuple[str, ...] = (
    "US_STK_",
    "US_ETF_",
    "CN_FUND_",
    "HK_ETF_",
    "HK_FUND_",
    "RSU_",
)
_SINGLE_ASSET_ID_ENTITIES = frozenset({"cash_earmark", "asset_thesis", "obligation"})
_LIST_ASSET_ID_FIELDS: Dict[str, str] = {
    "ratio_group": "match_asset_ids",
    "emergency_fund": "linked_asset_ids",
}


@dataclass
class ExtractedItem:
    entity_type: str
    payload: Dict[str, Any]
    source_excerpt: Optional[str]
    source_file: str
    file_index: int
    memo_date: date
    seq: int
    warnings: List[str] = field(default_factory=list)


def load_live_references(db: Any) -> Dict[str, Any]:
    """Read-only snapshot of live assets, classes, rule keys, and valid reference IDs before LLM I/O."""
    known_assets = load_known_asset_ids(db)
    full_candidates = load_candidate_assets(db, limit=200)
    candidate_assets: List[Dict[str, Any]] = [
        {
            "asset_id": c["asset_id"],
            "name": c["asset_name"],
            "asset_class": c["asset_class"],
            "is_held": c["is_held"],
        }
        for c in full_candidates
    ]
    held_asset_ids: Set[str] = {c["asset_id"] for c in full_candidates if c["is_held"]}

    try:
        candidate_classes = [c["name"] for c in load_top_level_rebalanceable_classes(db)]
    except Exception:
        candidate_classes = []

    live_earmark_ids: Set[int] = set()
    live_obligation_ids: Set[int] = set()
    live_memo_ids: Set[int] = set()
    live_ob_by_tc: Dict[Tuple[str, str], List[int]] = {}
    existing_rules: Dict[str, Any] = {}

    try:
        denom = ratio_store.load_denominator(db).settings
        existing_rules["emergency_fund"] = {
            "mode": denom.mode,
            "configured": denom.mode != "unset",
        }
    except Exception:
        pass
    try:
        groups = ratio_store.load_groups(db)
        existing_rules["ratio_groups"] = [{"group_key": g.group.group_key, "name": g.group.name} for g in groups]
    except Exception:
        pass
    try:
        anchors = d1_store.load_anchors(db)
        existing_rules["valuation_anchors"] = [f"{a['ticker']}:{a['metric']}" for a in anchors]
    except Exception:
        pass
    try:
        ob_rows = db.execute(
            "SELECT id, title, category, due_date FROM obligations WHERE status IN ('active', 'snoozed')"
        ).fetchall()
        existing_rules["obligations"] = []
        for r in ob_rows:
            oid = int(r[0])
            live_obligation_ids.add(oid)
            tc = (str(r[1]).strip().lower(), str(r[2]).strip())
            live_ob_by_tc.setdefault(tc, []).append(oid)
            existing_rules["obligations"].append({"id": oid, "title": r[1], "category": r[2], "due_date": str(r[3])})
    except Exception:
        pass
    try:
        em_rows = db.execute("SELECT id, name FROM cash_earmarks WHERE status = 'active'").fetchall()
        existing_rules["cash_earmarks"] = []
        for r in em_rows:
            eid = int(r[0])
            live_earmark_ids.add(eid)
            existing_rules["cash_earmarks"].append({"id": eid, "name": r[1]})
    except Exception:
        pass
    try:
        m_rows = db.execute("SELECT id FROM strategy_memos").fetchall()
        live_memo_ids = {int(r[0]) for r in m_rows if r and r[0] is not None}
    except Exception:
        pass

    unique_ob_by_tc = {tc: ids[0] for tc, ids in live_ob_by_tc.items() if len(ids) == 1}
    return {
        "candidate_assets": candidate_assets,
        "candidate_classes": candidate_classes,
        "known_asset_ids": known_assets,
        "held_asset_ids": held_asset_ids,
        "live_earmark_ids": live_earmark_ids,
        "live_obligation_ids": live_obligation_ids,
        "live_memo_ids": live_memo_ids,
        "live_obligation_by_tc": unique_ob_by_tc,
        "existing_rules": existing_rules,
    }


def _extract_ticker_suffix(canonical_id: str) -> Optional[str]:
    upper = canonical_id.upper()
    for prefix in _KNOWN_ASSET_PREFIXES:
        if upper.startswith(prefix) and len(canonical_id) > len(prefix):
            return canonical_id[len(prefix):].upper()
    return None


def _match_in_pool(target_upper: str, pool: Set[str]) -> Optional[str]:
    exact = sorted(cid for cid in pool if cid.upper() == target_upper)
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return None
    suffix = sorted(cid for cid in pool if _extract_ticker_suffix(cid) == target_upper)
    return suffix[0] if len(suffix) == 1 else None


def resolve_asset_id_token(
    raw_value: str,
    *,
    known_assets: Set[str],
    held_assets: Set[str],
) -> Tuple[str, Optional[str]]:
    """Resolve a bare ticker/code to canonical asset_id (held assets first, then registry)."""
    cleaned = raw_value.strip()
    if not cleaned or cleaned in known_assets:
        return cleaned, None
    target_upper = cleaned.upper()
    if held_assets:
        matched_held = _match_in_pool(target_upper, held_assets)
        if matched_held is not None:
            return matched_held, f"resolved_asset_id:{cleaned}->{matched_held}"
        # If multiple held assets share the same suffix, do not fall through to registry.
        if sum(1 for cid in held_assets if _extract_ticker_suffix(cid) == target_upper) > 1:
            return cleaned, f"unrecognized_asset_id:{cleaned}"
    matched_reg = _match_in_pool(target_upper, known_assets)
    if matched_reg is not None:
        return matched_reg, f"resolved_asset_id:{cleaned}->{matched_reg}"
    return cleaned, f"unrecognized_asset_id:{cleaned}"


def sanitize_references(
    entity_type: str,
    payload: Dict[str, Any],
    live_refs: Mapping[str, Any],
) -> Tuple[Dict[str, Any], List[str]]:
    out = dict(payload)
    warns: List[str] = []
    ref_sets = {
        "earmark_id": live_refs.get("live_earmark_ids", set()),
        "obligation_id": live_refs.get("live_obligation_ids", set()),
        "source_memo_id": live_refs.get("live_memo_ids", set()),
    }
    for field_name, valid_ids in ref_sets.items():
        if field_name in out and out[field_name] is not None:
            val = out[field_name]
            if isinstance(val, bool) or not isinstance(val, int) or val not in valid_ids:
                out.pop(field_name, None)
                warns.append(f"stripped_unknown_reference:{field_name}:{val}")

    known: Set[str] = set(live_refs.get("known_asset_ids") or ())
    held: Set[str] = set(live_refs.get("held_asset_ids") or ())
    if entity_type in _SINGLE_ASSET_ID_ENTITIES:
        raw_aid = out.get("asset_id")
        if isinstance(raw_aid, str) and raw_aid.strip():
            resolved, warn = resolve_asset_id_token(raw_aid, known_assets=known, held_assets=held)
            out["asset_id"] = resolved
            if warn and warn not in warns:
                warns.append(warn)
    elif entity_type in _LIST_ASSET_ID_FIELDS:
        list_key = _LIST_ASSET_ID_FIELDS[entity_type]
        raw_list = out.get(list_key)
        if isinstance(raw_list, list):
            resolved_list: List[Any] = []
            for el in raw_list:
                if isinstance(el, str) and el.strip():
                    resolved, warn = resolve_asset_id_token(el, known_assets=known, held_assets=held)
                    if resolved not in resolved_list:
                        resolved_list.append(resolved)
                    if warn and warn not in warns:
                        warns.append(warn)
                else:
                    resolved_list.append(el)
            out[list_key] = resolved_list
    return out, warns


def _merge_key(entity_type: str, payload: Mapping[str, Any], live_refs: Mapping[str, Any]) -> Optional[Tuple[Any, ...]]:
    if entity_type == "emergency_fund":
        return ("emergency_fund", "singleton")
    if entity_type == "ratio_group":
        gk = str(payload.get("group_key") or "").strip().lower()
        return ("ratio_group", gk) if gk else None
    if entity_type == "valuation_anchor":
        t = str(payload.get("ticker") or "").strip()
        m = str(payload.get("metric") or "").strip().lower()
        return ("valuation_anchor", normalize_ticker(t), m) if t and m else None
    if entity_type == "asset_thesis":
        aid = str(payload.get("asset_id") or "").strip()
        return ("asset_thesis", aid) if aid else None
    if entity_type == "cash_earmark":
        nm = str(payload.get("name") or "").strip().lower()
        return ("cash_earmark", nm) if nm else None
    if entity_type == "deviation_exemption":
        ac = str(payload.get("asset_class") or "").strip().lower()
        dr = str(payload.get("direction") or "").strip().lower()
        rc = str(payload.get("reason_code") or "").strip().lower()
        return ("deviation_exemption", ac, dr, rc) if (ac and dr and rc) else None
    if entity_type == "obligation":
        title = str(payload.get("title") or "").strip().lower()
        cat = str(payload.get("category") or "").strip()
        if not title or not cat:
            return None
        live_ob_id = (live_refs.get("live_obligation_by_tc") or {}).get((title, cat))
        if live_ob_id is not None:
            return ("obligation", f"live:{live_ob_id}")
        due = str(payload.get("due_date") or "").strip()[:10]
        return ("obligation", title, cat, due)
    return None


def chronological_merge(
    extracted: Sequence[ExtractedItem],
    live_refs: Mapping[str, Any],
) -> Tuple[List[ExtractedItem], int]:
    """Merge extracted items field-by-field older -> newer; newer wins on same logical entity."""
    ordered = sorted(extracted, key=lambda x: (x.memo_date, x.file_index, x.seq))
    merged: List[ExtractedItem] = []
    by_key: Dict[Tuple[Any, ...], int] = {}
    superseded = 0

    for item in ordered:
        key = _merge_key(item.entity_type, item.payload, live_refs)
        if key is None or key not in by_key:
            if key is not None:
                by_key[key] = len(merged)
            merged.append(item)
            continue
        idx = by_key[key]
        prev = merged[idx]
        combined_payload = {**prev.payload, **item.payload}
        combined_warns = list(dict.fromkeys([*prev.warnings, *item.warnings]))
        merged[idx] = ExtractedItem(
            entity_type=item.entity_type,
            payload=combined_payload,
            source_excerpt=item.source_excerpt or prev.source_excerpt,
            source_file=item.source_file,
            file_index=item.file_index,
            memo_date=item.memo_date,
            seq=item.seq,
            warnings=combined_warns,
        )
        superseded += 1
    return merged, superseded


def archive_memos_in_txn(db: Any, specs: Sequence[MemoFileSpec]) -> List[Dict[str, Any]]:
    cols = {str(r[1]) for r in db.execute("PRAGMA table_info('strategy_memos')").fetchall()}
    has_content = "content" in cols
    archived: List[Dict[str, Any]] = []
    for spec in specs:
        mdate = spec.memo_date.isoformat()
        existing = db.execute(
            f"SELECT id{', content' if has_content else ''} FROM strategy_memos "
            "WHERE memo_date = ? AND title = ? ORDER BY id ASC LIMIT 1",
            [mdate, spec.title],
        ).fetchone()
        if existing is not None:
            memo_id = int(existing[0])
            if has_content and existing[1] is None:
                db.execute(
                    "UPDATE strategy_memos SET content = ?, source_file = COALESCE(source_file, ?) WHERE id = ?",
                    [spec.content, spec.filename, memo_id],
                )
            archived.append({
                "filename": spec.filename, "memo_id": memo_id,
                "memo_date": mdate, "title": spec.title, "reused_existing": True,
            })
        else:
            bias = extract_bias(spec.content)
            directives_json = json.dumps(extract_directives(spec.content), ensure_ascii=False)
            if has_content:
                memo_id = int(db.execute(
                    "INSERT INTO strategy_memos (memo_date, title, strategic_bias, key_directives, content, source_file) "
                    "VALUES (?, ?, ?, ?, ?, ?) RETURNING id",
                    [mdate, spec.title, bias, directives_json, spec.content, spec.filename],
                ).fetchone()[0])
            else:
                memo_id = int(db.execute(
                    "INSERT INTO strategy_memos (memo_date, title, strategic_bias, key_directives, source_file) "
                    "VALUES (?, ?, ?, ?, ?) RETURNING id",
                    [mdate, spec.title, bias, directives_json, spec.filename],
                ).fetchone()[0])
            archived.append({
                "filename": spec.filename, "memo_id": memo_id,
                "memo_date": mdate, "title": spec.title, "reused_existing": False,
            })
    return archived
