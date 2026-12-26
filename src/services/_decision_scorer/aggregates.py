"""Adoption funnel and per-source leaderboard."""

from __future__ import annotations

from typing import Any

from src.services._decision_scorer import facade


def compute_adoption_funnel(db: Any) -> dict[str, Any]:
    """Adoption funnel (insights) and verdict totals (decisions).

    The verdict counts cover decisions only (Program RVW D3,
    ``decision_definitions.decision_scope_for``) so the funnel's hit rate is the
    same number decision_definitions.hit_rate gives everywhere. ``decision_hit_rate`` is
    ``{rate, good_calls, decisive, neutral}``; rate is None with no decisive verdict.
    """
    f = facade()
    from src.services.decision_definitions import decision_verdict_counts, hit_rate

    insight_stats = db.execute(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN adopted = 1 THEN 1 ELSE 0 END) AS adopted,
            SUM(CASE WHEN adopted = 0 THEN 1 ELSE 0 END) AS rejected,
            SUM(CASE WHEN adopted IS NULL THEN 1 ELSE 0 END) AS pending
        FROM insights
        WHERE COALESCE(category, '') != 'lesson'
        """
    ).fetchone()

    counts = decision_verdict_counts(db)

    return {
        "total": insight_stats[0] or 0,
        "adopted": insight_stats[1] or 0,
        "rejected": insight_stats[2] or 0,
        "pending": insight_stats[3] or 0,
        "good_call": counts[f.VERDICT_GOOD_CALL],
        "regret": counts[f.VERDICT_REGRET],
        "missed_opportunity": counts[f.VERDICT_MISSED_OPPORTUNITY],
        "bullet_dodged": counts[f.VERDICT_BULLET_DODGED],
        "neutral": counts[f.VERDICT_NEUTRAL],
        "decision_count": counts["decisions"],
        "decision_hit_rate": hit_rate(counts).as_dict(),
    }


def compute_leaderboard(db: Any) -> list[dict[str, Any]]:
    """Per-source hit rates and average outcome over AI-attributed decisions.

    Rows are decisions (``decision_definitions``) that also have a confirmed
    memo/insight attribution. Each source's ``hit_rate`` comes from
    ``decision_definitions.hit_rate``: good calls over decisive verdicts, neutral
    reported beside it, None when the source has no decisive verdict.
    ``scored`` still counts every verdict, neutral included.
    """
    f = facade()
    from src.services.decision_definitions import decision_scope_for, hit_rate

    ai_scope = f.build_ai_attribution_scope_sql(
        "tl",
        include_linked_memo=f._table_has_column(db, "trade_logs", "linked_memo_id"),
    )
    decision_scope = decision_scope_for(db, "tl")
    rows = db.execute(
        f"""
        SELECT
            tl.log_date, tl.asset_id, tl.suggestion_source,
            tl.ai_suggestion, tl.decision_reason,
            tl.verdict, tl.outcome_pct
        FROM trade_logs tl
        WHERE {decision_scope}
          AND {ai_scope}
        """
    ).fetchall()

    from src.services.decision_intelligence import normalize_source, resolve_trade_linkage

    grouped: dict[str, dict[str, Any]] = {}
    for log_date, asset_id, suggestion_source, ai_suggestion, decision_reason, verdict, outcome_pct in rows:
        linkage = resolve_trade_linkage(
            db,
            asset_id,
            log_date,
            suggestion_source=suggestion_source,
            ai_suggestion=ai_suggestion,
            decision_reason=decision_reason,
        )
        source = normalize_source(linkage["effective_source"])
        if source in (f.GENERIC_SUGGESTION_SOURCES | {"manual", "human", "user"}):
            continue
        bucket = grouped.setdefault(
            source,
            {"source": source, "total": 0, "scored": 0, "verdicts": {}, "outcomes": []},
        )
        bucket["total"] += 1
        if verdict is not None:
            bucket["scored"] += 1
            bucket["verdicts"][verdict] = bucket["verdicts"].get(verdict, 0) + 1
        if outcome_pct is not None:
            bucket["outcomes"].append(float(outcome_pct))

    result: list[dict[str, Any]] = []
    for source, stats in grouped.items():
        outcomes = stats["outcomes"]
        avg_outcome_pct = (sum(outcomes) / len(outcomes)) if outcomes else None
        hr = hit_rate(stats["verdicts"])
        result.append(
            {
                "source": source,
                "total": stats["total"],
                "scored": stats["scored"],
                "good_call": hr.good_calls,
                "decisive": hr.decisive,
                "neutral": hr.neutral,
                "hit_rate": hr.rate,
                "avg_outcome_pct": round(avg_outcome_pct, 2) if avg_outcome_pct is not None else None,
            }
        )
    result.sort(key=lambda item: (item["good_call"], item["scored"], item["source"]), reverse=True)
    return result
