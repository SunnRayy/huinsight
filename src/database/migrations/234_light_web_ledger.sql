-- V234: light web ledger (docs/api-specs/light-web-ledger.md §1)
-- Additive only. No row is written here.
-- Retention (Rule 25): owner-action bounded, human-entered rows only. The audit tables are append-only.
-- Reversal: nothing else reads these tables once they are gone, so removing the five tables, the index and the
-- four sequences restores the V233 schema. Export the rows first, because they are owner-entered.

-- Sequences for light web ledger owner tables (owner-action bounded, human-entered only)
CREATE SEQUENCE IF NOT EXISTS seq_manual_asset_flows_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_manual_asset_flow_audit_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_web_ledger_entries_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_web_ledger_audit_id START 1;

-- Part 1: Dated cash flows for non-broker assets (Bank Wealth, Fixed Income, Pension)
CREATE TABLE IF NOT EXISTS manual_asset_flows (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_manual_asset_flows_id'),
    asset_id VARCHAR NOT NULL,
    flow_date DATE NOT NULL,
    direction VARCHAR NOT NULL CHECK (direction IN ('in', 'out', 'opening')),
    amount DECIMAL(20, 2) NOT NULL CHECK (amount > 0),
    currency VARCHAR NOT NULL DEFAULT 'CNY' CHECK (currency IN ('CNY', 'USD', 'HKD')),
    memo VARCHAR,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Enforce at most one opening flow per asset at the database layer.
-- DuckDB 1.4.3 has no partial index (CREATE INDEX with WHERE raises NotImplementedException), so the
-- condition sits in the indexed expression: every other direction maps to NULL, and NULLs never collide.
CREATE UNIQUE INDEX IF NOT EXISTS idx_manual_asset_flows_one_opening
    ON manual_asset_flows ((CASE WHEN direction = 'opening' THEN asset_id END));

-- Append-only audit log for manual_asset_flows (owner-action bounded)
CREATE TABLE IF NOT EXISTS manual_asset_flow_audit (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_manual_asset_flow_audit_id'),
    flow_id INTEGER NOT NULL,
    asset_id VARCHAR NOT NULL,
    action VARCHAR NOT NULL CHECK (action IN ('create', 'update', 'delete')),
    old_value VARCHAR,
    new_value VARCHAR,
    changed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Part 2: Single-writer authority switch for Gold_Excel and RSU_Excel
CREATE TABLE IF NOT EXISTS ledger_source_authority (
    source_system VARCHAR PRIMARY KEY CHECK (source_system IN ('Gold_Excel', 'RSU_Excel')),
    mode VARCHAR NOT NULL DEFAULT 'excel' CHECK (mode IN ('excel', 'web')),
    cutover_date DATE,
    cutover_at TIMESTAMP,
    note VARCHAR,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (mode = 'excel' OR cutover_date IS NOT NULL)
);

-- Part 2: Owner-authoritative web ledger entries for Gold and RSU (precision matches transactions)
CREATE TABLE IF NOT EXISTS web_ledger_entries (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_web_ledger_entries_id'),
    source_system VARCHAR NOT NULL CHECK (source_system IN ('Gold_Excel', 'RSU_Excel')),
    asset_id VARCHAR NOT NULL,
    transaction_date DATE NOT NULL,
    transaction_type VARCHAR NOT NULL CHECK (transaction_type IN ('buy', 'sell', 'interest', 'vest')),
    quantity DECIMAL(20, 8) NOT NULL CHECK (quantity > 0),
    unit_price DECIMAL(20, 8) NOT NULL CHECK (unit_price >= 0),
    gross_amount DECIMAL(20, 2) NOT NULL CHECK (gross_amount >= 0),
    commission_fee DECIMAL(20, 4) NOT NULL DEFAULT 0 CHECK (commission_fee >= 0),
    currency VARCHAR NOT NULL CHECK (currency IN ('CNY', 'USD')),
    account VARCHAR,
    tax_withheld_shares DECIMAL(20, 8) CHECK (tax_withheld_shares IS NULL OR tax_withheld_shares >= 0),
    bank_receipt DECIMAL(20, 2) CHECK (bank_receipt IS NULL OR bank_receipt >= 0),
    memo VARCHAR,
    archived_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (source_system = 'Gold_Excel' AND currency = 'CNY' AND transaction_type IN ('buy', 'sell', 'interest'))
        OR
        (source_system = 'RSU_Excel' AND currency = 'USD' AND transaction_type IN ('vest', 'sell'))
    )
);

-- Append-only audit log for web_ledger_entries and authority transitions (owner-action bounded)
CREATE TABLE IF NOT EXISTS web_ledger_audit (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_web_ledger_audit_id'),
    entry_id INTEGER,
    source_system VARCHAR NOT NULL,
    action VARCHAR NOT NULL CHECK (action IN ('create', 'update', 'delete', 'cutover_to_web', 'revert_to_excel')),
    old_value VARCHAR,
    new_value VARCHAR,
    changed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
