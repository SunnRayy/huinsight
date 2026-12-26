-- V225: reprice superseded holdings snapshots that carry a later close (BACKLOG B42, the owner approved 12-12).
-- Why: before commit c83358c1 (2026-11-20) the price refresh (_update_from_dsa, src/sync/dsa_sync.py)
-- wrote the LATEST market_daily close to every non-shadowed row of an asset, not only its newest
-- snapshot. The writer is fixed (_dsa_predicate, Principle 4 of docs/api-specs/native-values.md), but
-- the superseded rows it repriced earlier still hold a later price, so month-end values and Monthly
-- Attribution from 2026-02 are wrong. The current writer can still leave the same mark when a reader
-- snapshot dated before the last refresh's close lands after that refresh (12-03/12-04 rows).
-- Signature of a damaged row (selection by joins only, never by decimal literals): a non-legacy row
-- that is NOT the newest of its (asset_id, source_system) and whose CAST(price_updated_at AS DATE) is
-- later than the next snapshot_date of the same (asset_id, source_system). On the 12-12 mirror about
-- 284 rows: CN_Fund_Excel, Schwab_CSV, RSU_Excel, Broker_IBKR, Gold_Excel. Out of scope: the PIS family
-- (LEGACY_HOLDING_SOURCES in src/sync/phases/_common.py) and 'AIA' (attribution BOUNDARY_LEGACY_SOURCES).
-- Step 1 archives every signature row first (repaired or not) in migration_v225_repriced_holdings:
--   status 'repriced'      the row gets the new values below
--   status 'not_repriced'  left as it is, reason no_close (no close within 7 days on or before the
--                          snapshot), no_fx_rate (foreign row, no rate > 0 within fx.LOOKBACK_DAYS = 5
--                          days), no_quantity, or unsupported_currency (not CNY, USD or HKD)
-- Step 2: market_price_unit = the newest market_daily close (> 0) on or before snapshot_date and at most
-- 7 days before it, matched with _MD_MATCH of dsa_sync.py (same regexes, h = d), market_value_native =
-- ROUND(quantity x close, 2). USD/HKD: fx_rate/fx_date = newest fx_daily rate > 0 for USDCNY/HKDCNY in
-- [snapshot_date - 5, snapshot_date] (as src/services/money/fx.rate), market_value = ROUND(native x rate,
-- 2). CNY: market_value = native, fx_rate/fx_date kept (1 / NULL). price_updated_at = the close's date,
-- price_source = 'b42_restated_close'. Never touched: quantity, is_shadow, snapshot_date, cost columns,
-- the newest row of any (asset_id, source_system). No row created or deleted.
-- Step 3: sync_state 'attribution_recompute_from' (attribution.RECOMPUTE_FROM_KEY) set to 2026-02-01 so
-- the next sync's recompute_after_sync rewrites the stored months from there; an earlier pending hint
-- wins (rsu_restate._request_attribution_recompute). Written only while a repair is still pending.
-- RSU_Excel: the B33 restatement (src/sync/phases/rsu_restate.py) recomputes value from the row's own
-- price and rate, so the repaired price carries through.
-- Re-run: the archive is created once, a repaired row no longer matches its archived old
-- price_updated_at, and the hint is written only while a repair is pending, so nothing changes.
-- Retention (AGENTS.md Rule 25): the archive holds one row per signature row once; nothing to prune.
-- Not mirrored in schema.sql: schema.sql runs first on every start, and an empty archive created there
-- would turn this copy into a no-op (as V214, V222, V223).
-- Reversal: UPDATE holdings SET market_price_unit = a.old_market_price_unit, market_value =
-- a.old_market_value, market_value_native = a.old_market_value_native, fx_rate = a.old_fx_rate,
-- fx_date = a.old_fx_date, price_source = a.old_price_source, price_updated_at = a.old_price_updated_at,
-- updated_at = a.old_updated_at FROM migration_v225_repriced_holdings a WHERE holdings.id = a.id AND
-- a.status = 'repriced'; then drop the archive table, the V225 line in connector.py and the
-- schema_version row 225, and set the attribution_recompute_from hint again so the months follow.
-- sync_state comes from V11; created here too (same DDL) so the file also runs on its own.
CREATE TABLE IF NOT EXISTS sync_state (
    key VARCHAR PRIMARY KEY,
    value TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS migration_v225_repriced_holdings AS
WITH snapshot_dates AS (
    SELECT DISTINCT asset_id, source_system, snapshot_date
    FROM holdings
),
next_dates AS (
    SELECT asset_id, source_system, snapshot_date,
           LEAD(snapshot_date) OVER (PARTITION BY asset_id, source_system ORDER BY snapshot_date)
               AS next_snapshot_date
    FROM snapshot_dates
),
damaged AS (
    SELECT h.id, h.asset_id, h.source_system, h.snapshot_date, n.next_snapshot_date,
           UPPER(COALESCE(h.currency, 'CNY')) AS currency, h.quantity,
           h.market_price_unit, h.market_value, h.market_value_native, h.fx_rate, h.fx_date,
           h.price_source, h.price_updated_at, h.updated_at
    FROM holdings h
    JOIN next_dates n
      ON n.asset_id = h.asset_id AND n.source_system = h.source_system
     AND n.snapshot_date = h.snapshot_date
    WHERE n.next_snapshot_date IS NOT NULL
      AND h.price_updated_at IS NOT NULL
      AND CAST(h.price_updated_at AS DATE) > n.next_snapshot_date
      AND h.source_system NOT IN ('PIS', 'PIS_SQLite', 'PIS_Excel', 'PIS_Historical', 'AIA')
),
closes AS (
    SELECT d.id, md.date AS close_date, md.close,
           ROW_NUMBER() OVER (PARTITION BY d.id ORDER BY md.date DESC, md.id DESC) AS rn
    FROM damaged d
    JOIN market_daily md ON (
        REGEXP_EXTRACT(d.asset_id, '^[^_]+_[^_]+_(.+)$', 1) = md.code
        OR (REGEXP_EXTRACT(d.asset_id, '^[^_]+_[^_]+_(.+)$', 1) = ''
            AND REGEXP_EXTRACT(d.asset_id, '^[^_]+_(.+)$', 1) = md.code)
    )
    WHERE md.date <= d.snapshot_date
      AND md.date >= d.snapshot_date - 7
      AND md.close > 0
),
rates AS (
    SELECT d.id, f.date AS rate_date, f.rate,
           ROW_NUMBER() OVER (PARTITION BY d.id ORDER BY f.date DESC) AS rn
    FROM damaged d
    JOIN fx_daily f ON f.pair = d.currency || 'CNY'
    WHERE d.currency IN ('USD', 'HKD')
      AND f.date <= d.snapshot_date
      AND f.date >= d.snapshot_date - 5
      AND f.rate > 0
),
priced AS (
    SELECT d.*, c.close AS new_close, c.close_date, r.rate, r.rate_date,
           ROUND(CAST(d.quantity AS DOUBLE) * CAST(c.close AS DOUBLE), 2) AS native_calc,
           CASE
               WHEN c.close IS NULL THEN 'no_close'
               WHEN d.quantity IS NULL THEN 'no_quantity'
               WHEN d.currency NOT IN ('CNY', 'USD', 'HKD') THEN 'unsupported_currency'
               WHEN d.currency <> 'CNY' AND r.rate IS NULL THEN 'no_fx_rate'
               ELSE NULL
           END AS reason
    FROM damaged d
    LEFT JOIN closes c ON c.id = d.id AND c.rn = 1
    LEFT JOIN rates r ON r.id = d.id AND r.rn = 1
)
SELECT id, asset_id, source_system, snapshot_date, next_snapshot_date, currency,
       market_price_unit AS old_market_price_unit,
       market_value AS old_market_value,
       market_value_native AS old_market_value_native,
       fx_rate AS old_fx_rate,
       fx_date AS old_fx_date,
       price_source AS old_price_source,
       price_updated_at AS old_price_updated_at,
       updated_at AS old_updated_at,
       new_close,
       close_date,
       CASE WHEN currency = 'CNY' THEN fx_rate ELSE CAST(rate AS DECIMAL(20,10)) END AS new_fx_rate,
       CASE WHEN currency = 'CNY' THEN fx_date ELSE rate_date END AS new_fx_date,
       CAST(native_calc AS DECIMAL(20,2)) AS new_market_value_native,
       CAST(CASE WHEN currency = 'CNY' THEN native_calc
                 ELSE ROUND(native_calc * CAST(rate AS DOUBLE), 2) END AS DECIMAL(20,2)) AS new_market_value,
       CASE WHEN reason IS NULL THEN 'repriced' ELSE 'not_repriced' END AS status,
       reason,
       CAST(CURRENT_TIMESTAMP AS TIMESTAMP) AS archived_at
FROM priced;
INSERT INTO sync_state (key, value, updated_at)
SELECT 'attribution_recompute_from', '{"from": "2026-02-01", "by": "v225_reprice_superseded_history"}',
       CURRENT_TIMESTAMP
WHERE NOT EXISTS (SELECT 1 FROM sync_state WHERE key = 'attribution_recompute_from')
  AND EXISTS (
      SELECT 1 FROM migration_v225_repriced_holdings a
      JOIN holdings h ON h.id = a.id
      WHERE a.status = 'repriced'
        AND h.price_updated_at IS NOT DISTINCT FROM a.old_price_updated_at
  );
UPDATE sync_state
SET value = '{"from": "2026-02-01", "by": "v225_reprice_superseded_history"}',
    updated_at = CURRENT_TIMESTAMP
WHERE key = 'attribution_recompute_from'
  AND COALESCE(
      CASE WHEN json_valid(value)
           THEN TRY_CAST(json_extract_string(value, '$.from') AS DATE) >= DATE '2026-02-01'
      END, TRUE)
  AND value IS DISTINCT FROM '{"from": "2026-02-01", "by": "v225_reprice_superseded_history"}'
  AND EXISTS (
      SELECT 1 FROM migration_v225_repriced_holdings a
      JOIN holdings h ON h.id = a.id
      WHERE a.status = 'repriced'
        AND h.price_updated_at IS NOT DISTINCT FROM a.old_price_updated_at
  );
UPDATE holdings
SET market_price_unit = a.new_close,
    market_value_native = a.new_market_value_native,
    market_value = a.new_market_value,
    fx_rate = a.new_fx_rate,
    fx_date = a.new_fx_date,
    price_updated_at = CAST(a.close_date AS TIMESTAMP),
    price_source = 'b42_restated_close',
    updated_at = CURRENT_TIMESTAMP
FROM migration_v225_repriced_holdings a
WHERE holdings.id = a.id
  AND a.status = 'repriced'
  AND holdings.price_updated_at IS NOT DISTINCT FROM a.old_price_updated_at;
