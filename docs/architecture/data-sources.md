# Data Sources — V4.3.1 Reference

> **Version**: V4.3.1 — 2026-03-20
> **Previous doc**: `docs/archive/data-sources-original-2026-01-25.md` (V1 — PIS/AIA/DSA only)

---

## Overview

The Huinsight aggregates holdings from **6 reader sources** plus one market data
provider. PIS (Personal Investment System) is deprecated as an active source and retained as a
historical baseline only.

AI Advisor Brief / Review is a downstream consumer of these sources. It must reuse shared
portfolio semantics derived from the same authoritative holdings / balance-sheet / market tables,
rather than introducing a separate prompt-only interpretation of allocations or performance.

| # | Source | Type | Asset Coverage | Canonical ID Prefix |
|---|--------|------|----------------|-------------------- |
| 1 | Schwab CSV | Real-time reader | US stocks, ETFs, USD cash | `US_STK_*`, `CASH_USD` |
| 2 | CN Fund Excel | Real-time reader | Chinese mutual funds | `CN_FUND_*` |
| 3 | Gold Excel | Real-time reader | Paper gold (all accounts) | `ALTS_Paper_Gold` |
| 4 | Insurance Excel | Real-time reader | Insurance policies | `INS_*` |
| 5 | RSU Excel | Derived reader | Amazon RSUs | `RSU_AMZN` |
| 6 | Financial Summary Excel | Historical reader | Deposits, property, pension, cash | `Property_*`, `Pension_*`, `CASH_Deposit_*`, `Wealth_CMB`, `CASH_CNY` |
| 7 | DSA | Market data | OHLCV for all tradeable assets | N/A (enriches existing holdings) |
| 8 | PIS | Deprecated (historical) | All asset types (legacy baseline) | Varies |

### AI Advisor Integration Notes

AI Advisor consumes the following data products:

- **Current allocation / target / drift**: shared Compass semantics via `src/services/compass_allocation.py`
- **Portfolio performance / risk summary**: shared Performance semantics via `src/services/portfolio_semantics.py`
- **Detailed holdings**: shared WealthOS active-holdings semantics via `src/services/portfolio_semantics.py`
- **Transactions / review flows**: `trade_logs` plus AI review Q&A context
- **LLM execution**: `src/services/llm_client.py` with prompt templates in `src/services/ai_advisor/prompts.py`

This keeps AI Advisor aligned with the same reader-first data contracts already used by Compass,
Performance, and WealthOS.

---

## Source 1: Schwab CSV

**Files**: `src/sources/schwab_reader.py`, `src/sources/schwab_transformer.py`, `src/sources/schwab_sync.py`

### Artifacts

| Artifact | Pattern | Notes |
|----------|---------|-------|
| Holdings | `Individual-Positions-*.csv` | Latest file only; no archive processing |
| Transactions | `Individual_*_Transactions_*.csv` | All available transaction history |

### Key Behaviors

- **Currency conversion**: All values multiplied by `USD_TO_CNY` (7.0) at transformer level
- **Per-unit cost**: Schwab exports total cost basis; transformer divides by quantity
- **Cash extraction**: Cash balance row in positions CSV → `CASH_USD` holding
- **ETF remap**: `US_ETF_*` canonical IDs → `US_STK_*` at insertion (DuckDB stores only `US_STK_*`)
- **Reads latest file only**: Unlike some readers that can process archives, Schwab reader selects the newest CSV by filename date

### Authority

`config/source_authority.yaml`:
- `US_STK_*`, `US_ETF_*`, `CASH_USD` → `Schwab_CSV` (priority 8)

---

## Source 2: CN Fund Excel

**Files**: `src/sources/cn_fund_reader.py`, `src/sources/cn_fund_transformer.py`, `src/sources/cn_fund_sync.py`

### Artifacts

| Artifact | Pattern | Notes |
|----------|---------|-------|
| Main file | `funding_transactions.xlsx` | Contains both processed and raw transaction tabs |
| TWR sidecar tabs | `TWR外部现金流`, `TWR估算口径` | Explicit estimated investment-boundary flows and coverage; optional in demo workbooks |

### Key Behaviors

- **Processed tab**: Reader reads the "processed" worksheet for clean, normalized data
- **Raw processor**: For unprocessed worksheets, a raw processor normalizes column names
- **Currency**: Already CNY — no conversion needed
- **FIFO cost**: Derived post-insertion via `_backfill_fifo_cost_basis()` from transaction history

### Authority

`config/source_authority.yaml`:
- `CN_FUND_*` → `CN_Fund_Excel` (priority 8)

