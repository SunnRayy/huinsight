"""Trades and strategy memos of one review period, for the Review prompts."""

from __future__ import annotations

from typing import Any, Optional

from src.services.ai_advisor._context_builder import facade

# Per-trade decision context is trimmed so a long note cannot crowd out the trade list.
_REVIEW_REASON_CHARS = 160
_REVIEW_MEMO_TITLE_CHARS = 80


def _short(text: Any, limit: int) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


# The review's trade set: every trade_logs row in the review period. format_review_trades
# renders it into the prompt and review_trade_ids records it beside the saved review
# (ai_report_trades, V211); both read this one predicate so they cannot drift apart.
_REVIEW_TRADES_WHERE = "tl.log_date >= ? AND tl.log_date <= ?"


def review_trade_ids(conn: Any, period_start: str, period_end: str) -> list[int]:
    """trade_logs ids of the review's trade set (the rows format_review_trades renders)."""
    f = facade()
    rows = conn.execute(
        f"SELECT tl.id FROM trade_logs tl WHERE {f._REVIEW_TRADES_WHERE} ORDER BY tl.log_date, tl.id",
        [period_start, period_end],
    ).fetchall()
    return [int(r[0]) for r in rows]


def format_review_trades(conn: Any, period_start: str, period_end: str) -> str | None:
    """Trade lines for both Review steps: the trade plus why it was made.

    Each line carries the trade's source (manual / memo / imported), the strategy
    memo it is linked to and its recorded decision reason, so the review judges
    memo-directed trades as plan execution instead of asking why they happened.
    """
    f = facade()
    try:
        rows = conn.execute(
            f"""
            SELECT
                tl.log_date,
                tl.asset_id,
                COALESCE(NULLIF(TRIM(tl.asset_name), ''), ar.display_name) AS display_name,
                tl.action,
                tl.quantity,
                tl.price,
                tl.decision_grade,
                tl.suggestion_source,
                sm.id,
                sm.memo_date,
                sm.title,
                tl.decision_reason
            FROM trade_logs tl
            LEFT JOIN asset_registry ar ON tl.asset_id = ar.canonical_id
            LEFT JOIN strategy_memos sm ON sm.id = tl.linked_memo_id
            WHERE {f._REVIEW_TRADES_WHERE}
            ORDER BY tl.log_date, tl.id
            """,
            [period_start, period_end],
        ).fetchall()
    except Exception as e:
        f.logger.warning("format_review_trades failed: %s", e)
        return None

    if not rows:
        return None

    lines = []
    for (
        log_date, asset_id, display_name, action, quantity, price, grade,
        source, memo_id, memo_date, memo_title, reason,
    ) in rows:
        label = f._format_trade_label(asset_id, display_name)
        currency = f._infer_trade_currency(asset_id)
        price_text = f._format_currency_value(currency, price)
        line = f"{log_date} | {label} | {action} | qty={quantity} | price={price_text} | grade={grade}"
        if source:
            line += f" | source={source}"
        if memo_id is not None:
            line += f" | memo=#{memo_id} {memo_date} {f._short(memo_title, f._REVIEW_MEMO_TITLE_CHARS)}"
        if reason and str(reason).strip():
            line += f" | reason={f._short(reason, f._REVIEW_REASON_CHARS)}"
        lines.append(line)
    return "\n".join(lines)


def format_review_memos(
    conn: Any, period_start: str, period_end: str, language: Optional[str] = None
) -> str | None:
    """Full text of the strategy memos that governed a review period.

    Included: the newest memo dated before the period (in force at its start),
    every memo dated inside the period, and any older memo a period trade links
    to. Scoped to the review period, not to today, and independent of the
    strategy tier toggle: a review without the plan reads planned trades as
    unexplained ones.
    """
    f = facade()
    lang = language or f._DEFAULT_CONTEXT_LANGUAGE
    try:
        rows = conn.execute(
            """
            WITH at_start AS (
                SELECT id FROM strategy_memos
                WHERE memo_date < CAST(? AS DATE)
                ORDER BY memo_date DESC, id DESC
                LIMIT 1
            ),
            linked AS (
                SELECT DISTINCT linked_memo_id AS id FROM trade_logs
                WHERE log_date >= ? AND log_date <= ? AND linked_memo_id IS NOT NULL
            )
            SELECT sm.id, sm.memo_date, sm.title, sm.strategic_bias, sm.key_directives, sm.content,
                   sm.memo_date >= CAST(? AS DATE) AND sm.memo_date <= CAST(? AS DATE) AS in_period,
                   sm.id IN (SELECT id FROM at_start) AS is_at_start
            FROM strategy_memos sm
            WHERE (sm.memo_date >= CAST(? AS DATE) AND sm.memo_date <= CAST(? AS DATE))
               OR sm.id IN (SELECT id FROM at_start)
               OR sm.id IN (SELECT id FROM linked)
            ORDER BY sm.memo_date, sm.id
            """,
            [period_start, period_start, period_end, period_start, period_end, period_start, period_end],
        ).fetchall()
    except Exception as e:
        f.logger.warning("format_review_memos failed: %s", e)
        return None

    if not rows:
        return None

    sections = [f._label("review_memos_header", lang)]
    for memo_id, memo_date, title, bias, directives_raw, content, in_period, is_at_start in rows:
        if in_period:
            role = f._label("review_memo_issued_in_period", lang)
        elif is_at_start:
            role = f._label("review_memo_in_force_at_start", lang)
        else:
            role = f._label("review_memo_linked_by_trade", lang)
        heading = f"### #{memo_id} · {memo_date} · {title or 'Untitled Memo'}"
        if bias:
            heading += f" [{bias}]"
        heading += f" ({role})"
        body = (content or "").strip()
        if not body:
            directives = f._coerce_directives(directives_raw)
            body = "\n".join(f"- {d}" for d in directives) if directives else f._label("no_body", lang)
        sections.append(f"\n{heading}\n\n{body}")
    return "\n".join(sections)
