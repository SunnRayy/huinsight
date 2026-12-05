-- V216: the owner's reporting currency (Program DCY WS-5a, ADR-030 D7 and its amendment of
-- 2026-11-22, docs/api-specs/reporting-currency.md A1). Additive only.
--   reporting_currency  'CNY' | 'USD', stored upper-case by PUT /settings/reporting-currency.
--                       NULL = never chosen; a request without ?currency= then resolves to CNY.
-- Nullable with no schema default and no data step (the V89 `language` precedent): a default
-- would blur "never chosen" with "chose CNY". The existing row stays NULL; no row is inserted.
-- Retention: one column on a single-row table, nothing to prune (AGENTS.md Rule 25).
ALTER TABLE user_profile ADD COLUMN IF NOT EXISTS reporting_currency VARCHAR;