---

## Source 3: Gold Excel

**Files**: `src/sources/gold_reader.py`, `src/sources/gold_transformer.py`, `src/sources/gold_sync.py`

### Artifacts

| Artifact | Pattern | Notes |
|----------|---------|-------|
| Main file | `Gold_transactions.xlsx` | Contains per-account gold positions and transactions |

### Key Behaviors

- **Per-account holdings**: Reader returns one row per gold account (bank A, bank B, etc.)
- **Aggregation**: `_aggregate_gold_holdings()` in orchestrator sums per-account rows → single `ALTS_Paper_Gold` row
- **Account breakdown**: Logged to `sync_audit_logs` with `conflict_type="gold_rollup"` for reconciliation
- **Currency**: Already CNY

### Authority

`config/source_authority.yaml`:
- `ALTS_Paper_Gold`, `GOLD_*` → `Gold_Excel` (priority 8)

---

## Source 4: Insurance Excel

**Files**: `src/sources/insurance_reader.py`, `src/sources/insurance_transformer.py`, `src/sources/insurance_sync.py`

### Artifacts

| Artifact | Pattern | Notes |
|----------|---------|-------|
| Main file | `Insurance_Portfolio.xlsx` | Contains current holdings and premium payment history |

### Key Behaviors

- **Holdings sheet**: `保险汇总` (Insurance Summary) — current cash value per policy
- **Market value**: Uses `cash_value` column (surrender value), not face value
- **Premium payments**: Read from `保费记录` sheet (wide-to-long melt via pandas)
- **Cost basis**: Set post-insertion by `_set_insurance_cost_from_premiums()`:
  - `cost_price_unit` = cumulative sum of all premium payments
  - `quantity` = 1
- **P&L**: Represents actual return on insurance investment (cash value vs premiums paid)

### Authority

`config/source_authority.yaml`:
- `INS_*` → `Insurance_Excel` (priority 8)

---

## Source 5: RSU Excel

**Files**: `src/sources/rsu_reader.py`, `src/sources/rsu_transformer.py`, `src/sources/rsu_sync.py`

### Artifacts

| Artifact | Pattern | Notes |
|----------|---------|-------|
| Main file | `RSU_transactions.xlsx` | Vest events and sell transactions |

### Key Behaviors

- **Holdings are derived**: RSU reader does NOT read current holdings directly. It reads vest
  and sell transactions, then computes `net_qty = sum(vested) - sum(sold)` per ticker
- **Market value**: `net_qty × vest_price × USD_TO_CNY` at time of computation
- **Cost basis = vest price**: The vest price is the taxable income reported to IRS, used as
  cost basis. This intentionally diverges from PIS (which uses 0)
- **Price update**: Post-insertion, `_update_rsu_prices_from_external_sources()` in
  `src/sync/orchestrator.py` updates `market_price_unit` using:
  (1) yfinance via `src/market_data/fetchers/yfinance_fetcher.py` (primary),
  (2) Financial Summary Excel fallback.
  Changed from AIA JSON to yfinance at V5.2.1 — see Change Log at end of file.

### Authority

`config/source_authority.yaml`:
- `RSU_*` → `RSU_Excel` (priority 5)

---

## Source 6: Financial Summary Excel

**Files**: `src/sources/financial_summary_reader.py`, `src/sources/financial_summary_transformer.py`, `src/sources/financial_summary_sync.py`

### Artifacts

| Artifact | Pattern | Notes |
|----------|---------|-------|
| Main file | `Financial Summary_new.xlsx` | Balance sheet + income/expense monthly |

### Key Behaviors

- **`melt_balance_sheet_to_holdings()`**: Extracts 10 discrete assets from balance sheet rows
- **Assets extracted**:

  | Asset ID | Description |
  |----------|-------------|
  | `CASH_Deposit_RMB_1` | RMB time deposit #1 |
  | `CASH_Deposit_RMB_2` | RMB time deposit #2 |
  | `CASH_Deposit_RMB_3` | RMB time deposit #3 |
  | `CASH_Deposit_USD_1` | USD time deposit #1 |
  | `CASH_Deposit_USD_2` | USD time deposit #2 |
  | `CASH_Deposit_USD_3` | USD time deposit #3 |
  | `CASH_CNY` | Cash in CNY |
  | `Property_Home` | Primary residence |
  | `Wealth_CMB` | Bank wealth management product |
  | `Pension_CNY` | Pension account balance |

- **Historical snapshots**: Data goes back to 2019. All are inserted; only latest per asset
  is active (`is_shadow=FALSE`)
