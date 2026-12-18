# Spec: Native Values on Holdings

> Feature: every holdings row keeps its native amount, the rate applied and that rate's date; one rate per sync; superseded snapshots are no longer restated (Program DCY WS-2, critical path)
> Status: Ready
> Last Updated: 2026-11-17

Program: `docs/archive/2026-11-17-dual-currency-program.md` §2.1 (principles 1, 3, 4, 7), §2.2, WS-2.
Decision record: ADR-030. Depends on WS-1 (`docs/api-specs/fx-rate.md`: `fx.py`, `RunRates`).
This is a pipeline change: AGENTS.md Rules 2, 3, 4, 13 and 18 apply. No endpoint changes in WS-2.

Terms:
- **Native amount** (`market_value_native`): the row's value in its own currency (`holdings.currency`).
- **Foreign row**: a row with `currency` in `USD`, `HKD`. **CNY row**: `currency = 'CNY'`.
- **Current row**: the row with the greatest `snapshot_date` for its (`asset_id`, `source_system`),
  whatever its `is_shadow`. Every other row of that pair is a **superseded** row.
- **Run rates**: the `RunRates` that `fx.resolve_run_rates()` returns once per sync (`fx-rate.md` §A4).
- **Legacy sources**: `LEGACY_HOLDING_SOURCES` = PIS, PIS_SQLite, PIS_Excel, PIS_Historical
  (`src/sync/phases/_common.py:60`).

---

## Section A: Contract

### A1. Schema — migration V212 (additive)

`src/database/migrations/212_holdings_native_values.sql`, a V212 block in `run_migrations`
(`src/database/connector.py:219`; V211 is the latest, `connector.py:2023-2031`), mirrored in the
`holdings` table of `src/database/schema.sql`:

```sql
ALTER TABLE holdings ADD COLUMN IF NOT EXISTS market_value_native DECIMAL(20,2);
ALTER TABLE holdings ADD COLUMN IF NOT EXISTS fx_rate DECIMAL(20,10);
ALTER TABLE holdings ADD COLUMN IF NOT EXISTS fx_date DATE;
```

| Column | Meaning | `NULL` means |
|---|---|---|
| `market_value_native` | Value in `currency`, 2 dp. A tombstone or zero-quantity row stores 0. | Native value unknown (a backfilled row whose stored figures do not support one, A2) |
| `fx_rate` | CNY per 1 unit of `currency` that produced `market_value`. `1` on every CNY row. | Rate unknown (tombstones, rows whose `market_value` is not CNY, A2) |
| `fx_date` | Date of the `fx_daily` row used. Always `NULL` on CNY rows. | On a foreign row: the rate's provenance is unknown (backfilled row, or a configured fallback rate was used) |

**Invariant (all rows with both values set):** `|market_value − market_value_native × fx_rate| ≤ 0.05`.
`market_value` stays CNY on every row (Rule 2 unchanged). No column is dropped or renamed.

### A2. Backfill — migration V213 (data, no `market_value` rewrite)

`src/database/migrations/213_holdings_native_backfill.sql`. Only rows with `market_value_native IS NULL`
are touched, so it is idempotent. Ratios use `CAST(… AS DOUBLE)`, never exact-DECIMAL equality
(memory "Migration DECIMAL no-op"). With `q = quantity`, `p = market_price_unit`, `mv = market_value`,
`k = mv / (q × p)`:

| Case (first match wins) | `market_value_native` | `fx_rate` | Mirror count, 2026-11-17 |
|---|---|---|---|
| CNY row | `mv` | `1` | 1,650 |
| Foreign row with `q = 0` or `mv = 0` (tombstone, zero position) | `0` | `NULL` | 8 |
| Foreign row, `q > 0`, `p > 0`, `k` in the plausible band (USD `[5.5, 8.5]`, HKD `[0.7, 1.1]`) | `ROUND(q × p, 2)` | `ROUND(mv / native, 10)` | 496 |
| Foreign row, `q > 0`, `p > 0`, `ABS(k − 1) < 0.001` (`mv` holds the native amount, a Rule 2 breach) | `ROUND(q × p, 2)` | `NULL` | 78 (72 Schwab_CSV, 6 PIS_Historical; all `is_shadow = TRUE`, snapshots 2025-11-29 → 2026-03-13) |
| Any other foreign row (no price, or `k` outside both) | `NULL` | `NULL` | 68 (54 PIS, 14 Schwab_CSV, all shadowed) |

