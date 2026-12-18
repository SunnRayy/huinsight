-- V220: CN Funds ledger corrections (BACKLOG D1, docs/api-specs/cn-ledger-corrections.md).
-- Additive only: two new tables, no data step.
--   cn_ledger_superseded            the pending list a sync derives: CN ledger rows the workbook
--                                   corrected (same source_event_key, a changed detail). Replaced at
--                                   each sync that reads keyed CN rows; nothing is removed at sync.
--   cn_ledger_archived_transactions every column of a transactions row the owner archived from that
--                                   list, plus the row that replaced it and when.
-- Retention (AGENTS.md Rule 25): the pending list holds a handful of rows and is rewritten each sync;
-- the archive grows only by owner approvals (a few rows a year). Nothing to prune.
-- Reversal: insert the archived rows back into transactions (same ids) and re-point
-- trade_logs.linked_transaction_id / holdings.derived_from_transaction_id; then drop both tables,
-- the V220 line in connector.py, their DDL in schema.sql and the schema_version row 220.
CREATE TABLE IF NOT EXISTS cn_ledger_superseded (
    transaction_id INTEGER PRIMARY KEY,
    replacement_id INTEGER NOT NULL,
    source_event_key VARCHAR NOT NULL,
    detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS cn_ledger_archived_transactions (
    id INTEGER PRIMARY KEY,
    transaction_date DATE NOT NULL,
    asset_id VARCHAR NOT NULL,
    asset_name VARCHAR,
    transaction_type VARCHAR NOT NULL,
    quantity DECIMAL(20,8),
    price_unit DECIMAL(20,8),
    amount_gross DECIMAL(20,2),
    amount_net DECIMAL(20,2),
    commission_fee DECIMAL(20,4),
    currency VARCHAR,
    account VARCHAR,
    memo VARCHAR,
    source_system VARCHAR,
    verified BOOLEAN,
    created_at TIMESTAMP,
    is_provisional BOOLEAN,
    raw_business_type VARCHAR,
    confirmation_status VARCHAR,
    counterparty VARCHAR,
    source_event_key VARCHAR,
    bank_receipt DECIMAL(20,2),
    tax_withheld_shares DECIMAL(20,8),
    replacement_id INTEGER NOT NULL,
    archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