- **Shadow direction**: `_shadow_stale_historical_holdings()` keeps only the latest snapshot
  per asset active
- **Balance sheet tables**: `balance_sheet_monthly`, `income_expense_monthly` are also
  populated from this source for trend analysis

### Authority

Financial Summary assets use the catch-all PIS rule (priority 100) since no other reader
covers `Property_*`, `Pension_*`, `CASH_Deposit_*`, `Wealth_CMB`.

---

## Source 7: DSA (Daily Stock Analysis — Market Data)

**Files**: `src/sync/dsa_sync.py`

**External system**: an optional companion market-data pipeline the owner runs
separately (not part of this repo) — a local SQLite path, configured per
install.

### Key Behaviors

- **Data**: OHLCV data from `stock_analysis.db` (SQLite)
- **Tables populated**: `market_daily` in DuckDB
- **Market regime codes**: Stores index codes like `"110020"`, `"900011"`, `"000300"` (not `"CSI300"` or `"SPY"`)
- **Does NOT create holdings**: Only enriches existing holdings with current prices

---

## Source 8: PIS (Personal Investment System — Deprecated)

**External system**: the owner's PIS Legacy repo (a separate, private codebase — not part of this repo)

> **Status**: Deprecated as active source. See `docs/decisions/ADR-003-phase9-pis-deprecation.md`.

### Why Deprecated

| Issue | Impact |
|-------|--------|
| Phantom transactions | PIS auto-generates `Adjustment_Buy` to reconcile gaps — pollutes FIFO |
| Schwab cash bug | 3-layer issue (skipfooter, raw/cleaned mismatch, snapshot date) |
| `Cost_Price_Unit` trap | Total-buy-cost, not FIFO remaining — cannot use directly |
| Future replacement | Huinsight is the planned full replacement for PIS |

### Current Role

PIS data remains in DuckDB as `is_shadow=TRUE` historical baseline. It is:
- Not actively synced on `--sync-v3`
- Visible in `holdings` table with `is_shadow=TRUE, source_system='PIS'`
- Used by FIFO backfill as transaction source (for CN_FUND assets with no other history)

---

## Unified DB Storage

All sources write to the same `holdings` and `transactions` tables. The `source_system`
column identifies the origin.

| `source_system` value | Origin |
|----------------------|--------|
| `Schwab_CSV` | Schwab CSV reader |
| `CN_Fund_Excel` | CN Fund Excel reader |
| `Gold_Excel` | Gold Excel reader |
| `Insurance_Excel` | Insurance Excel reader |
| `RSU_Excel` | RSU Excel reader |
| `Financial_Summary_Excel` | Financial Summary Excel reader |
| `DSA` | Daily Stock Analysis (market data only) |
| `PIS` | Legacy PIS (historical baseline, shadowed) |
| `PIS_SQLite` | Legacy PIS SQLite export (shadowed) |
| `AIA` | AI Investment Advisor (provisional trades only) |

---

## Data Flow Diagram

```mermaid
flowchart TD
    subgraph Sources["Source Files (iCloud Drive)"]
        SC[Individual-Positions-*.csv]
        CF[funding_transactions.xlsx]
        GE[Gold_transactions.xlsx]
        IE[Insurance_Portfolio.xlsx]
        RE[RSU_transactions.xlsx]
        FS[Financial Summary_new.xlsx]
    end

    subgraph Readers["6 Readers + Transformers"]
        SR[schwab_sync.py]
        CR[cn_fund_sync.py]
        GR[gold_sync.py]
        IR[insurance_sync.py]
        RR[rsu_sync.py]
        FR[financial_summary_sync.py]
    end

    subgraph Pipeline["Orchestrator Pipeline"]
        direction TB
        S1[Phase 0: Backup + Validation]
        S2[Phase 1: Identity Sync]
        S3[Phase 2: Reader Sync + Shadow Pipeline]
        S4[Phase 2.7: Authority Resolution]
        S5[Phase 3: Derived Data]
        S6[Phase 4: Post-Sync Validation]
        S7[Phase 5: Reconciliation]
        S8[Phase 6: Integrity Gate - 12 checks]
        S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7 --> S8
    end

    subgraph DB["DuckDB"]
        H[(holdings)]
        T[(transactions)]
        M[(market_daily)]
        BS[(balance_sheet_monthly)]
    end

    SC --> SR
    CF --> CR
    GE --> GR
    IE --> IR
    RE --> RR
    FS --> FR

    SR & CR & GR & IR & RR & FR --> S3
    DSA[stock_analysis.db] --> S3

    S3 --> H
    S3 --> T
    S3 --> M
    S3 --> BS
```

