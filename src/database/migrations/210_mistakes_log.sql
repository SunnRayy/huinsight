-- V210: mistakes log (2026-11-16, docs/api-specs/mistakes-log.md Section B, Program RVW WS-6).
-- Additive and idempotent only: four nullable columns on unforced_errors and one new table.
-- No existing row is rewritten: every existing entry keeps its values and gets NULL in the new
-- columns (a live, hand-typed entry).
--
-- deleted_at: soft delete. Lists and counts exclude rows where it is set. Restore = set it back
--   to NULL (POST /north-star/unforced-errors/{id}/restore).
-- source_type / source_id / source_key: where an accepted proposal came from
--   (loss_review = value_trap_reviews.id, ai_review = ai_reports.id). NULL = typed by hand.
ALTER TABLE unforced_errors ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP;
ALTER TABLE unforced_errors ADD COLUMN IF NOT EXISTS source_type VARCHAR(20);
ALTER TABLE unforced_errors ADD COLUMN IF NOT EXISTS source_id INTEGER;
ALTER TABLE unforced_errors ADD COLUMN IF NOT EXISTS source_key VARCHAR(100);

-- Proposals the owner dismissed, so they are not proposed again.
CREATE TABLE IF NOT EXISTS unforced_error_dismissals (
    source_type VARCHAR(20) NOT NULL,
    source_key VARCHAR(100) NOT NULL,
    dismissed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (source_type, source_key)
);
