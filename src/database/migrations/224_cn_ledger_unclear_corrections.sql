-- V224: CN Funds ledger corrections whose replacement is unclear (BACKLOG B32,
-- docs/api-specs/cn-ledger-corrections.md "Unclear rows"). Additive only: one new table, no data step.
--   cn_ledger_unclear   corrected CN ledger rows a sync could not pair with one replacement (no fit,
--                       several fits with a rival, or a later row of another kind). Each holds the
--                       reason code and the ids of its candidate replacements (a JSON array of
--                       transactions.id). Replaced at each sync that reads keyed CN rows, together
--                       with cn_ledger_superseded. The owner picks one candidate when archiving; the
--                       row then moves to cn_ledger_superseded and is archived as a clear row.
-- A separate table, not a nullable cn_ledger_superseded.replacement_id: V220's NOT NULL stays, and
-- every clear-row query (pending list, archive re-link) keeps reading one non-null replacement.
-- Retention (AGENTS.md Rule 25): a handful of rows, rewritten each sync. Nothing to prune.
-- Reversal: drop the table, its DDL in schema.sql, the V224 line in connector.py and the
-- schema_version row 224. Archived rows are in cn_ledger_archived_transactions as for V220.
CREATE TABLE IF NOT EXISTS cn_ledger_unclear (
    transaction_id INTEGER PRIMARY KEY,
    source_event_key VARCHAR NOT NULL,
    reason VARCHAR NOT NULL,
    candidate_ids VARCHAR NOT NULL,
    detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
