-- V209: loss-review loop (2026-11-15, docs/api-specs/loss-review-loop.md A2/A3, Program RVW WS-5).
-- Additive and idempotent only: one new table plus two nullable columns. No existing row is
-- rewritten; every existing value_trap_reviews row keeps its values and gets NULL in the new columns.
--
-- value_trap_scans: one row per loss-review scan (after each sync, or "Run scan now").
-- Retention: the scan itself keeps the newest 200 rows (src/services/loss_review_loop.py).
CREATE SEQUENCE IF NOT EXISTS seq_value_trap_scans_id START 1;
CREATE TABLE IF NOT EXISTS value_trap_scans (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_value_trap_scans_id'),
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP,
    trigger VARCHAR(10) NOT NULL,
    evaluated INTEGER NOT NULL DEFAULT 0,
    opened INTEGER NOT NULL DEFAULT 0,
    refreshed INTEGER NOT NULL DEFAULT 0,
    resolved INTEGER NOT NULL DEFAULT 0,
    deferred_stale INTEGER NOT NULL DEFAULT 0,
    error VARCHAR
);

-- A review that closed itself (status resolved_sold / resolved_recovered): when, and the
-- unrealized return at that moment.
ALTER TABLE value_trap_reviews ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMP;
ALTER TABLE value_trap_reviews ADD COLUMN IF NOT EXISTS resolved_return_pct DECIMAL(10,4);
