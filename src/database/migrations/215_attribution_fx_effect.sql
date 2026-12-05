-- V215: Monthly Attribution gains the currency effect (Program DCY WS-3c,
-- docs/api-specs/fx-effect.md A7). Additive only: no existing column changes.
--   fx_effect  CNY, 2 dp. NULL = not separated: price_effect then holds the combined
--              price and currency term (rates unknown, valuation-source change, or a
--              row computed before the split). 0 on CNY assets.
-- Identity: mv_end - mv_start = price + COALESCE(fx, 0) + trade + transfer + income + residual.
-- Retention: one column on an existing table, no new rows (AGENTS.md Rule 25).
ALTER TABLE attribution_monthly ADD COLUMN IF NOT EXISTS fx_effect DECIMAL(20,2);