`fx_date` stays `NULL` on every backfilled row: the rate that produced an old `market_value` is known
only as a ratio, not as a dated row. Bands cover the 2019–2026 range of both pairs with margin; the
worker re-counts on a fresh mirror and records the counts in the report (counts only).

**Post-condition**, checked in Python in the V213 block before `_record_migration`: zero CNY rows with
`market_value_native IS NULL`, and zero rows where the invariant fails. If either fails, log the counts
and do **not** record V213, so the next start retries (the DECIMAL no-op lesson: a version must not be
burned by a migration that did nothing).

The 78 rows whose `market_value` is not CNY are not repaired here (they are shadowed history; WS-2 does
not rewrite `market_value`). The A6 check lists them; see the lead's open points.

### A3. Writers: one conversion point, one rate per sync

**Run rates.** The sync resolves `RunRates` once, at the start of P2 (in `_dispatch_phase2_readers`,
`src/sync/orchestrator.py:828`, before the first reader), and keeps them on a new optional field
`SyncResult.run_rates` (`src/sync/phases/_common.py:253`). Every writer below in that sync uses that
object; nothing in the sync calls `fetch_fx_rates()` or `get_default_usd_cny_rate()` any more. Outside a
sync (API refresh, scheduler, import adapter) the writer resolves its own `RunRates` once per call.

**Conversion rule** (`convert_row(native, currency, rates)`, new, in `src/services/money/fx.py`):
- CNY: `market_value = native`, `fx_rate = 1`, `fx_date = NULL`.
- Foreign with a run rate: `market_value = ROUND(native × rate, 2)`, `fx_rate = rate`,
  `fx_date = RunRate.date` (`NULL` when `basis = 'config_fallback'`).
- Never multiply by a rate anywhere else in the pipeline.

