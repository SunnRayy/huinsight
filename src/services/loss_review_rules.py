"""Loss-review loop rules (docs/api-specs/loss-review-loop.md A3/A4/A5/A7, Program RVW WS-5).

The decisions the scan, the list endpoint, the alerts, the AI Brief and the Reviews
scoreboard share, kept in one place so their numbers cannot disagree:

- ``review_action``     — what one scan does with one evaluated asset (open / refresh /
  resolve-recovered / nothing), including the D5 re-arm rule after a ruling.
- ``resolve_sold_reviews`` — closes open reviews whose position is no longer held.
- ``is_recheck_due`` / ``loss_review_counts`` — the open / overdue / due-for-recheck
  numbers.

Read-only except ``resolve_review`` and ``resolve_sold_reviews`` (called by the scan only).
This module never imports src/services/value_trap.py (that module imports this one).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional

from src.services.verification_config import VerificationConfig, load_verification_config

STATUS_OPEN = "open"
STATUS_RULED = "ruled"
STATUS_RESOLVED_SOLD = "resolved_sold"
STATUS_RESOLVED_RECOVERED = "resolved_recovered"
RESOLVED_STATUSES = (STATUS_RESOLVED_SOLD, STATUS_RESOLVED_RECOVERED)

LOSS_REVIEWS_LINK = "/advisor/reviews?tab=loss-reviews"

_QTY_TOL = 1e-6

# Columns _latest_review() in value_trap.py selects, in order (review_action reads them).
LATEST_REVIEW_COLUMNS = (
    "id, status, trigger_threshold_pct, next_trigger_threshold_pct, "
    "ruling, next_review_date, last_reviewed_at"
)


def as_date(value: Any) -> Optional[date]:
    """date / datetime / ISO string → date; None stays None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def days_open(opened_at: Any, now: Optional[datetime] = None) -> Optional[int]:
    """Whole days since ``opened_at`` (naive local timestamps, like the rest of the table)."""
    if opened_at is None:
        return None
    if isinstance(opened_at, str):
        try:
            opened_at = datetime.fromisoformat(opened_at)
        except ValueError:
            return None
    if not isinstance(opened_at, datetime):
        return None
    return max(0, ((now or datetime.now()) - opened_at).days)


def effective_next_review_date(
    next_review_date: Any, ruled_at: Any, recheck_days: int
) -> Optional[date]:
    """The owner's next_review_date, else ruled_at + the configured re-check interval (A4)."""
    stored = as_date(next_review_date)
    if stored is not None:
        return stored
    ruled = as_date(ruled_at)
    return ruled + timedelta(days=int(recheck_days)) if ruled is not None else None


def rearm_threshold(
    latest: tuple, return_pct: float, cfg: VerificationConfig, today: date
) -> Optional[float]:
    """For an asset whose newest review is ruled: the threshold a new review opens at, or None.

    D5 / spec A4. ``rung`` is the threshold the ruled review was opened at; the deeper rung is
    the stored next_trigger_threshold_pct (hold) or rung - escalation_step_pp (trim/liquidate,
    which store none). A new review opens when the loss reaches the deeper rung, or when the
    review date has arrived and the loss is still at or below ``rung``. The scan only evaluates
    held positions, so "still held" is implied.
    """
    _id, _status, rung_raw, next_raw, _ruling, next_review_date, ruled_at = latest
    rung = float(rung_raw)
    deeper = float(next_raw) if next_raw is not None else rung - cfg.value_trap.escalation_step_pp
    if return_pct <= deeper:
        return deeper
    due = effective_next_review_date(next_review_date, ruled_at, cfg.value_trap.recheck_days)
    if due is not None and today >= due and return_pct <= rung:
        return rung
    return None


def review_action(
    latest: Optional[tuple], return_pct: float, cfg: VerificationConfig, today: date
) -> tuple[str, Optional[float]]:
    """('open' | 'refresh' | 'resolve' | 'none', threshold) for one freshly priced asset."""
    status = latest[1] if latest is not None else None
    if status == STATUS_OPEN:
        threshold = float(latest[2])
        return ("refresh", threshold) if return_pct <= threshold else ("resolve", threshold)
    if status == STATUS_RULED:
        threshold = rearm_threshold(latest, return_pct, cfg, today)
        return ("open", threshold) if threshold is not None else ("none", None)
    # No review yet, or the newest one resolved itself: the configured first rung.
    threshold = cfg.value_trap.trigger_threshold_pct
    return ("open", threshold) if return_pct <= threshold else ("none", None)


