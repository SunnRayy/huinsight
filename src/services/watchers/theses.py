"""Asset holding theses domain service (docs/api-specs/rules-and-watchers.md A4)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Mapping, Optional

from src.database.connector import DatabaseConnector
from src.services.decision_definitions import decision_scope_for
from src.services.freshness import is_cash_like
from src.services.money.reporting import cny_context
from src.services.rebalanceable_holdings import fetch_active_holdings, load_rebalanceable_scope
from src.services.rule_buckets import classify_asset_bucket
from src.services.valuation import anchors as anchors_svc
from src.services.valuation.fetchers.book_value import normalize_ticker
from src.services.verification_config import load_verification_config
from src.services.watchers._common import (
    QTY_TOL, VALID_RULE_BUCKETS, ZERO, WatcherNotFoundError, WatcherValidationError, app_today,
    as_date, check_day, check_enum, check_int, check_optional_int_id, check_text, iso_day,
    iso_utc, load_active_holding_quantities, load_asset_meta, table_exists, utc_now,
)

THESIS_STATUSES = frozenset({"active", "archived"})
LIST_STATUS_FILTERS = frozenset({"active", "all"})
THESES_LINK = "/advisor/strategy?tab=watch-desk&section=theses"
_ANCHOR_PRIORITY = {"invalidated": 0, "near_invalidation": 1, "neutral": 2, "below_recovery": 3, None: 4}
_COLS = (
    "asset_id, thesis_summary, invalidation_criteria, exit_plan, rule_bucket, "
    "next_review_date, review_cadence_days, anchor_ticker, source_memo_id, "
    "status, last_reviewed_at, created_at, updated_at"
)


@dataclass(frozen=True)
class _Row:
    asset_id: str
    thesis_summary: str
    invalidation_criteria: str
    exit_plan: Optional[str]
    rule_bucket: Optional[str]
    next_review_date: Optional[date]
    review_cadence_days: Optional[int]
    anchor_ticker: Optional[str]
    source_memo_id: Optional[int]
    status: str
    last_reviewed_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


def _from_tuple(r: tuple) -> _Row:
    return _Row(
        str(r[0]), str(r[1]), str(r[2]), str(r[3]) if r[3] is not None else None,
        str(r[4]) if r[4] is not None else None, as_date(r[5]),
        int(r[6]) if r[6] is not None else None, str(r[7]) if r[7] is not None else None,
        int(r[8]) if r[8] is not None else None, str(r[9]), r[10], r[11], r[12],
    )


def _fetch_optional(db: DatabaseConnector, asset_id: str) -> Optional[_Row]:
    row = db.execute(f"SELECT {_COLS} FROM asset_theses WHERE asset_id = ?", [asset_id]).fetchone()
    return None if row is None else _from_tuple(row)


def _fetch_one(db: DatabaseConnector, asset_id: str) -> _Row:
    row = _fetch_optional(db, asset_id)
    if row is None:
        raise WatcherNotFoundError("thesis_not_found")
    return row


def _anchor_summary(a: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "ticker": a["ticker"], "metric": a["metric"], "current_value": a.get("current_value"),
        "invalidation_threshold": a.get("invalidation_threshold"),
        "recovery_threshold": a.get("recovery_threshold"), "status": a.get("status"),
        "status_reason": a.get("status_reason"),
        "invalidation_distance_pct": (a.get("invalidation") or {}).get("distance_pct"),
        "price_is_stale": bool(a.get("price_is_stale")),
        "denominator_is_stale": bool((a.get("denominator") or {}).get("is_stale")),
    }


def _load_anchor_map(db: DatabaseConnector, today: date) -> Dict[str, Dict[str, Any]]:
    if not table_exists(db, "valuation_anchors"):
        return {}
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for a in anchors_svc.get_anchors(db, today=today).get("anchors", []):
        grouped.setdefault(normalize_ticker(str(a["ticker"])), []).append(a)
    out: Dict[str, Dict[str, Any]] = {}
    for key, items in grouped.items():
        items.sort(key=lambda a: (_ANCHOR_PRIORITY.get(a.get("status"), 5), str(a.get("metric", ""))))
        out[key] = _anchor_summary(items[0])
    return out


def _load_recent_decision_counts(db: DatabaseConnector, today: date) -> Dict[str, int]:
    if not table_exists(db, "trade_logs"):
        return {}
    rows = db.execute(
        f"SELECT t.asset_id, COUNT(*) FROM trade_logs t "
        f"WHERE t.asset_id IS NOT NULL AND t.log_date >= ? AND {decision_scope_for(db, 't')} "
        f"GROUP BY t.asset_id",
        [today - timedelta(days=365)],
    ).fetchall()
    return {str(r[0]): int(r[1]) for r in rows if r and r[0] is not None}


def _load_held_context(db: DatabaseConnector) -> tuple[set[str], List[Dict[str, Any]]]:
    scope, cfg = load_rebalanceable_scope(db), load_verification_config()
    meta, qty_map = load_asset_meta(db), load_active_holding_quantities(db)
    held_ids: set[str] = set()
    non_cash_rebal: List[Dict[str, Any]] = []
    for h in fetch_active_holdings(db, cny_context(db)):
        qty, _cur, h_name = qty_map.get(h.asset_id, (ZERO, None, None))
        if qty <= QTY_TOL or h.value_cny is None or float(h.value_cny) <= 0:
            continue
        held_ids.add(h.asset_id)
        if (
            not scope.includes(h.asset_id, h.top_class, h.sub_class)
            or is_cash_like(h.asset_id, h.asset_class or "", cfg)
        ):
            continue
        info = meta.get(h.asset_id, {})
        non_cash_rebal.append({
            "asset_id": h.asset_id, "asset_name": info.get("asset_name") or h_name or h.asset_id,
            "asset_class": h.asset_class, "asset_class_cn": info.get("asset_class_cn"),
            "effective_bucket": classify_asset_bucket(h.asset_id, cfg=cfg),
        })
    return held_ids, non_cash_rebal


def _serialize(
    row: _Row, *, today: date, held_ids: set[str], meta: Mapping[str, Mapping[str, Optional[str]]],
    anchor_map: Mapping[str, Dict[str, Any]], decision_counts: Mapping[str, int], cfg: Any,
) -> Dict[str, Any]:
    info = meta.get(row.asset_id, {})
    is_held = row.asset_id in held_ids
    review_due = (
        is_held and row.status == "active"
        and row.next_review_date is not None and row.next_review_date <= today
    )
    linked_anchor = anchor_map.get(normalize_ticker(row.anchor_ticker)) if row.anchor_ticker else None
    return {
        "asset_id": row.asset_id, "asset_name": info.get("asset_name"), "asset_class": info.get("asset_class"),
        "asset_class_cn": info.get("asset_class_cn"), "is_held": is_held, "thesis_summary": row.thesis_summary,
        "invalidation_criteria": row.invalidation_criteria, "exit_plan": row.exit_plan,
        "rule_bucket": row.rule_bucket, "effective_bucket": classify_asset_bucket(row.asset_id, cfg=cfg),
        "next_review_date": iso_day(row.next_review_date), "review_cadence_days": row.review_cadence_days,
        "review_due": review_due, "anchor_ticker": row.anchor_ticker, "linked_anchor": linked_anchor,
        "source_memo_id": row.source_memo_id, "recent_decision_count": int(decision_counts.get(row.asset_id, 0)),
        "status": row.status, "last_reviewed_at": iso_utc(row.last_reviewed_at),
        "created_at": iso_utc(row.created_at), "updated_at": iso_utc(row.updated_at),
    }


def _enrich_single(db: DatabaseConnector, row: _Row, today: date) -> Dict[str, Any]:
    held_ids, _ = _load_held_context(db)
    return _serialize(
        row, today=today, held_ids=held_ids, meta=load_asset_meta(db),
        anchor_map=_load_anchor_map(db, today), decision_counts=_load_recent_decision_counts(db, today),
        cfg=load_verification_config(),
    )


def list_asset_theses(
    db: DatabaseConnector, *, status: str = "active", today: Optional[date] = None
) -> Dict[str, Any]:
    if status not in LIST_STATUS_FILTERS:
        raise WatcherValidationError("thesis_status_invalid")
    on, cfg = today or app_today(), load_verification_config()
    held_ids, non_cash_rebal = _load_held_context(db)
    meta, anchor_map = load_asset_meta(db), _load_anchor_map(db, on)
    decision_counts = _load_recent_decision_counts(db, on)

    rows = [_from_tuple(r) for r in db.execute(f"SELECT {_COLS} FROM asset_theses ORDER BY asset_id ASC").fetchall()]
    all_items = [
        _serialize(r, today=on, held_ids=held_ids, meta=meta, anchor_map=anchor_map,
                   decision_counts=decision_counts, cfg=cfg)
        for r in rows
    ]
    active_items = [i for i in all_items if i["status"] == "active"]
    active_ids = {i["asset_id"] for i in active_items}
    non_cash_ids = {c["asset_id"] for c in non_cash_rebal}

    summary = {
        "total_active": len(active_items),
        "held_with_thesis": sum(1 for aid in non_cash_ids if aid in active_ids),
        "held_rebalanceable_non_cash_total": len(non_cash_rebal),
        "review_due_count": sum(1 for i in active_items if i["review_due"]),
        "anchor_invalidated_count": sum(
            1 for i in active_items if i["linked_anchor"] and i["linked_anchor"]["status"] == "invalidated"
        ),
    }
    shown = active_items if status == "active" else all_items
    shown.sort(key=lambda i: (not i["review_due"], not i["is_held"], i["asset_id"]))
    candidates = [
        {**c, "has_thesis": c["asset_id"] in active_ids}
        for c in sorted(non_cash_rebal, key=lambda c: (c["asset_name"], c["asset_id"]))
    ]
    return {"as_of": on.isoformat(), "summary": summary, "theses": shown, "candidate_assets": candidates}


def validate_thesis_payload(
    asset_id: Any,
    raw: Mapping[str, Any],
    *,
    default_status: str = "active",
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Validate and normalize an asset thesis payload without writing."""
    on = today or app_today()
    cid = check_text(asset_id, "thesis_asset_id_invalid", min_len=1, max_len=80)
    assert cid is not None
    summary = check_text(raw.get("thesis_summary"), "thesis_summary_invalid", min_len=1, max_len=1000)
    invalidation = check_text(raw.get("invalidation_criteria"), "thesis_invalidation_invalid", min_len=1, max_len=1000)
    exit_plan = check_text(raw.get("exit_plan"), "notes_too_long", min_len=1, max_len=1000, optional=True)
    rule_bucket = check_enum(raw.get("rule_bucket"), VALID_RULE_BUCKETS, "rule_bucket_invalid", optional=True)
    next_date = check_day(raw.get("next_review_date"), "thesis_cadence_invalid", optional=True)
    cadence = check_int(raw.get("review_cadence_days"), "thesis_cadence_invalid", low=7, high=730, optional=True)
    if next_date is None and cadence is not None:
        next_date = on + timedelta(days=cadence)
    raw_ticker = check_text(raw.get("anchor_ticker"), "thesis_asset_id_invalid", min_len=1, max_len=32, optional=True)
    anchor_ticker = normalize_ticker(raw_ticker) if raw_ticker is not None else None
    memo_id = check_optional_int_id(raw.get("source_memo_id"), "thesis_summary_invalid")
    status = check_enum(raw.get("status"), THESIS_STATUSES, "thesis_status_invalid", default=default_status)
    return {
        "asset_id": cid, "thesis_summary": summary, "invalidation_criteria": invalidation,
        "exit_plan": exit_plan, "rule_bucket": rule_bucket, "next_review_date": next_date,
        "review_cadence_days": cadence, "anchor_ticker": anchor_ticker,
        "source_memo_id": memo_id, "status": status,
    }


