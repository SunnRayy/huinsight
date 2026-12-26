-- V236: Draft-only strategy proposal batches and items (shared by Phase 3A MCP and Phase 3B Memo Import Confirmation Desk)
-- Retention (AGENTS.md Rule 25): max 50 items per batch, max 50 pending_review batches, newest 200 terminal batches retained on insert
-- Reversal: drop strategy_proposal_items, strategy_proposal_batches, 1 index, and 2 sequences, remove V236 from connector.py, schema.sql and schema_version 236

CREATE SEQUENCE IF NOT EXISTS seq_strategy_proposal_batches_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_strategy_proposal_items_id START 1;

CREATE TABLE IF NOT EXISTS strategy_proposal_batches (
    id             INTEGER PRIMARY KEY DEFAULT nextval('seq_strategy_proposal_batches_id'),
    batch_key      VARCHAR NOT NULL UNIQUE,
    source_type    VARCHAR NOT NULL CHECK (source_type IN ('mcp_agent', 'memo_markdown', 'json_import')),
    source_label   VARCHAR NOT NULL,
    source_memo_id INTEGER,
    summary        VARCHAR,
    status         VARCHAR NOT NULL DEFAULT 'pending_review' CHECK (status IN ('pending_review', 'partially_applied', 'applied', 'discarded', 'undone')),
    item_count     INTEGER NOT NULL DEFAULT 0 CHECK (item_count >= 0 AND item_count <= 50),
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at    TIMESTAMP,
    applied_at     TIMESTAMP,
    discard_reason VARCHAR
);

CREATE TABLE IF NOT EXISTS strategy_proposal_items (
    id                      INTEGER PRIMARY KEY DEFAULT nextval('seq_strategy_proposal_items_id'),
    batch_id                INTEGER NOT NULL,
    item_index              INTEGER NOT NULL CHECK (item_index >= 0),
    entity_type             VARCHAR NOT NULL CHECK (entity_type IN ('emergency_fund', 'ratio_group', 'valuation_anchor', 'obligation', 'cash_earmark', 'asset_thesis', 'deviation_exemption')),
    target_key              VARCHAR,
    diff_action             VARCHAR NOT NULL CHECK (diff_action IN ('create', 'update', 'duplicate_skip', 'conflict')),
    existing_snapshot_json  VARCHAR,
    payload_json            VARCHAR NOT NULL,
    validation_errors_json  VARCHAR,
    source_excerpt          VARCHAR,
    selected                BOOLEAN NOT NULL DEFAULT TRUE,
    status                  VARCHAR NOT NULL DEFAULT 'pending_review' CHECK (status IN ('pending_review', 'applied', 'skipped', 'discarded', 'failed', 'undone')),
    applied_entity_ref_json VARCHAR,
    error_code              VARCHAR,
    created_at              TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at              TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    applied_at              TIMESTAMP,
    UNIQUE (batch_id, item_index)
);

CREATE INDEX IF NOT EXISTS idx_strategy_proposal_batches_status
    ON strategy_proposal_batches (status, created_at);
