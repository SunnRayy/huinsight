-- V226: restate superseded insurance values that were not cash values (BACKLOG B45, owner approved 12-14).
-- Why: old insurance rows held a PIS estimate, the premiums paid (the sync read a cash value of 0 as missing,
-- BACKLOG B46) or an old workbook estimate, so Monthly Attribution's month ends were wrong. The Financial
-- Summary (balance_sheet_monthly) holds the right value of each month. Plan:
-- docs/archive/2026-12-14-insurance-history.md. No policy is named here: this file is exported publicly.
-- Rows: 16 ids of the 12-12 mirror, each taken only with its source, its date, an INS_ id, is_shadow and a
-- value > 0. On any other database nothing matches and nothing below happens.
-- Step 1 archives in migration_v226_insurance_history:
--   action 'corrected'      the row gets new_value: the month's Financial Summary column whose name is
--                           投资资产_长期保险_ plus a prefix of the policy's name; 0 for a policy without one
--   action 'not_corrected'  left as it is: that month has no readable 长期保险 value
--   action 'added'          a copy of a row of the 2026-12-01 snapshot (copied_from_id) to add on 2026-11-30.
--                           The workbook corrected in November is dated by its upload, 12-01. Every policy is
--                           copied, because attribution reads a snapshot as the full list. Only when rows were
--                           corrected, no Insurance_Excel row is dated 11-30, and the November value is known.
-- Step 2 asks for the recompute: sync_state 'attribution_recompute_from' (attribution.RECOMPUTE_FROM_KEY) =
-- 2026-01-01; an earlier pending hint wins. Written only while a change is still pending.
-- Step 3 writes the corrected rows: value, native value, cost and unit price where one was stored,
-- price_source 'b45_restated_value'. Step 4 adds the November rows, shadowed.
-- Never touched: the 2026-12-01 snapshot, any active row, transactions, the source 'PIS'.
-- Re-run, also after a crash between statements: the archive is created once and holds the plan; a corrected
-- row carries the new price_source and an added row exists, so each step does only what is still missing.
-- Retention (AGENTS.md Rule 25): 31 rows once; nothing to prune.
-- Not mirrored in schema.sql: an empty archive created there would make this a no-op (as V214, V222 to V225).
-- Reversal: UPDATE holdings SET market_value = a.old_market_value, market_value_native =
-- a.old_market_value_native, cost_price_unit = a.old_cost_price_unit, market_price_unit =
-- a.old_market_price_unit, price_source = a.old_price_source, updated_at = a.old_updated_at FROM
-- migration_v226_insurance_history a WHERE holdings.id = a.id AND a.action = 'corrected'; remove the holdings
-- rows with price_source 'b45_restated_value' that match an 'added' archive row on snapshot_date, asset_id and
-- source_system; then drop the archive table, the V226 line in connector.py and the schema_version row 226,
-- and set the attribution_recompute_from hint again so the months follow.
-- sync_state comes from V11; created here too (same DDL) so the file also runs on its own.
CREATE TABLE IF NOT EXISTS sync_state (
    key VARCHAR PRIMARY KEY,
    value TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS migration_v226_insurance_history AS
WITH targets(id, source_system, snapshot_date) AS (VALUES
    (2295, 'PIS_Historical', DATE '2025-12-31'),
    (2296, 'PIS_Historical', DATE '2025-12-31'),
    (2297, 'PIS_Historical', DATE '2025-12-31'),
    (2344, 'PIS_Historical', DATE '2026-01-31'),
    (2345, 'PIS_Historical', DATE '2026-01-31'),
    (2346, 'PIS_Historical', DATE '2026-01-31'),
    (6698, 'Insurance_Excel', DATE '2026-02-28'),
    (6699, 'Insurance_Excel', DATE '2026-02-28'),
    (6700, 'Insurance_Excel', DATE '2026-02-28'),
    (8383, 'Insurance_Excel', DATE '2026-03-09'),
    (8384, 'Insurance_Excel', DATE '2026-03-09'),
    (107119, 'Insurance_Excel', DATE '2026-05-05'),
    (107120, 'Insurance_Excel', DATE '2026-05-05'),
    (108224, 'Insurance_Excel', DATE '2026-05-23'),
    (109939, 'Insurance_Excel', DATE '2026-05-29'),
    (111085, 'Insurance_Excel', DATE '2026-06-06')
),
fs AS (
    SELECT month, SUBSTR(k, LENGTH('投资资产_长期保险_') + 1) AS policy,
           TRY_CAST(json_extract_string(payload, '/' || k) AS DECIMAL(20,2)) AS recorded
    FROM (SELECT snapshot_date AS month, payload, UNNEST(json_keys(payload)) AS k FROM balance_sheet_monthly)
    WHERE STARTS_WITH(k, '投资资产_长期保险_') AND LENGTH(k) > LENGTH('投资资产_长期保险_')
),
policies AS (
    SELECT DISTINCT policy FROM fs
),
damaged AS (
    SELECT h.*, CAST(DATE_TRUNC('month', h.snapshot_date) AS DATE) AS month,
           (SELECT MAX(p.policy) FROM policies p WHERE STARTS_WITH(SUBSTR(h.asset_id, 5), p.policy)) AS policy
    FROM holdings h
    JOIN targets t ON t.id = h.id AND t.source_system = h.source_system AND t.snapshot_date = h.snapshot_date
    WHERE STARTS_WITH(h.asset_id, 'INS_') AND h.is_shadow AND h.market_value > 0
),
valued AS (
    SELECT d.*,
           CASE WHEN NOT EXISTS (SELECT 1 FROM fs WHERE fs.month = d.month AND fs.recorded IS NOT NULL) THEN NULL
                WHEN d.policy IS NULL THEN CAST(0 AS DECIMAL(20,2))
                ELSE (SELECT MAX(fs.recorded) FROM fs WHERE fs.month = d.month AND fs.policy = d.policy)
           END AS new_value
    FROM damaged d
),
november AS (
    SELECT h.*,
           (SELECT MAX(p.policy) FROM policies p WHERE STARTS_WITH(SUBSTR(h.asset_id, 5), p.policy)) AS policy
    FROM holdings h
    WHERE h.source_system = 'Insurance_Excel' AND h.snapshot_date = DATE '2026-12-01'
      AND STARTS_WITH(h.asset_id, 'INS_')
      AND EXISTS (SELECT 1 FROM valued v WHERE v.new_value IS NOT NULL)
      AND NOT EXISTS (SELECT 1 FROM holdings x
                      WHERE x.source_system = 'Insurance_Excel' AND x.snapshot_date = DATE '2026-11-30')
),
added AS (
    SELECT n.*,
           CASE WHEN n.policy IS NULL THEN COALESCE(n.market_value, 0)
                ELSE (SELECT MAX(fs.recorded) FROM fs
                      WHERE fs.month = DATE '2026-11-01' AND fs.policy = n.policy)
           END AS new_value
    FROM november n
)
SELECT CASE WHEN new_value IS NULL THEN 'not_corrected' ELSE 'corrected' END AS action,
       id, CAST(NULL AS INTEGER) AS copied_from_id, asset_id, source_system, snapshot_date, quantity,
       market_value AS old_market_value,
       market_value_native AS old_market_value_native,
       cost_price_unit AS old_cost_price_unit,
       market_price_unit AS old_market_price_unit,
       price_source AS old_price_source,
       updated_at AS old_updated_at,
       new_value,
       CAST(CURRENT_TIMESTAMP AS TIMESTAMP) AS archived_at
FROM valued
UNION ALL
SELECT 'added', NULL, id, asset_id, source_system, DATE '2026-11-30', quantity,
       NULL, NULL, NULL, NULL, NULL, NULL,
       new_value,
       CAST(CURRENT_TIMESTAMP AS TIMESTAMP)
FROM added
WHERE EXISTS (SELECT 1 FROM added a WHERE a.policy IS NOT NULL)
  AND NOT EXISTS (SELECT 1 FROM added a WHERE a.new_value IS NULL);
INSERT INTO sync_state (key, value, updated_at)
SELECT 'attribution_recompute_from', '{"from": "2026-01-01", "by": "v226_restate_insurance_history"}',
       CURRENT_TIMESTAMP
WHERE NOT EXISTS (SELECT 1 FROM sync_state WHERE key = 'attribution_recompute_from')
  AND EXISTS (
      SELECT 1 FROM migration_v226_insurance_history a JOIN holdings h ON h.id = a.id
      WHERE a.action = 'corrected' AND h.price_source IS DISTINCT FROM 'b45_restated_value'
  );
UPDATE sync_state
SET value = '{"from": "2026-01-01", "by": "v226_restate_insurance_history"}',
    updated_at = CURRENT_TIMESTAMP
WHERE key = 'attribution_recompute_from'
  AND COALESCE(
      CASE WHEN json_valid(value)
           THEN TRY_CAST(json_extract_string(value, '$.from') AS DATE) >= DATE '2026-01-01'
      END, TRUE)
  AND EXISTS (
      SELECT 1 FROM migration_v226_insurance_history a JOIN holdings h ON h.id = a.id
      WHERE a.action = 'corrected' AND h.price_source IS DISTINCT FROM 'b45_restated_value'
  );
UPDATE holdings
SET market_value = a.new_value,
    market_value_native = a.new_value,
    cost_price_unit = CASE WHEN a.old_cost_price_unit > 0 THEN a.new_value / COALESCE(NULLIF(a.quantity, 0), 1)
                           ELSE a.old_cost_price_unit END,
    market_price_unit = CASE WHEN a.old_market_price_unit IS NULL THEN NULL
                             ELSE a.new_value / COALESCE(NULLIF(a.quantity, 0), 1) END,
    price_source = 'b45_restated_value',
    updated_at = CURRENT_TIMESTAMP
FROM migration_v226_insurance_history a
WHERE holdings.id = a.id
  AND a.action = 'corrected'
  AND holdings.price_source IS DISTINCT FROM 'b45_restated_value';
INSERT INTO holdings (snapshot_date, asset_id, asset_name, asset_type, quantity, unit, cost_price_unit,
                      market_price_unit, market_value, currency, account, source_system, is_shadow,
                      market_value_native, fx_rate, fx_date, price_source)
SELECT a.snapshot_date, h.asset_id, h.asset_name, h.asset_type, h.quantity, h.unit,
       CASE WHEN h.cost_price_unit > 0 THEN a.new_value / COALESCE(NULLIF(h.quantity, 0), 1)
            ELSE h.cost_price_unit END,
       CASE WHEN h.market_price_unit IS NULL THEN NULL
            ELSE a.new_value / COALESCE(NULLIF(h.quantity, 0), 1) END,
       a.new_value, h.currency, h.account, h.source_system, TRUE,
       a.new_value, h.fx_rate, h.fx_date, 'b45_restated_value'
FROM migration_v226_insurance_history a
JOIN holdings h ON h.id = a.copied_from_id
WHERE a.action = 'added'
ON CONFLICT DO NOTHING;