---

## Change Log

| Version | Date | Change | See |
|---------|------|--------|-----|
| V2026.12.25 | 2026-12-25 | BACKLOG B73: Hang Seng D1 source 1 (`hsi_official`) Official Month-End Fallback Mode (`d1_engine.official_monthly_reading`, `d1_panel.official_values`). While Eniu's gap stays within 65 weekdays (`HSI_MAX_MISSING_DAYS`), daily mode (`data_source="eniu+hsi_month_end"`, `frequency="daily"`) is unchanged. Once Eniu's daily gap exceeds 65 weekdays and continuous official HSIL month-ends exist (`HSI_MAX_MISSING_MONTHS = 0` missing calendar months), source 1 switches to a pure monthly 10-year official-method series (one point per calendar month: `hsi_official_month_end` where present, last trading day per earlier month from `hsi_eniu`; `data_source="hsi_month_end"`, `frequency="monthly"`, `gap_missing_days=0`, `max_age_days=45`). Any missing month still fails with `series_gap`, `official_mismatch` still disables source 1 immediately, and source 2 (`hsi_danjuan`) stays strictly independent. | `docs/api-specs/valuation-d1-engine.md` Q1, A2, F3 |
| V2026.12.23 | 2026-12-23 | BACKLOG P11, the D1 valuation engine. New read-only sources, fetched only by `POST /valuation/d1/refresh`; all P/E figures are in **times**. **CSIndex direct** (`index-perf`, field `peg` = rolling P/E, not a PEG ratio; daily; 11 years per request; 403 and 429 mean "too fast"): `fetchers/csindex_d1.py`. **Hang Seng**, `fetchers/hsi_pe.py`: Eniu (daily, official method), the Hang Seng Indexes month-end file (xlsx content under an `.xls` name, latest 12 month-ends) and Danjuan (weekly, own method, `ts` in ms at midnight UTC+8). **Book value**, `fetchers/book_value.py`: yfinance `bookValue` with the report date, checked against SEC XBRL `StockholdersEquity` ÷ class-B-equivalent shares (2 %). **Unit fix:** for `BRK-B` yfinance gives the book value of a class A share; it is divided by 1,500, so the page's P/B is no longer dropped as out of bounds. Every other ticker keeps the vendor's `priceToBook`. The older akshare and legulegu index feeds are unchanged. | `docs/api-specs/valuation-d1-engine.md` F2–F5 |
| V2026.12.14b | 2026-12-14 | BACKLOG B49 + B50: new sync step `P3.c_close_history` (non-critical, `src/market_data/close_history.py`) completes and corrects `market_daily` from 2025-11-17 for every US, RSU, CN fund and gold asset held or traded since. **US** (`yfinance_fetcher.fetch_us_closes`): one batched Yahoo download with `auto_adjust=False`, later splits undone, so a close is what the fund traded at that day; the dividend-adjusted closes stored before are corrected. `fetch_ohlcv` stays adjusted, for the technical analysis page only. **CN funds**: the EastMoney unit NAV history in one request (`fetch_nav_closes`), not the paged scraper. **Gold**: SGE Au99.99 history (`fetch_gold_closes`), primary source only. Units unchanged. A code is read again when its newest confirmed day is before the last month end or over 7 days old. Changed closes are archived in `market_daily_close_archive` (V227). `backfill_trade_window_prices` uses the same US closes and checks. | `docs/archive/2026-12-14-month-end-prices.md`, data-pipeline-v6.md §9.0c |
| V2026.12.14 | 2026-12-14 | BACKLOG C11: new sync step `P3.d_boundary_prices` (non-critical) fetches the unit NAV history of a QDII fund only when the USD-view currency effect has no close within 7 days before a period start (this month, YTD, 1 year). Same provider and unit as the existing CN fund prices (EastMoney unit NAV), through `MarketDataService.backfill_trade_window_prices`. | `docs/api-specs/fx-effect.md` A10.4 |
| V2026.11.22 | 2026-11-22 | BACKLOG P9(a): RSU holdings rows carry the date of their price, `price_updated_at` = the latest transaction's `transaction_date` (`price_source = 'file'`); `_upsert_holdings` stores it. P3 `_update_from_dsa` judges a row by `COALESCE(price_updated_at, snapshot_date)`, so a sync reprices RSU from any close newer than that transaction instead of keeping it until the next market refresh. Readers that set no price date (Financial Summary, Insurance, gold Excel) keep the `snapshot_date` guard. | `src/sync/dsa_sync.py` `_dsa_predicate` |
| V2026.11.20 | 2026-11-20 | Program DCY WS-2: holdings values use one run rate per sync from `fx_daily` (`run_rates.ensure_run_rates` at the start of P2: today's row, else the newest stored row, else the configured fallback with no date), not the live `fetch_fx_rates()` chain or literal defaults. The Schwab, IBKR and RSU hooks now emit `market_value_native` (USD: Schwab Mkt Val, IBKR `PositionValueInBase`, RSU qty × price) and no CNY value; `_upsert_holdings` converts. Every holdings row stores `market_value_native`, `fx_rate` (CNY per unit) and `fx_date`. | `docs/api-specs/native-values.md` A3, data-pipeline-v6.md §7.1, §9.0 |
| V2026.11.19 | 2026-11-19 | Program DCY WS-1: `fx_daily` is the single dated-rate store for `USDCNY` and `HKDCNY` from 2019-10-25, written by sync step `P3.b_fx_rates` (`src/services/money/fx.py`, transport `fred.py`). Official rows: FRED `DEXCHUS` (Chinese Yuan Renminbi to One U.S. Dollar = CNY per USD, as is) and `DEXHKUS` (Hong Kong Dollars to One U.S. Dollar); `HKDCNY = DEXCHUS ÷ DEXHKUS` on dates both publish. Endpoint: FRED JSON API with `FRED_API_KEY`, else the keyless `fredgraph.csv` (same series). `.`/empty values are skipped. Live rows (`live:yfinance` / `live:google`, CNY per unit) fill today until the official row replaces them. No constant fallback. | `docs/api-specs/fx-rate.md` A1-A3 |
| V2026.11.08 | 2026-11-08 | CN fund NAV scraper (EastMoney `f10/lsjz`) pages at 20 rows: the API now caps pages at 20 and returns no data for `pageSize=2000`. Money-market funds (`Data.SYType` 每万份收益) record close = 1.00, their fixed unit NAV, because their `DWJZ` is income per 10,000 units, not a price. | data-pipeline-v6.md §15 M |
| V2026.10.19b | 2026-10-19 | CN boundary rules now use the optional read-only TTFund website raw_web_transactions tab and V198 cn_platform_events (displayed 元/份 units); app raw fields remain provenance only. RSU sales including tax-cover use gross less commission; bank_receipt is evidence only. | data-pipeline-v6.md §7.2 |
| V2026.10.19 | 2026-10-19 | Forward investment flows retain CN raw type/status/card/gross, Schwab actions and IBKR CTRN identities. Dated FX uses FRED DEXCHUS (CNY per USD), cached daily; at most five calendar days backward, no current-rate fallback. RSU accepts optional USD bank receipt and tax-withheld shares. | data-pipeline-v6.md §7.2 |
| V2026.10.04 | 2026-10-04 | CN fund standalone `份额调增` maps to `adjustment_buy`, matching the existing reader mapping and keeping a share adjustment distinct from a cash deposit. | data-pipeline-v6.md §7.2 |
| V2026.09.29 | 2026-09-29 | CN fund workbook can also provide explicit estimated investment-boundary flows; dates/FX/coverage are validated before atomic import. | data-pipeline-v6.md §7.2 |
| V5.2.1 | 2026-04-13 | RSU price source changed from AIA JSON to yfinance. AIA Integration was deprecated (ADR-005). Primary source is now `yfinance` via `src/market_data/fetchers/yfinance_fetcher.py`; Financial Summary Excel remains the fallback. | ADR-005, ADR-007 |
| V5.2.0 | 2026-04-12 | Native-currency P&L: `cost_price_unit` and `market_price_unit` for Schwab/RSU now stored in native USD (not CNY). `market_value` remains CNY-canonical. Introduced FIFO backfill stale-CNY detector (ratio > 4.5). | ADR-007 |
| V5.0.0 | 2026-04-04 | QDII lag documentation: CN Fund source introduced explicit T+2 NAV lag. `STALE_READER_SHADOW_DAYS=7` added to handle lag without shadowing lagged assets. | data-pipeline-v4.md §8 |
| V3.28.0 | 2026-03-10 | Document rewritten for reader-first V3.28 architecture. PIS demoted to `is_shadow=TRUE` historical baseline (ADR-003). 6-reader authority model established. | ADR-003 |

> **Rule 17 obligation:** If you change a data-feed source, URL, or unit convention, update this Change Log and add a `# see docs/architecture/data-sources.md Change Log` comment at the change site.

---

*Document Version: V3.28.1*
*Created: 2026-01-25 (original) | Rewritten: 2026-03-10 | Change Log added: 2026-05-29*
