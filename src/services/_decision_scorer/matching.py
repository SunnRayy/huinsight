"""Backfills ``trade_logs.suggestion_source`` from nearby insights and memos."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from src.services._decision_scorer import facade


def match_trades_to_insights(db: Any, trade_id: int | None = None) -> int:
    """Backfill trade_logs.suggestion_source by matching nearby adopted insights."""
    f = facade()
    display_scope = f.build_trade_display_scope_sql("tl")
    trade_filter = "AND tl.id = ?" if trade_id is not None else ""
    params: list[Any] = [trade_id] if trade_id is not None else []
    rows = db.execute(
        f"""
        SELECT id, asset_id, log_date
        FROM trade_logs tl
        WHERE (
            tl.suggestion_source IS NULL
            OR LOWER(TRIM(COALESCE(tl.suggestion_source, ''))) IN (
                '', 'unknown', 'other', 'system', 'strategy_memo', 'imported'
            )
        )
          -- Backfill generic-source rows from display scope; this keeps explicit
          -- manual labels intact while allowing imported/system rows to be attributed.
          AND {display_scope}
          -- Never relabel a row that is verified without a verdict: the reader
          -- provenance ('imported'/NULL) is what exempts it from integrity
          -- check trade_log_verdict_consistency (Rule B v2). Relabeling it to
          -- 'memo' or a model name would manufacture a violation — which a
          -- plain GET of /decisions/scorecard did on any DB with a memo
          -- mentioning an imported trade's ticker (Round 5).
          AND NOT (
              LOWER(COALESCE(tl.verification_status, '')) = 'verified'
              AND tl.verdict IS NULL
          )
          {trade_filter}
        """,
        params,
    ).fetchall()

    updated = 0
    has_title = f._insights_has_title_column(db)
    for row_id, asset_id, log_date in rows:
        trade_date = f._to_date(log_date)
        ticker = f._extract_trade_ticker(asset_id or "")
        if not trade_date or not ticker:
            continue

        if has_title:
            candidates = db.execute(
                """
                SELECT ai_model, title, content
                FROM insights
                WHERE adopted = 1
                  AND insight_date BETWEEN ? AND ?
                ORDER BY insight_date DESC
                """,
                (trade_date - timedelta(days=3), trade_date + timedelta(days=3)),
            ).fetchall()
        else:
            candidates = db.execute(
                """
                SELECT ai_model, '' AS title, content
                FROM insights
                WHERE adopted = 1
                  AND insight_date BETWEEN ? AND ?
                ORDER BY insight_date DESC
                """,
                (trade_date - timedelta(days=3), trade_date + timedelta(days=3)),
            ).fetchall()

        matched = False
        for ai_model, title, content in candidates:
            haystack = f"{title or ''} {content or ''}".upper()
            if ticker not in haystack:
                continue
            source = (ai_model or "unknown").strip().lower()
            if source == "strategy_memo":
                source = "memo"
            db.execute("UPDATE trade_logs SET suggestion_source = ? WHERE id = ?", (source, row_id))
            updated += 1
            matched = True
            break

        if not matched:
            # Fallback: check if a strategy memo directed this trade
            has_content = f._strategy_memos_has_content_col(db)
            select_content = ", content" if has_content else ", NULL AS content"
            memo_rows = db.execute(
                f"""
                SELECT id, title, key_directives{select_content}
                FROM strategy_memos
                WHERE memo_date BETWEEN ? AND ?
                ORDER BY memo_date DESC
                """,
                (trade_date - timedelta(days=90), trade_date),
            ).fetchall()
            for memo_id, memo_title, key_directives, content in memo_rows:
                haystack = f"{memo_title or ''} {key_directives or ''} {content or ''}".upper()
                if ticker in haystack:
                    db.execute(
                        "UPDATE trade_logs SET suggestion_source = ? WHERE id = ?",
                        ("memo", row_id),
                    )
                    updated += 1
                    break

    return updated
