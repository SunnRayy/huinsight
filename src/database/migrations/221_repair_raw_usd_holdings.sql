-- V221: repair the USD holdings rows V213 could not split (BACKLOG C7; the owner ruled 12-05: repair).
-- V213 found USD rows whose market_value equals quantity x market_price_unit (ratio within 0.1% of 1),
-- set market_value_native = market_value and left fx_rate NULL. On the 12-05 mirror these are 78
-- shadowed rows (72 Schwab_CSV, 6 PIS_Historical), 2025-11-29 to 2026-03-13. They are two kinds:
--   raw_usd    the unit price is a USD price, so market_value holds USD (an AGENTS.md Rule 2 breach;
--              18 rows, all from the 2026-02-12/13/15 backup restore): market_value is repaired to
--              native x rate.
--   cny_value  the unit price is a CNY price (e.g. IEF at 682.50), so market_value is right and the
--              native amount is the CNY figure (54 rows): market_value_native is repaired to
--              market_value / rate; market_value is unchanged.
-- Kind = the row's unit price / the same asset's USD unit price from the nearest row within 60 days that has an
-- in-band rate (5.5-8.5): 0.8-1.25 = raw_usd, 4.5-11 = cny_value (bitcoin ETFs move, hence the wide
-- band). A row without such a reference (6 PIS_Historical rows; its 4 USD cash deposits match the
-- Financial Summary's CNY figures) or with another ratio is left as it is. The rate is the USDCNY rate on or before the snapshot date,
-- at most 5 days earlier (as lookup_fx); a row without one is left as it is. DOUBLE ratios only (V213).
-- Attribution: the sync recomputes only the current and previous month once the one-time full
-- recompute flag is set, so the last statement clears it and the next sync recomputes every month
-- from HISTORY_FLOOR_MONTH once (src/services/attribution.py, fx-effect.md A7).
-- Re-run: a repaired row has fx_rate set and no longer matches, so both UPDATEs are no-ops.
-- Retention (AGENTS.md Rule 25): the archive holds 72 rows once; nothing to prune.
-- Reversal: UPDATE holdings SET market_value = a.market_value, market_value_native =
-- a.market_value_native, fx_rate = a.fx_rate, fx_date = a.fx_date FROM migration_v221_usd_holdings a
-- WHERE holdings.id = a.id; then drop the archive table, the V221 line in connector.py and the
-- schema_version row 221.
CREATE TABLE IF NOT EXISTS migration_v221_usd_holdings AS
WITH flagged AS (
    SELECT id, asset_id, source_system, snapshot_date, quantity, market_price_unit, market_value,
           market_value_native, fx_rate, fx_date
    FROM holdings
    WHERE UPPER(COALESCE(currency, 'CNY')) = 'USD'
      AND market_value_native IS NOT NULL AND fx_rate IS NULL
      AND quantity > 0 AND market_value <> 0 AND market_price_unit > 0
      AND ABS(CAST(market_value AS DOUBLE) / NULLIF(CAST(market_value_native AS DOUBLE), 0) - 1) < 0.001
),
reference AS (
    SELECT asset_id, snapshot_date,
           CAST(market_value_native AS DOUBLE) / CAST(quantity AS DOUBLE) AS usd_unit
    FROM holdings
    WHERE UPPER(COALESCE(currency, 'CNY')) = 'USD'
      AND CAST(fx_rate AS DOUBLE) BETWEEN 5.5 AND 8.5
      AND quantity > 0 AND market_value_native > 0
),
priced AS (
    SELECT f.*,
           (SELECT r.usd_unit FROM reference r
            WHERE r.asset_id = f.asset_id AND ABS(r.snapshot_date - f.snapshot_date) <= 60
            ORDER BY ABS(r.snapshot_date - f.snapshot_date), r.snapshot_date LIMIT 1) AS usd_unit
    FROM flagged f
)
SELECT id, asset_id, source_system, snapshot_date, market_value, market_value_native, fx_rate, fx_date,
       CASE WHEN CAST(market_price_unit AS DOUBLE) / usd_unit BETWEEN 0.8 AND 1.25 THEN 'raw_usd'
            ELSE 'cny_value' END AS kind,
       CAST(CURRENT_TIMESTAMP AS TIMESTAMP) AS archived_at
FROM priced
WHERE usd_unit > 0
  AND (CAST(market_price_unit AS DOUBLE) / usd_unit BETWEEN 0.8 AND 1.25
       OR CAST(market_price_unit AS DOUBLE) / usd_unit BETWEEN 4.5 AND 11);
UPDATE holdings
SET market_value = ROUND(r.market_value_native * r.rate, 2),
    fx_rate = r.rate,
    fx_date = r.rate_date
FROM (
    SELECT a.id, a.market_value_native, f.rate, f.date AS rate_date
    FROM migration_v221_usd_holdings a
    ASOF JOIN (SELECT date, rate FROM fx_daily WHERE pair = 'USDCNY') f ON a.snapshot_date >= f.date
    WHERE a.kind = 'raw_usd' AND a.snapshot_date - f.date <= 5
) r
WHERE holdings.id = r.id AND holdings.fx_rate IS NULL;
UPDATE holdings
SET market_value_native = ROUND(r.market_value / r.rate, 2),
    fx_rate = r.rate,
    fx_date = r.rate_date
FROM (
    SELECT a.id, a.market_value, f.rate, f.date AS rate_date
    FROM migration_v221_usd_holdings a
    ASOF JOIN (SELECT date, rate FROM fx_daily WHERE pair = 'USDCNY') f ON a.snapshot_date >= f.date
    WHERE a.kind = 'cny_value' AND a.snapshot_date - f.date <= 5
) r
WHERE holdings.id = r.id AND holdings.fx_rate IS NULL;
-- sync_state comes from V11; created here too (same DDL) so the file also runs on its own.
CREATE TABLE IF NOT EXISTS sync_state (
    key VARCHAR PRIMARY KEY,
    value TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
DELETE FROM sync_state WHERE key = 'dcy_attribution_recomputed_v1';
