"""Mistakes log — the owner's ``unforced_errors`` entries (PRD 2026-07-07 F3.3; Program RVW WS-6).

Contract: docs/api-specs/mistakes-log.md. Moved here from north_star_glide.py (2026-11-16);
``src.services.north_star`` re-exports these functions and stays the import surface.

- Unknown cost is NULL, never 0 (Cross-Cutting Requirement 3).
- Delete is soft (``deleted_at``, migration V210); every list and count excludes deleted rows;
  ``restore_unforced_error`` undoes it.
- An entry may record its origin (``source_type``/``source_id``/``source_key``) when the owner
  accepted a proposal (D7). Proposals themselves live in ``mistakes_proposals.py``.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any, Optional

from src.services.mistakes_in_r import with_cost_in_view

SOURCE_LOSS_REVIEW = "loss_review"
SOURCE_AI_REVIEW = "ai_review"
SOURCE_TYPES = (SOURCE_LOSS_REVIEW, SOURCE_AI_REVIEW)
LINKED_RULE_MAX = 200
SOURCE_KEY_MAX = 100
EDITABLE_FIELDS = ("error_date", "description", "est_cost_cny", "root_cause", "linked_rule")

_COLUMNS = (
    "id, error_date, description, est_cost_cny, root_cause, linked_rule, created_at, "
    "cost_edit_history, source_type, source_id, source_key, deleted_at"
)


class MistakeConflictError(Exception):
    """A second live entry for the same proposal source (HTTP 409)."""


def _iso(value: Any) -> Optional[str]:
    return str(value) if value is not None else None


def _history(raw: Any) -> list:
    try:
        parsed = json.loads(raw) if isinstance(raw, str) and raw else []
    except (ValueError, TypeError):
        return []
    return parsed if isinstance(parsed, list) else []


def _row_to_dict(r: tuple) -> dict:
    return {
        "id": r[0],
        "error_date": _iso(r[1]),
        "description": r[2],
        "est_cost_cny": float(r[3]) if r[3] is not None else None,
        "root_cause": r[4],
        "linked_rule": r[5],
        "created_at": _iso(r[6]),
        "cost_edit_history": _history(r[7]),
        "source_type": r[8],
        "source_id": int(r[9]) if r[9] is not None else None,
        "source_key": r[10],
        "deleted_at": _iso(r[11]),
    }


def _written(row: tuple) -> dict:
    """A write response: the entry as stored plus ``est_cost_in_view`` in CNY (T6; no envelope)."""
    return with_cost_in_view([_row_to_dict(row)])[0]


def _fetch(db, error_id: int) -> Optional[tuple]:
    return db.execute(f"SELECT {_COLUMNS} FROM unforced_errors WHERE id = ?", [error_id]).fetchone()


# ── Validation ───────────────────────────────────────────────────────────────


def _clean_date(value: Any) -> str:
    try:
        datetime.strptime(str(value), "%Y-%m-%d")
    except (ValueError, TypeError) as e:
        raise ValueError(f"error_date must be YYYY-MM-DD, got {value!r}") from e
    return str(value)


def _clean_description(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("description must be non-empty")
    return value.strip()


def _clean_text(value: Any) -> Optional[str]:
    """Optional free text: blank → None."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _clean_rule(value: Any) -> Optional[str]:
    text = _clean_text(value)
    if text is not None and len(text) > LINKED_RULE_MAX:
        raise ValueError(f"linked_rule must be at most {LINKED_RULE_MAX} characters")
    return text


