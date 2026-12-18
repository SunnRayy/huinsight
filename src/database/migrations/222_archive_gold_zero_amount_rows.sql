-- V222: archive three paper-gold ledger rows stored without their amount (the owner approved 12-05, BACKLOG R17).
-- The 2026-11-09 06:00 sync read three 招行 rows of Gold_transactions.xlsx whose amount cells were formulas
-- saved without a result (before the uncached-formula guard, cd72a5be, shipped that day): amount_gross NULL,
-- amount_net 0. Once the workbook held the numbers, the next sync added the real rows next to them (the
-- identity tuple includes the amount), so the 招行 ledger summed above its holding and paper gold's FIFO
-- cost was unknown. The three rows (ids from the 12-05 cloud DB):
--   1087550  2025-06-21 interest   twin 1089133
--   1087571  2025-12-31 buy        twin 1089154
--   1087572  2025-12-31 buy        twin 1089155
-- Guarded: a row is archived only if it still has those ids, no gross amount, a zero net amount, and a twin
-- (same asset, account, date, type, units and price) with a real amount. Nothing links to them (no trade_logs
-- or holdings reference, checked 12-05). The workbook and the DB agree on every other row.
-- Re-run: the archive is created once and the rows are gone, so nothing happens.
-- Retention (AGENTS.md Rule 25): 3 rows, kept; nothing to prune.
-- Reversal: INSERT INTO transactions SELECT * EXCLUDE (archived_at) FROM migration_v222_gold_zero_rows;
-- then drop the archive table, the V222 line in connector.py and the schema_version row 222.
CREATE TABLE IF NOT EXISTS migration_v222_gold_zero_rows AS
SELECT t.*, CAST(CURRENT_TIMESTAMP AS TIMESTAMP) AS archived_at
FROM transactions t
WHERE t.id IN (1087550, 1087571, 1087572)
  AND t.asset_id = 'ALTS_Paper_Gold' AND t.account = '招行' AND t.source_system = 'Gold_Excel'
  AND t.amount_gross IS NULL AND COALESCE(t.amount_net, 0) = 0
  AND EXISTS (
      SELECT 1 FROM transactions r
      WHERE r.id <> t.id AND r.asset_id = t.asset_id AND r.account = t.account
        AND r.transaction_date = t.transaction_date AND r.transaction_type = t.transaction_type
        AND r.quantity = t.quantity AND r.price_unit = t.price_unit
        AND r.amount_gross IS NOT NULL AND r.amount_gross <> 0
  );
DELETE FROM transactions WHERE id IN (SELECT id FROM migration_v222_gold_zero_rows);
