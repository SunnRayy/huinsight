"""
Verification service — computes fresh verification metrics from existing data sources.

Replaces the --verify-monthly CLI dependency by computing on-demand from:
  - insights table (adoption stats, monthly history)
  - trade_logs table (verdict/outcome counts)
  - strategy_reviewer (allocation drift)

Decision counts and the hit rate come from src/services/decision_definitions.py
(Program RVW D3): only decisions count, and the hit rate is good calls over decisive
verdicts with neutral reported beside it.

Persists a summary row in verification_logs only when asked (sync step P9 (d)).
The /verification/* routes and the Review Center page that read this report were
removed in Program RVW WS-8 (2026-11-16); the 12-month verdict scoreboard is
GET /advisor/reviews/scoreboard.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from src.config import load_config
from src.services.decision_definitions import (
    decision_scope_for,
    decision_verdict_counts,
    hit_rate,
)
from src.services.decision_scorer import compute_insight_adoption_metrics

logger = logging.getLogger(__name__)


def compute_verification_report(db: Any, persist: bool = True) -> dict:
    """
    Aggregate fresh verification metrics from existing data.

    ``persist=True`` (sync P9 (d)) also inserts a summary row into
    verification_logs; ``persist=False`` is a pure read.

    Returns a dict with KPI values, adoption history, and verdict breakdown.
    Safe to call even if trade_logs has no scored rows or insights is empty.
    """
    today = date.today()
    month_start = today.replace(day=1)

    # --- Overall adoption stats (compute_insight_adoption_metrics) ---
    _adoption = compute_insight_adoption_metrics(db)
    total_insights = _adoption["total_insights"]
    adoption_rate = _adoption["adoption_rate"]

    # --- Monthly adoption history ---
    monthly_rows = db.execute(
        """
        SELECT
            DATE_TRUNC('month', created_at)::DATE AS month,
            COUNT(*)                              AS total,
            SUM(CASE WHEN adopted = 1 THEN 1 ELSE 0 END) AS adopted
        FROM insights
        WHERE created_at IS NOT NULL
          AND COALESCE(category, '') != 'lesson'
        GROUP BY DATE_TRUNC('month', created_at)::DATE
        ORDER BY month ASC
        """
    ).fetchall()
    adoption_history = [
        {
            "period_start": str(r[0]) if r[0] else None,
            "adoption_rate": round(int(r[2] or 0) / int(r[1]) * 100, 1) if r[1] else 0.0,
            "total": int(r[1]),
            "adopted": int(r[2] or 0),
        }
        for r in monthly_rows
    ]

    # --- Monthly verdict breakdown (decisions only, last 12 months) ---
    # Rows are months from the last 12 (current month included) with at least one
    # verdict on a decision. 'total_scored' counts every verdict incl. neutral;
    # 'neutrals' is the neutral count.
    scope = decision_scope_for(db, "t")
    window_start = _months_back(month_start, 11)
    verdict_rows = db.execute(
        f"""
        SELECT
            DATE_TRUNC('month', t.log_date)::DATE AS month,
            SUM(CASE WHEN t.verdict = 'good_call'           THEN 1 ELSE 0 END) AS good_calls,
            SUM(CASE WHEN t.verdict = 'regret'              THEN 1 ELSE 0 END) AS regrets,
            SUM(CASE WHEN t.verdict = 'missed_opportunity'  THEN 1 ELSE 0 END) AS missed,
            SUM(CASE WHEN t.verdict = 'bullet_dodged'       THEN 1 ELSE 0 END) AS bullet_dodged,
            COUNT(*) FILTER (WHERE t.verdict IS NOT NULL)                         AS total_scored,
            SUM(CASE WHEN t.verdict = 'neutral'             THEN 1 ELSE 0 END) AS neutrals
        FROM trade_logs t
        WHERE t.log_date IS NOT NULL
          AND t.log_date >= ?
          AND {scope}
        GROUP BY DATE_TRUNC('month', t.log_date)::DATE
        HAVING COUNT(*) FILTER (WHERE t.verdict IS NOT NULL) > 0
        ORDER BY month DESC
        """,
        [window_start],
    ).fetchall()
    verdict_breakdown = [
        {
            "period_start": str(r[0]) if r[0] else None,
            "good_calls": int(r[1] or 0),
            "regrets": int(r[2] or 0),
            "missed_opportunity": int(r[3] or 0),
            "bullet_dodged": int(r[4] or 0),
            "total_scored": int(r[5] or 0),
            "neutrals": int(r[6] or 0),
        }
        for r in verdict_rows
    ]

    # --- Overall verdict KPIs (all decisions, all time) ---
    # One hit rate everywhere: decision_definitions.hit_rate(). 'total_scored' keeps
    # its old meaning here — the decisive count, the hit-rate denominator.
    counts = decision_verdict_counts(db)
    hr = hit_rate(counts)
    total_scored = hr.decisive
    good_calls = hr.good_calls
    verdict_hit_rate = hr.rate

    # --- Portfolio vs benchmark ---
    portfolio_return = None
    benchmark_return = None
    alpha = None
    try:
        from src.verification.monthly_verifier import (
            calculate_benchmark_return,
            calculate_portfolio_return,
        )

        config = load_config()
        benchmark_code = config.get("verification", {}).get("benchmark_code", "000300")
        portfolio_return = calculate_portfolio_return(db, month_start, today)
        benchmark_return = calculate_benchmark_return(db, month_start, today, benchmark_code)
        if portfolio_return is not None and benchmark_return is not None:
            alpha = round(portfolio_return - benchmark_return, 4)
    except Exception as exc:
        logger.warning("Could not compute portfolio vs benchmark returns: %s", exc)

    # --- Max allocation drift vs the active risk profile (Program RVW D2) ---
    max_drift = None
    try:
        from src.services.strategy_reviewer import review_allocation_alignment
        alignment = review_allocation_alignment(db)
        drift_scope = alignment.get("uis_scope_alignment", {})
        drifts = [
            abs(v["drift_pct"])
            for v in drift_scope.values()
            if v.get("drift_pct") is not None
        ]
        if drifts:
            max_drift = round(max(drifts), 2)
    except Exception as exc:
        logger.warning("Could not compute max allocation drift: %s", exc)

    # --- Persist summary to verification_logs (POST /run and sync only) ---
    if persist:
        _persist_summary(
            db, today, month_start, adoption_rate, max_drift, total_insights,
            portfolio_return, benchmark_return, alpha,
        )

    return {
        "verification_date": str(today),
        "period_start": str(month_start),
        "period_end": str(today),
        "adoption_rate": adoption_rate,
        "max_drift": max_drift,
        "total_insights": total_insights,
        "verdict_hit_rate": verdict_hit_rate,
        "good_calls": good_calls,
        "total_scored": total_scored,
        "decision_count": counts["decisions"],
        "decision_hit_rate": hr.as_dict(),
        "portfolio_return": portfolio_return,
        "benchmark_return": benchmark_return,
        "alpha": alpha,
        "adoption_history": adoption_history,
        "verdict_breakdown": verdict_breakdown,
    }


def _months_back(month_start: date, months: int) -> date:
    """First day of the month ``months`` before ``month_start`` (a first-of-month)."""
    index = month_start.year * 12 + (month_start.month - 1) - months
    return date(index // 12, index % 12 + 1, 1)


def _persist_summary(
    db: Any,
    today: date,
    month_start: date,
    adoption_rate: Any,
    max_drift: Any,
    total_insights: Any,
    portfolio_return: Any,
    benchmark_return: Any,
    alpha: Any,
) -> None:
    try:
        db.execute(
            """
            INSERT INTO verification_logs (
                verification_date, verification_type,
                period_start, period_end,
                adoption_rate, max_allocation_drift,
                total_insights, generated_by,
                portfolio_return, benchmark_return, alpha
            ) VALUES (?, 'monthly', ?, ?, ?, ?, ?, 'system', ?, ?, ?)
            """,
            (
                today, month_start, today,
                adoption_rate, max_drift, total_insights,
                portfolio_return, benchmark_return, alpha,
            ),
        )
    except Exception as exc:
        logger.warning("Could not persist verification_log row: %s", exc)
