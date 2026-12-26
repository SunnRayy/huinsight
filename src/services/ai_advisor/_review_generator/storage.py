"""Writes to ``ai_reports`` (reviews and cross-check audits)."""

from __future__ import annotations

from typing import Optional, TYPE_CHECKING

from src.services.ai_advisor._review_generator import facade

if TYPE_CHECKING:
    from src.database.connector import DatabaseConnector


def _save_to_db(
    record: dict, db_path: str, trade_ids: Optional[list[int]] = None
) -> Optional[int]:
    """Insert a record into ai_reports, and the trades it discussed into ai_report_trades
    (V211) in the same transaction. Returns the inserted id or None on failure."""
    f = facade()
    try:
        conn = f.duckdb.connect(db_path)
        try:
            conn.execute("BEGIN TRANSACTION")
            try:
                cols = {str(r[1]) for r in conn.execute("PRAGMA table_info('ai_reports')").fetchall()}
                if "primary_model" in cols:
                    row = conn.execute(
                        """
                        INSERT INTO ai_reports (
                            report_type, title, context_config_json,
                            content_json, content_markdown, model_used,
                            period_start, period_end, prompt_text, raw_response_text,
                            primary_model, fallback_used, attempted_models_json,
                            context_sections_json, duration_ms
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        RETURNING id
                        """,
                        [
                            record["report_type"],
                            record["title"],
                            record["context_config_json"],
                            record["content_json"],
                            record["content_markdown"],
                            record["model_used"],
                            record["period_start"],
                            record["period_end"],
                            record.get("prompt_text"),
                            record.get("raw_response_text"),
                            record.get("primary_model"),
                            record.get("fallback_used"),
                            record.get("attempted_models_json"),
                            record.get("context_sections_json"),
                            record.get("duration_ms"),
                        ],
                    ).fetchone()
                else:
                    row = conn.execute(
                        """
                        INSERT INTO ai_reports (
                            report_type, title, context_config_json,
                            content_json, content_markdown, model_used,
                            period_start, period_end, prompt_text, raw_response_text
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        RETURNING id
                        """,
                        [
                            record["report_type"],
                            record["title"],
                            record["context_config_json"],
                            record["content_json"],
                            record["content_markdown"],
                            record["model_used"],
                            record["period_start"],
                            record["period_end"],
                            record.get("prompt_text"),
                            record.get("raw_response_text"),
                        ],
                    ).fetchone()
                report_id = row[0] if row else None
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            # The trade links are recorded after the review itself is safely saved: a
            # review costs an LLM call and must never be lost because its links could
            # not be written. A failure here leaves the review unlinked and is logged.
            if report_id is not None and trade_ids:
                try:
                    conn.executemany(
                        "INSERT INTO ai_report_trades (report_id, trade_id) VALUES (?, ?) "
                        "ON CONFLICT DO NOTHING",
                        [[report_id, int(t)] for t in sorted(set(trade_ids))],
                    )
                except Exception as link_exc:
                    f.logger.warning(
                        "Review %s saved, but its trade links could not be recorded: %s",
                        report_id, link_exc,
                    )
            return report_id
        finally:
            conn.close()
    except Exception as e:
        f.logger.error("Failed to save review to ai_reports: %s", e)
        return None


def _save_cross_check_to_db(
    db: "DatabaseConnector",
    period_start: str,
    period_end: str,
    context_summary: dict,
    audit_markdown: str,
    model_used: str,
    prompt_text: str,
) -> Optional[int]:
    """Insert a cross_check_audit record into ai_reports via DatabaseConnector.

    Mirrors the brief_generator._save_to_db pattern but accepts a connector directly.
    """
    f = facade()
    import json as _json
    try:
        db.execute(
            """
            INSERT INTO ai_reports (
                report_type, title, context_config_json,
                content_json, content_markdown, model_used,
                period_start, period_end, prompt_text, raw_response_text
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                "cross_check_audit",
                f"Cross-Check Audit {period_start} to {period_end}",
                _json.dumps(context_summary, ensure_ascii=False, default=str),
                _json.dumps({"audit_markdown": audit_markdown}, ensure_ascii=False),
                audit_markdown,
                model_used,
                period_start,
                period_end,
                prompt_text,
                audit_markdown,
            ],
        )
        row = db.execute(
            "SELECT id FROM ai_reports ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else None
    except Exception as e:
        f.logger.error("Failed to save cross_check_audit to ai_reports: %s", e)
        return None