def upsert_asset_thesis(
    db: DatabaseConnector, asset_id: str, raw: Mapping[str, Any], *, today: Optional[date] = None
) -> Dict[str, Any]:
    on = today or app_today()
    cid = check_text(asset_id, "thesis_asset_id_invalid", min_len=1, max_len=80)
    assert cid is not None
    existing = _fetch_optional(db, cid)
    d = validate_thesis_payload(
        cid, raw, default_status=existing.status if existing is not None else "active", today=on
    )
    now = utc_now()
    if existing is None:
        db.execute(
            "INSERT INTO asset_theses (asset_id, thesis_summary, invalidation_criteria, exit_plan, rule_bucket, "
            "next_review_date, review_cadence_days, anchor_ticker, source_memo_id, status, last_reviewed_at, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
            [d["asset_id"], d["thesis_summary"], d["invalidation_criteria"], d["exit_plan"], d["rule_bucket"],
             d["next_review_date"], d["review_cadence_days"], d["anchor_ticker"], d["source_memo_id"],
             d["status"], now, now],
        )
    else:
        db.execute(
            "UPDATE asset_theses SET thesis_summary=?, invalidation_criteria=?, exit_plan=?, rule_bucket=?, "
            "next_review_date=?, review_cadence_days=?, anchor_ticker=?, source_memo_id=?, status=?, updated_at=? "
            "WHERE asset_id = ?",
            [d["thesis_summary"], d["invalidation_criteria"], d["exit_plan"], d["rule_bucket"],
             d["next_review_date"], d["review_cadence_days"], d["anchor_ticker"], d["source_memo_id"],
             d["status"], now, cid],
        )
    return _enrich_single(db, _fetch_one(db, cid), on)