| # | Writer (file:line) | Today | Change |
|---|---|---|---|
| 1 | Schwab hook `schwab_holdings_from_csv` (`src/sources/hooks/schwab.py:191`; rate `:278-280`; `× _usd_cny` `:304`; `CASH_USD` `:312-321`) | Converts to CNY with the live chain | Emits `market_value_native` (USD) and `market_value = NULL`; no rate fetch |
| 2 | IBKR hook `ibkr_holdings_from_flex` (`src/sources/hooks/ibkr.py:26`; rate `:44-53`; `PositionValueInBase × fx` `:84`; cash `:117-128`) | Same | Same as 1 |
| 3 | RSU hook `derive_rsu_holdings` (`src/sources/hooks/rsu.py:16`; rate `:67-69`; `:85`) | Same | Same as 1 |
| 4 | `_normalize_holdings_df` (`src/sync/phases/_ingest.py:25-126`) | Builds `HOLDINGS_INSERT_COLUMNS` (`_common.py:24-38`) | Adds the three columns to `HOLDINGS_INSERT_COLUMNS`; carries `market_value_native`; for a CNY row given only `market_value`, sets native = `market_value` |
| 5 | `_upsert_holdings` (`src/sync/phases/_ingest.py:370-426`, INSERT `:394`, `market_value = EXCLUDED.market_value` `:413`) | Stores what it is given | New keyword `rates: RunRates | None`; applies the conversion rule to every row; the `ON CONFLICT` update also sets the three columns. A foreign row that arrives with `market_value` but no native (an old caller) keeps its `market_value`, gets native/rate/date `NULL`, and logs a WARNING |
| 6 | Reader runners in `orchestrator.py` (upserts at `:322, :401, :468, :526, :580, :633, :717, :802`) and `src/import_adapters/sync.py:76-77` | — | Pass `rates=result.run_rates` (the import adapter passes nothing and resolves its own) |
| 7 | `_update_from_dsa` (`src/sync/dsa_sync.py:237`, UPDATE `:263-297`, count `:299-312`; rates `:227-228, 258-259`) | Rewrites every active row with `md.date >= snapshot_date`, older snapshots included, at the refresh-day rate | New signature `(connector, rates: RunRates)`. Predicate adds: current row only (`snapshot_date = MAX(snapshot_date)` over all rows of that `asset_id` and `source_system`), `source_system NOT IN` legacy sources; keeps `is_shadow = FALSE` and `md.date >= snapshot_date`; the "needs update" test gains `OR fx_rate IS DISTINCT FROM <run rate>` for foreign rows. Sets `market_price_unit`, `market_value_native = ROUND(quantity × close, 2)`, and the converted `market_value`, `fx_rate`, `fx_date` |
| 8 | `MarketDataService.refresh_portfolio_prices` (`src/market_data/service.py:108-113`, call `:245-247`, return `:253`) | `fx_rates = fetch_fx_rates()` | Takes `rates: RunRates | None`; after `_update_from_dsa` calls the new `revalue_current_foreign_rows(connector, rates)` (row 9); returns `holdings_revalued` and `fx_used` instead of `fx_rates`. P3 passes `result.run_rates` (`orchestrator.py:980-1011`) |
| 9 | `revalue_current_foreign_rows` (new, `src/sync/fx_revalue.py`) | — | For current foreign rows of non-legacy sources, **shadowed or not**, with `market_value_native IS NOT NULL` and `fx_rate IS DISTINCT FROM` the run rate: set converted `market_value`, `fx_rate`, `fx_date`. Covers `CASH_USD` rows (no market price) and shadowed broker rows, so `consolidated_equals_sum` (`src/validation/data_integrity_gate.py:740-842`, blocking) keeps holding |
| 10 | RSU price update `_update_rsu_prices_from_external_sources` (`src/sync/phases/_post_reader.py:313`; rate `:362-363`; UPDATE `:389-399`, newest snapshot only) | `fetch_fx_rates().get("USD", 7.0)` | Uses `result.run_rates`; sets native = `quantity × price` and the converted columns |
| 11 | Insurance `_set_insurance_cost_from_premiums` (`src/sync/phases/_post_reader.py:175`, UPDATE `:217-224`) | Sets `market_value` (CNY) | Also sets `market_value_native = market_value`, `fx_rate = 1` |
| 12 | Tombstones (`src/sync/phases/_shadow.py:228` empty-source, `:556` co-authority) | Zero rows | `market_value_native = 0`; `fx_rate` = 1 for CNY, `NULL` for foreign |
| 13 | Consolidated insert (`_consolidate_coauthority_holdings`, `src/sync/phases/_shadow.py:574`, logic `:640-700`, INSERT `:766`) | `cons_mv` = Σ broker `market_value` | `market_value_native` = Σ broker native (`NULL` if any is `NULL`); `fx_rate = ROUND(cons_mv / native, 10)`; `fx_date` = the brokers' common `fx_date`, else `NULL`. `market_value` unchanged (still the sum) |

`UPDATE holdings` statements that change only `asset_id`, `is_shadow`, `authority_source` or cost
(`connector.py:1763, 2096, 2181, 2273`; `orchestrator.py:1088, 1252`; `holdings_aggregator.py:87`;
`_post_reader.py:43, 68, 116, 299`; `_shadow.py:121, 295, 397, 520, 629, 785, 840`;
`_pre_reader.py:27, 31, 88`; `api/routes/taxonomy.py:493`) need no change. The worker re-greps
`INSERT INTO holdings|UPDATE holdings` and confirms each one against this list in the report.

**Principle 4, as built.** A superseded row is never repriced or revalued again. Only current rows are
(rows 7 and 9). Today the mirror has 195 active superseded rows (Schwab_CSV 85, CN_Fund_Excel 86,
Broker_IBKR 24) that the refresh still rewrites; after WS-2 they keep their own snapshot-day values.

