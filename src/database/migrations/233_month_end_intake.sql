-- V233: month-end intake desk and per-source freshness (docs/api-specs/month-end-intake.md §1)
-- Additive only. No row is written here.

-- Per-source staleness thresholds (A4) overriding built-in cadence defaults
CREATE TABLE IF NOT EXISTS source_freshness_settings (
    reader_key VARCHAR PRIMARY KEY,
    threshold_days INTEGER CHECK (threshold_days IS NULL OR threshold_days BETWEEN 1 AND 3650),
    exempt BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Lightweight audit trail of committed month-end intake batches (P13 and Phase 3 MCP)
-- Retention: pruned to latest 50 rows on every commit (Rule 25)
CREATE TABLE IF NOT EXISTS intake_batch_runs (
    batch_id VARCHAR PRIMARY KEY,
    target_month VARCHAR NOT NULL,
    file_count INTEGER NOT NULL,
    files_json VARCHAR NOT NULL,
    pass_count INTEGER NOT NULL,
    info_count INTEGER NOT NULL,
    warn_count INTEGER NOT NULL,
    fail_count INTEGER NOT NULL,
    warnings_acknowledged BOOLEAN NOT NULL DEFAULT FALSE,
    checks_json VARCHAR NOT NULL,
    sync_started_at VARCHAR,
    committed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
