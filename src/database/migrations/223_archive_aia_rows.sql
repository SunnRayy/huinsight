-- V223: archive the deprecated 'AIA' import rows (BACKLOG B40, the owner approved 12-11).
-- AIA was the AI-advisor trade import, retired at Phase 4. Nothing writes it any more and every reader
-- already skips it (attribution BOUNDARY_LEGACY_SOURCES, LEGACY_TRANSACTION_SOURCES, the P&L bridge), but
-- the rows were still live, so any new query could count them again. On the 12-11 mirror:
--   transactions  11 rows, all is_provisional, CNY, 2026-02-02..02-23. Each duplicates a Schwab_CSV trade:
--                 AGG, IBIT, ETHA and IEF were imported twice (86840-86845 and 104913-104918), plus SGOV x2
--                 and MSFT (104922, 395415, 395416).
--   holdings      12 rows, all is_shadow, 2026-02-06..02-09, IEF / SGOV / IBIT.
-- Seven decision-journal entries (trade_logs) link to the second import. trade_logs.linked_transaction_id
-- is a foreign key, so they move first to the Schwab_CSV row of the same trade (asset, date, type):
--   2522 -> 1089458 AGG   2524 -> 1089455 ETHA   2527 -> 1089453 IEF   2531 -> 1089444 SGOV
--   2532 -> 1089441 SGOV  2533 -> 1089440 MSFT   2523 -> 1089456 IBIT
-- The IBIT trade has no single twin: Schwab filled it as two lots on 02-03, 1089456 and 1089457.
-- The log goes to the lower id, 1089456. The owner-reason test (transactions.memo vs
-- decision_reason) and the advisor journal match (link first, else asset/date/action) give the same
-- result before and after, so decision pages and the advisor context are unchanged.
-- Guarded: a link moves only when the log still points at that AIA id and both rows have the expected
-- source, asset and date (and the same trade type), so on any other DB (fresh, public demo) nothing
-- matches. A transaction still referenced by any trade log afterwards is neither archived nor removed.
-- Matching is by source_system, never by decimal values (an exact-DECIMAL match can find 0 rows).
-- Re-run: the archives are created once, the links no longer point at the old ids and the rows are
-- gone, so nothing happens.
-- Retention (AGENTS.md Rule 25): 7 + 11 + 12 rows once, no growth; nothing to prune.
-- Not mirrored in schema.sql: schema.sql runs first on every start, and an empty archive created there
-- would turn these copies into no-ops (as V214, V222).
-- Reversal: INSERT INTO transactions SELECT * EXCLUDE (archived_at, archive_reason) FROM
-- migration_v223_aia_transactions; INSERT INTO holdings SELECT * EXCLUDE (archived_at, archive_reason)
-- FROM migration_v223_aia_holdings; UPDATE trade_logs SET linked_transaction_id = a.old_transaction_id
-- FROM migration_v223_aia_trade_log_links a WHERE trade_logs.id = a.trade_log_id; then drop the three
-- archive tables, the V223 line in connector.py and the schema_version row 223.
CREATE TABLE IF NOT EXISTS migration_v223_aia_trade_log_links AS
SELECT tl.id AS trade_log_id,
       tl.linked_transaction_id AS old_transaction_id,
       m.new_id AS new_transaction_id,
       CAST(CURRENT_TIMESTAMP AS TIMESTAMP) AS archived_at,
       m.reason
FROM trade_logs tl
JOIN (VALUES
    (2522, 104913, 1089458, 'US_STK_AGG',  DATE '2026-02-02', 'V223 AIA archive: link moved to the Schwab_CSV row of the same trade'),
    (2523, 104914, 1089456, 'US_STK_IBIT', DATE '2026-02-03', 'V223 AIA archive: the trade was filled by Schwab as two lots, 1089456 and 1089457, link moved to the lower id 1089456'),
    (2524, 104915, 1089455, 'US_STK_ETHA', DATE '2026-02-04', 'V223 AIA archive: link moved to the Schwab_CSV row of the same trade'),
    (2527, 104918, 1089453, 'US_STK_IEF',  DATE '2026-02-04', 'V223 AIA archive: link moved to the Schwab_CSV row of the same trade'),
    (2531, 104922, 1089444, 'US_STK_SGOV', DATE '2026-02-05', 'V223 AIA archive: link moved to the Schwab_CSV row of the same trade'),
    (2532, 395415, 1089441, 'US_STK_SGOV', DATE '2026-02-09', 'V223 AIA archive: link moved to the Schwab_CSV row of the same trade'),
    (2533, 395416, 1089440, 'US_STK_MSFT', DATE '2026-02-23', 'V223 AIA archive: link moved to the Schwab_CSV row of the same trade')
) AS m(trade_log_id, old_id, new_id, asset_id, trade_date, reason)
  ON tl.id = m.trade_log_id AND tl.linked_transaction_id = m.old_id AND tl.asset_id = m.asset_id
JOIN transactions o
  ON o.id = m.old_id AND o.source_system = 'AIA'
 AND o.asset_id = m.asset_id AND o.transaction_date = m.trade_date
JOIN transactions n
  ON n.id = m.new_id AND n.source_system = 'Schwab_CSV'
 AND n.asset_id = m.asset_id AND n.transaction_date = m.trade_date
 AND LOWER(n.transaction_type) = LOWER(o.transaction_type);
UPDATE trade_logs SET linked_transaction_id = a.new_transaction_id
FROM migration_v223_aia_trade_log_links a
WHERE trade_logs.id = a.trade_log_id AND trade_logs.linked_transaction_id = a.old_transaction_id;
CREATE TABLE IF NOT EXISTS migration_v223_aia_transactions AS
SELECT t.*, CAST(CURRENT_TIMESTAMP AS TIMESTAMP) AS archived_at,
       'V223 deprecated AIA import, duplicates a Schwab_CSV trade' AS archive_reason
FROM transactions t
WHERE t.source_system = 'AIA'
  AND NOT EXISTS (SELECT 1 FROM trade_logs tl WHERE tl.linked_transaction_id = t.id);
DELETE FROM transactions WHERE id IN (SELECT id FROM migration_v223_aia_transactions);
CREATE TABLE IF NOT EXISTS migration_v223_aia_holdings AS
SELECT h.*, CAST(CURRENT_TIMESTAMP AS TIMESTAMP) AS archived_at,
       'V223 deprecated AIA import, shadowed snapshot' AS archive_reason
FROM holdings h
WHERE h.source_system = 'AIA';
DELETE FROM holdings WHERE id IN (SELECT id FROM migration_v223_aia_holdings);
