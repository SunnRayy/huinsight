-- V217: Monthly Attribution in a non-CNY reporting currency (Program DCY WS-5d,
-- docs/api-specs/attribution.md AM.1, AM.2). Additive only: one new table and its sequence;
-- attribution_monthly (the CNY rows) and every other table are untouched.
--   reporting_currency  'USD' today (the loader refuses anything else). CNY rows are never
--                       written here: they live in attribution_monthly (one store per number).
--   money columns       in the reporting currency, 2 dp. All NULL when unknown_reason is set.
--   fx_basis            NULL = measured; 'not_separated' (fx_effect NULL, price_effect holds the
--                       combined term) or 'not_included' (a QDII fund, AM.3).
--   unknown_reason      NULL, 'missing_rate' or 'missing_native' (AM.2).
--   usd_cny_start/end   USDCNY at the month's boundary days t0 and t1 (audit; NULL if unknown).
-- Identity per known row: mv_end - mv_start = price + COALESCE(fx, 0) + trade + transfer
-- + income + residual.
-- A derived cache, like attribution_monthly: src/services/attribution_in_r.py deletes and
-- rewrites one (reporting_currency, month) partition per recompute; nothing else writes it.
-- Retention (AGENTS.md Rule 25): one row per asset-month per currency, the growth of
-- attribution_monthly; no pruning.
-- Reversal: nothing outside src/services/attribution_in_r.py reads the table. Drop the table
-- and its sequence (DROP TABLE attribution_monthly_in_r, then DROP SEQUENCE
-- seq_attribution_monthly_in_r_id), remove the V217 block in connector.py and the schema.sql
-- mirror, and remove the schema_version row 217 and the sync_state key dcy_attribution_usd_v1.
CREATE SEQUENCE IF NOT EXISTS seq_attribution_monthly_in_r_id START 1;
CREATE TABLE IF NOT EXISTS attribution_monthly_in_r (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_attribution_monthly_in_r_id'),
    reporting_currency VARCHAR NOT NULL,
    month DATE NOT NULL,
    asset_id VARCHAR(50) NOT NULL,
    mv_start DECIMAL(20,2),
    mv_end DECIMAL(20,2),
    price_effect DECIMAL(20,2),
    fx_effect DECIMAL(20,2),
    trade_effect DECIMAL(20,2),
    transfer_effect DECIMAL(20,2),
    income_effect DECIMAL(20,2),
    residual DECIMAL(20,2),
    dq_flag BOOLEAN NOT NULL DEFAULT FALSE,
    fx_basis VARCHAR,
    unknown_reason VARCHAR,
    usd_cny_start DECIMAL(20,10),
    usd_cny_end DECIMAL(20,10),
    computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (reporting_currency, month, asset_id)
);
