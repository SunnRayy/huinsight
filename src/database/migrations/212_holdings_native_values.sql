-- V212: holdings keep their native amount, the rate applied and that rate's date
-- (Program DCY WS-2, docs/api-specs/native-values.md A1, ADR-030). Additive only:
-- no column is dropped or renamed, market_value stays CNY (AGENTS.md Rule 2).
--   market_value_native  value in holdings.currency, 2 dp (NULL = unknown)
--   fx_rate              CNY per 1 unit of currency that produced market_value (1 on CNY rows)
--   fx_date              date of the fx_daily row used (always NULL on CNY rows)
-- Invariant on rows with both set: |market_value - market_value_native * fx_rate| <= 0.05.
-- Retention: three columns on an existing table, no new rows (AGENTS.md Rule 25).
ALTER TABLE holdings ADD COLUMN IF NOT EXISTS market_value_native DECIMAL(20,2);
ALTER TABLE holdings ADD COLUMN IF NOT EXISTS fx_rate DECIMAL(20,10);
ALTER TABLE holdings ADD COLUMN IF NOT EXISTS fx_date DATE;