**Exception (B42/B43, 2026-12-12).** A superseded row that still carries a price dated after its next
snapshot (the pre-WS-2 damage, or a current row repriced to a later close before an earlier-dated reader
snapshot superseded it) is given its own day's close once: V225 repaired the history, and P2 step
2.4.10a (`src/sync/phases/superseded_reprice.py`) does the same on every sync. It only restores the
row's own-day value (`price_source` `b42_restated_close` / `superseded_restated_close`).

**Order inside a sync** (unchanged phases): P2 resolves run rates and writes reader rows (rows 1–6) →
P3 price refresh then revalue (rows 7–9) → P3.b rate update (WS-1) → P4 RSU price, insurance,
tombstones, Consolidated (rows 10–13). Because P3.b runs after the revalue, a run never mixes two rates.

### A4. Exposure configuration (config, not schema)

`config/fx_exposure.yaml` (tracked in the private repo; owner workbook column names), with a persona
twin `config/fx_exposure.example.yaml` added to `tools/release/export_manifest.txt`; the real file is
**not** listed there, so the public tree loads the twin through `_resolve_config_file`
(`src/config.py:12`). Loader `src/services/money/exposure.py` (new) returns typed account groups;
WS-3 consumes it. Synthetic example (persona column names):

```yaml
version: 1
accounts:
  us_brokers:          # exact method (fx-effect.md A3)
    currency: USD
    holdings_sources: [Schwab_CSV, Broker_IBKR, Consolidated]
    flow_sources: [Schwab, IBKR]
    month_end_native_columns: [Brokerage_A_USD, Brokerage_B_USD]
    cash_asset_id: CASH_USD
  rsu:
    currency: USD
    holdings_sources: [RSU_Excel]
    flow_sources: [RSU]
    month_end_native_columns: [Employer_Stock_USD]
  usd_deposits:        # estimate method (monthly balances)
    currency: USD
    assets:
      - {asset_id: CASH_Deposit_BankA_USD, cny_column: USD_Deposit_BankA, native_column: USD_Deposit_BankA_USD}
  usd_bonds:
    currency: USD
    assets:
      - {asset_id: Bond_BankA_USD, cny_column: USD_Bond_BankA, native_column: USD_Bond_BankA_USD}
  hkd_deposit:
    currency: HKD
    assets:
      - {asset_id: CASH_Deposit_BankB_HKD, cny_column: HKD_Deposit_BankB, native_column: HKD_Deposit_BankB_HKD}
not_included:          # CNY funds holding foreign assets (QDII): shown, never split
  sub_classes: [US Equity, HK ETF]
  holdings_sources: [CN_Fund_Excel]
workbook_rate_columns: {USD: USD Rate, HKD: HKD Rate}
workbook_rate_tolerance_pct: 0.5
```

The owner file lists the seven workbook assets found on 2026-11-17 (four USD deposits, two USD bonds,
one HKD deposit; payload columns verified in `balance_sheet_monthly`). **Validation at load**, each
failure a WARNING plus an entry in `exposure.problems` (WS-3 shows it, never guesses): every `asset_id`
exists in `reader_mappings` (`financial_summary`/`fs_column`) for its `cny_column`; every column exists
in at least one `balance_sheet_monthly.payload`; no asset appears in two groups. A missing file or
section → that group is absent and WS-3 reports it as `not_configured`.

### A5. What the sync records

- `metrics.fx_used` in the sync's `sync_metrics_log` row (`headline_metrics`,
  `src/services/sync_metrics_log.py:68-110`, already stores `metrics.usd_cny` at today's P&L rate):
  `{"USDCNY": {"rate": 6.6704, "date": "2026-11-17", "source": "live:yfinance", "basis": "today"},
  "HKDCNY": {...}}`. `record_sync_metrics` (`:113`) gains an optional `run_rates` argument; the
  orchestrator passes `result.run_rates` (`orchestrator.py:1993-1997`). There is no `sync_runs` table;
  this row is the sync's record (plan §2.2 names `sync_runs`).
- One `result.info_messages` line: `FX for this sync: USD/CNY 6.6704 (2026-11-17, live)`. When
  `basis` is `stale` or `config_fallback`: a `result.warnings` line saying so (the sync still succeeds).

