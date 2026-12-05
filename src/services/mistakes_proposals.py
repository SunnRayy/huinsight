"""Mistakes-log proposals (decision D7, docs/api-specs/mistakes-log.md "Proposals").

A proposal is a candidate log entry derived read-only from data that already exists. Nothing is
logged until the owner accepts it (a normal create carrying the source fields) or dismisses it
(one ``unforced_error_dismissals`` row).

Loss-review rule ``hold_then_deeper_loss`` — a ruled loss review is a candidate only when:
  1. its ruling is ``hold_with_thesis``;
  2. it is the newest ruled review of its asset (a later trim or sell means the owner acted);
  3. the position is still held at a fresh price (``since_ruling.return_now_pct`` is not None —
     the loss-review read model's own freshness gate);
  4. the return at the ruling is known and the return now is at least
     ``value_trap.escalation_step_pp`` points (one loss rung) below it;
  5. no entry (live or deleted) and no dismissal exists for ("loss_review", str(review id)).

AI-review rule ``review_mistake_item`` — a review generated since 0.3.0 may name mistakes under
``lessons_learned.mistakes`` (``ai_advisor/review_mistakes.py``). Each item of the newest
``AI_REVIEW_SCAN_LIMIT`` reviews is a candidate unless an entry (live or deleted) or a dismissal
exists for ("ai_review", "<report id>:<text digest>"). Older reviews carry no such list.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from src.services.ai_advisor.review_mistakes import mistake_key, review_mistake_items

from src.services.loss_review_rules import STATUS_RULED, as_date
from src.services.mistakes_log import SOURCE_AI_REVIEW, SOURCE_KEY_MAX, SOURCE_LOSS_REVIEW, SOURCE_TYPES
from src.services.verification_config import VerificationConfig, load_verification_config

RULE_HOLD_THEN_DEEPER_LOSS = "hold_then_deeper_loss"
RULE_REVIEW_MISTAKE_ITEM = "review_mistake_item"
AI_REVIEW_SCAN_LIMIT = 12   # newest reviews read for mistake items (bounds the read and the list)
HOLD_RULING = "hold_with_thesis"


def _suppressed_keys(db) -> set[tuple[str, str]]:
    """(source_type, source_key) already logged (live or deleted) or dismissed."""
    logged = db.execute(
        "SELECT source_type, source_key FROM unforced_errors "
        "WHERE source_type IS NOT NULL AND source_key IS NOT NULL"
    ).fetchall()
    dismissed = db.execute(
        "SELECT source_type, source_key FROM unforced_error_dismissals"
    ).fetchall()
    return {(str(t), str(k)) for t, k in [*logged, *dismissed]}


def _newest_ruled_per_asset(rows: list[dict]) -> dict[str, dict]:
    newest: dict[str, dict] = {}
    for row in rows:
        if row.get("status") != STATUS_RULED or row.get("ruling") is None:
            continue
        key = (str(row.get("ruled_at") or ""), int(row["id"]))
        current = newest.get(row["asset_id"])
        if current is None or key > (str(current.get("ruled_at") or ""), int(current["id"])):
            newest[row["asset_id"]] = row
    return newest


def loss_review_candidates(rows: list[dict], min_further_drop_pp: float,
                           suppressed: set[tuple[str, str]]) -> list[dict]:
    """Pure rule over loss-review read-model rows (``list_review_rows`` output)."""
    out = []
    for row in _newest_ruled_per_asset(rows).values():
        if row.get("ruling") != HOLD_RULING:
            continue
        since = row.get("since_ruling") or {}
        then, now = since.get("return_at_ruling_pct"), since.get("return_now_pct")
        if then is None or now is None:
            continue
        if float(now) > float(then) - float(min_further_drop_pp):
            continue
        key = str(row["id"])
        if (SOURCE_LOSS_REVIEW, key) in suppressed:
            continue
        ruled_on = as_date(row.get("ruled_at"))
        out.append({
            "source_type": SOURCE_LOSS_REVIEW,
            "source_id": int(row["id"]),
            "source_key": key,
            "suggested_date": ruled_on.isoformat() if ruled_on else None,
            "rule": RULE_HOLD_THEN_DEEPER_LOSS,
            "text": None,
            "ai_review": None,
            "loss_review": {
                "review_id": int(row["id"]),
                "asset_id": row["asset_id"],
                "asset_name": row.get("asset_name"),
                "ruling": row["ruling"],
                "ruled_at": row.get("ruled_at"),
                "return_at_ruling_pct": float(then),
                "return_now_pct": float(now),
            },
        })
    out.sort(key=lambda p: (str(p["loss_review"]["ruled_at"] or ""), p["source_id"]), reverse=True)
    return out


def ai_review_candidates(db, suppressed: set[tuple[str, str]]) -> tuple[list[dict], int]:
    """Mistake items of the newest reviews, newest review first. Returns (proposals, reviews read)."""
    # ai_reports comes from migration 008, not schema.sql: a database without it has no reviews.
    has_table = db.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_name = 'ai_reports'"
    ).fetchone()
    if not has_table:
        return [], 0
    rows = db.execute(
        "SELECT id, content_json, period_start, period_end, created_at FROM ai_reports "
        "WHERE report_type = 'review' ORDER BY created_at DESC, id DESC LIMIT ?",
        [AI_REVIEW_SCAN_LIMIT],
    ).fetchall()
    out = []
    for report_id, raw, period_start, period_end, created_at in rows:
        try:
            content = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            continue  # an unreadable stored review has no items to offer
        for item in review_mistake_items(content):
            key = mistake_key(report_id, item["text"])
            if (SOURCE_AI_REVIEW, key) in suppressed:
                continue
            fallback = as_date(period_end) or as_date(created_at)
            out.append({
                "source_type": SOURCE_AI_REVIEW,
                "source_id": int(report_id),
                "source_key": key,
                "suggested_date": item["date"] or (fallback.isoformat() if fallback else None),
                "rule": RULE_REVIEW_MISTAKE_ITEM,
                "text": item["text"],
                "ai_review": {
                    "report_id": int(report_id),
                    "period_start": str(period_start) if period_start else None,
                    "period_end": str(period_end) if period_end else None,
                    "assets": item["assets"],
                },
                "loss_review": None,
            })
    return out, len(rows)


def list_proposals(db, *, now: Optional[datetime] = None,
                   cfg: Optional[VerificationConfig] = None) -> dict:
    """GET /north-star/unforced-errors/proposals. Read-only."""
    from src.services.loss_review_loop import list_review_rows  # noqa: PLC0415 — heavy import, route-time only

    cfg = cfg or load_verification_config()
    step = float(cfg.value_trap.escalation_step_pp)
    rows = list_review_rows(db, "ruled", now=now, cfg=cfg)
    suppressed = _suppressed_keys(db)
    from_reviews, reviews_read = ai_review_candidates(db, suppressed)
    proposals = loss_review_candidates(rows, step, suppressed) + from_reviews
    return {
        "proposals": proposals,
        "sources": {
            SOURCE_LOSS_REVIEW: {"rule": RULE_HOLD_THEN_DEEPER_LOSS, "min_further_drop_pp": step},
            SOURCE_AI_REVIEW: {"rule": RULE_REVIEW_MISTAKE_ITEM, "reviews_read": reviews_read},
        },
    }


def dismiss_proposal(db, source_type: Any, source_key: Any) -> dict:
    """Record a dismissal so the proposal is not offered again. Idempotent."""
    if source_type not in SOURCE_TYPES:
        raise ValueError(f"source_type must be one of {SOURCE_TYPES}, got {source_type!r}")
    key = str(source_key).strip() if source_key is not None else ""
    if not key or len(key) > SOURCE_KEY_MAX:
        raise ValueError(f"source_key must be 1-{SOURCE_KEY_MAX} characters")
    db.execute(
        "INSERT INTO unforced_error_dismissals (source_type, source_key, dismissed_at) "
        "VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
        [source_type, key, datetime.now()],
    )
    row = db.execute(
        "SELECT dismissed_at FROM unforced_error_dismissals WHERE source_type = ? AND source_key = ?",
        [source_type, key],
    ).fetchone()
    return {"source_type": source_type, "source_key": key, "dismissed_at": str(row[0])}
