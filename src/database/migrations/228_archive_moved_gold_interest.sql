-- V228: archive two paper-gold interest rows whose date the owner corrected (BACKLOG B55, owner approval 12-14).
-- The gold import adds rows and removes only exact matches, so a row whose date changed in the workbook stayed
-- beside its corrected copy: the ledger summed above the holding and paper gold lost its cost.
-- Guarded: the two ids (from the cloud DB of 12-14), their old date, and a newer row with an earlier date and the
-- same account, quantity, price and amounts. Nothing links to them (trade_logs, holdings checked 12-14).
-- Order: archive, recompute hint, removal. The hint is set only while an archived row is still in the ledger, so a
-- re-run changes nothing; an earlier pending month wins (attribution.RECOMPUTE_FROM_KEY). It is needed because
-- only income changes here, and the sync's own month comparison looks at month-end values.
-- Retention (AGENTS.md Rule 25): 2 rows, kept; nothing to prune.
-- Reversal: INSERT INTO transactions SELECT * EXCLUDE (archived_at) FROM migration_v228_moved_gold_interest;
-- then drop the archive table, the V228 line in connector.py and the schema_version row 228.
CREATE TABLE IF NOT EXISTS migration_v228_moved_gold_interest AS
SELECT t.*, CAST(CURRENT_TIMESTAMP AS TIMESTAMP) AS archived_at
FROM transactions t
WHERE t.id IN (1090571, 1090572)
  AND t.source_system = 'Gold_Excel' AND t.asset_id = 'ALTS_Paper_Gold' AND t.transaction_type = 'interest'
  AND t.transaction_date = DATE '2026-08-29'
  AND EXISTS (
      SELECT 1 FROM transactions r
      WHERE r.id > t.id AND r.transaction_date < t.transaction_date
        AND r.source_system = t.source_system AND r.asset_id = t.asset_id
        AND r.transaction_type = t.transaction_type AND r.account = t.account
        AND r.quantity = t.quantity AND r.price_unit = t.price_unit
        AND r.amount_gross = t.amount_gross AND r.amount_net = t.amount_net
  );
INSERT INTO sync_state (key, value, updated_at)
SELECT 'attribution_recompute_from', '{"from": "2026-08-01", "by": "v228_moved_gold_interest"}', CURRENT_TIMESTAMP
WHERE NOT EXISTS (SELECT 1 FROM sync_state WHERE key = 'attribution_recompute_from')
  AND EXISTS (SELECT 1 FROM migration_v228_moved_gold_interest a JOIN transactions t ON t.id = a.id);
UPDATE sync_state
SET value = '{"from": "2026-08-01", "by": "v228_moved_gold_interest"}', updated_at = CURRENT_TIMESTAMP
WHERE key = 'attribution_recompute_from'
  AND COALESCE(
      CASE WHEN json_valid(value)
           THEN TRY_CAST(json_extract_string(value, '$.from') AS DATE) >= DATE '2026-08-01'
      END, TRUE)
  AND EXISTS (SELECT 1 FROM migration_v228_moved_gold_interest a JOIN transactions t ON t.id = a.id);
DELETE FROM transactions WHERE id IN (SELECT id FROM migration_v228_moved_gold_interest);
