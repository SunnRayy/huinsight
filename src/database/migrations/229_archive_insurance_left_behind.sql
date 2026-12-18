-- V229: archive four insurance premium rows left behind when their amount was corrected (BACKLOG B56, owner approval 12-16).
-- The import adds rows and removes only exact matches, so a row whose amount changed in the workbook stayed beside its
-- corrected copy (as B55 for gold). Ids from the cloud DB of 12-15, all created by the 11-20 sync.
-- Guarded: the four ids, the insurance source, a premium row, no trade log pointing at it, and exactly the newer copy the
-- workbook holds now: a larger id with the same date, asset, type, account and source and another gross amount.
-- No recompute hint: neither policy has an active holding and attribution does not change (checked 12-16, CNY and USD).
-- Not in schema.sql: an archive table created there would exist empty before this runs.
-- Retention (AGENTS.md Rule 25): 4 rows, kept; nothing to prune.
-- Reversal: INSERT INTO transactions SELECT * EXCLUDE (archived_at) FROM migration_v229_insurance_left_behind;
-- then drop the archive table, the V229 line in connector.py and the schema_version row 229.
CREATE TABLE IF NOT EXISTS migration_v229_insurance_left_behind AS
SELECT t.*, CAST(CURRENT_TIMESTAMP AS TIMESTAMP) AS archived_at
FROM transactions t
WHERE t.id IN (1088260, 1088337, 1088338, 1088339)
  AND t.source_system = 'Insurance_Excel' AND t.transaction_type = 'premium_payment'
  AND NOT EXISTS (SELECT 1 FROM trade_logs l WHERE l.linked_transaction_id = t.id)
  AND EXISTS (
      SELECT 1 FROM transactions r
      WHERE r.id > t.id AND r.transaction_date = t.transaction_date
        AND r.source_system = t.source_system AND r.asset_id = t.asset_id
        AND r.transaction_type = t.transaction_type AND r.account IS NOT DISTINCT FROM t.account
        AND r.amount_gross IS DISTINCT FROM t.amount_gross
  );
DELETE FROM transactions WHERE id IN (SELECT id FROM migration_v229_insurance_left_behind);
