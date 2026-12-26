"""Read-only loads of the review period's trades and memos."""

from __future__ import annotations

from typing import Optional

from src.services.ai_advisor._review_generator import facade


def _load_trades_text(
    period_start: str,
    period_end: str,
    db_path: str,
) -> Optional[str]:
    """Trade lines for question generation, with source, linked memo and reason."""
    f = facade()
    try:
        conn = f.connect_read_connection(db_path)
        try:
            return f.format_review_trades(conn, period_start, period_end)
        finally:
            conn.close()
    except Exception as e:
        f.logger.warning("Could not load trade_logs (%s): %s", db_path, e)
        return None


def _load_memos_text(
    period_start: str,
    period_end: str,
    db_path: str,
    language: Optional[str] = None,
) -> Optional[str]:
    """Strategy memos in force during the period, for question generation."""
    f = facade()
    try:
        conn = f.connect_read_connection(db_path)
        try:
            return f.format_review_memos(conn, period_start, period_end, language)
        finally:
            conn.close()
    except Exception as e:
        f.logger.warning("Could not load strategy_memos (%s): %s", db_path, e)
        return None


def _load_review_trade_ids(period_start: str, period_end: str, db_path: str) -> list[int]:
    """trade_logs ids of the review's trade set ([] when they cannot be read).

    An unreadable set leaves the review unlinked rather than failing it: the review
    text is still useful, and a missing link shows as "no review" on the Decisions log.
    """
    f = facade()
    try:
        conn = f.connect_read_connection(db_path)
        try:
            return f.review_trade_ids(conn, period_start, period_end)
        finally:
            conn.close()
    except Exception as e:
        f.logger.warning("Could not read the review's trade ids (%s): %s", db_path, e)
        return []