### A6. Integrity check `holdings_native_value_consistency` (new, advisory)

In `src/validation/fx_checks.py` (created by WS-1), registered in `INTEGRITY_CHECKS`
(`data_integrity_gate.py:1565-1582`), not blocking. Count 17 → 18 (update the files `verify.sh`
counts, `scripts/verify.sh:487`). Fails when any of:
1. a row with native and rate set breaks the A1 invariant;
2. a **current, active** foreign row of a non-legacy source has `market_value_native IS NULL` or `fx_rate IS NULL`;
3. a CNY row has `fx_rate <> 1`.

`details` lists counts per source and up to five `(asset_id, source_system, snapshot_date)` per
condition, plus, as information only, the count of rows whose `market_value` is not CNY (A2).

### A7. Net-worth before/after (D4)

`scripts/dcy_networth_report.py` (new, read-only, `duckdb.connect(path, read_only=True)`), output to
`output/dcy/` (gitignored, owner data; the lead reads it, it is never committed). It simulates the first
post-deploy sync on the local mirror: for current, active, non-legacy foreign rows, `market_value` now
vs `native × r` where `r` = today's `fx_daily` row; per source: rows, CNY difference, % of net worth.
"Explained" = Σ `native × (r − fx_rate)`; "unexplained" = difference − explained (expected: rounding
only). Also reports superseded rows that will stop being restated (counts per source).
**Stop rule:** total unexplained over 1% of net worth → stop and report; do not deploy. After the
deploy the lead compares the first cloud sync's `sync_audit_reports.net_worth_change_pct` with the
prediction plus that sync's price moves.

---

## Section B: Tests (acceptance)

All on temp DBs (`tests/_db_isolation.py`); synthetic data; no network.

1. V212 then V213 on a fixture with each A2 case: expected native/rate/date per row; running both again
   changes nothing; `market_value` byte-identical before and after.
2. V213 post-condition: a fixture where a CNY row cannot be filled leaves V213 unrecorded.
3. `_upsert_holdings` with a USD native 5,000.00 and a run rate 6.6000 dated 2026-11-17 stores
   `market_value` 33,000.00, `fx_rate` 6.6, `fx_date` 2026-11-17; a CNY row stores rate 1, date `NULL`.
4. Config-fallback run rate → `fx_date NULL`, sync warning present.
5. `_update_from_dsa`: two snapshots of one asset, newer close available → only the current row
   changes; a PIS row with the same code is untouched; a shadowed current row is skipped (row 7) but
   revalued by row 9 when the rate changed.
6. Revalue: `CASH_USD` current row with native 1,000.00 at rate 6.70 and run rate 6.60 → `market_value`
   6,600.00; the superseded `CASH_USD` row keeps 6,700.00.
7. Consolidated after revalue: `consolidated_equals_sum` passes; Consolidated native = Σ broker native.
8. One sync, two foreign readers: every row written carries the same `fx_rate` and `fx_date`.
9. Hooks: Schwab/IBKR/RSU outputs contain native amounts and make no FX call (patch the fetchers to raise).
10. A6 check: each failing condition detected; a clean fixture passes; empty DB passes.
11. Exposure loader: example file loads; a missing mapping or column becomes a `problems` entry.
12. `tests/e2e/test_financial_integrity.py` passes unchanged.

## Validation Checklist (AGENTS.md Rules 13 and 18)

- [ ] `--check-integrity` baseline recorded before any change; after: 18 checks, no new failure
- [ ] V212/V213 run on a **temp copy** of the mirror; A2 counts and the A7 report go to the lead
- [ ] A7 unexplained ≤ 1% of net worth (else stop)
- [ ] `docs/architecture/data-pipeline-v6.md` §7.1, §7.2, §7.5, §9.0, §9.4, §13 updated; P3 manifest text
      and `scripts/generate_pipeline_diagram.py --check`
- [ ] Commit body states "pipeline change: WS-2 native values" (Rule 17 note for the hooks)
- [ ] `./dev.sh verify --full` green
