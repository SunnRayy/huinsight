-- V208 (2026-11-15): remove test-fixture rows from the insights library.
--
-- What they are: until 2026-11-15 a unit test (tests/services/test_review_generator.py,
-- via ReviewGenerator.extract_insights with its default DB path) wrote its fixture
-- lessons into the real database. Production holds 30 such rows (ai_insights ids 1-30,
-- created 2026-03-19, body equal to the title, source_report_id pointing at a review
-- that does not exist). Three of them were still active and were later "reinforced" by
-- real reviews, and 15 automatic insight_trade_links rows point at them.
-- Approved for removal by the owner on 2026-11-15 (BACKLOG R16).
--
-- Reversible: every removed row is copied first, with all its columns, into
--   ai_insights_removed_v208           (plus removed_at)
--   insight_trade_links_removed_v208   (plus removed_at)
-- To restore:
--   INSERT INTO ai_insights BY NAME SELECT * EXCLUDE (removed_at) FROM ai_insights_removed_v208
--   INSERT INTO insight_trade_links BY NAME SELECT * EXCLUDE (removed_at) FROM insight_trade_links_removed_v208
--
-- Scope: the three fixture titles, created before 2026-11-16. From that date the test
-- suite cannot open the real database (tests/_db_isolation.py), so an insight with one
-- of these titles created later is the owner's own and is left alone.
--
-- Order: archive tables are created empty, rows are copied into them, links are removed
-- before their insights, and only archived rows are deleted. Every statement is safe to
-- run again: nothing is copied twice and nothing un-archived is ever deleted.

CREATE TABLE IF NOT EXISTS ai_insights_removed_v208 AS
SELECT i.*, CURRENT_TIMESTAMP AS removed_at FROM ai_insights i WHERE 1 = 0;

CREATE TABLE IF NOT EXISTS insight_trade_links_removed_v208 AS
SELECT l.*, CURRENT_TIMESTAMP AS removed_at FROM insight_trade_links l WHERE 1 = 0;

INSERT INTO ai_insights_removed_v208
SELECT i.*, CURRENT_TIMESTAMP
FROM ai_insights i
WHERE i.title IN ('及时止损是关键', '应更早设置止盈位', '单票仓位不超过15%')
  AND i.created_at < TIMESTAMP '2026-11-16 00:00:00'
  AND i.id NOT IN (SELECT id FROM ai_insights_removed_v208);

INSERT INTO insight_trade_links_removed_v208
SELECT l.*, CURRENT_TIMESTAMP
FROM insight_trade_links l
WHERE l.insight_id IN (SELECT id FROM ai_insights_removed_v208)
  AND l.id NOT IN (SELECT id FROM insight_trade_links_removed_v208);

DELETE FROM insight_trade_links
WHERE id IN (SELECT id FROM insight_trade_links_removed_v208);

DELETE FROM ai_insights
WHERE id IN (SELECT id FROM ai_insights_removed_v208);