def mark_thesis_reviewed(
    db: DatabaseConnector, asset_id: str, raw: Mapping[str, Any], *, today: Optional[date] = None
) -> Dict[str, Any]:
    on = today or app_today()
    cid = check_text(asset_id, "thesis_asset_id_invalid", min_len=1, max_len=80)
    assert cid is not None
    existing = _fetch_one(db, cid)
    if raw.get("next_review_date") is not None:
        next_date = check_day(raw.get("next_review_date"), "thesis_cadence_invalid")
    elif existing.review_cadence_days is not None:
        next_date = on + timedelta(days=existing.review_cadence_days)
    else:
        next_date = None
    now = utc_now()
    db.execute(
        "UPDATE asset_theses SET last_reviewed_at=?, next_review_date=?, updated_at=? WHERE asset_id = ?",
        [now, next_date, now, cid],
    )
    return _enrich_single(db, _fetch_one(db, cid), on)


def delete_asset_thesis(db: DatabaseConnector, asset_id: str) -> Dict[str, Any]:
    cid = check_text(asset_id, "thesis_asset_id_invalid", min_len=1, max_len=80)
    assert cid is not None
    _fetch_one(db, cid)
    db.execute("DELETE FROM asset_theses WHERE asset_id = ?", [cid])
    return {"asset_id": cid, "deleted": True}


def thesis_review_alerts(db: DatabaseConnector, *, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Check #7b: active held asset theses whose review date has arrived."""
    n = int(list_asset_theses(db, status="active", today=today or app_today())["summary"]["review_due_count"])
    if n <= 0:
        return []
    return [{
        "category": "thesis_review", "priority": "medium",
        "title": f"{n} asset {'thesis' if n == 1 else 'theses'} due for review",
        "message": "Scheduled holding-thesis reviews have reached their review date.",
        "data": {"kind": "thesis_review_due", "count": n, "link": THESES_LINK},
    }]
