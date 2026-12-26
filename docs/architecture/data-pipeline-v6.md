# Data Pipeline Architecture — V6.1 (Manifest-Driven Phases P0–P8 + Reader-First)

> Public copy: amounts and share counts measured on the owner's own data are shown as ¥N, $N and N sh.

> **Version**: V6.1 — 2026-06-10
> **Previous doc**: `docs/architecture/data-pipeline-v4.md` (V5.6.1 — superseded, kept for history)
> **Status**: Current
> **Quick map**: [`pipeline-flow.md`](pipeline-flow.md) — ASCII flow + auto-generated mermaid
> diagram. The mermaid diagram there is generated from `src/sync/phases/manifest.py` by
> `scripts/generate_pipeline_diagram.py` and drift-checked by `verify.sh` step [j].
> **Runnable verification**: `scripts/reconcile_readers.py` (files ↔ DB proof, read-only),
> `scripts/freshness_report.py` (what's latest per asset).

---

## Section 1: What Changed?

### V6.1 (2026-06-10) — Manifest-Driven Pipeline (Data Layer Transformation, Workstream A)

| Before (V5.6.1) | After (V6.1) |
|------------------|--------------|
| Phase order encoded in comments ("2.4.13" appeared twice, no Phase 5) | **`PIPELINE_MANIFEST` (P0–P8)** in `src/sync/phases/manifest.py` is the single source of truth; `run_full_sync_v3()` iterates it |
| Deprecated DSA SQLite market-data ingest still ran as step 2.3 | **Removed from the orchestrator** — the only price path is P3 (`MarketDataService.refresh_portfolio_prices`); historical backfill stays available via `main.py --sync-market` |
| Per-phase results in-memory only | Per-phase `StepResult` (status + duration) recorded in the manifest loop and **persisted to `sync_audit_reports.steps`** (migration V55); served by `GET /operations/pipeline` |
| Pipeline diagram hand-maintained (went stale) | Diagram generated from the manifest; doc drift fails `verify.sh` |

Phase map (old → new): Phase 0 → P0 · Phase 1 → P1 · Phase 2 readers/adapters → P2 ·
2.4.11b live price refresh → P3 · 2.4.12–16 shadow/cleanup/FIFO/cost → P4 ·
Phase 2.7 authority → P5 · Phase 3 derived → P6 · Phase 4 validation + decision layer → P7 ·
Phase 6 diff + integrity gate → P8.

**Planned next** (not yet built — see `docs/plans/2026-06-10-data-layer-transformation-program.md`):
Workstream B (config-driven readers + Excel template v2) and Workstream C (IBKR via Flex
Query with multi-broker co-authority, ADR-016). Do not assume those exist.

### V4.0 (original)

V4.0 completes the **Reader-First Architecture** migration started in Phase 9 (ADR-003).

| Before (V3.0–V3.2) | After (V4.0) |
|--------------------|---------------|
| PIS (Personal Investment System) was authoritative | **6 Excel/CSV readers** are authoritative |
| AIA provisional transactions | AIA fully deprecated — no holdings or trade reconciliation |
| DSA as market data provider | DSA still used for market OHLCV data |
| 10 integrity invariant checks | **15 self-derived integrity invariant checks** |
| Single-layer PIS shadow | **3-tier shadow pipeline** (stale-reader, historical, legacy) |

**Authority model**: 6 readers are the source of truth for current holdings. PIS remains in the
database as historical baseline (shadowed, `is_shadow=TRUE`). It is no longer refreshed.

### V5.2.0 (2026-04-12) — Native-Currency P&L and Sync Fixes

| Before (V4.x) | After (V5.2.0) |
|----------------|----------------|
| `market_price_unit` for Schwab = price × 7.0 (CNY) | `market_price_unit` for Schwab = native USD price |
| `cost_price_unit` for Schwab = cost/qty × 7.0 (CNY) | `cost_price_unit` for Schwab = cost/qty in native USD |
| `CostBasisCalculator` converted USD cashflows → CNY via live FX | `CostBasisCalculator` works in native currency; FX is caller's responsibility |
| USD P&L polluted by historical FX rates (SGOV showed −86%) | USD P&L computed in USD; CNY P&L uses today's live FX |
| XIRR: historical USD cashflows converted at historical rate | XIRR: all USD cashflows multiplied by today's rate for constant-FX comparison |
| `validate_cost_basis` multiplied transaction prices by 7.0 | Validator is a no-op (native USD matches native USD, no conversion needed) |
| `trade_log.linked_transaction_id` FK violated on re-sync | `_reset_trade_log_links()` called before `_replace_transactions()` |
| Portfolio oscillated ±0.41% every sync on Sundays | Fixed — DSA condition C no longer fires when USD price is stored natively |

**Key invariant introduced in V5.2.0** (see Section 2.2 item 2 and Section 14.J):

- `market_price_unit` = **native USD** for Schwab/RSU assets (set by `_update_from_dsa`)
- `cost_price_unit` = **native USD** for Schwab/RSU assets (set by transformer or FIFO backfill)
- `market_value` = **always CNY** for all assets (set by `_update_from_dsa` using live FX)
- Never compute `market_value − cost_price_unit × qty` for USD assets — it mixes currencies

---

## Section 2: Quick Reference

### Key Commands

```bash
# Full sync (recommended)
python main.py --sync-v3

# Verify data integrity (self-derived checks; the count is INTEGRITY_CHECK_COUNT)
python main.py --check-integrity

# Validate reader sources before sync
python main.py --validate-readers

# FIFO cost basis consistency check
python main.py --validate-cost-basis
```

### Critical Files

| File | Purpose |
|------|---------|
| `src/sync/orchestrator.py` | Central pipeline — `run_full_sync_v3()` |
| `src/sources/schwab_sync.py` | Schwab CSV reader sync |
| `src/sources/cn_fund_sync.py` | CN Fund Excel reader sync |
| `src/sources/gold_sync.py` | Gold Excel reader sync |
| `src/sources/insurance_sync.py` | Insurance Excel reader sync |
| `src/sources/rsu_sync.py` | RSU Excel reader sync |
| `src/sync/phases/web_ledger.py` | P2 step of Gold or RSU while the owner keeps that ledger on the web (§7.7) |
| `src/services/light_ledger/projection.py` | Web entries → `transactions` and `holdings` (§7.7) |
| `src/sources/financial_summary_sync.py` | Financial Summary Excel reader sync |
| `src/sync/holdings_aggregator.py` | Authority resolution per snapshot date |
| `src/identity/authority_resolver.py` | Pattern-based source priority matching |
| `src/validation/data_integrity_gate.py` | 15 self-derived invariant checks |
| `src/services/transaction_source_selector.py` | FIFO transaction source authority |
| `src/services/rebalanceable_filter.py` | Rebalanceable asset filtering |
| `src/services/compass_allocation.py` | Shared current / target / drift semantics for Compass and AI Advisor |
| `src/services/portfolio_semantics.py` | Shared Performance / WealthOS portfolio semantics reused by AI Advisor |
| `src/services/llm_client.py` | Centralized LLM call path for AI Advisor Brief / Review |
| `config/source_authority.yaml` | Source priority rules |

### "Watch Out For" — Common Agent Traps

> See also AGENTS.md Rule 7 for full list.

1. **Global `MAX(snapshot_date)`** is wrong — QDII funds lag 2 days. Always use per-asset MAX.
2. **Currency invariant (V5.2.0+)**: `market_price_unit` and `cost_price_unit` for Schwab/RSU are **native USD**. `market_value` is **always CNY**. Do NOT multiply `market_price_unit` by 7.0 — `_update_from_dsa` stores native USD. A Schwab non-cash holding with `market_value < 500 CNY` and `qty > 1` may indicate raw USD leaked into `market_value` (Check 2 catches this).
3. **`asset_registry.is_rebalanceable` is unreliable** — use `taxonomy_classes.is_rebalanceable` joined via `tc.name = r.asset_class`.
4. **`at` is a reserved keyword in DuckDB** — use `tiers` as alias for `asset_tiers`.
5. **PIS `Cost_Price_Unit`** = total-buy-cost, NOT FIFO remaining cost — never use it directly.
6. **Financial_Summary_Excel shadow direction** — only the latest snapshot per asset is active (`is_shadow=FALSE`). Older historical snapshots are shadowed.
7. **Reader rows must never be shadowed** — `is_shadow=TRUE` for reader sources triggers the `shadow_mutual_exclusion` integrity check (Check 6).
8. **RSU holdings are derived from transactions** — the RSU reader does NOT read current holdings directly; it computes them from vest/sell history.

---

## Section 3: Design Decisions Summary

| Decision | What | Why |
|----------|------|-----|
| Reader-first authority | 6 readers replace PIS/AIA as primary holding sources | PIS data had phantom transactions, Schwab cash bugs, FIFO mismatches |
| PIS deprecated | PIS stays in DB as `is_shadow=TRUE` baseline only | ADR-003 — see `docs/decisions/ADR-003-phase9-pis-deprecation.md` |
| `config/source_authority.yaml` | Pattern-based priority rules per asset ID | Flexible, auditable, no hard-coded logic |
| Multi-layer shadow (3 tiers) | Stale-reader, historical, legacy | Prevents duplicate active holdings across time and source |
| Gold aggregation | Per-account → `ALTS_Paper_Gold` at insertion | PIS used a single gold asset; readers have per-account breakdown |
| Insurance `cash_value` | `market_value = cash_value` column from spreadsheet | Surrender value, not face value |
| Insurance cost = cumulative premiums | `cost_price_unit = SUM(premium_payments)` | Correct P&L for insurance = total money paid in |
| FIFO backfill post-insertion | Reader holdings with `NULL cost_price_unit` get FIFO applied after insert | Readers don't compute cost; cost comes from transaction history |
| Permanent shadow persistence | `apply_authority_rules()` in HoldingsAggregator: once `is_shadow=TRUE`, stays `TRUE` | Prevents re-activation of stale data on subsequent syncs |
| Financial Summary melt extraction | `melt_balance_sheet_to_holdings()` extracts 10 discrete assets from balance sheet rows | Property, cash, pension, bank wealth exist only in Financial Summary |
| UNKNOWN_/GOLD_PAPER_/CASH_ cleanup | Cleanup step in orchestrator normalizes these IDs | Avoids classification drift from PIS phantom assets |
| API `read_only=True` | DuckDB opened in read-only mode by API server | Prevents concurrent write corruption |
| Investment TWR uses qualified BS monthly values and explicit boundary flows | Fixed investment-account scope; reported as estimated with coverage dates | Security trades are internal, and household assets cannot share the same return denominator |
| XIRR search range | `-0.99` to `1000.0` | Handles early-stage RSU accumulation with 10x+ gains |
| AI Advisor is downstream only | Brief / Review may consume shared portfolio semantics, but never become a source of truth | Prevents a second inconsistent portfolio interpretation from emerging inside prompt code |
| **V5.2.0** Native-currency P&L | `market_price_unit` and `cost_price_unit` for Schwab/RSU stored in native USD; `market_value` always CNY | USD P&L was FX-polluted — SGOV showed −86% return because historical USD cashflows used historical FX. Storing prices in native USD isolates currency impact to a single live-FX multiply at display time |
| **V5.2.0** DSA trigger condition | `_update_from_dsa` updates when `md.close != holdings.market_price_unit` (condition C) | With market_price_unit in native USD (≈100), condition C fires only when price actually changes. Previously (USD×7.0≈703 stored), condition C fired every sync, forcing FX-rate-dependent recalculation |
| **V5.2.0** Constant-FX XIRR | USD cashflows × today's live FX rate; terminal value = SUM(qty × market_price_unit) × today_rate | Eliminates historical-FX pollution from XIRR. Result measures USD performance, not USD/CNY movement |
| **V5.2.0** FIFO FX-migration guard | `_backfill_fifo_cost_basis()` nulls stale CNY cost entries where `cost / market_price_unit > 4.5` before FIFO recompute | Old DB rows had cost stored as USD×7.0 CNY; migration guard fingerprints the ~7× ratio and resets them so FIFO recomputes in USD |
| **V5.2.0** Trade-log FK reset | `_reset_trade_log_links()` NULLs `trade_logs.linked_transaction_id` before `_replace_transactions()` | `_replace_transactions` deletes and reinserts rows (new auto-increment IDs). Old IDs in `trade_logs.linked_transaction_id` caused FK constraint violations on every sync |

### 3.1 Downstream AI Advisor Integration

AI Advisor in V4.3.1 is a **downstream consumer** of the reader-first pipeline, not a parallel data model.

- **Prompt preview**: `ContextBuilder` renders a prompt draft from already-authoritative data.
- **Portfolio semantics**: AI Advisor must reuse shared helpers instead of writing its own allocation / performance / holdings SQL:
  - `src/services/compass_allocation.py`
  - `src/services/portfolio_semantics.py`
- **LLM execution**: final Brief / Review calls go through `src/services/llm_client.py`, not direct `litellm` calls.
- **Safety boundary**: LLM outputs are advisory artifacts stored in `ai_reports` / `ai_insights`; they do not write back into authoritative holdings, transactions, or taxonomy state.
- **Prompt boundary**: Brief / Review prompts are required to reason only from provided context and must not claim external search or unseen data.

---

## Section 4: High-Level Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────────────┐
│  SOURCE FILES (Excel/CSV on iCloud Drive)                               │
│  Individual-Positions-*.csv   funding_transactions.xlsx                  │
│  Gold_transactions.xlsx       Insurance_Portfolio.xlsx                   │
│  RSU_transactions.xlsx        Financial Summary_new.xlsx                 │
└────────────────────────────┬────────────────────────────────────────────┘
                             ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  6 READERS (src/sources/*_reader.py)                                    │
│  Each reads raw source file(s), returns raw DataFrame                   │
└────────────────────────────┬────────────────────────────────────────────┘
                             ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  6 TRANSFORMERS (src/sources/*_transformer.py)                          │
│  Each normalizes: canonical IDs, currency conversion, type coercion     │
└────────────────────────────┬────────────────────────────────────────────┘
                             ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  ORCHESTRATOR — run_full_sync_v3() iterates PIPELINE_MANIFEST (P0–P8)   │
│  src/sync/orchestrator.py + src/sync/phases/manifest.py                 │
│  Each phase is timed; StepResults persist to sync_audit_reports.steps   │
│                                                                          │
│  P0 Backup & schema setup                                               │
│     create_backup("pre-sync-v3"); classification tables (idempotent)    │
│     Cloud mode (UIS_GCS_BUCKET set): local backup SKIPPED — every GCS   │
│     flush uploads a timestamped backup (gcs.py); /tmp is tmpfs          │
│                                                                          │
│  P1 Identity sync                                                       │
│     Asset registry sync (taxonomy sync REMOVED 2026-03-10 —             │
│     taxonomy_classes is authoritative, seeded once, UI-managed)         │
│                                                                          │
│  P2 Reader & adapter ingest                                             │
│     pre-reader backup (skipped in cloud mode, as P0) ·                  │
│     legacy prefix normalization                                          │
│     Schwab CSV → CN Fund Excel → Gold Excel → Insurance Excel →         │
│     RSU Excel → Financial Summary Excel (melt_balance_sheet)            │
│     Approved Import Adapters (staged rows only):                        │
│       - upload/validate/stage into control tables                        │
│       - only explicitly approved adapters are synced                     │
│       - adapter holdings must store market_value in CNY                  │
│     _auto_register_new_assets · position deltas ·                       │
│     no-op backup cleanup · zero-ingest alert                            │
│                                                                          │
│  P3 Live price refresh (THE ONLY PRICE PATH)                            │
│     MarketDataService.refresh_portfolio_prices()                        │
│     → yfinance (US) / akshare (CN funds) / SGE (gold) quotes            │
│     → upserts market_daily → _update_from_dsa() updates holdings        │
│     _update_from_dsa() condition:                                       │
│       price_updated_at IS NULL                                          │
│       OR price_updated_at < md.date (new day)                           │
│       OR md.close != holdings.market_price_unit (C)                     │
│     Sets: market_price_unit = md.close (native ccy)                     │
│           market_value = qty × md.close × live_FX (CNY)                 │
│     FX source: yfinance USDCNY=X; default=7.0 on failure                │
│     P3.b_fx_rates (non-critical): fx.update_rates() → fx_daily          │
│       today's live quote, then FRED official USDCNY/HKDCNY rows         │
│     P3.c_close_history (non-critical): completes and corrects the       │
│       stored daily closes → market_daily, changes archived (§9.0c)      │
│     P3.d_boundary_prices (non-critical): a fund close the currency      │
│       effect still needs at a period start                              │
│                                                                          │
│  P4 Shadow pipeline & post-ingest normalization  [is_shadow writer #1]  │
│     _shadow_stale_reader_holdings()                                     │
│     _shadow_stale_non_tradable_holdings()                               │
│     _shadow_stale_historical_holdings()                                 │
│     _shadow_legacy_holdings()                                           │
│     Cleanup: UNKNOWN_*, GOLD_PAPER_*, BRK/CASH_ normalization           │
│     _backfill_fifo_cost_basis() (native currency)                       │
│     _set_insurance_cost_from_premiums()                                 │
│     _zero_pl_for_non_tradeable_assets()                                 │
│     Sold-asset shadow (PIS phantom rows)                                │
│     _update_rsu_prices_from_external_sources()                          │
│                                                                          │
│  P5 Authority resolution  [is_shadow writer #2]                         │
│     HoldingsAggregator.apply_authority_rules() per snapshot date        │
│                                                                          │
│  P6 Derived data — current allocations sync                             │
│                                                                          │
│  P7 Validation & decision layer                                         │
│     Cost basis (1%) · allocation drift (5%) · divergence (10%)          │
│     Trade-log linking (bidirectional) · backfill · scoring              │
│                                                                          │
│  P8 Sync diff & integrity gate (self-derived checks, 6 blocking)         │
│     Before/after net worth, Δ%, alert if >30% · persist sync audit      │
│                                                                          │
│  P9 Insights continuity (ADVISORY — never blocks sync success)           │
│     (a0) refresh_prices_for_asset_ids — price continuity for pending-    │
│         verification assets (pending ≤45d; verification_blocked ≤120d)  │
│         so sold assets keep +30d outcome prices                          │
│     (a) bridge_ai_insights_to_decision_hub — qualifying ai_insights      │
│         (recommendation/recurring/principle) → Decision Hub insights     │
│     (b) score_all_trades — verdict/outcome_pct backfill for matured      │
│         trade_logs rows; narrative-optional ONLY for pending/blocked     │
│         statuses (auto rows marked 'auto:'); never overwrites verdicts  │
│     (c) recompute_auto_links — upsert insight↔trade attribution links   │
│         from the ±3-day source-match heuristic                           │
│     (d) removed 2026-12-25 (wrote verification_logs rows nobody read)    │
│     (e) BehavioralMetricsComputer (window_days=90) — all 6 dimensions   │
│         persisted to ai_behavioral_log                                   │
│     (f) loss-review scan (run_scan): opens, refreshes and resolves       │
│         value_trap_reviews; one value_trap_scans row per run             │
│     All sub-tasks share the orchestrator write connection (no new        │
│     connections opened). Config: insights_continuity.enabled (default ON)│
└─────────────────────────────────────────────────────────────────────────┘
```

> The authoritative, always-current version of this diagram is the mermaid block in
> [`pipeline-flow.md`](pipeline-flow.md), generated from the manifest. If this ASCII
> sketch and the manifest ever disagree, the manifest wins.

---

## Section 5: Pre-Sync Validation Layer (REMOVED — history)

Both components of the old pre-sync validation layer are **gone from the codebase**
(files deleted); this section is kept only so historical references resolve.

### 5.1 Freshness Gate — REMOVED

`src/validation/freshness_validator.py` no longer exists. It compared PIS Excel vs PIS
SQLite timestamps — meaningless after PIS deprecation (ADR-003). Freshness is now an
*observable*, not a gate: per-source freshness is served by `GET /operations/pipeline`
(Source Freshness panel) and `scripts/freshness_report.py`.

### 5.2 Taxonomy Validator — REMOVED

`src/validation/taxonomy_validator.py` no longer exists (removed 2026-03-10, table
`asset_taxonomy` dropped in Pass F Migration V42). `taxonomy_classes` is the authoritative
taxonomy (seeded once, UI-managed via Compass / Settings).

What still validates inputs before insertion: per-source **format validators**
(`src/validation/source_format_validator.py`, invoked inside each `sync_<source>()`),
and the read-only pre-sync preview (`POST /management/import/preview`).

---

## Section 6: Identity Layer

**Files**: `src/identity/authority_resolver.py`

### 6.1 Canonical ID Format

Pattern: `{MARKET}_{TYPE}_{CODE}`

| Example | Meaning |
|---------|---------|
| `CN_FUND_000001` | Chinese mutual fund |
| `US_STK_AAPL` | US stock (Apple) |
| `HK_STK_00700` | Hong Kong stock (Tencent) |
| `RSU_AMZN` | Amazon RSU |
| `CASH_USD` | Cash in USD |
| `ALTS_Paper_Gold` | Paper gold (aggregated) |
| `INS_CITIC_Life` | Insurance policy |
| `Property_Home` | Real estate asset |

### 6.2 Asset Registry

Table: `asset_registry`

- `canonical_id` — unique asset identifier
- `source_system` — which reader registered this asset
- `asset_class` — from taxonomy (e.g., "CN Equity", "US Equity", "Cash Checking")
- `is_rebalanceable` — **unreliable** — use `taxonomy_classes.is_rebalanceable` instead

### 6.3 Synthetic Assets

`identity_sync.py` registers synthetic assets that don't come from any reader:

- `CASH_USD` as "Cash Checking" with asset class from taxonomy

### 6.4 Financial Summary Manual Classifications

`melt_balance_sheet_to_holdings()` registers these asset IDs with hardcoded classifications:

| Asset ID | Description |
|----------|-------------|
| `Property_Home` | Primary residence |
| `Pension_CNY` | Pension account |
| `Wealth_CMB` | Bank wealth management |
| `CASH_Deposit_*` | Time deposits (3 RMB + 3 USD) |

---

## Section 7: Source Reader Layer

### 7.1 Schwab CSV

**Files**: `src/sources/schwab_reader.py`, `src/sources/schwab_transformer.py`, `src/sources/schwab_sync.py`

| Detail | Value |
|--------|-------|
| Holdings artifact | `Individual-Positions-*.csv` (latest file only, no archive) |
| Transaction artifact | `Individual_*_Transactions_*.csv` |
| `market_price_unit` | **Native USD** (NOT × 7.0). `_update_from_dsa` writes `md.close` (native USD); transformer must match. |
| `cost_price_unit` | **Native USD** = `cost_basis / quantity` (Schwab total cost ÷ shares). |
| `market_value_native` | **Native USD** = Mkt Val. The hook makes no FX call and leaves `market_value` empty (Program DCY WS-2). |
| `market_value` | **CNY**, set by `_upsert_holdings` = `ROUND(native × run rate, 2)` with `fx_rate` and `fx_date` (see "Native values and the run rate" below). |
| Cash | `CASH_USD` extracted from cash balance row. `market_price_unit = cash_balance`, `market_value_native = cash_balance` (native USD). |
| ETF remap | `US_ETF_*` → `US_STK_*` at insertion boundary |
| Authority | `source_authority.yaml`: `US_STK_*`, `US_ETF_*`, `CASH_USD` → `Schwab_CSV` (priority 8) |

**Native values and the run rate (Program DCY WS-2, `docs/api-specs/native-values.md` A3).**
Every holdings row stores `market_value_native` (in `holdings.currency`), `fx_rate` (CNY per unit;
1 on CNY rows) and `fx_date` (the `fx_daily` row's date; `NULL` on CNY rows and when the configured
fallback rate was used). The sync resolves one `RunRates` at the start of P2
(`fx.ensure_run_rates`, kept on `SyncResult.run_rates`) and every writer of that sync converts with
it through `fx.convert_row`; `metrics.fx_used` in the sync's `sync_metrics_log` row and one info
line (`FX for this sync: …`; a warning when the rate is stale or the configured fallback) record
it. The same row's `metrics.fx_snapshot` carries each asset's native value, top class and
rebalanceable flag (the headline totals' own rule) and the insurance value, and `metrics.forecast_base`
the forecast inputs in the goal currency; `GET /performance/since-last-sync` compares two of them
(`docs/api-specs/since-last-sync.md` A3.1). Each part that fails is left out and never blocks the row. The Schwab, IBKR and RSU hooks emit the native amount only. A foreign row that reaches
`_upsert_holdings` with `market_value` but no native (an old caller) keeps its value with
native/rate/date `NULL` and is logged.

Schwab MoneyLink transfers can share a posting date and amount while naming
different banks. Transaction deduplication therefore includes the description
at both reader and insertion boundaries. Repeated identical export rows still
collapse. The incremental replacement removes all rows matching its existing
date/asset/type/amount/source key before inserting the distinct descriptions.

### 7.2 CN Fund Excel

**Files**: `src/sources/cn_fund_reader.py`, `src/sources/cn_fund_transformer.py`, `src/sources/cn_fund_sync.py`

| Detail | Value |
|--------|-------|
| Artifact | `funding_transactions.xlsx` |
| Sheet | Processed tab (raw processor for unprocessed sheets) |
| Currency | Already CNY — `market_value_native = market_value`, `fx_rate = 1`, `fx_date = NULL` (set by `_normalize_holdings_df` / `_upsert_holdings`) |
| Authority | `CN_FUND_*` → `CN_Fund_Excel` (priority 8) |

The transaction ingest deduplicates CN fund rows by confirmation date, fund,
type, shares, price, amount, fee, account and memo. A confirmed order's source event ID belongs in memo
when same-day orders can have identical amounts and shares; repeated imports
of the same event ID still collapse.

The CN workbook has no order-ID column. Incremental ingest leaves an existing
row in place unless all stored economic and source fields match the incoming
row; an exact match is a no-op and preserves its linked trade log. A changed
amount, type, quantity, price, account or memo remains a separate transaction
until a reviewed source correction identifies the precise stale row. The sync
does not infer corrections from date, fund and share count alone.

The optional `TWR外部现金流` and `TWR估算口径` tabs bootstrap explicit
investment-boundary history. V197 pins `frozen_coverage_end` on the first forward
sync when the stored source is estimated, coverage ends at month-end, and its input
fingerprint matches. An `investment_twr_reviews` row is not required. The FS reader
uses the same guard before importing boundary tabs. Covered rows are immutable.

CN appends retain raw business type/status/card/gross as provenance only. Boundary
rules use the optional, owner-pasted TTFund website `raw_web_transactions` tab,
read without modifying it. V198 stores normalized cells in `cn_platform_events`;
stable event keys collapse repeated pastes. Header detection supports newline and
split date/time or fund/name/code cells, merged headers/dates and blank rows.
Only 成功/确认成功/充值成功 classify. 受理失败*, 无效申请 and 已撤单 are ignored;
已撤单(已支付) and unknown types need confirmation. Bank-funded
银行卡定投/银行卡支付买入/活期宝充值 use applied 元 amounts as inflows.
活期宝转入 and 超级转换* are internal; pasted labels normalize whitespace and brackets.
卖出回银行卡/活期宝快速取现/活期宝普通取现 use confirmed 元 amounts as outflows;
confirmed 份 amounts match the earliest unconsumed ledger sell for the same fund
within ±10 days and 0.01 shares. Bank-card 现金分红 matches ledger dividend_cash
within ±10 days; 活期宝 dividends and fund↔活期宝/reinvestment/share adjustments
are internal. No CN rule reads `transactions.raw_business_type`.

Schwab retains its action; IBKR CTRN Deposits/Withdrawals retain signed USD amounts
and transaction identity. BOF bounds distinguish empty CTRN from absent reporting.
Gold buys use gross payment and sales use received proceeds. RSU's boundary is the
brokerage account: vests use (quantity − withheld shares) × vest price; every sale,
including tax-cover sales, withdraws gross proceeds less commission. Optional bank
receipts are evidence only; sales use transaction dates, with no receipt/proxy estimate.

After all readers, pure `derive_flows` reads cached FX and owner decisions without
network or writes. Sync caches FRED DEXCHUS (CNY per USD), using the latest prior
observation at most five calendar days old. Missing FX or unmatched boundary amounts
produce review items. Open items append a warning, without failed sync steps.
Each extension deletes and regenerates only auto_rule/owner_decision flows strictly
after the current coverage_end, allowing new pastes/decisions to revise this tail.
Rows through coverage_end are never changed by the job.

Coverage advances consecutively from its current end. Every month needs one FS
month-label row with all six finite nonnegative investment values and no unresolved
item through month-end. CN requires a website event in that month or later; app
transactions or fresh holdings cannot substitute. Carrying reader sources are complete when transactions or snapshots reach
month-end, a successful `source_upload_history` row (`reader`, `is_valid=true`)
has `uploaded_at::date` strictly after month-end, or an `internal` owner decision
exists at `no-activity:<source_system>:<YYYY-MM>`. Upload reader keys are gold,
schwab, rsu, cn_fund and ibkr. CN's website gate remains independently required.
Otherwise a `no_activity_unconfirmed` review and a `source_data_behind` blocker
ask the owner to confirm no activity or upload a newer file. Both coverage paths
and review generation use the same source completeness helper. No reader valuation replaces missing
FS months. Fingerprints refresh atomically with flows and coverage; no review record
is automatically created. Complete historical FS edits retain returns with
`history_changed_since_review=true`; flow/evidence tampering and missing inputs
remain fail-closed. Coverage never retreats.

Once TTFund activity is known through a month end (web event or coverage record),
the CN_Fund_Excel carrying source is not asked for that month (owner decision
2026-12-04): Returns take CN flows from the TTFund list, and a sell only the ledger
could price still becomes an open confirmation. `no_activity_reviews` offers the
month after `coverage_end` even before its FS row exists.

The CN Funds workbook is a third kind of TTFund evidence (`basis = holdings_check`,
`src/financial_analysis/cn_workbook_evidence.py`, 2026-12-04). It is derived on every read
and never stored. Units check: the newest full holdings paste (snapshot dates within 3 days,
at least 3 funds) is compared fund by fund with that fund's own previous snapshot plus the
signed ledger units between them. Every fund must match within 0.05 units; a 货币型 money fund
may also grow by up to 1%, because daily income is booked as units without a trade. If every
fund matches, `coverage_frontier` adds a record from the day after the oldest previous snapshot
through the paste date. Classification: a workbook buy, sell or cash dividend dated after the
*platform* frontier (web list, export and declaration only) becomes a CN flow row. A recorded
bank card classifies it with the web rules (活期宝 = inside the account); without a card it is
asked once (key `cn-ledger:<source_event_key>`). Ledger rows a web event already priced are
skipped. Spec: `docs/api-specs/returns-owner-actions.md` → "TTFund from the CN Funds workbook".

CN ledger corrections (BACKLOG D1, V220, `src/sync/phases/cn_ledger_corrections.py`). The CN import
stays append-only. After each keyed CN import, `record_superseded` rewrites `cn_ledger_superseded`.
That list holds DB rows whose `source_event_key` is in the workbook just read but which no workbook row
equals in every identity field, each paired with a same-key DB row that does equal one (its
replacement). Nothing is removed at sync time. The owner archives from Data Sources, which copies the
row to `cn_ledger_archived_transactions`, re-points trade-log and holdings links to the replacement, and
removes it. Spec: `docs/api-specs/cn-ledger-corrections.md`.

Read-only `coverage_status` shares the exact monthly gates with extension and
reports missing FS/CN/IBKR evidence, stale carrying sources, missing dated FX and
open confirmation counts for the next month. Its `month_end` block
(`src/financial_analysis/month_end.py`) lists the last six months' states and the
waiting month's inputs, done or not, from the same helpers. Data Sources → Month-end data
shows them with their actions; Performance → Returns shows the same month strip read-only.
IBKR unknown-deposit items can be resolved by a signed manual CNY amount at the
original review key, or an internal decision for a month without deposits.

A blank valuation is missing data; an explicit zero still requires account
reconciliation before the candidate can be independently reviewed. Internal
fund purchases, sales and money-fund reallocations do not become boundary
flows. TWR uses Schwab, IBKR, CN funds,
gold, RSU and their account cash; household cash, property, insurance, bank
wealth and pension are excluded. `balance_sheet_monthly` first-of-month keys
are month labels for approximate month-end values. Monthly Modified Dietz
returns are chained only across contiguous covered months. The API returns
quality and actual start/end dates; incomplete input yields no TWR.
Validation is scoped to the requested monthly window. Account XIRR requires
only its two endpoint valuations and complete intervening external flows;
missing intermediate month values do not suppress XIRR. 12M/36M windows are
anchored to the qualified valuation endpoint, not the wall-clock date.
Returns now uses `calculate_investment_account_xirr` with the same qualified
input loader as TWR: negative opening value, reversed external flows in (start,
end], and positive closing value on the qualified endpoint date. It consumes
stored CNY values/dated flow conversions and never substitutes today's FX or
holdings. The API exposes the actual window, candidate/reviewed state and solver
status; unavailable inputs remain unavailable. Multiple detected roots or a
monetary residual above CNY 0.01 suppress the XIRR; a solved nonconventional
cashflow vector retains an explicit ambiguity warning. Monthly TWR remains an
estimate. The legacy security-transaction/constant-FX XIRR used by other surfaces
is a different metric and does not validate this account return. This extends the
account-return contract; the historical V5.2.0 constant-FX P&L convention above
continues to describe the legacy security analysis.
The integrity gate compares this TWR with an XIRR built from the same opening
value, boundary flows and closing value; household XIRR is a separate metric.

When a Financial Summary snapshot is reimported with no cost field, holdings
upsert retains the existing cost only for the same asset, date, source and
positive quantity. An explicit new cost replaces it, and a zero-quantity
snapshot clears it. This prevents a valuation-only workbook correction from
erasing an existing property cost basis and changing WealthOS P&L.

### 7.3 Gold Excel

**Files**: `src/sources/gold_reader.py`, `src/sources/gold_transformer.py`, `src/sources/gold_sync.py`

| Detail | Value |
|--------|-------|
| Artifact | `Gold_transactions.xlsx` |
| Holdings | Per-account holdings (multiple rows) |
| Aggregation | `_aggregate_gold_holdings()` combines per-account → single `ALTS_Paper_Gold` row |
| Authority | `ALTS_Paper_Gold`, `GOLD_*` → `Gold_Excel` (priority 8) |

> **Why aggregation?** PIS stored gold as a single `ALTS_Paper_Gold` entry. The reader has
> per-account breakdown. We aggregate to maintain consistency with historical PIS data and
> simplify allocation calculations.

Gold transaction deduplication also compares account, quantity, and unit price.
Separate orders can share date and cash amount even within one bank account;
matching raw rows still collapse on re-import.

The workbook is read only while `ledger_source_authority` has no `mode = 'web'` row for `Gold_Excel`; see §7.7.

### 7.4 Insurance Excel

**Files**: `src/sources/insurance_reader.py`, `src/sources/insurance_transformer.py`, `src/sources/insurance_sync.py`

| Detail | Value |
|--------|-------|
| Artifact | `Insurance_Portfolio.xlsx` |
| Holdings sheet | `保险汇总` (Insurance Summary) |
| Market value | `cash_value` column (surrender value) |
| Premium payments | `保费记录` sheet (wide-to-long melt) |
| Cost | Set post-insertion by `_set_insurance_cost_from_premiums()` |
| Authority | `INS_*` → `Insurance_Excel` (priority 8) |

### 7.5 RSU Excel

**Files**: `src/sources/rsu_reader.py`, `src/sources/rsu_transformer.py`, `src/sources/rsu_sync.py`

| Detail | Value |
|--------|-------|
| Artifact | `RSU_transactions.xlsx` |
| Holdings | **Derived from transactions** (net vest qty − sold qty) — NOT read directly |
| Market value | Hook: `market_value_native = net_qty × price_usd` (USD), no FX call; `_upsert_holdings` converts with the run rate (cost basis = vest price = taxable income) |
| Price update | Post-insertion: `_update_rsu_prices_from_external_sources(connector, config, rates)` uses yfinance primary, Financial Summary fallback; native = `quantity × price`, converted with the sync's run rate (newest USD snapshot only) |
| Authority | `RSU_*` → `RSU_Excel` (priority 5) |

The RSU hook receives prior non-zero RSU assets and existing liquidation zeros from the sync connection.
When a ledger nets to `abs(quantity) < 1e-6`, it emits an active exact-zero holding at
the sync snapshot date. Normal holding upsert overwrites a same-day row. Assets absent
from the ledger, materially negative quantities, and assets with no prior non-zero holding
do not trigger liquidation. The zero wins per-asset latest valuation without shadowing
the prior qty-bearing row (Rule 4).

The workbook is read only while `ledger_source_authority` has no `mode = 'web'` row for `RSU_Excel`; see §7.7.

**Superseded snapshot reprice (B43, 2026-12-12)**: step 2.4.10a (`src/sync/phases/superseded_reprice.py`),
right after P2 reader dispatch and before 2.4.10b, gives every non-legacy superseded row whose price is dated
after its next snapshot the `market_daily` close on or before its own snapshot date (≤ 7 days; USD/HKD at the
`fx_daily` rate on or before it), `price_source = superseded_restated_close`, and leaves the attribution
recompute hint. It applies to every source (described here because 2.4.10b depends on it). V225 did the same once
for the pre-0.4.0 history; check 21 `superseded_rows_not_repriced` reports what is left.

**History restatement (B33, 2026-12-11)**: right after P2 reader dispatch, step 2.4.10b
(`src/sync/phases/rsu_restate.py`, called from `_run_phase2_ingest`) restates every older
`RSU_Excel` holdings row from the ledger just ingested: quantity = the asset's ledger sum dated
on or before the row's snapshot date; native = quantity × the row's own price, CNY = native × the
row's own `fx_rate`. Only quantity/value columns change (never `is_shadow`, `snapshot_date`,
price or rate); no row is created or deleted; each asset's newest row is left to the reader. The
earliest changed month goes to `sync_state['attribution_recompute_from']`, which the post-P8
`recompute_after_sync` honours. Effect: a trade entered late corrects history at the next sync.

> **RSU cost basis divergence from PIS**: Huinsight uses vest price (= taxable income reported to IRS).
> PIS uses 0 (total wealth approach). This divergence is intentional — documented as known edge case.

### 7.6 Financial Summary Excel

**Files**: `src/sources/financial_summary_reader.py`, `src/sources/financial_summary_transformer.py`, `src/sources/financial_summary_sync.py`

| Detail | Value |
|--------|-------|
| Artifact | `Financial Summary_new.xlsx` |
| Function | `melt_balance_sheet_to_holdings()` |
| Assets extracted | One asset per mapped `fs_column` (`FS_ASSET_MAPPING_SEED` plus owner overrides): cash (CNY), RMB/USD/HKD deposits, property, bank wealth, pension. Columns are found by header name, never by letter; a default added after V75 reaches existing DBs through a later seed migration (V219, 2026-11). Liability columns (`短期负债_*`, `长期负债_*`) are never melted: the Balance Sheet report reads them from `balance_sheet_monthly` by prefix |
| Historical data | Snapshots back to 2019 (all inserted, only latest active per asset) |
| Shadowing | `_shadow_stale_historical_holdings()` — per asset, all but latest `snapshot_date` → `is_shadow=TRUE` |
| Authority | No PIS catch-all fallback; Financial Summary rows remain active reader rows when no higher-priority source overlaps |

> **Why Financial Summary is separate from readers**: The balance sheet rows are metadata
> (net worth summary), not individual holdings records. `melt_balance_sheet_to_holdings()`
> transforms them into discrete holdings rows at insertion time.

Both Financial Summary paths consume the workbook's grouping rows through
`header=3`. They retain every subsequent dated row, including the first three
months of history; the holdings melt does not trim them again.

> **Reader mapping management (ADR-023, WS-A)**: the Excel column → `asset_id` mapping used
> by `melt_financial_summary_holdings()` (`src/sources/reader_hooks.py`) is no longer a
> hardcoded dict. `src/sync/orchestrator.py::_run_financial_summary_reader` loads the merged
> mapping (code defaults + DB overrides) via `src.services.reader_mappings.load_reader_mappings`
> from the sync's own connection and injects it through the existing config-engine `metadata`
> argument — the reader hook itself stays stdlib+pandas only (no `src.database` import). The
> mapping rows live in the `reader_mappings` table (migration V75) and are UI-managed from the
> Data Sources page's "Manage assets" expander (`docs/api-specs/reader-mappings.md`). A column
> can also be marked `status='ignored'` (V76) — "reviewed, never melted by design" — for FS
> columns that are informational-only duplicates of data another reader already owns (Schwab/
> IBKR US equities, RSU_Excel vesting, Gold Excel paper gold, Insurance Excel policies) or
> computed totals/ratios/liability rows the Balance Sheet report reads separately.

> **Zero-value tombstones (P1 fix, 2026-08-01)**: the melt used to drop every null **and zero**
> cell "to keep the holdings table lean". Because §8.2's historical shadow is keyed **per
> asset_id**, an asset that stopped emitting rows kept its last non-zero row as its own latest
> snapshot and went on counting in net worth forever — the "invisible states" failure class
> (absence indistinguishable from "no update"). Live instance: `CASH_Deposit_BOC_USD` held
> ~¥N at 2026-07-01 after the owner moved the balance into `Bond_CMB_USD`.
> `_shadow_stale_reader_holdings` cannot catch it — that phase measures a row's age against the
> source's own latest snapshot, and the phantom row *is* at the latest snapshot.
>
> `melt_financial_summary_holdings()` now emits an explicit `market_value = 0` /
> `quantity = 0` row (never `is_shadow` — reader rows are `is_shadow=FALSE` on ingest by
> construction, AGENTS.md Rule 4) in two cases:
> 1. the cell literally contains `0` — an affirmative owner entry; and
> 2. the cell is blank **and** lies in the trailing run of blanks after the column's last
>    non-zero value (`_fs_trailing_blank_tombstones`).
>
> Interior blanks and never-populated columns still emit nothing — the lean-table filter is
> intact for the ~1000 historical blank cells that are followed by a real value. The zero row
> becomes the asset's per-asset MAX snapshot, so §8.2 shadows the phantom on the same sync.
> A mapped column that vanishes from the sheet entirely is **logged, not tombstoned**: a
> rename is indistinguishable from a deletion and zeroing a live asset on that signal is the
> more damaging error.

### 7.7 Gold and RSU kept on the web (V234)

**Files**: `src/services/light_ledger/`, `src/sync/phases/web_ledger.py`. Contract:
[`light-web-ledger.md`](../api-specs/light-web-ledger.md) §3.

One writer per source. `ledger_source_authority` says who: `excel` (or no row) means the reader of §7.3 / §7.5,
`web` means the entries in `web_ledger_entries`. `source_system` stays `Gold_Excel` / `RSU_Excel` in both modes, so
authority rules, sign conventions (AGENTS.md Rule 26) and every reader of the ledger see no difference.

| Topic | Rule in `web` mode |
|---|---|
| History | Workbook rows dated on or before `cutover_date` stay as they are; entries must be dated after it |
| Ledger row | One `transactions` row per active entry, `source_event_key = 'web:<entry id>'` |
| P2 | Mode is checked **before** `enabled`. The workbook is not read; step `gold_reader` / `rsu_reader` is `skipped` with `web_ledger_authoritative`. The source is never added to `empty_verified_sources` (§8.6 would zero it) |
| Reconcile | P2 compares entries with their ledger rows and writes only the differences. A failure adds a failed `*_web_ledger` step and a warning |
| Snapshot date | Moves only when an entry is written. A sync without a difference writes no holdings row |
| Holdings | Units = signed ledger sum. Unit cost = remaining FIFO cost ÷ units (acquisitions first within a day). Price = newest `market_daily` close, else the last trade price (`price_source = 'web_ledger'`, not a live price). FX = stored `USDCNY` on a request, the run rate during a sync |
| All assets of the source | Each gets a row for the same day, because §8.7 hides rows older than the source's newest one |
| Sold out | Active zero row for today, and the asset's newest row with units is active again (check 6) |
| Back-dated entry | `rsu_restate.py` restates that asset's rows from the first affected day, for Gold too (`restate_gold_holdings`), in the caller's transaction. The attribution hint is set as in §7.5 |
| Upload | `POST /settings/sources/upload/{gold,rsu}` answers 409; a staged workbook is blocked by intake check `PF-00c` |
| Freshness | `exempt`, `web_managed = true`; `data_through` = the later of the last trade and the cut-over |
| Month completeness | `flow_rules.source_completeness` needs an entry in or after the month, or the owner's `no-activity` confirmation. A month without entries is never complete by itself |

**Foreign keys**: DuckDB 1.4.3 refuses to change an indexed column of a `transactions` row that `trade_logs` points
at, or to remove the row, even in the transaction that cuts the link. A new entry or a same-day change is one
transaction that leaves `transaction_date` and `asset_id` out of the update. A new date, a removal and a revert cut
the links, commit, and change the row in a second transaction; if that one fails the links are put back. All
refusals come before the first transaction.

**Revert** archives the entries, removes their ledger rows and derives the holdings again; the workbook is read from
the next sync on. The Excel archive (`GET /light-ledger/export`) has the readers' own sheet layout, so its trades can
be put back into the workbook first.

### 7.8 Dated flows of bank assets (V234)

`manual_asset_flows` holds what the owner paid into and took out of a bank wealth product, bond, pension or deposit,
starting with one `opening`. No phase writes it. From the opening's month on these flows replace the asset's
`fs_cash_delta` candidates in contributions and attribution; earlier months and their stored tags stay. One stored
tag still counts after the opening: in a month tagged `internal_transfer` the flows are part of the return and no
contribution or withdrawal (`FlowFeed.external_flows`, owner ruling 2026-12-24). Balances
labelled `YYYY-MM-01` by the Financial Summary count as that month's **end**. A flow newer than the latest balance is
`pending`: it is shown, and stays out of the return until a balance covers it. In a period view the whole gain is
`realized` (`AssetPnL.flow_tracked_period`), so no reader may add value − cost to it.

---

## Section 8: Shadow Pipeline

The shadow pipeline ensures only one active (non-shadowed) row exists per asset at any given
snapshot date, and that reader sources always take precedence over legacy PIS data.

### 8.0 The two `is_shadow` writers (read this first)

Two different stages write the same column with two different meanings:

| Writer | Phase | Meaning of `is_shadow=TRUE` | Reversible? |
|---|---|---|---|
| Shadow pipeline (this section) | P4 | "this row is OBSOLETE" — older snapshot, liquidated stale position, or legacy PIS baseline | No — permanent archival |
| Authority resolution (Section 10) | P5 | "this row LOST the source conflict" — another source is authoritative for this asset on this date | Re-evaluated each sync from `config/source_authority.yaml` |

Consequence for every query: `is_shadow = FALSE` means "active AND authoritative".

**What "latest" means**: the latest holding for an asset is per-asset
`MAX(snapshot_date) WHERE is_shadow = FALSE`, per source — never a global MAX
(QDII funds legitimately lag 2+ days; AGENTS.md Rule 3). An active holding's
*value* can be newer than its *snapshot*: P3 stamps `price_updated_at` /
`price_source` and rewrites `market_price_unit`/`market_value` without touching
`snapshot_date` (which is reader truth for quantity).

**Core invariant**: shadowing direction. Reader rows (`Schwab_CSV`, `CN_Fund_Excel`,
`Gold_Excel`, `Insurance_Excel`, `RSU_Excel`) must **never be shadowed by legacy PIS
precedence** — only by the pipeline's own staleness rules (P4: older snapshots,
liquidated stale positions) or by authority resolution between sources (P5). A
reader-sourced asset whose *latest* row is shadowed with no active replacement is a
broken pipeline — enforced by integrity Checks 6 (`shadow_mutual_exclusion`) and 9
(`reader_rows_not_all_shadowed`).

### 8.1 Stale Reader Shadow

**Function**: `_shadow_stale_reader_holdings(connector, empty_verified_sources)` —
`src/sync/phases/_shadow.py`

For each source in `READER_HOLDING_SOURCES`, a row is shadowed only when BOTH hold: it is older
than that source's latest snapshot by more than `STALE_READER_SHADOW_DAYS` (7), AND the row shows
a post-snapshot full-liquidation signal, counted from the **same source's** transactions only:
a post-snapshot row moving units out exists, no later post-snapshot row moving units in,
and units out minus units in use up the held quantity —
`quantity + net_post_snapshot_qty ≤ STALE_READER_LIQUIDATION_QTY_TOLERANCE` (0.01). A partial
redemption after the snapshot leaves the row active; a CN fund fully converted out
(`超级转换-转出` → `transfer_out`) is shadowed (C9, the owner 2026-11-22). The unit-moving types are one
set in three groups (`_STALE_READER_*_TYPES`, U1): always out (`sell`, `adjustment_sell`,
`transfer_out`, `sell_to_cover`); always in (`buy`, `adjustment_buy`, `vest`, `rsu_vest`,
`transfer_in`, `premium_payment`, `dividend_reinvest`, `reinvest_dividend`, gold `interest` paid in
grams); and sign-directed (`other` — CN `转换`/`互转`/`调仓`/`组合调仓`, Schwab `Journal` — and
`stock_split`), where a negative quantity is out and a positive one in, so an unsigned row can
never shadow a holding. Fixed-direction quantities are sized with `ABS()` because readers sign
them differently (CN fund / IBKR `transfer_out` positive, Schwab negative, RSU sells negative). The
0.01 tolerance is one rounding unit on the CN fund 0.01 share
grid and dust for 4-decimal sources. The sell requirement is what protects QDII T+1/T+2 laggards
from being shadowed just for being a few days behind. See 8.6 for the `empty_verified_sources`
carve-out.

### 8.2 Historical Shadow (Financial Summary)

**Function**: `_shadow_stale_historical_holdings(connector)` — `orchestrator.py:723`

For `Financial_Summary_Excel` only: per asset_id, all snapshot dates except the maximum →
`is_shadow=TRUE`. This preserves historical data in DB for trend analysis while keeping only
the latest snapshot active.

### 8.3 Legacy Shadow

**Function**: `_shadow_legacy_holdings(connector, reader_sources)` — `orchestrator.py:753`

Sources shadowed: `PIS`, `PIS_SQLite`, `PIS_Excel`, `AIA`, `PIS_Historical`

Logic: For each asset_id covered by ANY reader source (including Financial_Summary_Excel),
ALL legacy source rows → `is_shadow=TRUE`. This is **asset-level** (not date-level).

**Example**: `CN_FUND_000001` exists in both PIS and CN_Fund_Excel. The PIS row gets
`is_shadow=TRUE` regardless of snapshot date. The CN_Fund_Excel row is authoritative.

### 8.4 Sold-Asset Shadow

**Code**: `orchestrator.py:1797-1826`

PIS phantom rows for fully-sold assets: if an asset has sell transactions and no active
reader coverage → `is_shadow=TRUE`. Handles the CN_FUND_000002 case where PIS auto-generated
`Adjustment_Buy` transactions for zero-balance positions.

### 8.5 Co-authority Tombstone (C3.2, P4 step 2.4.12.6)

**Function**: `_shadow_coauthority_tombstone(connector)` — `src/sync/phases/_shadow.py`

**ACAT gap**: When an asset transfers from Schwab to IBKR via ACAT, Schwab simply omits it from
the next CSV — there is no sell transaction. The stale-reader shadow phase (8.1) needs a same-source
sell or `transfer_out` in the ledger plus a row more than 7 days stale, and therefore misses this,
leaving a stale Schwab row active alongside the IBKR row → double-count.

**What it does**: For each co-authority broker source (those in rules with ≥2 declared authorities,
e.g. `{Schwab_CSV, Broker_IBKR}`), it finds asset_ids present in an older snapshot but absent from
the source's latest file. Each such dropped asset has its stale active row set to `is_shadow=TRUE`
and a zero-qty tombstone row (`quantity=0, is_shadow=TRUE, price_source='coauthority_tombstone'`) is
inserted at `date.today()` for idempotent re-sync. Scoped to co-authority broker sources only —
CN funds, Gold, Insurance, and RSU are excluded to avoid QDII-lag false positives.

**Integrity gate**: check #6 (`shadow_mutual_exclusion`) exempts (a) zero-qty tombstone rows and
(b) reader rows superseded by a `Consolidated` source row. Qty-bearing unsuperseded reader rows
remain a violation — the original Gold/Insurance protection is preserved.

### 8.6 Empty-Source Tombstone (task #16, P4 step 2.4.11.9)

**Function**: `_tombstone_empty_verified_sources(connector, empty_verified_sources, as_of_date)`
— `src/sync/phases/_shadow.py`

**Empty-source gap**: 8.1 and 8.7 both shadow rows whose `snapshot_date` is *older* than their
source's `MAX(snapshot_date)`. A source that emits **no rows at all** (total liquidation, empty
workbook) never advances `MAX`, so its previous rows sit exactly *at* that date, `<` is false, and
the whole last snapshot stays active forever. Same "invisible states" class as the V7.8.1
Financial-Summary blank-column phantom.

**The signal**: `sync_config_source` now returns `read_status` alongside the DataFrames.
`READ_STATUS_OK` is the *only* affirmative value — artifact located, format validator passed, parse
did not raise. P2 (`_record_empty_source_signal` in `orchestrator.py`) adds a source to
`SyncResult.empty_verified_sources` only on `READ_STATUS_OK` **and** zero holdings rows. Disabled,
missing file, failed validator, raised reader, and any unrecognised status all stay out and instead
produce a loud `[EMPTY-SOURCE]` warning that changes no data. Zeroing a live portfolio because a
file was still uploading is the more damaging error, so the ambiguous case is loud, never
destructive.

**What it does**: for each verified-empty source, writes an **active** `quantity = 0,
market_value = 0` row (`price_source = 'empty_source_tombstone'`, `is_shadow = FALSE`) at
`as_of_date` for every asset whose latest active row is still non-zero, via
`ON CONFLICT … DO UPDATE` so a same-day row is zeroed in place. Idempotent: an asset already at
zero is skipped.

**Why an active zero and not `is_shadow`**: integrity check #6 (`shadow_mutual_exclusion`,
BLOCKING) inspects reader rows at each source's newest **qty-bearing** snapshot_date and fails when
one is shadowed without a `Consolidated` supersession. For an empty source that row *is* the last
real snapshot, so shadowing it trips the gate. An active zero dated later wins every per-asset
`MAX(snapshot_date)` query instead and drops the asset from net worth (which filters
`market_value > 0`). Checks #5 and #10 already tolerate zero-valued rows. This also matches the
V7.8.1 FS precedent.

**Freeze**: `_shadow_stale_reader_holdings` (8.1) and `_shadow_stale_non_tradable_holdings` (8.7)
both take `empty_verified_sources` and **skip** those sources for that sync, so nothing shadows the
last qty-bearing row out from under the tombstone. Normal sweeping resumes the moment the source
returns data.

### 8.7 Non-Tradable Staleness Sweep

**Function**: `_shadow_stale_non_tradable_holdings(connector, empty_verified_sources)` —
`src/sync/phases/_shadow.py`

For `Insurance_Excel`, `RSU_Excel`, `Gold_Excel` (`NON_TRADABLE_HOLDING_SOURCES` in `_common.py`):
these sources carry no buy/sell stream, so 8.1's liquidation signal cannot apply, but each file is
a COMPLETE snapshot — every row older than the source's latest active snapshot date is shadowed.
See 8.6 for the empty-source carve-out.

For RSU and Gold assets with an active zero at the source's latest snapshot, both staleness
sweeps preserve prior rows, following the empty-source tombstone precedent (Gold since V234: a ledger kept on
the web writes that zero itself, §7.7). The zero
represents the liquidation; shadowing the newest qty-bearing row would fail Check 6.
A later re-vest writes a positive row and resumes the normal sweep behavior.

### 8.8 Permanent Persistence

**Function**: `HoldingsAggregator.apply_authority_rules(connector, date)` — `src/sync/holdings_aggregator.py`

Once `is_shadow=TRUE`, it stays `TRUE`. This function runs on each distinct snapshot date
across all reader sources. It does NOT re-activate previously shadowed rows.

---

## Section 9: Post-Insertion Processing

These steps run after all 6 readers have inserted their data and the shadow pipeline has run.

### 9.0 Live Price Refresh (V5.2.0+)

**Function**: `MarketDataService.refresh_portfolio_prices(connector, rates=None)` — `src/market_data/service.py`
(P3 passes `result.run_rates`; the API refresh and the scheduler pass nothing and resolve their own once)

**When**: P3 — immediately after all reader/adapter ingestion (P2), before the shadow pipeline (P4).

**What it does**:

1. Fetches live OHLCV quotes from yfinance (US stocks/ETFs/RSU), akshare (CN funds), and SGE (gold) for all active assets.
2. Upserts quotes into `market_daily` table.
3. Calls `_update_from_dsa(connector, rates)` to push live prices into `holdings`.
4. Calls `revalue_current_foreign_rows(connector, rates)` (`src/sync/fx_revalue.py`): current USD/HKD
   rows of non-legacy sources with a native amount and a stored rate that differs from the run rate
   get `market_value = ROUND(native × rate, 2)`, `fx_rate`, `fx_date`. This covers `CASH_USD` (no
   market price) and the broker rows shadowed behind a `Consolidated` row, so
   `consolidated_equals_sum` keeps holding. A shadowed current row is revalued only at its source's
   newest snapshot date (an asset that left its source keeps its last row); rows with no stored
   rate (tombstones, the V213 rows whose `market_value` holds the native amount) are not touched.
   Returns `holdings_revalued` and `fx_used` (the result no longer carries `fx_rates`).

**`_update_from_dsa` trigger condition** (fires for any row where):

```sql
WHERE (holdings.price_updated_at IS NULL
       OR CAST(holdings.price_updated_at AS DATE) < md.date   -- new day
       OR md.close != holdings.market_price_unit               -- condition C
       OR <foreign row> AND (fx_rate, fx_date) differ from the run rate)
  AND is_shadow = FALSE AND md.date >= snapshot_date
  AND snapshot_date = MAX(snapshot_date) of its (asset_id, source_system)   -- current row only
  AND source_system NOT IN (PIS, PIS_SQLite, PIS_Excel, PIS_Historical)
```

**Superseded snapshots are not restated (principle 4, WS-2).** Before WS-2 every active row with
`md.date >= snapshot_date` was repriced, older snapshots included, at the refresh day's rate. Now
only the current row of each (asset, source) is repriced or revalued; older snapshots keep their
own snapshot-day values.

Condition C is the critical one. Before V5.2.0, `market_price_unit` was stored as USD×7.0 (≈703), while `md.close` was native USD (≈100). Condition C was always `TRUE` → every sync triggered a full market-value recalculation using whatever live FX was available, causing portfolio oscillation.

**Fields written by `_update_from_dsa`**:

| Field | Value | Unit |
|-------|-------|------|
| `market_price_unit` | `md.close` | Native USD (Schwab/RSU) or CNY (CN assets) |
| `market_value_native` | `ROUND(quantity × md.close, 2)` | `holdings.currency` |
| `market_value` | `ROUND(native × run rate, 2)` (CNY rows: native) | Always CNY |
| `fx_rate`, `fx_date` | The run rate and its `fx_daily` date (CNY rows: 1, `NULL`) | CNY per unit |
| `price_updated_at` | `md.date` | Date of price |

**FX rate source**: the sync's `RunRates` (`fx.resolve_run_rates`: today's `fx_daily` row, else the
newest stored row (`stale`), else the configured fallback with `fx_date = NULL`). Nothing in the
sync calls `fetch_fx_rates()` or a literal rate any more. Because P3.b runs after the revalue and
the run rates were fixed at P2, one sync never mixes two rates.

### 9.0b Dated FX rates — step `P3.b_fx_rates` (Program DCY WS-1)

Runs at the end of P3, after the live price refresh; non-critical (a failure records the step
`failed` and a warning, never fails the sync). `fx.update_rates(connector)`
(`src/services/money/fx.py`) inserts today's live `USDCNY`/`HKDCNY` quotes into `fx_daily` where
no row exists, then fetches FRED official rows: from 2019-10-25 when either pair has a coverage
gap, else from the newest official date − 10 days. Official rows replace live rows of the same
date; nothing else overwrites an official row. Lookups (`fx.rate`) take the newest row within the
5 days before a date and return `None` beyond that. Contract: `docs/api-specs/fx-rate.md`. The
Returns flow path reads it through `fx_daily.lookup_fx` / `cache_fred_fx` (thin wrappers).

### 9.0c Daily closes — step `P3.c_close_history` (B49 + B50, 2026-12-14)

`close_history.complete_closes(connector)` (`src/market_data/close_history.py`) keeps `market_daily` complete
and as traded. Monthly Attribution values each past month end at its own close, and Top Movers, the market
regime and the trade outcomes read the same rows; a missing, dividend-adjusted or intraday close is a
wrong figure there.

- **Codes**: from the asset ids of holdings and transactions since 2025-11-17; money funds skipped (price 1).
- **Requests**: one batched Yahoo download, one per CN fund, one for gold; 60 s in all. The first run reads
  everything (about 40 s); later a code is read again only when its confirmed date (`sync_state`
  `market_close_confirmed_v1`) is before the last month end or over 7 days old. Codes not reached wait
  for the next sync.
- **Checks**: a stored US close must lie between the day's adjusted low and its high; a fund or gold close within
  10%. One day outside is left and reported; when most days are outside (a split, a unit error) the code is
  refused. Bars of the market's current day are ignored.
- **Writes**, one transaction per code: archive (`market_daily_close_archive`, V227, the first close per code and
  day), correct, insert, set `attribution_recompute_from` to the earliest month end whose close changed or
  arrived, confirmed date. Reversal: the V227 header.

No holdings row is read for its price or changed by this step.

### 9.1 FIFO Cost Basis Backfill

**Function**: `_backfill_fifo_cost_basis(connector)` — `orchestrator.py:808`

Reader holdings with `NULL cost_price_unit` get FIFO cost computed from transaction history
using `CostBasisCalculator`. The transaction source is selected by
`select_transaction_sources()` from `src/services/transaction_source_selector.py`.

**Only applies to**: Active reader holdings where `cost_price_unit IS NULL`.

**V5.2.0 FX-migration guard**: Before FIFO recompute, a one-time migration NULLs stale CNY
cost entries for Schwab/RSU holdings where `cost_price_unit / market_price_unit > 4.5`. This
ratio fingerprints the old USD×7.0 storage (ratio ≈ 7). After NULL-out, FIFO recomputes in
native USD using `CostBasisCalculator` (which no longer converts USD→CNY internally).

**`CostBasisCalculator` native-currency behavior (V5.2.0+)**:
- Works in native currency (USD for Schwab/RSU transactions).
- No internal FX conversion — the caller is responsible for FX at display time.
- `native_currency` attribute auto-detected from first non-CNY transaction.

**C3.3 Co-authority merged-ledger FIFO** (V6.4.0+):

For co-authority assets (`US_STK_*`, `US_ETF_*`, `CASH_USD`) authoritative from both
`Schwab_CSV` and `Broker_IBKR`, the cost basis is a **lifetime MERGED-ledger FIFO per
`asset_id`** across both brokers. When an asset transfers Schwab→IBKR via ACAT:

- `select_transaction_sources()` resolves co-authority via the **authority RULE**
  (i.e. which sources are declared co-authority for this asset), NOT the latest-holding
  source. This returns ALL co-authority sources that have transactions — e.g.
  `['Broker_IBKR', 'Schwab_CSV']` — even if only IBKR carries the surviving holding.
  Without this, IBKR-only selection would drop Schwab buy lots → cost basis $0.

- **ACAT transfer legs are non-realizing**: `transfer_in` and `transfer_out` transaction
  types (and Schwab `Security Transfer` mapped to `other`) fall through
  `_process_single_transaction` as no-ops. Lots persist across the broker boundary;
  cost basis carries from Schwab into the IBKR position.

- **C3.3 RISK-3 null-out**: Before the backfill loop, co-authority broker holdings
  (e.g. `Broker_IBKR`) with `cost_price_unit = 0` and `quantity > 0` are NULLed so
  the FIFO loop picks them up and recomputes from the merged ledger. `CASH_*` assets
  are excluded (cash cost basis is not FIFO). The existing Schwab/RSU ratio-guard runs
  first; the co-authority null-out runs immediately after.

### 9.2 Insurance Cost from Premiums

**Function**: `_set_insurance_cost_from_premiums(connector)` — `orchestrator.py:902`

For each `INS_*` holding:

- `cost_price_unit` = cumulative sum of premium payments
- `quantity` = 1 (forces P&L formula to work correctly)
- `market_value` = `cash_value` (surrender value), a recorded 0 included (then `cost_price_unit` = 0 too);
  only a blank cash value falls back to cumulative premiums (B46)

### 9.3 Non-Tradeable P&L Zeroing

**Function**: `_zero_pl_for_non_tradeable_assets(connector)` — `orchestrator.py:958`

For non-tradeable assets:

- `Pension_*` with missing cost:
  - `cost_price_unit = market_value`, `quantity = 1` (keeps unrealized P&L at 0)
- `Property_*` with missing cost:
  - First try legacy shadow history:
    - `source_system IN ('PIS', 'PIS_Historical')`
    - `is_shadow = TRUE`
    - latest `cost_price_unit > 0`
  - If found, reuse that historical cost basis (`quantity = 1`)
  - If not found, fallback to `cost_price_unit = market_value` and log warning
- `INS_*`:
  - always normalized to `cost_price_unit = market_value`, `quantity = 1` in this step
  - insurance-specific premium-based cost is handled in Section 9.2 before this step

### 9.4 RSU Price Update

**Function**: `_update_rsu_prices_from_external_sources(connector, config, rates=None)` — `src/sync/phases/_post_reader.py` (P4 passes `result.run_rates`)

Updates `market_price_unit` for `RSU_*` holdings (newest active USD snapshot only):

1. Primary source: yfinance (live AMZN quote) — replaced AIA JSON in V5.2.1
2. Fallback: Financial Summary Excel (last known price from balance sheet)
3. `market_value_native = ROUND(quantity × price, 2)`; `market_value`, `fx_rate`, `fx_date` from the sync's USD run rate

P4 also writes the other native-value columns: insurance cost from premiums sets `market_value_native =
market_value`, `fx_rate = 1` on CNY rows; both tombstones (empty-source, co-authority) store native 0,
rate 1 on CNY rows and `NULL` on foreign ones; the `Consolidated` row stores Σ broker native (unknown
if any is unknown), the brokers' common rate and date (else `market_value / native` and `NULL`).

### 9.5 Cleanup

**Code**: `orchestrator.py:1717-1771`

| Step | Action |
|------|--------|
| Delete `UNKNOWN_*` holdings | Metadata artifacts from PIS phantom assets (zero-value only) |
| Delete `UNKNOWN_*` transactions | PIS phantom adjustment transactions |
| Migrate `GOLD_PAPER_*` transactions | → `ALTS_Paper_Gold` canonical ID |
| Normalize `CASH_` asset_class | `'现金'` → `'Cash Checking'` in `asset_registry` |

### 9.6 Legacy Prefix Normalization

**Function**: `_normalize_legacy_prefixes(connector)` — `orchestrator.py:270`

Applied at start of reader sync block:

| Old Prefix | New Prefix |
|------------|------------|
| `Ins_` | `INS_` |
| `RSU_RSU_` | `RSU_` |

---

## Section 10: Authority Resolution

**Files**: `config/source_authority.yaml`, `src/identity/authority_resolver.py`, `src/sync/holdings_aggregator.py`

### 10.1 Priority Rules (`config/source_authority.yaml`)

| Pattern | Authority | Priority |
|---------|-----------|----------|
| `RSU_*` | `RSU_Excel` | 5 |
| `US_STK_*`, `US_ETF_*`, `CASH_USD` | `Schwab_CSV` | 8 |
| `CN_FUND_*` | `CN_Fund_Excel` | 8 |
| `GOLD_*`, `ALTS_Paper_Gold` | `Gold_Excel` | 8 |
| `INS_*` | `Insurance_Excel` | 8 |
| `Financial_Summary_Excel` assets (catch-all) | `Financial_Summary_Excel` | 9 | ← AIA catch-all removed in V5.7.0 |

Lower number = higher priority. Multiple rules can match; lowest priority number wins.

### 10.2 HoldingsAggregator

For each distinct snapshot date (from reader sources + today):

1. Loads all holdings for that date
2. For each `asset_id`, calls `AuthorityResolver.resolve()` to find the authoritative source
3. Sets `is_authoritative=TRUE` for the winning source row; `FALSE` for others
4. Permanent: once `is_shadow=TRUE`, not changed by authority resolution

### 10.3 AuthorityResolver

Uses pattern matching (fnmatch-style) against `config/source_authority.yaml`. Returns
the source with the lowest priority number that matches the asset ID.

---

## Section 11: Post-Sync Validation

### 11.1 Cost Basis Validation

**Threshold**: 1%
Compares FIFO-calculated cost basis against the stored `cost_price_unit` in holdings.
Discrepancies above threshold are logged as warnings.

### 11.2 Allocation Drift

**Threshold**: 5%
Compares current allocation percentages (from `current_allocations`) against target
allocations. Drift above threshold triggers a warning.

### 11.3 Divergence Check (Authority vs Shadow)

**Threshold**: 10% (warning only, does not fail sync)
Compares market value of authoritative holdings against shadow (legacy PIS) holdings for
the same asset. Significant divergence may indicate data quality issues.
Report generated at: `reports/discrepancy_*.md`

---

## Section 12: Integrity Gate — Self-Derived Checks

**File**: `src/validation/data_integrity_gate.py`

Run with: `python main.py --check-integrity` (human-readable) or `python main.py --check-integrity --json` (machine-readable, non-zero exit on failure).

All checks are read-only (non-mutating). Total runtime < 5 seconds.

`run_integrity_checks(connector, log_audit=False)` runs the same registry without
writing `sync_audit_logs`, for read-only backup inspection and before/after reports.
The default still writes the audit summary for existing callers.

**Canonical count**: `INTEGRITY_CHECK_COUNT = len(INTEGRITY_CHECKS)` in `data_integrity_gate.py`.
Checks 13–14 are labeled by their historical bug IDs (#19/#20) in older session notes.

| # | Check Name | Description | Threshold |
|---|-----------|-------------|-----------|
| 1 | `net_worth_plausible` | Net worth (per-asset latest) is in reasonable range | 1M–100M CNY |
| 2 | `no_raw_usd_in_schwab_holdings` | No Schwab non-cash holding with `qty > 1` and `market_value < 500 CNY` | 0 suspect rows |
| 3 | `twr_in_range` | Annualized TWR is within range | -80% to +200% |
| 4 | `xirr_proxy_in_range` | XIRR proxy is within range | -80% to +200% |
| 5 | `active_holdings_have_positive_value` | No active holdings with NULL or negative `market_value` | 0 violations |
| 6 | `shadow_mutual_exclusion` | Qty-bearing reader rows at the source's latest snapshot are not shadowed, except zero-qty co-authority tombstones and rows superseded by an active `Consolidated` row | 0 unsuperseded shadowed reader rows |
| 7 | `cost_basis_ratio_under_10x` | `cost_price_unit × quantity` over the value in the row's own currency stays under 10× (native comparison for USD rows; a USD row without a native value uses `market_value / fx_rate`) | < 10x |
| 8 | `cash_pnl_is_zero` | CNY-denominated `CASH_*` holdings have P&L ratio < 50%. **Excludes `CASH_USD`** (cost_price_unit is native USD after V5.2.0; arithmetic on CNY market_value vs USD cost would always fail). | < 50% P&L ratio |
| 9 | `reader_rows_not_all_shadowed` | At least some reader rows are active (not all shadowed) | > 0 active reader rows |
| 10 | `no_extreme_single_asset_change` | No single asset changes > 15x in 14 days. **Excludes `CASH_*`** — cash balances can legitimately drop to near-zero when converted to securities (e.g., sell CASH_USD to buy SGOV). | < 15x change |
| 11 | `net_worth_cross_endpoint_consistency` | Net worth computed 3 different ways agrees within 0.1% | < 0.1% spread |
| 12 | `twr_xirr_consistency` | TWR and XIRR spread is within bounds | < 25% spread |
| 13 | `trade_log_verdict_consistency` *(was "check #19")* | Trade-log verdicts are consistent with linked trade records | 0 inconsistencies |
| 14 | `insight_trade_links_no_orphans` *(was "check #20")* | `insight_trade_links` table has no orphaned rows (all insights and trade logs exist) | 0 orphans |
| 15 | `consolidated_equals_sum` *(C3.4)* | Each active `Consolidated` row's market_value (and, for non-cash, quantity) equals the sum of its contributing co-authority broker rows' latest values | rel ≤0.5% or abs ≤1.0 |
| 16 | `unmatched_security_transfer` *(advisory)* | Every real security-transfer leg has a same-asset counterpart within 7 days | 0 orphan legs |
| 17 | `fx_rate_coverage` *(advisory)* | `fx_daily` has a rate (within its lookback window) for every day from the coverage start to today minus the refetch window, and the newest rate is recent | no uncovered day |
| 18 | `holdings_native_value_consistency` *(advisory)* | Current active rows: `market_value` equals `native × fx_rate` | within `INVARIANT_TOLERANCE` |
| 19 | `usd_view_value_parity` *(advisory)* | The USD net worth (native first) times today's stored rate equals the CNY net worth of the same per-asset-latest set; every current USD row has a native amount | gap ≤ 0.5% of net worth |
| 20 | `fx_effect_account_identity` *(advisory)* | Currency-effect identities per account row (price + currency = total; asset rows + remainder = account) and the reconciliation difference | ≤ 0.01 per row; ≤ 1 CNY |
| 21 | `superseded_rows_not_repriced` *(advisory)* | Non-legacy holdings rows that are not the newest of their (asset, source) yet carry a price dated after the next snapshot (B42; V225 repaired the history; rows V225 could not reprice are exempt via `migration_v225_repriced_holdings`) | 0 rows |
| 22 | `insurance_matches_financial_summary` *(advisory, B47)* | At each month end from the first `Insurance_Excel` snapshot, the total of that source's newest snapshot on or before the month end (no `is_shadow` filter) equals the Financial Summary's `投资资产_长期保险*` columns (`src/validation/source_value_checks.py`) | max(¥N 0.5%) per month |
| 23 | `holdings_priced_at_market_close` *(advisory, C13)* | Per-asset newest priced rows (`US_STK_`, `RSU_`, `CN_FUND_`, `ALTS_Paper_Gold`, qty > 0): `market_value / quantity` against the newest close ≤ 45 days before the price date (matched as the refresh matches, `dsa_sync._MD_MATCH`) × the stored dated rate; and that close against the code's previous close (`src/validation/unit_value_checks.py`). No close or no stored rate = not judged | 0.8–1.25×; continuity 0.5–2× |
| 24 | `held_asset_split_signature` *(advisory, B51)* | Held `US_STK_`, `RSU_`, `CN_FUND_` assets: no two consecutive `market_daily` closes (≤ 10 days apart, last 366 days) jump by a whole-number ratio ≥ 1.8, or for a CN fund fall ≥ 1.8× to a NAV of about 1.0 (a split nothing records). Names the asset, date, ratio and the pages that show it as a move. Misses splits across a gap of more than 10 days between closes and ratios under 1.8 (3:2). `src/validation/split_checks.py` |

The blocking set is `BLOCKING_CHECKS` in `data_integrity_gate.py`; every check not in it is advisory and never fails a sync.

---

## Section 13: Database Bootstrap & Migration Layer (V5.11.0 — Pass D)

**Context**: Prior to V5.11.0, the schema was defined in four places and the server lifespan called only `run_migrations()`, never `initialize_schema()`. This left classification tables and newer sentinel columns absent on servers that hadn't synced. See ADR-011.

### Bootstrap sequence

All entry points (server lifespan, CLI `--init`, CLI sync/check-integrity) now call `bootstrap_database(connector)` in `src/database/schema.py`:

```
1. initialize_schema(connector)   # schema.sql — all CREATE TABLE IF NOT EXISTS (idempotent)
2. connector.run_migrations()     # incremental ALTERs, new tables, indexes, data-fixes
3. _assert_bootstrap_complete()   # raises if any required table/column/index is missing
```

| File | Role |
|------|------|
| `src/database/schema.sql` | Canonical base: ~40 `CREATE TABLE IF NOT EXISTS`, sequences, indexes. Run by `initialize_schema()`. |
| `src/database/connector.py:run_migrations()` | Migrations 008–15. Numbered order; each migration uses `_run_migration(label, stmt)` which logs and collects non-idempotent failures. |
| `src/database/schema.py:bootstrap_database()` | Single entry point. Calls `initialize_schema` → `run_migrations` → `_assert_bootstrap_complete`. |
| `src/database/schema.py:_assert_bootstrap_complete()` | Post-bootstrap assertion. Checks `_REQUIRED_TABLES` (20), `_REQUIRED_COLUMNS` (3 sentiment cols), `_REQUIRED_INDEXES` (4 hot-path). Raises `RuntimeError` on any gap — server refuses to start. |

### Migrations added in Pass D

| Migration | What | Why |
|-----------|------|-----|
| 13 (a–f) | 6 classification tables (`taxonomy_classes`, `asset_tiers`, `risk_profiles`, `risk_profile_allocations`, `classification_rules`, `classification_audit_log`) | Previously only created during orchestrator sync. Server without a completed sync lacked them. |
| 14 (a–c) | `market_sentiment_cache.is_stale`, `.last_refresh_attempt`, `.error_detail` | Previously only added by `ensure_sentiment_table()` at request time — failed on `read_only=True` connections (Issue #6 class). |
| 15 (a–d) | Hot-path indexes: `idx_holdings_source_system`, `idx_holdings_is_shadow`, `idx_transactions_asset_id`, `idx_trade_logs_linked_transaction_id` | Back per-source/shadow queries and post-sync trade-linker FK rebuild. |

### Native-value columns (V212, V213 — Program DCY WS-2)

V212 adds `holdings.market_value_native DECIMAL(20,2)`, `fx_rate DECIMAL(20,10)`, `fx_date DATE`
(additive; mirrored in `schema.sql`). V213 backfills rows with `market_value_native IS NULL` from the
stored figures (CNY rows native = value, rate 1; foreign rows `q × p` with the ratio rate when it is
plausible) and leaves `fx_date NULL`; its Python post-condition keeps V213 unrecorded when a CNY row
is left unfilled or a row breaks `|market_value − native × fx_rate| ≤ 0.05`. From WS-2 on, every
holdings writer of the sync sets the three columns (§7.1). Integrity check 18
`holdings_native_value_consistency` (advisory) watches the invariant. Contract:
`docs/api-specs/native-values.md`.

### Light web ledger (V234 — Phase 1D)

V234 adds four sequences and five tables (additive; mirrored in `schema.sql`), all owner-entered and never written
by a reader: `manual_asset_flows` + `manual_asset_flow_audit` (§7.8), and `ledger_source_authority`,
`web_ledger_entries`, `web_ledger_audit` (§7.7). `tests/database/test_v86_manual_asset_pnl_migration.py` fails when
sync code writes or clears one of them. Pipeline and service code that can meet a database from before V234 asks
`information_schema.tables` first. DuckDB 1.4.3 has no partial indexes, so "one opening per asset" is a unique index
on `CASE WHEN direction = 'opening' THEN asset_id END` (NULLs do not collide).

### Rules, deadlines, earmarks, theses & watchers (V235 — Phase 2A, `P14`)

V235 adds four sequences and five owner-entered bounded tables (additive; zero seeded rows; mirrored verbatim in
`schema.sql`): `obligations`, `cash_earmarks`, `asset_theses`, `deviation_exemptions`, and `valuation_reviews`, plus
the unique expression index `idx_valuation_reviews_one_open` (`CASE WHEN status = 'open' THEN asset_id END`) so each
asset has at most one open high-valuation review. All five tables are owner data guarded by
`tests/database/test_v86_manual_asset_pnl_migration.py` (no sync/reader module may write them). Pre-existing callers
(`alert_generator.py`, `advisor_strategy.py`) guard V235 reads with `information_schema.tables`; new `/watchers/*`
routes return Rule 12 5xx envelopes on DB failure. Contract: `docs/api-specs/rules-and-watchers.md`.

### Loud-failure doctrine

`_run_migration(label, stmt)` catches only DuckDB "already exists"/"duplicate column" (idempotency-safe). Any other failure is `logger.warning(..., exc_info=True)` and appended to `connector._migration_failures`. `_assert_bootstrap_complete()` raises on any collected failure. All pre-existing silent `except: pass` blocks in `run_migrations()` were upgraded to `logger.warning`.

### Deferred (not in V5.11.0)

- Single version-ledger migration runner + iterating `migrations/` directory (orphaned 001–007 files not yet wired).
- Replacing naive `split(';')` in `initialize_schema()` with a proper DuckDB multi-statement executor.
- Dropping orphaned tables (`committee_decisions`, `market_events`, etc.) — pending usage audit.
- `POST /goals` read-only write-path bug (see `docs/known-issues.md`).

---

## Section 14: Configuration

### `config/settings.yaml`

```yaml
finance_dir: "./data/import"  # owner path shown here is illustrative only

source_registry:
  schwab:
    enabled: true
    data_dir: null
    file_patterns:
      positions: "Individual-Positions-*.csv"
      transactions: "Individual_*_Transactions_*.csv"
  cn_fund:
    enabled: true
    data_dir: null
    file_patterns:
      workbook: "funding_transactions.xlsx"
  gold:
    enabled: true
    data_dir: null
    file_patterns:
      workbook: "Gold_transactions.xlsx"
  insurance:
    enabled: true
    data_dir: null
    file_patterns:
      workbook: "Insurance_Portfolio.xlsx"
  rsu:
    enabled: true
    data_dir: null
    file_patterns:
      workbook: "RSU_transactions.xlsx"
  financial_summary:
    enabled: true
    data_dir: null
    file_patterns:
      workbook: "Financial Summary_new.xlsx"

validation:
  cost_basis:
    threshold_pct: 1.0
  allocations:
    drift_threshold_pct: 5.0
  divergence:
    threshold_pct: 10.0
```

### `config/source_authority.yaml`

Priority-ordered rules for which source is authoritative per asset ID pattern.
See Section 10.1 for full table. Lower `priority` number = higher authority.

## Section 15: Appendix — Known Edge Cases

> These edge cases have caused production bugs. Every agent should read this section before
> touching pipeline code.

### A. Schwab CSV Security Types

Schwab uses verbose security type strings: `"ETFs & Closed End Funds"` (not `"ETF"`).
Always use substring matching for type detection.

### B. RSU Cost Basis Divergence from PIS

Huinsight RSU cost basis = vest price (taxable income). PIS RSU cost basis = 0 (total wealth model).
The divergence is **intentional**. Do not attempt to reconcile them.

### C. Insurance `cash_value` Column

Insurance policies have two values: face value (death benefit) and surrender value (cash value).
Huinsight uses `cash_value` (surrender value) as `market_value` because it represents the actual
economic value the holder can realize.

### D. Financial Summary Historical Snapshots

The Financial Summary Excel has balance sheet rows going back to 2019. These are all inserted
into DuckDB and shadowed (except the latest per asset). This enables historical trend analysis
via the API. **Do not delete old Financial Summary rows** — they are needed for trend data.

### E. PIS `Cost_Price_Unit` Column Trap

The PIS Excel exports `Cost_Price_Unit` as the **total cost of all historical purchases**,
not the FIFO remaining cost basis. Using this column directly will overstate cost basis.
Huinsight computes FIFO cost from transaction history instead.

### F. Complex Fund Transaction History

`CN_FUND_000001` has a complex transaction history (partial redemptions, reinvestments) that
triggers FIFO edge case warnings. These warnings are suppressed in production — the computed
cost basis is within acceptable tolerance.

### G. RSU Price Update Source Priority

RSU market prices: yfinance (primary, live quote) → Financial Summary Excel (fallback, balance sheet price) → vest price (last resort).
AIA JSON was replaced by yfinance in V5.2.1 (see CHANGELOG). Do not remove the Financial Summary fallback — it activates when yfinance is unavailable (network errors, weekends).

### H. QDII Fund T+2 Settlement Lag

QDII funds (e.g., `CN_FUND_000002`) settle T+2. After a sync, the QDII holding snapshot date
may be 2 days behind other CN funds. This is expected — **never use global `MAX(snapshot_date)`**.
Always group by asset or source.

### I. Multi-Account Gold Aggregation

Gold is held in multiple accounts (bank A, bank B, etc.). The reader produces one row per
account. `_aggregate_gold_holdings()` sums them to `ALTS_Paper_Gold` with account breakdown
logged in `sync_audit_logs`. The breakdown is preserved for reconciliation but not exposed
in the holdings table.

---

### J. TWR/Risk Metrics Historical Data Source

Investment TWR uses the six investment-value columns in `balance_sheet_monthly`
and the explicit boundary-flow table described in §7.2. It is a fixed scope and
does not change with the household/rebalanceability UI filter. It remains an
estimate until exact observation and settlement dates are available. Risk
metrics (`Sharpe`, `Sortino`, `max_drawdown`, `volatility`) use the same qualified
monthly flow-adjusted account returns (`services/investment_risk.py`). Volatility
is sample standard deviation times sqrt(12); drawdown observes month ends only.
Forecast defaults share this full account window via `projection_defaults.forecast_basis`:
annualized TWR and annualized volatility require at least 36 monthly returns,
otherwise both fall back to the labelled configured long-run assumption.

### K. Native-Currency P&L Invariant (V5.2.0+)

**The invariant** (must be preserved — breaking it causes FX-polluted P&L or oscillation):

| Field | Schwab/RSU | CN/Gold/Insurance | Cash CNY |
|-------|-----------|-------------------|----------|
| `market_price_unit` | Native USD | Native CNY | Native CNY |
| `cost_price_unit` | Native USD | Native CNY | 0 (or native CNY) |
| `market_value` | CNY (via live FX) | CNY | CNY |

**Never write `market_price_unit = price × 7.0`** for Schwab/RSU. This breaks condition C in `_update_from_dsa` and causes portfolio oscillation whenever FX data is unavailable.

**Never compute `(market_value − cost_price_unit × qty)`** for USD assets in SQL — it mixes CNY and USD. Use the API route helpers which apply currency-aware P&L:
- `calculate_unrealized_pl_values()` in `src/api/routes/performance.py`
- Returns `(cny, native)` tuple: USD unrealized = `(market_price_unit − cost_price_unit) × qty`

### L. FX Oscillation Pattern

**Symptom**: Portfolio toggles between two values ±1–3% on consecutive syncs (e.g., ~¥N ↔ ~¥N). Net worth change shows 0% one sync, ±0.4% next.

**Root cause**: `_update_from_dsa` condition C fires because stored `market_price_unit` doesn't match `md.close`. If stored in CNY (≈703) but DSA returns native USD (≈100), condition C is always TRUE. `market_value` recalculates using whichever FX rate was available — alternating between live (~6.83) and default (7.0) on weekends.

**Diagnostic check**:
```sql
-- Ratio should be 0.9–1.3 for Schwab/RSU (native USD price vs native USD cost)
-- If ratio is 5–10, market_price_unit was stored as USD×7.0 (pre-V5.2.0 bug)
SELECT asset_id, market_price_unit, cost_price_unit,
       ROUND(market_price_unit / NULLIF(cost_price_unit, 0), 2) AS ratio
FROM holdings
WHERE source_system = 'Schwab_CSV' AND is_shadow = FALSE
ORDER BY ratio DESC;
```

**Fix**: `schwab_transformer.py` must store `market_price_unit = float(row['price'])` (native USD). Run `_backfill_fifo_cost_basis` to clear stale CNY cost entries.

### M. Trade Log FK Reset (V5.2.0+)

`_replace_transactions()` in the orchestrator deletes and reinserts transaction rows, assigning new auto-increment IDs. Before V5.2.0, `trade_logs.linked_transaction_id` still referenced the deleted IDs, causing FK constraint violations on the next sync for Schwab_CSV, CN_Fund_Excel, Gold_Excel, RSU_Excel.

**Fix**: `_reset_trade_log_links()` is called before each delete path in `_replace_transactions()`. It:
1. Snapshots every `trade_logs` row linked to a transaction about to be deleted, capturing `(trade_id, prev_verification_status, has_verdict, source_system, tx_signature)` (exact normalized transaction fields: asset, date, lowercase type, quantity, price, gross/net amounts, currency, account, memo).
2. NULLs `linked_transaction_id` and sets `verification_status = 'pending'` for all affected rows so any row that cannot be restored by exact signature remains eligible for the post-sync fuzzy linker.
3. Immediately after the replacement transactions are inserted, restores `linked_transaction_id` (to the newly inserted transaction ID) and `verification_status` (`'verified'` if `has_verdict` else `prev_verification_status`) for every snapshot whose normalized `(source_system, tx_signature)` matches **exactly one** newly inserted unclaimed row. This preserves manual matches (P7, including links outside the auto-linker's ±3-day window) and existing verified/pending_window links across re-syncs for Gold, Schwab, IBKR, and RSU.
4. Any unrestored row (e.g., source memo edited, two trades sharing one fill, or a genuinely removed fill) enters `link_trade_logs_to_transactions` as `'pending'` so fuzzy matching can re-link it; the linker's final normalization step then promotes any judged leftover (`verdict IS NOT NULL`) back to `'verified'`.

**Reader trade lifecycle (2026-11-08):** the linker gives reader/backfill trade logs
(`suggestion_source` NULL or `'imported'`) a status by date. Before
`trade_linker.IMPORTED_REVIEW_START` (2026-05-01) they go to `verified` with no verdict
and stay out of Review: they are the KPI baseline. From that date they go to
`pending_window` like owner-recorded trades, so P9 (a0b) back-fills their prices and
`score_all_trades` gives them the `auto:` price verdict at +30 days. The rule applies
on insert, on relink after a full-replace reset, and through a self-heal in
`backfill_trade_logs_from_transactions` that reopens rows an older linker parked at
`verified`. P9 (a0b) processes trades oldest first, so one fetch per code covers every
trade of that fund.

---

*Document Version: V6.1 — 2026-06-10 (Data Layer Transformation, Workstream A)*
*Created: 2026-01-27 (original) | Updated: 2026-05-22 (V5.7.0: AIA catch-all rule removed from authority table, AIA fully deprecated)*
*Source references: `src/sync/orchestrator.py:1354-1999`, `src/validation/data_integrity_gate.py:93-113`, `src/financial_analysis/snapshot_provider.py`, `src/market_data/service.py`, `src/sources/schwab_transformer.py`*

### Application DuckDB connection mode

Request reads open READ-ONLY connections via `connect_readonly_with_retry` (DatabaseConnector)
or `connect_read_connection` (raw DuckDB), both retrying transient "different configuration" /
lock conflicts for ~2 s. Writers alone open read-write (`get_writable_db`, the GCS flush
CHECKPOINT, explicit write paths). DuckDB forbids mixing modes for one file in one process, so a
read that opens read-write is a bug: it caused the 2026-06-24 auth lockout and the intermittent
"Set your name" profile fallback (fixed 2026-10-19 by moving `get_profile` to the read helper).
