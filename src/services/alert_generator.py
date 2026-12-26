"""
Alert generator — produces strategy-aware action items for the Action Inbox.
Runs on-demand (not every sync — keeps it lightweight).
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import List, Dict

from src.database.connector import DatabaseConnector
from src.services.light_ledger.clock import app_today
from src.services.watchers._common import table_exists

logger = logging.getLogger(__name__)


def generate_alerts(
    db: DatabaseConnector,
    failed: List[str] | None = None,
    *,
    by_design: List[Dict] | None = None,
    today: date | None = None,
) -> List[Dict]:
    """Generate strategy-aware alerts (drift, strategy, verification, trading, loss_review, data,
    obligation, thesis_review, exemption, valuation_review). Failed checks append to ``failed``."""
    alerts = []
    failed = [] if failed is None else failed
    today = today or app_today()

    # 1. Allocation drift: >5pp from the active risk profile's targets, unified on
    # build_compass_allocation(db) (rules-and-watchers.md R4 / A7) with fail-open
    # by-design deviation exemptions.
    try:
        if table_exists(db, "risk_profile_allocations") and table_exists(db, "taxonomy_classes"):
            from src.services.compass_allocation import build_compass_allocation
            from src.services.watchers.exemptions import (
                list_deviation_exemptions,
                match_deviation_exemption,
            )

            rows = build_compass_allocation(db)
            top_targets = [
                r for r in rows
                if r.get("is_top_level") and r.get("has_target") and r.get("drift_pct") is not None
            ]
            if top_targets:
                basis = "risk_profile"
                yardstick = drift_yardstick(db, basis)
                exemptions: List[Dict] = []
                if table_exists(db, "deviation_exemptions"):
                    try:
                        exemptions = list_deviation_exemptions(db, today=today)["exemptions"]
                    except Exception as e:
                        logger.warning("Alert generation: exemption read failed (fail-open): %s", e)
                        if "exemption" not in failed:
                            failed.append("exemption")
                for row in top_targets:
                    signed_drift = float(row["drift_pct"])
                    abs_drift = abs(signed_drift)
                    if abs_drift <= 5:
                        continue
                    cls = str(row["class_name"])
                    cls_cn = row.get("class_name_cn") or _class_name_cn(db, cls)
                    matched = match_deviation_exemption(exemptions, cls, signed_drift, today=today)
                    if matched is not None:
                        if by_design is not None:
                            by_design.append({
                                "asset_class": cls,
                                "asset_class_cn": cls_cn,
                                "drift_pct": signed_drift,
                                "actual_pct": row["current_pct"],
                                "target_pct": row["target_pct"],
                                "exemption_id": matched["id"],
                                "reason_code": matched["reason_code"],
                                "reason_note": matched["reason_note"],
                                "expires_on": matched["expires_on"],
                            })
                        continue
                    phrase = _yardstick_phrase(yardstick)
                    alerts.append({
                        "category": "drift",
                        "priority": "high" if abs_drift > 10 else "medium",
                        "title": f"{cls} allocation drifted {abs_drift:.1f}% from target · {phrase}",
                        "message": f"Current: {row['current_pct']:.1f}% | Target: {row['target_pct']:.1f}%",
                        "data": {
                            "asset_class": cls,
                            "asset_class_cn": cls_cn,
                            "drift_pct": abs_drift,
                            "actual_pct": row["current_pct"],
                            "target_pct": row["target_pct"],
                            "basis": basis,
                            "yardstick": yardstick,
                        },
                    })
    except Exception as e:
        logger.warning(f"Alert generation: allocation drift check failed: {e}")
        failed.append("drift")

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
        failed.append("verification")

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
        failed.append("trading")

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
        failed.append("strategy")

    # 5. Loss reviews (docs/api-specs/loss-review-loop.md A7): one alert for overdue open
    # reviews, one for rulings due for re-check. Counts only — no asset names. Same
    # numbers as the Reviews scoreboard and the AI Brief line (loss_review_counts).
    try:
        alerts.extend(loss_review_alerts(db))
    except Exception as e:
        logger.warning(f"Alert generation: loss review check failed: {e}")
        failed.append("loss_review")

    # 6. Data completeness & freshness (P10 G1, A4): overdue month-end + deduplicated stale sources
    try:
        alerts.extend(data_freshness_alerts(db, today=today))
    except Exception as e:
        logger.warning(f"Alert generation: data freshness check failed: {e}")
        failed.append("data")

    # 7a-c & 8. Watchers (P14 / V235): isolated checks guarded by table_exists for pre-V235 DBs.
    from src.services.watchers.exemptions import exemption_alerts
    from src.services.watchers.obligations import obligation_alerts
    from src.services.watchers.theses import thesis_review_alerts
    from src.services.watchers.valuation_reviews import valuation_review_alerts

    for table, cat, fn in (
        ("obligations", "obligation", obligation_alerts),
        ("asset_theses", "thesis_review", thesis_review_alerts),
        ("deviation_exemptions", "exemption", exemption_alerts),
        ("valuation_reviews", "valuation_review", valuation_review_alerts),
    ):
        try:
            if table_exists(db, table):
                alerts.extend(fn(db, today=today))
        except Exception as e:
            logger.warning("Alert generation: %s check failed: %s", cat, e)
            if cat not in failed:
                failed.append(cat)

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


def data_freshness_alerts(db: DatabaseConnector, *, today: date | None = None) -> List[Dict]:
    """Check #6 (P10 G1): overdue month-end checklist + deduplicated A4 stale sources."""
    from src.financial_analysis.flow_coverage import coverage_status
    from src.services import settings_manager, source_freshness
    from src.sources.registry import get_registry

    out: List[Dict] = []
    flagged_readers: set[str] = set()

    # 6a. Overdue month-end waiting month (normal <=15d grace period stays silent)
    cov = coverage_status(db)
    month_end = (cov or {}).get("month_end") or {}
    for item in month_end.get("months") or []:
        if (
            item.get("state") == "waiting"
            and item.get("overdue") is True
            and int(item.get("done", 0)) < int(item.get("total", 0))
        ):
            for inp in item.get("inputs") or []:
                if inp.get("done"):
                    continue
                action = str(inp.get("action") or "")
                if action.startswith("upload_reader:"):
                    flagged_readers.add(action.split(":", 1)[1])
                elif inp.get("upload"):
                    flagged_readers.add(str(inp["upload"]))
            month_str = str(item.get("month") or "")
            done = int(item.get("done", 0))
            total = int(item.get("total", 0))
            out.append({
                "category": "data",
                "priority": "medium",
                "title": f"Month-end data overdue for {month_str}",
                "message": f"{done}/{total} month-end inputs ready for {month_str}.",
                "data": {
                    "kind": "month_end_overdue",
                    "month": month_str,
                    "done": done,
                    "total": total,
                    "missing_readers": sorted(flagged_readers),
                    "link": "/data-sources#month-end",
                },
            })
            break

    # 6b. Stale sources from A4, excluding any reader already named by month_end_overdue
    settings = settings_manager.load_settings()
    freshness = source_freshness.get_sources_freshness(db, settings, today=today)
    reg = get_registry()
    key_to_sys = reg.key_to_system()
    display_names = reg.source_display_names()
    stale_readers: List[str] = []
    stale_labels: List[str] = []
    for reader_key, state in freshness.items():
        if state.stale_status == "stale" and reader_key not in flagged_readers:
            stale_readers.append(reader_key)
            sys_name = key_to_sys.get(reader_key, "")
            stale_labels.append(display_names.get(sys_name, reader_key))

    if stale_readers:
        n = len(stale_readers)
        out.append({
            "category": "data",
            "priority": "medium",
            "title": f"{n} data source{'s' if n != 1 else ''} stale",
            "message": f"Stale sources: {', '.join(stale_labels)}.",
            "data": {
                "kind": "sources_stale",
                "count": n,
                "readers": stale_readers,
                "reader_labels": stale_labels,
                "link": "/data-sources#sources-table",
            },
        })
    return out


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
