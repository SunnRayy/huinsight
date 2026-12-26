"""Lessons, improvements and rule suggestions of a review → ``ai_insights``."""

from __future__ import annotations

from typing import Optional

from src.services.ai_advisor._review_generator import facade


class InsightExtractionMixin:
    """Mixin of ``ReviewGenerator``."""

    def extract_insights(
        self,
        review_content: dict,
        report_id: Optional[int],
        db_path: Optional[str] = None,   # None: resolve_db_path() (A10; never the working directory)
    ) -> None:
        """
        Persist the review's lessons, improvements and rule suggestions to ai_insights.

        Each item either reinforces existing insights (ids the model named from the
        insight library, or an existing row with the same title from another review)
        or becomes a new raw insight. One reinforcing review = one validated case per
        insight, counted once per review (spec: docs/api-specs/insight-reinforcement.md).
        """
        f = facade()
        # Normalize first: this method is called with content_json that may come
        # straight off a stored row, which for anything written before Program
        # BIL is keyed in Chinese. Without this the extraction silently finds
        # nothing and no insight is ever created — a quiet, total no-op.
        db_path = db_path or f.resolve_db_path()
        review_content = f.normalize_section_keys(review_content)
        items = f.insight_items(review_content)
        if not items:
            return

        try:
            conn = f.duckdb.connect(db_path)
            try:
                for item in items:
                    category = item["category"]
                    text = str(item["text"]).strip()
                    title, body = f.title_and_body(text)
                    assets = f.resolve_assets(conn, item.get("assets") or [])

                    # Idempotent guard: this report already created this item.
                    if report_id is not None and conn.execute(
                        """SELECT 1 FROM ai_insights
                           WHERE title = ? AND category = ? AND source_report_id = ?""",
                        [title, category, report_id],
                    ).fetchone():
                        continue

                    targets = [
                        i for i in item.get("reinforces") or []
                        if conn.execute(
                            "SELECT 1 FROM ai_insights WHERE id = ? AND status <> 'deprecated'", [i]
                        ).fetchone()
                    ]
                    if not targets:
                        same_title = conn.execute(
                            """SELECT id FROM ai_insights
                               WHERE title = ? AND category = ? AND status != 'deprecated'
                               ORDER BY id LIMIT 1""",
                            [title, category],
                        ).fetchone()
                        if same_title:
                            targets = [same_title[0]]

                    if targets:
                        if report_id is None:
                            # No provenance: a case cannot be counted once-per-review
                            # (the old 173x inflation path). Nothing to create either.
                            continue
                        for insight_id in targets:
                            f.reinforce(conn, insight_id, report_id, text, assets)
                        continue

                    conn.execute(
                        """INSERT INTO ai_insights
                               (source_report_id, category, title, body, status, confidence,
                                entity_refs, created_at, updated_at)
                           VALUES (?, ?, ?, ?, 'raw', 0.3, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
                        [report_id, category, title, body, ",".join(assets) or None],
                    )

                # Auto-bridge qualifying ai_insights rows into the Decision Hub.
                # Failures are non-fatal and must never break review generation.
                try:
                    _n = f.bridge_ai_insights_to_decision_hub(conn)
                    if _n:
                        f.logger.info("extract_insights: bridged %d insight(s) to Decision Hub", _n)
                except Exception as _bridge_err:
                    f.logger.warning(
                        "bridge_ai_insights_to_decision_hub failed (non-fatal): %s", _bridge_err
                    )
            finally:
                conn.close()
        except Exception as e:
            # Table may not exist yet (migration not run)
            f.logger.warning("Could not save insights to ai_insights: %s", e)
