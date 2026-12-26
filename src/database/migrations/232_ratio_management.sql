-- V232: Emergency fund denominator and asset-group ratio management (docs/api-specs/ratio-management.md F2).
-- Two new tables, nothing seeded: the amounts, bands and groups are owner data typed in on the Settings page.
-- Retention (AGENTS.md Rule 25): one settings row plus at most 20 group rows. Bounded.
-- Reversal: remove the two tables, the V232 line in connector.py, their DDL in schema.sql and the
-- schema_version row 232. No other table refers to them.
CREATE TABLE IF NOT EXISTS portfolio_denominator_settings (
    id                    INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    mode                  VARCHAR NOT NULL,          -- unset | fixed_amount | linked_assets
    fixed_amount          DECIMAL(18,2),             -- in fixed_currency, only with mode fixed_amount
    fixed_currency        VARCHAR(8),                -- CNY | USD
    linked_asset_ids_json VARCHAR,                   -- only with mode linked_assets
    notes                 VARCHAR,
    updated_at            TIMESTAMP NOT NULL         -- UTC
);
CREATE TABLE IF NOT EXISTS ratio_groups (
    group_key             VARCHAR PRIMARY KEY,
    name                  VARCHAR NOT NULL,          -- as the owner typed it, never translated
    name_cn               VARCHAR,
    match_asset_ids_json  VARCHAR NOT NULL,
    match_classes_json    VARCHAR NOT NULL,
    target_pct            DECIMAL(6,2) NOT NULL,     -- percent of the effective denominator, as are the bands
    buy_below_pct         DECIMAL(6,2) NOT NULL,
    sell_above_pct        DECIMAL(6,2) NOT NULL,
    exception_low_pct     DECIMAL(6,2),
    exception_high_pct    DECIMAL(6,2),
    rounding_step         DECIMAL(12,2) NOT NULL DEFAULT 100.00,   -- in the currency a page is shown in
    funding_source_note   VARCHAR,
    sort_order            INTEGER NOT NULL DEFAULT 0,
    notes                 VARCHAR,
    created_at            TIMESTAMP NOT NULL,        -- UTC
    updated_at            TIMESTAMP NOT NULL
);
