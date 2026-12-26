"""SQL scope predicates, the process-verification flag and column probes."""

from __future__ import annotations

from typing import Any

from src.services._decision_scorer import facade


def _process_verification_flag_enabled() -> bool:
    """Best-effort read of cfg.process_verification.enabled; defaults to False on
    any error (missing config module/file) so the scorer never breaks in an
    environment where the process-verification feature isn't wired up."""
    try:
        from src.services.verification_config import load_verification_config
        return load_verification_config().process_verification.enabled
    except Exception:
        return False


def build_trade_display_scope_sql(alias: str = "trade_logs") -> str:
    """Return a reusable SQL predicate for trade rows shown in Decision Hub display surfaces."""
    p = f"{alias}." if alias else ""
    return f"""
    (
      {p}suggestion_source IS NOT NULL
      OR ({p}ai_suggestion IS NOT NULL AND TRIM({p}ai_suggestion) != '')
      OR ({p}decision_reason IS NOT NULL AND TRIM({p}decision_reason) != '')
      OR ({p}verification_result IS NOT NULL AND TRIM({p}verification_result) != '')
      OR {p}linked_transaction_id IS NOT NULL
    )
    """


def build_ai_attribution_scope_sql(alias: str = "trade_logs", include_linked_memo: bool = False) -> str:
    """Return a reusable SQL predicate for trades with confirmed memo/insight attribution."""
    f = facade()
    p = f"{alias}." if alias else ""
    source_expr = f"LOWER(TRIM(COALESCE({p}suggestion_source, '')))"
    ticker_expr = f"UPPER(regexp_extract(COALESCE({p}asset_id, ''), '([^_\\\\.]+)$', 1))"
    manual_or_generic = "', '".join(
        sorted(
            {
                "manual",
                "human",
                "user",
                *f.GENERIC_SUGGESTION_SOURCES,
            }
        )
    )

    conditions = [
        f"""
        EXISTS (
          SELECT 1
          FROM strategy_memos sm
          WHERE {source_expr} IN ('memo', 'strategy_memo')
            AND sm.memo_date BETWEEN {p}log_date - INTERVAL 90 DAY AND {p}log_date
            AND {ticker_expr} != ''
            AND (
              UPPER(COALESCE(sm.title, '')) LIKE '%' || {ticker_expr} || '%'
              OR UPPER(COALESCE(sm.key_directives, '')) LIKE '%' || {ticker_expr} || '%'
            )
        )
        """,
        f"""
        EXISTS (
          SELECT 1
          FROM insights i
          WHERE COALESCE(i.category, '') != 'lesson'
            AND i.insight_date BETWEEN {p}log_date - INTERVAL 3 DAY AND {p}log_date + INTERVAL 3 DAY
            AND (
              (
                {source_expr} NOT IN ('{manual_or_generic}')
                AND LOWER(TRIM(COALESCE(i.ai_model, ''))) = {source_expr}
              )
              OR (
                {ticker_expr} != ''
                AND UPPER(COALESCE(i.content, '')) LIKE '%' || {ticker_expr} || '%'
              )
            )
        )
        """,
    ]
    if include_linked_memo:
        conditions.insert(0, f"{p}linked_memo_id IS NOT NULL")

    joined = "\n      OR ".join(cond.strip() for cond in conditions)
    return f"""
    (
      {joined}
    )
    """


def _insights_has_title_column(db: Any) -> bool:
    cols = db.execute("PRAGMA table_info('insights')").fetchall()
    # DuckDB returns (cid, name, type, notnull, dflt_value, pk)
    return any(str(c[1]).lower() == "title" for c in cols)


def _table_has_column(db: Any, table_name: str, column_name: str) -> bool:
    cols = db.execute(f"PRAGMA table_info('{table_name}')").fetchall()
    return any(str(c[1]).lower() == column_name.lower() for c in cols)


def _strategy_memos_has_content_col(db: Any) -> bool:
    f = facade()
    try:
        cached = f._STRATEGY_MEMOS_HAS_CONTENT_CACHE.get(db)
    except TypeError:
        cached = None
    if cached is not None:
        return cached
    cols = db.execute("PRAGMA table_info('strategy_memos')").fetchall()
    has_content = any(str(c[1]).lower() == "content" for c in cols)
    if has_content:
        try:
            f._STRATEGY_MEMOS_HAS_CONTENT_CACHE[db] = True
        except TypeError:
            pass
    return has_content