def resolve_review(db: Any, review_id: int, status: str, return_pct: Optional[float]) -> None:
    """Close one open review (A3). Never touches a review that is not open."""
    db.execute(
        """
        UPDATE value_trap_reviews
        SET status = ?, resolved_at = CURRENT_TIMESTAMP, resolved_return_pct = ?
        WHERE id = ? AND status = 'open'
        """,
        [status, return_pct, review_id],
    )


def held_asset_ids(db: Any) -> set[str]:
    """Assets with a positive quantity at their own latest non-shadow snapshot (Rule 3)."""
    rows = db.execute(
        """
        WITH latest_per_asset AS (
            SELECT asset_id, MAX(snapshot_date) AS latest_date
            FROM holdings WHERE is_shadow = FALSE
            GROUP BY asset_id
        )
        SELECT h.asset_id
        FROM holdings h
        JOIN latest_per_asset lpa
          ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
        WHERE h.is_shadow = FALSE
        GROUP BY h.asset_id
        HAVING SUM(h.quantity) > ?
        """,
        [_QTY_TOL],
    ).fetchall()
    return {str(r[0]) for r in rows}


def resolve_sold_reviews(db: Any) -> int:
    """Close open reviews whose position is no longer held as resolved_sold. Returns the count.

    The recorded return is the last one the scan saw while the position was held (no current
    price exists for a position that is gone). Guard: when no position at all reads as held,
    nothing is resolved — an empty holdings read must never close every review.
    """
    held = held_asset_ids(db)
    if not held:
        return 0
    rows = db.execute(
        "SELECT id, asset_id, unrealized_return_pct FROM value_trap_reviews WHERE status = 'open'"
    ).fetchall()
    resolved = 0
    for review_id, asset_id, last_return in rows:
        if str(asset_id) not in held:
            resolve_review(db, review_id, STATUS_RESOLVED_SOLD,
                           float(last_return) if last_return is not None else None)
            resolved += 1
    return resolved


def latest_review_ids(rows: list[tuple]) -> set[int]:
    """Ids of the newest review per asset from (id, asset_id, opened_at) rows."""
    newest: dict[str, tuple] = {}
    for review_id, asset_id, opened_at in rows:
        key = (opened_at or datetime.min, review_id)
        if asset_id not in newest or key > newest[asset_id][0]:
            newest[asset_id] = (key, review_id)
    return {v[1] for v in newest.values()}


def is_recheck_due(
    *, status: str, ruling: Optional[str], next_review_date: Any, ruled_at: Any,
    is_latest: bool, held: bool, today: date, recheck_days: int,
) -> bool:
    """A5 recheck_due: the asset's newest review is ruled, its review date has arrived and the
    position is still held."""
    if status != STATUS_RULED or ruling is None or not is_latest or not held:
        return False
    due = effective_next_review_date(next_review_date, ruled_at, recheck_days)
    return due is not None and today >= due


def loss_review_counts(
    db: Any, *, today: Optional[date] = None, now: Optional[datetime] = None,
    cfg: Optional[VerificationConfig] = None,
) -> dict[str, int]:
    """{open, overdue, due_for_recheck} — the one source for the alerts, the AI Brief line, the
    Reviews scoreboard and GET /reviews/value-trap/pending-count. Read-only."""
    cfg = cfg or load_verification_config()
    now = now or datetime.now()
    today = today or now.date()
    rows = db.execute(
        """
        SELECT id, asset_id, status, opened_at, ruling, next_review_date, last_reviewed_at
        FROM value_trap_reviews
        """
    ).fetchall()
    latest = latest_review_ids([(r[0], r[1], r[3]) for r in rows])
    held = held_asset_ids(db) if any(r[2] == STATUS_RULED for r in rows) else set()
    open_n = overdue = due = 0
    for review_id, asset_id, status, opened_at, ruling, next_review_date, ruled_at in rows:
        if status == STATUS_OPEN:
            open_n += 1
            days = days_open(opened_at, now)
            if days is not None and days > cfg.value_trap.overdue_alert_days:
                overdue += 1
        elif is_recheck_due(
            status=status, ruling=ruling, next_review_date=next_review_date, ruled_at=ruled_at,
            is_latest=review_id in latest, held=str(asset_id) in held, today=today,
            recheck_days=cfg.value_trap.recheck_days,
        ):
            due += 1
    return {"open": open_n, "overdue": overdue, "due_for_recheck": due}
