-- V211: which trades an AI review discussed (2026-11-16, Program RVW WS-7, BACKLOG P7 item 1,
-- docs/api-specs/advisor-decisions-reviews.md "As built (2026-11-16)").
-- Additive and idempotent only: one new table, no existing row read or rewritten.
--
-- One row per (review, trade): the trade_logs.id values selected for the review period when
-- ReviewGenerator.generate_review saved the ai_reports row (written in the same transaction).
-- If the owner edited the prompt text, some of these trades may have been cut from what the
-- model saw; the set is still the one selected for the period.
-- Reviews generated before V211 have no rows here (no backfill: matching by date would be a guess).
-- Retention: rows go with their review (DELETE /ai-advisor/review/{id} removes them in the same
-- transaction as the ai_reports row). No other writer.
CREATE TABLE IF NOT EXISTS ai_report_trades (
    report_id INTEGER NOT NULL,
    trade_id INTEGER NOT NULL,
    PRIMARY KEY (report_id, trade_id)
);
