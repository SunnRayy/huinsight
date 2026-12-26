"""The Strategy page's Alignment tab and per-memo decision counts (Program RVW WS-6b).

Contract: ``docs/api-specs/advisor-strategy.md``. Every function here is a pure
read on the connection it is given; nothing is written and no other connection
is opened.

Nothing is recomputed that already has a home:

* allocation drift is the Allocation Report's own computation,
  :func:`src.services.compass_allocation.build_compass_allocation`, in the
  report's default view (rebalanceable classes only, no pending overlay). Drift
  is against the active risk profile only (decision D2);
* "a decision" is :func:`src.services.decision_definitions.decision_scope_for`
  (decision D3);
* the trading-frequency threshold is ``trading_frequency.max_decisions_per_30_days``
  in ``config/verification.yaml`` (it was a literal in ``strategy_reviewer``).
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any, Callable, Optional

from src.services.compass_allocation import build_compass_allocation
from src.services.decision_definitions import decision_scope_for
from src.services.light_ledger.clock import app_today
from src.services.verification_config import load_verification_config
from src.services.watchers._common import table_exists
from src.services.watchers.exemptions import list_deviation_exemptions, match_deviation_exemption

logger = logging.getLogger(__name__)

ALLOCATION_REPORT_PATH = "/compass"
FREQUENCY_WINDOWS = (30, 60, 90)
THRESHOLD_SOURCE = "config/verification.yaml: trading_frequency.max_decisions_per_30_days"
SECTIONS = ("allocation", "memo_share", "trading_frequency")


# ── Allocation vs the active risk profile ──────────────────────────────────


def _active_risk_profile(db: Any) -> Optional[dict[str, Any]]:
    """The active risk profile (lowest id if several), or None when none is active.

    ``is_default`` follows the drift alerts' yardstick
    (``alert_generator.drift_yardstick``): True while ``activated_by_user_at``
    is NULL, None when the column does not exist.
    """
    try:
        row = db.execute(
            "SELECT id, name, name_en, activated_by_user_at IS NULL FROM risk_profiles "
            "WHERE is_active = TRUE ORDER BY id LIMIT 1"
        ).fetchone()
    except Exception:
        row = db.execute(
            "SELECT id, name, name_en, NULL FROM risk_profiles WHERE is_active = TRUE ORDER BY id LIMIT 1"
        ).fetchone()
    if not row:
        return None
    return {
        "id": int(row[0]),
        "name": row[1],
        "name_en": row[2],
        "is_default": None if row[3] is None else bool(row[3]),
    }


def _has_table(db: Any, table: str) -> bool:
    try:
        db.execute(f"SELECT 1 FROM {table} LIMIT 0")
        return True
    except Exception:
        return False


def allocation_vs_profile(db: Any, *, today: Optional[date] = None) -> dict[str, Any]:
    """Top-level classes of the Allocation Report, with no-target placeholders as None."""
    on = today or app_today()
    profile = _active_risk_profile(db) if _has_table(db, "risk_profiles") else None
    rows = build_compass_allocation(db)  # report defaults; returns a plain list
    exemptions: list[dict[str, Any]] = []
    if table_exists(db, "deviation_exemptions"):
        exemptions = list_deviation_exemptions(db, today=on)["exemptions"]

    classes: list[dict[str, Any]] = []
    for row in rows:
        if not row.get("is_top_level"):
            continue
        has_target = bool(row.get("has_target"))
        drift_pct = row["drift_pct"] if has_target else None
        matched = (
            match_deviation_exemption(exemptions, str(row["class_name"]), float(drift_pct), today=on)
            if drift_pct is not None and row["status"] in ("over", "under")
            else None
        )
        classes.append(
            {
                "class_name": row["class_name"],
                "class_name_cn": row.get("class_name_cn"),
                "actual_pct": row["current_pct"],
                "target_pct": row["target_pct"] if has_target else None,
                "drift_pct": drift_pct,
                "tolerance_pct": row["tolerance_pct"],
                "status": row["status"],
                "by_design_exemption": (
                    None
                    if matched is None
                    else {
                        "id": matched["id"],
                        "reason_code": matched["reason_code"],
                        "reason_note": matched["reason_note"],
                        "expires_on": matched["expires_on"],
                        "max_exempt_drift_pp": matched["max_exempt_drift_pp"],
                    }
                ),
            }
        )

    with_target = [c for c in classes if c["drift_pct"] is not None]
    largest = max(with_target, key=lambda c: abs(c["drift_pct"]), default=None)
    drifting = [c for c in with_target if c["status"] in ("over", "under")]
    return {
        "risk_profile": profile,
        "classes": classes,
        "largest_drift": (
            None
            if largest is None
            else {
                "class_name": largest["class_name"],
                "class_name_cn": largest["class_name_cn"],
                "drift_pct": largest["drift_pct"],
            }
        ),
        "drifting_count": None if not with_target else len(drifting),
        "exempted_drifting_count": (
            None if not with_target else sum(1 for c in drifting if c["by_design_exemption"] is not None)
        ),
        "report_path": ALLOCATION_REPORT_PATH,
    }


# ── Decisions made under a memo ────────────────────────────────────────────


def _has_memo_link_column(db: Any) -> bool:
    rows = db.execute("PRAGMA table_info('trade_logs')").fetchall()
    return "linked_memo_id" in {str(r[1]).lower() for r in rows}


def _count_decisions(db: Any, start: date, end: date, *, memo_linked_only: bool = False) -> int:
    where = [decision_scope_for(db, "t"), "t.log_date >= ?", "t.log_date <= ?"]
    if memo_linked_only:
        where.append("t.linked_memo_id IS NOT NULL")
    row = db.execute(
        f"SELECT COUNT(*) FROM trade_logs t WHERE {' AND '.join(where)}", [start, end]
    ).fetchone()
    return int(row[0] or 0) if row else 0


def memo_share(db: Any, *, today: date, days: int) -> dict[str, Any]:
    """Of the decisions in [today - days, today], how many were made under a memo."""
    start = today - timedelta(days=days)
    decisions = _count_decisions(db, start, today)
    linked = (
        _count_decisions(db, start, today, memo_linked_only=True) if _has_memo_link_column(db) else 0
    )
    return {
        "days": days,
        "from": start.isoformat(),
        "to": today.isoformat(),
        "decisions": decisions,
        "memo_linked": linked,
        "pct": round(linked / decisions * 100, 1) if decisions > 0 else None,
    }


# ── Trading frequency ─────────────────────────────────────────────────────


def trading_frequency(db: Any, *, today: date, threshold: Optional[float]) -> dict[str, Any]:
    """Decisions in the last 30 / 60 / 90 days against the configured monthly threshold."""
    windows = []
    for days in FREQUENCY_WINDOWS:
        count = _count_decisions(db, today - timedelta(days=days), today)
        limit = None if threshold is None else round(threshold * days / 30, 1)
        windows.append(
            {
                "days": days,
                "decisions": count,
                "limit": limit,
                "status": None if limit is None else ("within" if count <= limit else "above"),
            }
        )
    return {
        "max_decisions_per_30_days": threshold,
        "threshold_source": THRESHOLD_SOURCE,
        "windows": windows,
    }


# ── The endpoint payloads ─────────────────────────────────────────────────


def strategy_alignment(db: Any, *, today: date, days: int) -> dict[str, Any]:
    """The three Alignment sections, each isolated (AGENTS.md Rule 12, partial results).

    A failing section is None and named in ``errors`` with the exception type.
    Raises when every section failed, so the route answers an error, not an empty 200.
    """
    threshold = load_verification_config().trading_frequency.max_decisions_per_30_days
    builders: dict[str, Callable[[], dict[str, Any]]] = {
        "allocation": lambda: allocation_vs_profile(db, today=today),
        "memo_share": lambda: memo_share(db, today=today, days=days),
        "trading_frequency": lambda: trading_frequency(db, today=today, threshold=threshold),
    }
    payload: dict[str, Any] = {"as_of": today.isoformat()}
    errors: dict[str, str] = {}
    last_exc: Optional[Exception] = None
    for name in SECTIONS:
        try:
            payload[name] = builders[name]()
        except Exception as exc:  # isolate: the other sections still serve
            logger.exception("advisor/strategy/alignment: section %s failed", name)
            payload[name] = None
            errors[name] = type(exc).__name__
            last_exc = exc
    if len(errors) == len(SECTIONS) and last_exc is not None:
        raise last_exc
    payload["errors"] = errors
    return payload


def memo_decision_counts(db: Any) -> dict[str, int]:
    """Decisions per strategy memo (memo id → count). Memos with none are absent;
    links to a memo that no longer exists are not counted. One query."""
    if not _has_memo_link_column(db):
        return {}  # a database from before memo links: no decision is under a memo
    rows = db.execute(
        f"""
        SELECT t.linked_memo_id, COUNT(*)
        FROM trade_logs t
        JOIN strategy_memos m ON m.id = t.linked_memo_id
        WHERE {decision_scope_for(db, 't')}
        GROUP BY t.linked_memo_id
        ORDER BY t.linked_memo_id
        """
    ).fetchall()
    return {str(int(r[0])): int(r[1]) for r in rows}
