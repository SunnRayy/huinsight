"""
Alert generator — produces strategy-aware action items for the Action Inbox.
Runs on-demand (not every sync — keeps it lightweight).
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import List, Dict

from src.database.connector import DatabaseConnector

logger = logging.getLogger(__name__)


def generate_alerts(db: DatabaseConnector) -> List[Dict]:
    """
    Generate strategy-aware alerts.
    Returns list of {category, priority, title, message, data} dicts.
    Categories: drift | strategy | verification | trading | loss_review
    Priorities: high | medium | low
    """
    alerts = []
    today = date.today()

    # 1. Allocation drift: >5pp from the active risk profile's targets.
    #
    # Program RVW D2 (2026-11-15): drift is measured against the active risk
    # profile only (`uis_scope_alignment`). The strategic-targets scope
    # (`target_allocations`) is no longer read for drift. If the profile has no
    # targets there is no drift section at all; `drift_basis()` reports that as
    # None ("not measurable" rather than 0).
    try:
        from src.services.strategy_reviewer import review_allocation_alignment
        alignment = review_allocation_alignment(db)
        scope = alignment.get("uis_scope_alignment", {})

        if scope:
            basis = "risk_profile"
            # Round 7 #1: every drift alert names its yardstick — which profile
            # it measured against, and whether that risk profile is the seeded
            # default the user never chose. The frontend renders the localized
            # line from `data`; `title`/`message` are the English fallback.
            yardstick = drift_yardstick(db, basis)
            for cls, data in scope.items():
                if data.get('status') == 'drifting' and data.get('drift_pct') is not None:
                    drift = abs(data['drift_pct'])
                    if drift > 5:
                        alerts.append({
                            "category": "drift",
                            "priority": "high" if drift > 10 else "medium",
                            "title": f"{cls} allocation drifted {drift:.1f}% from target · {_yardstick_phrase(yardstick)}",
                            "message": f"Current: {data['actual_pct']:.1f}% | Target: {data['target_pct']:.1f}%",
                            "data": {
                                "asset_class": cls,
                                "asset_class_cn": _class_name_cn(db, cls),
                                "drift_pct": drift,
                                "actual_pct": data['actual_pct'],
                                "target_pct": data['target_pct'],
                                "basis": basis,
                                "yardstick": yardstick,
                            },
                        })
    except Exception as e:
        logger.warning(f"Alert generation: allocation drift check failed: {e}")

    # 2. Verification deadlines approaching (within 7 days)
    try:
        upcoming = db.execute("""
            SELECT asset_id, asset_name, log_date, verification_date, action
            FROM trade_logs
            WHERE verification_date IS NOT NULL
              AND verification_result IS NULL
              AND verification_date BETWEEN ? AND ?
            ORDER BY verification_date ASC
        """, (today, today + timedelta(days=7))).fetchall()

        for row in upcoming:
            days_left = (row[3] - today).days
            alerts.append({
                "category": "verification",
                "priority": "high" if days_left <= 3 else "medium",
                "title": f"Verification due in {days_left}d: {row[4]} {row[0]}",
                "message": f"Trade on {row[2]} needs verification by {row[3]}",
                "data": {"asset_id": row[0], "verification_date": str(row[3])},
            })
    except Exception as e:
        logger.warning(f"Alert generation: verification deadline check failed: {e}")

    # 3. High trading frequency alert — decisions only (Program RVW D3): DCA and
    # imported broker/ledger fills are not counted. The limit is the same setting the
    # Strategy page uses (config/verification.yaml trading_frequency: at most N
    # decisions per 30 days); the alert fires at more than twice that limit, as before.
    try:
        from src.services.decision_definitions import decision_scope_for
        from src.services.verification_config import load_verification_config
        limit = load_verification_config().trading_frequency.max_decisions_per_30_days
        if limit is not None:
            cutoff_30d = today - timedelta(days=30)
            count_30d = db.execute(
                f"SELECT COUNT(*) FROM trade_logs t WHERE t.log_date >= ? AND {decision_scope_for(db, 't')}",
                (cutoff_30d,),
            ).fetchone()[0]
            if count_30d > 2 * limit:
                alerts.append({
                    "category": "trading",
                    "priority": "medium",
                    "title": f"High trading frequency: {count_30d} decisions in 30 days",
                    "message": (
                        f"Your plan allows at most {limit:g} decisions per 30 days. "
                        "Review if momentum trading is creeping in."
                    ),
                    "data": {"count_30d": count_30d, "limit_per_30_days": limit},
                })
    except Exception as e:
        logger.warning(f"Alert generation: trading frequency check failed: {e}")

    # 4. Strategy memos with pending directives (last 30 days)
    try:
        recent_memos = db.execute("""
            SELECT id, memo_date, title, key_directives
            FROM strategy_memos
            WHERE memo_date >= ?
            ORDER BY memo_date DESC LIMIT 3
        """, (today - timedelta(days=30),)).fetchall()

        import json
        for memo in recent_memos:
            directives = json.loads(memo[3]) if memo[3] else []
            if directives:
                alerts.append({
                    "category": "strategy",
                    "priority": "low",
                    "title": f"Strategy memo: {memo[2][:60]}",
                    "message": f"Key directive: {directives[0][:120]}" if directives else "Review strategy memo",
                    "data": {"memo_id": memo[0], "date": str(memo[1])},
                })
    except Exception as e:
        logger.warning(f"Alert generation: strategy memo check failed: {e}")

    # 5. Loss reviews (docs/api-specs/loss-review-loop.md A7): one alert for overdue open
    # reviews, one for rulings due for re-check. Counts only — no asset names. Same
    # numbers as the Reviews scoreboard and the AI Brief line (loss_review_counts).
    try:
        alerts.extend(loss_review_alerts(db))
    except Exception as e:
        logger.warning(f"Alert generation: loss review check failed: {e}")

    # Sort by priority
    priority_order = {"high": 0, "medium": 1, "low": 2}
    alerts.sort(key=lambda x: priority_order.get(x["priority"], 3))

    return alerts


def loss_review_alerts(db: DatabaseConnector, counts: dict | None = None) -> List[Dict]:
    """The `loss_review` alerts: overdue open reviews (high), rulings due for re-check
    (medium). Each links to Reviews → Loss reviews. None when nothing is due."""
    from src.services.loss_review_rules import LOSS_REVIEWS_LINK, loss_review_counts
    counts = counts if counts is not None else loss_review_counts(db)
    out: List[Dict] = []
    if counts["overdue"] > 0:
        n = counts["overdue"]
        out.append({
            "category": "loss_review",
            "priority": "high",
            "title": f"{n} loss review{'s' if n != 1 else ''} overdue",
            "message": "Open loss reviews waiting longer than the review window need a ruling.",
            "data": {"kind": "overdue", "count": n, "link": LOSS_REVIEWS_LINK},
        })
    if counts["due_for_recheck"] > 0:
        n = counts["due_for_recheck"]
        out.append({
            "category": "loss_review",
            "priority": "medium",
            "title": f"{n} loss-review ruling{'s' if n != 1 else ''} due for re-check",
            "message": "The review date of an earlier ruling has arrived and the position is still held.",
            "data": {"kind": "recheck", "count": n, "link": LOSS_REVIEWS_LINK},
        })
    return out


def drift_basis(db: DatabaseConnector) -> str | None:
    """Which allocation-target scope `generate_alerts()` measures drift against:
    'risk_profile' when the active risk profile has targets (every install after
    V193), or None when it has none, meaning drift is not measurable at all.

    Program RVW D2: the risk profile is the only basis; strategic targets
    (`target_allocations`) are not read for drift.

    Exists so a caller can tell a genuine "0 drift
    alerts, checked against your risk-profile targets" apart from "0 because
    there is nothing to compare against" -- generate_alerts() itself can't
    express that distinction through its list-of-alerts return type.
    Its only API caller, GET /decisions/stats, was removed in Program RVW WS-8
    (2026-11-16); no production code calls it now.
    """
    try:
        from src.services.strategy_reviewer import review_allocation_alignment
        alignment = review_allocation_alignment(db)
        if alignment.get("uis_scope_alignment"):
            return "risk_profile"
        return None
    except Exception as e:
        logger.warning(f"drift_basis check failed: {e}")
        return None


def drift_yardstick(db: DatabaseConnector, basis: str | None) -> dict | None:
    """What a drift alert measured against (Round 7 #1).

    'risk_profile' -> the active profile's id and name, plus `is_default`: True
    while the active profile has no `activated_by_user_at` (the V193 seed's
    default, never chosen by the user), False once a person has activated one,
    None if that can't be read (a database without the V195 column) — the UI
    then shows no marker rather than guess. Never inferred from the profile's
    name. Any other basis -> None.
    """
    if basis != "risk_profile":
        return None
    try:
        row = db.execute(
            "SELECT id, name, activated_by_user_at IS NULL FROM risk_profiles "
            "WHERE is_active = TRUE ORDER BY id LIMIT 1"
        ).fetchone()
    except Exception:
        try:
            row = db.execute(
                "SELECT id, name, NULL FROM risk_profiles WHERE is_active = TRUE ORDER BY id LIMIT 1"
            ).fetchone()
        except Exception as e:
            logger.warning(f"drift_yardstick: active risk profile unreadable: {e}")
            row = None
    if not row:
        return {"kind": "risk_profile", "profile_id": None, "profile_name": None, "is_default": None}
    return {
        "kind": "risk_profile",
        "profile_id": int(row[0]),
        "profile_name": row[1],
        "is_default": None if row[2] is None else bool(row[2]),
    }


def _yardstick_phrase(yardstick: dict | None) -> str:
    if not yardstick:
        return "vs target"
    name = yardstick.get("profile_name") or "active"
    suffix = " (default)" if yardstick.get("is_default") else ""
    return f"vs risk profile: {name}{suffix}"


def _class_name_cn(db: DatabaseConnector, name: str) -> str | None:
    """taxonomy_classes.name_cn for a class name, so the UI can localize the
    alert the same way it localizes every other class label."""
    try:
        row = db.execute(
            "SELECT name_cn FROM taxonomy_classes WHERE name = ? AND name_cn IS NOT NULL "
            "ORDER BY level, id LIMIT 1",
            [name],
        ).fetchone()
        return row[0] if row else None
    except Exception:
        return None