def _clean_cost(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        cost = float(value)
    except (TypeError, ValueError) as e:
        raise ValueError("est_cost_cny must be a number") from e
    if not math.isfinite(cost) or cost < 0:
        raise ValueError("est_cost_cny must be a finite number >= 0")
    return cost


def _clean_source(db, source_type: Optional[str], source_id: Any,
                  source_key: Optional[str]) -> tuple[Optional[str], Optional[int], Optional[str]]:
    if source_type is None:
        return None, None, None
    if source_type not in SOURCE_TYPES:
        raise ValueError(f"source_type must be one of {SOURCE_TYPES}, got {source_type!r}")
    if source_id is None:
        raise ValueError("source_id is required when source_type is set")
    try:
        sid = int(source_id)
    except (TypeError, ValueError) as e:
        raise ValueError("source_id must be an integer") from e
    if source_type == SOURCE_LOSS_REVIEW:
        row = db.execute("SELECT status FROM value_trap_reviews WHERE id = ?", [sid]).fetchone()
        if row is None or row[0] != "ruled":
            raise ValueError(f"loss review {sid} does not exist or is not ruled")
        return source_type, sid, str(sid)
    row = db.execute("SELECT report_type FROM ai_reports WHERE id = ?", [sid]).fetchone()
    if row is None or row[0] != "review":
        raise ValueError(f"AI review {sid} does not exist")
    key = _clean_text(source_key)
    if key is None or len(key) > SOURCE_KEY_MAX:
        raise ValueError(f"source_key is required for ai_review (max {SOURCE_KEY_MAX} characters)")
    return source_type, sid, key


def _assert_no_live_duplicate(db, source_type: Optional[str], source_key: Optional[str],
                              exclude_id: Optional[int] = None) -> None:
    if source_type is None:
        return
    row = db.execute(
        "SELECT id FROM unforced_errors WHERE source_type = ? AND source_key = ? "
        "AND deleted_at IS NULL AND id IS DISTINCT FROM ?",
        [source_type, source_key, exclude_id],
    ).fetchone()
    if row is not None:
        raise MistakeConflictError(
            f"entry {row[0]} is already logged for {source_type} {source_key}"
        )


# ── Read ─────────────────────────────────────────────────────────────────────


def list_unforced_errors(db, *, ctx=None) -> list[dict]:
    """The log, newest first. Soft-deleted entries are excluded (V210). Read-only.

    Each entry also carries ``est_cost_in_view`` in ``ctx``'s currency (T6; CNY without ``ctx``)."""
    rows = db.execute(
        f"""
        SELECT {_COLUMNS}
        FROM unforced_errors
        WHERE deleted_at IS NULL
        ORDER BY error_date DESC, id DESC
        """
    ).fetchall()
    return with_cost_in_view([_row_to_dict(r) for r in rows], ctx)


# ── Write ────────────────────────────────────────────────────────────────────


def create_unforced_error(
    db, error_date: str, description: str, est_cost_cny: Optional[float] = None,
    root_cause: Optional[str] = None, linked_rule: Optional[str] = None,
    source_type: Optional[str] = None, source_id: Optional[int] = None,
    source_key: Optional[str] = None,
) -> dict:
    date_v = _clean_date(error_date)
    desc = _clean_description(description)
    cost = _clean_cost(est_cost_cny)
    cause = _clean_text(root_cause)
    rule = _clean_rule(linked_rule)
    s_type, s_id, s_key = _clean_source(db, source_type, source_id, source_key)
    _assert_no_live_duplicate(db, s_type, s_key)
    new_id = db.execute(
        """
        INSERT INTO unforced_errors
            (error_date, description, est_cost_cny, root_cause, linked_rule,
             source_type, source_id, source_key)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        RETURNING id
        """,
        [date_v, desc, cost, cause, rule, s_type, s_id, s_key],
    ).fetchone()[0]
    return _written(_fetch(db, new_id))


def update_unforced_error(db, error_id: int, fields: dict) -> dict:
    """Partial edit of a live entry (docs/api-specs/mistakes-log.md PATCH).

    ``fields`` holds only the keys the caller sent. A cost change appends one
    ``{ts, old, new}`` entry to ``cost_edit_history``; an unchanged cost appends nothing.
    Raises LookupError for a missing or deleted entry, ValueError for invalid values.
    """
    row = _fetch(db, error_id)
    if row is None or row[11] is not None:
        raise LookupError(f"unforced error {error_id} not found")
    unknown = set(fields) - set(EDITABLE_FIELDS)
    if unknown:
        raise ValueError(f"not editable: {sorted(unknown)}")

    updates: dict[str, Any] = {}
    if "error_date" in fields:
        updates["error_date"] = _clean_date(fields["error_date"])
    if "description" in fields:
        updates["description"] = _clean_description(fields["description"])
    if "root_cause" in fields:
        updates["root_cause"] = _clean_text(fields["root_cause"])
    if "linked_rule" in fields:
        updates["linked_rule"] = _clean_rule(fields["linked_rule"])
    if "est_cost_cny" in fields:
        new_cost = _clean_cost(fields["est_cost_cny"])
        old_cost = float(row[3]) if row[3] is not None else None
        if new_cost != old_cost:
            history = _history(row[7])
            history.append({
                "ts": datetime.now(timezone.utc).isoformat(),
                "old": old_cost,
                "new": new_cost,
            })
            updates["est_cost_cny"] = new_cost
            updates["cost_edit_history"] = json.dumps(history)

    if updates:
        assignments = ", ".join(f"{col} = ?" for col in updates)
        db.execute(
            f"UPDATE unforced_errors SET {assignments} WHERE id = ?",
            [*updates.values(), error_id],
        )
    return _written(_fetch(db, error_id))


def update_unforced_error_cost(db, error_id: int, new_cost_cny: Optional[float]) -> dict:
    """Update est_cost_cny and append to the edit history (R2-7.5). Kept for callers of the
    cost-only edit; same rules as ``update_unforced_error``."""
    return update_unforced_error(db, error_id, {"est_cost_cny": new_cost_cny})


def soft_delete_unforced_error(db, error_id: int) -> dict:
    """Set ``deleted_at`` (nothing is removed). Idempotent. LookupError when the id is unknown."""
    row = _fetch(db, error_id)
    if row is None:
        raise LookupError(f"unforced error {error_id} not found")
    if row[11] is None:
        db.execute(
            "UPDATE unforced_errors SET deleted_at = ? WHERE id = ?", [datetime.now(), error_id]
        )
    return _written(_fetch(db, error_id))


def restore_unforced_error(db, error_id: int) -> dict:
    """Undo a soft delete. LookupError when unknown; MistakeConflictError when another live
    entry now holds the same proposal source."""
    row = _fetch(db, error_id)
    if row is None:
        raise LookupError(f"unforced error {error_id} not found")
    if row[11] is not None:
        _assert_no_live_duplicate(db, row[8], row[10], exclude_id=error_id)
        db.execute("UPDATE unforced_errors SET deleted_at = NULL WHERE id = ?", [error_id])
    return _written(_fetch(db, error_id))
