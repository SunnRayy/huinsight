-- V237: AI run record metadata (P4) and memo-import run/undo metadata on V236 proposal tables (P17)
-- All added columns are nullable so historical rows remain untouched
-- Reversal: drop the added columns below and remove V237 from connector.py, schema.sql and schema_version 237

-- P4: ai_reports run provenance (table created by V4 008_ai_advisor_tables.sql)
ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS primary_model VARCHAR;
ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS fallback_used BOOLEAN;
ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS attempted_models_json VARCHAR;
ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS context_sections_json VARCHAR;
ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS duration_ms INTEGER;

-- P4: llm_usage fallback and timing (table created by V4 008_ai_advisor_tables.sql)
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS primary_model VARCHAR;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS fallback_used BOOLEAN;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS duration_ms INTEGER;

-- P17: strategy_proposal_batches / items run provenance, archive links, and undo timestamps
ALTER TABLE strategy_proposal_batches ADD COLUMN IF NOT EXISTS run_meta_json VARCHAR;
ALTER TABLE strategy_proposal_batches ADD COLUMN IF NOT EXISTS source_memo_ids_json VARCHAR;
ALTER TABLE strategy_proposal_batches ADD COLUMN IF NOT EXISTS undone_at TIMESTAMP;

ALTER TABLE strategy_proposal_items ADD COLUMN IF NOT EXISTS source_file VARCHAR;
ALTER TABLE strategy_proposal_items ADD COLUMN IF NOT EXISTS undone_at TIMESTAMP;
