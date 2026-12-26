# API Spec: Valuation Dashboard Consolidation (`/valuation`)

> Feature: Consolidate the Valuation Dashboard into a single sequential refresh lifecycle and one
> unified **Core Indexes & Market Benchmarks** table, decompose `Valuation.tsx` into modular
> components (`≤ 400` lines each), and fix the backend parent-index proxy mapping, writable
> DuckDB connection lifecycle, and D1 serving/export edge cases.
> Version: **v2.0 — Revised after Independent Claude Opus Spec Review**
> Status: **Ready for Implementation**
> Last Updated: 2026-12-25
> Related Specs: `docs/api-specs/valuation-d1-engine.md` (supersedes Sections D.1, D.2, and D.5 item 2 upon implementation), `docs/api-specs/rules-and-watchers.md` (Section A6)

All example figures in this specification are synthetic round numbers (`ACME`, `000001`, `$420.00`).
No portfolio money fields are added or altered; native security prices remain outside
`MONEY_ENDPOINTS` and `CNY_BY_DESIGN` in `tests/api/money_endpoints.py`.

---

## 1. Goals & Preserved Invariants

### 1.1 Consolidation Goals

1. **Single Top-Level `Refresh Data` (`刷新数据`) Action**
   - Retire the secondary `"Refresh Index Valuation"` (`"刷新指数估值"`) button and collapsible
     wrapper previously rendered by `D1Panel.tsx`.
   - The page header's single **`Refresh Data`** button executes a **strictly sequential** two-step
     pipeline:
     1. `POST /valuation/d1/refresh` with `{ "force_refresh": false }` (displaying the `"up to 5 minutes"` expectation notice while running)
     2. `POST /valuation/refresh`
     3. Parallel read reload (`Promise.allSettled`) of all five valuation read endpoints.
   - **Never `Promise.all` on write refreshes**: DuckDB enforces a single-writer lock on the
     database file, and `GET /valuation/snapshot/latest` overlays D1 readings (`d1_overlay.py`) onto
     the three legacy CSI `CN_INDEX` rows. Running D1 refresh first prevents read-write lock
     collisions and guarantees fresh D1 percentiles are committed before snapshots refresh.
   - **D1-Only Inline Retry**: Whenever Step 1 is `skipped` (already fetched today), `partial`
     (one or more sources incomplete/failed), or fails (`503` / `429` cooldown / timeout / network),
     offer an inline D1-only retry button (`POST /valuation/d1/refresh` with `{ "force_refresh": true }`
     when `skipped`, and `{ "force_refresh": false }` when `partial` or failed) so re-fetching D1
     never consumes `POST /valuation/refresh`'s 3 daily snapshot runs or burns the 10/day forced D1
     quota on un-fetched failed sources.

2. **Zero Duplicate A-Share Broad Index Rows**
   - Replace the split `D1Panel` (5 CSI rows + 2 Hang Seng cards) + `TrackedIndexTable` (which
     repeated `沪深300`, `中证500`, `上证50` at 1-decimal PE-TTM with `"See Core Index Valuation
     above"`) with **one unified Core Indexes & Market Benchmarks (`CoreBenchmarksSection.tsx`)**
     card rendered as a single semantic HTML `<table>` with multiple `<tbody>` groups:
     - **Group 1 — CSI Core Indexes (5 rows)**: `csi_000300` (`沪深300`), `csi_000905` (`中证500`),
       `csi_000016` (`上证50`), `csi_931139` (`中证主要消费50`), `csi_000510` (`中证A500`) from
       `GET /valuation/d1`, enriched client-side with `pb_ratio` and `linked_ticker` from the
       companion `CN_INDEX` rows in `GET /valuation/snapshot/latest`.
     - **Group 2 — Hang Seng Dual-Source Rows (2 adjacent unmerged `<tbody data-testid="d1-source-...">` groups)**:
       `hsi_official` and `hsi_danjuan` from `GET /valuation/d1`.
     - **Group 3 — Global & Sector Market Benchmarks**: remaining non-CSI `tracked_index` rows
       (`3033.HK`, `S&P500`, `Nasdaq100`, etc.) and `US_ETF` holding benchmark rows (`VOO`, `QQQ`,
       etc.) from `GET /valuation/snapshot/latest`, excluding any `CN_INDEX` row already covered by
       Group 1 (`沪深300`, `000300`, `中证500`, `000905`, `上证50`, `000016`, or any row carrying
       `d1_series_key`).

3. **Uniform 2-Decimal Valuation Multiples & Exact Page-Order CSV Export**
   - Format all present `PE-TTM` and `PB` cells in the unified benchmarks table to **2 decimal
     places** via `num2(value, lang)` (missing/unsupported `PB` values such as `S&P500`,
     `Nasdaq100`, and Hang Seng D1 rows render `'—'`).
   - Update CSV export (`toCsv`) to export rows in **exact visual page order** (Core Indexes &
     Market Benchmarks → Holdings → Watchlist) with an explicit column-by-column mapping for CSI
     D1 rows, unmerged Hang Seng dual-source rows, non-D1 benchmarks, holdings, and watchlist items.

### 1.2 Non-Negotiable Preserved Invariants

| Area | Invariant |
|---|---|
| **Hang Seng Dual-Source (Roadmap Principle 5)** | `hsi_official` (Source 1 · official method) and `hsi_danjuan` (Source 2 · independent) render as **two independent adjacent `<tbody data-testid="d1-source-...">` groups** inside the unified `<table>`. Their `pe_ttm` and `percentile` values are **never merged, collapsed, or averaged**. They share paired aggregate governance (`panel.hsi.veto_gate`, `panel.hsi.uses_manual`, `panel.hsi.dca_pause`) in the Group 2 sub-header while preserving every per-source detail: frequency pill (`Daily` / `Monthly` for `hsi_month_end` or `frequency === 'monthly'`, with 45-day freshness / `Weekly`), the official month-end series note of monthly mode (B73), exact manual-pill condition (`row.is_manual \|\| (shown !== null && !row.auto && !!row.manual)`), `Expired` / `Re-check` pills, standby comparison line (`autoLine` / `"Automatic: no value yet"` when `in_use === 'manual' && !auto`, and `manualLine`), missing-day uncertainty gap band (`gap_missing_days` + `uncertainty_band`), `unusable_reason` / `not_in_use_reason` / `gap_band` / `auto_manual_split` notices, `AttemptNote`, and per-row manual override actions. |
| **Targeted D1 Refetches & Queued Post-Save Reloads** | `D1NearLines` per-target `[Fetch again]` (`POST /valuation/d1/refresh` with `{ force_refresh: true, targets: ['csindex'] }` or `{ force_refresh: true, targets: ['hsi'] }`) and `AnchorModal` post-save fetch (`POST /valuation/d1/refresh` with `{ targets: ['anchors'] }`) remain intact. If an anchor or manual override is saved while a refresh is already in flight, the saved confirmation shows immediately and the follow-up anchor fetch / reload is **queued** rather than silently dropped. |
| **Backend HTTP & Domain Compatibility** | Every existing HTTP route (`GET/POST/PUT/DELETE /valuation/*`) and Python service function (`d1_service.get_d1_panel`, `anchors.get_anchors`, `get_latest_valuation_snapshots`) preserves its exact request/response schema for `src/services/monthly_check.py`, `src/services/watchers/valuation_reviews.py`, `src/services/ai_advisor/context_builder.py`, `src/reports/context_generator.py`, `mcp`, `scenario_packs`, and `Dashboard.tsx`. |
| **Legacy CSI `tracked_index` Rows** | `ValuationCollector.refresh_all()` continues writing `tracked_index` rows in `valuation_snapshots` for `沪深300`, `中证500`, and `上证50` (supplying `pb_ratio` and `linked_ticker`, and overlaid at read time by `apply_d1_snapshot_overlay`). |
| **Shared Frontend Modules** | `ux-command-center/components/valuation/d1Parts.tsx`, `d1Types.ts`, and `typedNumber.ts` keep 100% of their exported types, constants, formatters, hooks, and components backwards-compatible for `CockpitValuationCard.tsx` (and sibling `monthly-check/` cards) plus all non-valuation callers (`light-ledger/`, `ratio/`, `intake/`, `wealthos/LogPnlDialog.tsx`, `src/services/api/valuation.ts`, `src/services/api/intake.ts`). |

---

## 2. Backend Surgical Fixes & API Contract (Sections A & F)

### 2.1 Section A: HTTP Endpoints & Sequential Refresh Lifecycle

No endpoint URL, HTTP verb, or JSON payload shape is removed or renamed:

| Method | Path | Role in Consolidated `/valuation` | Writes |
|---|---|---|---|
| `GET` | `/valuation/d1` | Authoritative 5 CSI rows + 2-source Hang Seng block + `method` rules | No |
| `GET` | `/valuation/anchors` | Security-specific PB anchors with live distance & SEC book-value check | No |
| `GET` | `/valuation/snapshot/latest` | D1-overlaid, canonically-deduped, bucket-suppressed holdings, benchmarks & watchlist rows | No |
| `GET` | `/valuation/macro` | `us10y`, `rate_adjustment_factor`, `fallback_used`, and stored `usd_cny` | No |
| `GET` | `/valuation/watchlist` | Configured watchlist definitions | No |
| `POST` | `/valuation/d1/refresh` | Step 1 of unified refresh & partial/failed D1-only retry (`{ "force_refresh": false }`), `skipped` D1-only retry (`{ "force_refresh": true }`), or targeted (`targets: ["csindex" \| "hsi" \| "anchors"]`) | Yes |
| `POST` | `/valuation/refresh` | Step 2 of unified refresh (holdings, tracked indexes, US proxies, watchlist) | Yes |
| `PUT` / `DELETE` | `/valuation/d1/manual-override/{source_key}` | Per-source manual PE-TTM + percentile override | Yes |
| `PUT` / `DELETE` | `/valuation/anchors/{ticker:path}/{metric}` | Create/update/delete valuation anchor | Yes |
| `PUT` | `/valuation/reference/{ticker}/{metric}` | Update valuation threshold reference | Yes |
| `POST` / `DELETE` | `/valuation/watchlist` / `/valuation/watchlist/{ticker}` | Add/remove watchlist item | Yes |

### 2.2 Fix 1: Writable DuckDB Connection Lifecycle Across `src/api/routes/valuation.py`

**File:** `src/api/routes/valuation.py`

- **Current Defects:**
  1. `_open_writable(db)` closes the injected read-only `DatabaseConnector` (`db.read_only is True`) and opens a raw `DatabaseConnector(db_path, read_only=False)` without `connect_writable_with_retry` (so concurrent readers can trigger an immediate DuckDB configuration conflict) and **never closes it** in `POST /valuation/refresh`, `PUT /valuation/reference/{ticker}/{metric}`, `POST /valuation/watchlist`, or `DELETE /valuation/watchlist/{ticker}`.
  2. `POST /valuation/watchlist` passes that open `writable_db` instance into `background_tasks.add_task(_backfill_cn_index_history_task, body.ticker, writable_db)`, holding an unclosed writable handle across threads and during external AKShare network I/O.

- **Contracted Fix:**
  1. **Use `connect_writable_with_retry` & Always Close Writable Handles:**
     - When `getattr(db, "read_only", False) is True`, extract `db_path = db.db_path`, call `db.close()` to release the request's read-only handle first, acquire the writable connection via `await asyncio.to_thread(connect_writable_with_retry, db_path)` (or inside `asyncio.to_thread` via `with connect_writable_with_retry(db_path) as writable_db:`), and **guarantee `writable_db.close()` in a `finally:` / context-manager exit block** on every exit path (`200`, `422`, `429`, `500`).
     - When `getattr(db, "read_only", False) is not True` (e.g., an injected `:memory:` `DatabaseConnector` or `MagicMock` in `dependency_overrides[get_db]`), borrow `db` without closing the caller-owned test fixture.
  2. **Keep `mark_dirty()` Directly in Each `async def` Route Body:**
     - `scripts/check_mark_dirty.py` (`verify.sh` check `[k]`) statically inspects every `async def` in `src/api/routes/*.py` whose source contains `connect_writable_with_retry(` / `_open_writable(` / `read_only=False` and requires `mark_dirty(` to appear lexically inside that `async def`. Keep `mark_dirty()` explicitly inside `trigger_refresh`, `update_reference`, `create_watchlist`, and `delete_watchlist` (skipping `mark_dirty()` on pre-write `409` / `429` `rate_limited` / `422` validation refusals).
  3. **Close Writable DB Cleanly in `POST /valuation/watchlist` and Its Background Task:**
     - `create_watchlist` performs the `SELECT COUNT(*)` + `INSERT INTO valuation_watchlist` and closes its writable connection **before** returning (calling `mark_dirty()` in the route body).
     - Pass `(body.ticker, db_path)` (falling back to borrowed `db` only for non-file test mocks) to `_backfill_cn_index_history_task`. Inside `_backfill_cn_index_history_task`:
       - Check `_needs_history_backfill` on a short connection (closed immediately), perform `fetch_cn_index_history(ticker)` **with no writable DuckDB connection held during network I/O**, and then open `with connect_writable_with_retry(db_path) as writable_db:` to run `_bulk_insert_history(...)` and `mark_dirty()`, guaranteeing zero leaked handles.

### 2.3 Fix 2: Parent-Index Proxy Mapping, Unlinked `3033.HK`, and US Index PB `null`

**File:** `src/services/valuation/collector.py`

**Background: what a parent-index proxy is.** A CN index feeder fund publishes a NAV but no P/E of its
own. The page therefore values such a fund through the index it tracks (its *parent index*):
`FUND_TO_INDEX_MAP` maps a fund code to a CSI index name, and every consumer (`linked_ticker` on the
benchmark row, the high-valuation check in `src/services/watchers/_valuation_eval.py`) resolves the
fund through that one map. An ETF proxy (`HK_ETF_PROXY_MAP`) is the same idea for an index that only a
listed ETF makes observable.

- **Defect class.** A fund listed under the wrong proxy is judged by an index it does not track. Two
  things follow: the benchmark row names a fund that has nothing to do with it, and the high-valuation
  check reads the wrong percentile, so a review can stay closed while the right index is `HIGH`.

- **Contracted fix:**
  1. **One entry per index in `FUND_TO_INDEX_MAP`** (`沪深300`, `中证500`, `上证50`), each a feeder code of
     that index.
     - Phase B collects by unique `index_name`: when several feeder codes map to one index (a custom or a
       test map), `_collect_tracked_index(index_name, linked_fund, adj, refs)` runs **exactly once per
       index**, preferring a held code from `seen_index_funds` as `linked_fund`.
     - `_valuation_eval.py` resolves a held feeder fund through `FUND_TO_INDEX_MAP.get(raw_code, "")` to
       its parent index and so to that index's D1 reading (`csi_000016` for `上证50`).
  2. **`3033.HK` is an unlinked market benchmark:**
     - `HK_ETF_PROXY_MAP: dict[str, str] = {}` stays exported (the import contract of
       `_valuation_eval.py` and the test monkeypatching hooks).
     - `HK_BENCHMARK_PROXIES: tuple[str, ...] = ("3033.HK",)`, and `_collect_tracked_hk_index` accepts
       `fund_code: str | None = None` (`"linked_ticker": fund_code`).
     - Phase B collects every `(fund_code, proxy_ticker)` in `HK_ETF_PROXY_MAP.items()` plus every
       unmapped `proxy_ticker` in `HK_BENCHMARK_PROXIES` with `fund_code=None`, so `3033.HK` is written
       with `linked_ticker = None`.
  3. **US broad index `pb_ratio` stays `None` (`null` / `'—'`): an ETF vendor PB is not copied:**
     - The vendor's `priceToBook` for `SPY` and `QQQ` describes the ETF wrapper's share accounting, not
       the constituents' P/B, and can differ from it several times over.
     - `_collect_tracked_us_index` **must NOT** copy `snapshot.get("pb_ratio")`; `pb_ratio` and `pb_pct` on
       `S&P500` and `Nasdaq100` remain `None` (`null` in JSON, rendered as `'—'` in the UI, per AGENTS.md
       Rule 2, unknown is null).

### 2.4 Section F: Data Model Reference & Example Responses

No schema migration is required. Existing tables (`valuation_d1_*`, `valuation_anchors`,
`valuation_snapshots`, `valuation_history`, `valuation_watchlist`) remain unchanged.

Example `GET /valuation/snapshot/latest` benchmark slice (synthetic `linked_ticker` `"000001"`; note `pb_ratio: null` on `3033.HK` when unpopulated and always `pb_ratio: null` on `S&P500`):

```json
[
  {
    "id": 101,
    "snapshot_date": "2026-12-23",
    "ticker": "上证50",
    "display_name": "上证50",
    "row_kind": "tracked_index",
    "linked_ticker": "000001",
    "asset_id": "INDEX_上证50",
    "asset_class": "CN_INDEX",
    "pe_ttm": 11.24,
    "pe_forward": null,
    "pb_ratio": 1.18,
    "percentile_value": 74.50,
    "percentile_metric": "pe_ttm",
    "pct_years": 10.0,
    "valuation_signal": "HIGH",
    "signal_basis": "D1 10年 74.50% (2026-12-23)",
    "data_source": "csindex",
    "is_estimable": true,
    "is_stale": false,
    "percentile_method": "d1",
    "d1_series_key": "csi_000016",
    "d1_in_use": "auto",
    "d1_veto_gate": "vetoed",
    "d1_not_in_use_reason": null
  },
  {
    "id": 102,
    "snapshot_date": "2026-12-23",
    "ticker": "3033.HK",
    "display_name": "3033.HK",
    "row_kind": "tracked_index",
    "linked_ticker": null,
    "asset_id": "HK_INDEX_3033.HK",
    "asset_class": "HK_INDEX",
    "pe_ttm": 21.35,
    "pe_forward": null,
    "pb_ratio": null,
    "percentile_value": 34.20,
    "percentile_metric": "pe_ttm",
    "pct_years": 4.2,
    "valuation_signal": "FAIR",
    "signal_basis": "10Y 34.20% (4.2y)",
    "data_source": "yfinance_hk_proxy",
    "is_estimable": true,
    "is_stale": false
  },
  {
    "id": 103,
    "snapshot_date": "2026-12-23",
    "ticker": "S&P500",
    "display_name": "S&P500",
    "row_kind": "tracked_index",
    "linked_ticker": "SPY",
    "asset_id": "US_INDEX_S&P500",
    "asset_class": "US_INDEX",
    "pe_ttm": 27.84,
    "pe_forward": null,
    "pb_ratio": null,
    "percentile_value": 86.40,
    "percentile_metric": "pe_ttm",
    "pct_years": 10.0,
    "valuation_signal": "HIGH",
    "signal_basis": "10Y 86.40% (10.0y)",
    "data_source": "yfinance_proxy",
    "is_estimable": true,
    "is_stale": false
  }
]
```

---

## 3. Unified Valuation Frontend Layout, Data Bindings & Decomposition (Sections B, C & D)

### 3.1 File Decomposition & Line-Count Budgets (`≤ 400` Lines Each)

Every new or refactored TypeScript/TSX file must stay **at or below 400 lines** and be registered in
`ux-command-center/i18n-converted-files.json` (removing retired file entries in the same commit).
Because `scripts/verify.sh` check `[e]` only scans `src/` (`find src ...`), frontend file lengths in
`ux-command-center/pages/` and `ux-command-center/components/valuation/` **must be checked explicitly
with `wc -l`** during verification (§5.3).

| File Path (under `ux-command-center/`) | Target Size | Responsibility |
|---|---|---|
| `pages/Valuation.tsx` | ~260 lines (down from 979) | Independent `Promise.allSettled` loading + conditional `getRatioManagementStatus` lookup, sequential `handleRefresh` (`D1` → `snapshots`), queued post-save follow-up runner, combined status/error banners with D1-only retry trigger, page-order CSV export, header + macro KPI strip, and root-mounted modals. |
| `components/valuation/valuationShared.tsx` | ~230 lines (new) | Shared snapshot types (`ValuationSnapshot` including D1 overlay fields, `WatchlistEntry`, `MacroData`), exact page-order `toCsv` builder, `SignalPill`, `DataSourceCell`, `ValHist`, `PEHist`, D1-aware `PctText` (Blocker 4 fix), `SectionCard`, and shared table cell classes. |
| `components/valuation/CoreBenchmarksSection.tsx` | ~340 lines (new) | Unified **Core Indexes & Market Benchmarks** card wrapped in `<div data-testid="d1-panel">`: `D1NearLines` (`csindex` & `hsi`) at top, single semantic `<table>` with `<tbody>` sections for 5 CSI rows, 2 unmerged `<tbody data-testid="d1-source-...">` Hang Seng sources + paired governance header, and Group 3 market benchmarks, plus `CalendarCheck` disclosure & footnote at bottom. (Optionally split `CalendarCheck` / `HsiSourceTbody` into a sibling helper `≤ 160` lines, also registered in `i18n-converted-files.json`.) |
| `components/valuation/ValuationHoldingsSection.tsx` | ~200 lines (new) | Extracted `HoldingsTable` card: estimable holdings table, `ratioManaged` band-position sub-table (`data-testid="valuation-ratio-managed"`), and `nonEstimable` untracked chips. |
| `components/valuation/ValuationWatchlistSection.tsx` | ~200 lines (new) | Extracted `WatchlistTable` card + `AddWatchlistModal`. |
| `components/valuation/AnchorCards.tsx` | ~115 lines (existing) | Rendered as a dedicated top-level **Valuation Anchors** card between Core Benchmarks and Holdings. |
| `components/valuation/D1NearLines.tsx`, `D1ManualModal.tsx`, `AnchorModal.tsx` | 41–130 lines (existing) | Preserved intact; modals mounted at the root of `Valuation.tsx` outside loading branches. |
| `components/valuation/d1Parts.tsx`, `d1Types.ts`, `typedNumber.ts` | 13–215 lines (existing) | **100% backwards-compatible exports**; `D1Method` in `d1Types.ts` adds optional `veto_rules?: { csi: { line: number }; hsi: { line: number } }` already returned by `GET /valuation/d1`. |
| `src/services/api/valuation.ts` | ~180 lines (existing) | Exports `ValuationRefreshError` (`status: number`) on `!res.ok` in `triggerValuationRefresh` so callers inspect `err.status` instead of parsing prose. |
| `components/valuation/D1Panel.tsx`, `D1IndexTable.tsx`, `D1HangSeng.tsx` | Retired | Superseded by `CoreBenchmarksSection.tsx`; remove files and remove their 3 entries from `ux-command-center/i18n-converted-files.json`. |

### 3.2 Page Lifecycle, HTTP Error Contract & Queued Mutations (`Valuation.tsx`)

1. **Independent Loading (`Promise.allSettled`) & Conditional Ratio-Group Lookup**:
   - `loadAll()` runs `Promise.allSettled([api.getValuationD1(), api.getValuationAnchors(), api.getValuationSnapshots(), api.getValuationMacro(), api.getValuationWatchlist()])` guarded by a monotonic request counter (`lastLoadRef`).
   - **Conditional `getRatioManagementStatus()` call**: Whenever `getValuationSnapshots()` fulfills and at least one snapshot has `display_mode === 'band_position' && band_position?.group_key && !band_position?.group_name_cn` (and `typeof api.getRatioManagementStatus === 'function'`), fire a non-blocking `api.getRatioManagementStatus()` lookup to populate `groupNameCn: Record<string, string>` for `zh-CN` group labels in `ValuationHoldingsSection` (swallowing rejections quietly because `bp.group_name` is the safe display fallback).
   - Separate `initialLoading` (`true` **only** before the first `loadAll()` finishes) from subsequent reloads so refreshes and CRUD actions update state in place and **never unmount** open modals or disclosures.
   - **Partial-failure isolation**: A failure in `GET /valuation/d1`, `GET /valuation/anchors`, `GET /valuation/snapshot/latest`, `GET /valuation/macro`, or `GET /valuation/watchlist` isolates its error banner / `'—'` fallback to its own section without blanking sibling data.

2. **Typed Step 2 HTTP Statuses & `200 + status: "error"` Detection (`valuation.ts` & `Valuation.tsx`)**:
   - In `ux-command-center/src/services/api/valuation.ts`:
     - Add `export class ValuationRefreshError extends Error { constructor(message: string, public readonly status: number) { super(message); this.name = 'ValuationRefreshError'; } }`.
     - In `triggerValuationRefresh()`, on `!res.ok`, throw `new ValuationRefreshError(errorData?.detail || i18n.t('errors:valuation.refresh', { status: res.status }), res.status)`.
   - In `Valuation.tsx`:
     - Branch on `err instanceof ValuationRefreshError && err.status === 409` → `t('refresh.inProgress')` and `err.status === 429` → `t('refresh.dailyLimitReached')` — **never** `err.message.includes('409')` / `includes('429')` (the backend `429` detail `"rate limit: 3 refreshes per day"` does not contain `"429"`).
     - When `triggerValuationRefresh()` resolves with HTTP `200` and `result.status === 'error'` (emitted when `ValuationCollector.refresh_all()` catches a top-level failure), treat Step 2 as **failed**: extract the error text from `result.failed` (`t('refresh.errorPrefix', { message })`), set warning/danger banner state (`ActionErrorBanner`), and **never** report `"Refreshed 0 items"`.

3. **Sequential Unified `handleRefresh` & D1-Only Inline Retry**:
   - Guarded by `runningRef` so rapid double-clicks on `Refresh Data` cannot launch concurrent writes.
   - **Step 1 (`POST /valuation/d1/refresh` `{ force_refresh: false }`)**:
     - Button / banner shows `t('refresh.phaseD1')` (preserving the `"this can take up to 5 minutes"` / `"最长约需5分钟"` notice).
     - Records outcome: `ok`, `partial` (`d1Retry = 'retry'`), `skipped` (`d1Retry = 'force'`), or caught D1 error (`d1Retry = 'retry'` for `503` / `429` cooldown / timeout / network; omitted only when `409` in-progress).
     - Step 1 completion or non-fatal failure proceeds sequentially to Step 2 once Step 1's HTTP call has settled and released its DuckDB writer lock.
   - **Step 2 (`POST /valuation/refresh`)**:
     - Shows `t('refresh.phaseSnapshots')`; classifies `result.status === 'error'` or thrown `ValuationRefreshError` (`409` / `429` / `5xx`) vs. `ok` (with partial `result.failed` ticker list if non-empty).
   - **Step 3 (`await loadAll()`)**: Runs in `finally` after both write calls finish.
   - **Inline D1-Only Retry Action**: Whenever `d1Retry` is set, the refresh notice / error banner renders an inline D1-only retry button (`t('refresh.forceD1Action')` calling `{ force_refresh: true }` when `skipped`, or `t('refresh.retryD1Action')` calling `{ force_refresh: false }` when `partial` or failed, displaying `t('refresh.phaseD1Only')` while running and preserving the retry button across `429` cooldowns) followed by `loadAll()` — never touching `POST /valuation/refresh`.

4. **Queued Follow-Up Refresh on Modal Save During Active Refresh**:
   - `D1ManualModal`, `AnchorModal`, and `AddWatchlistModal` execute their own `PUT`/`DELETE`/`POST` requests when the user clicks Save/Delete.
   - When `onSaved` or `onDeleted` fires:
     1. Close the modal and immediately display the confirmation notice (`d1.manual.saved`, `d1.anchors.saved`, `d1.anchors.deleted`) so user feedback is never lost.
     2. If `runningRef.current` is `false`, immediately run the post-save work (`refreshValuationD1({ targets: ['anchors'] })` for anchor save, then `loadAll()`).
     3. If `runningRef.current` is `true` (e.g., a multi-minute refresh is in flight), record `queuedFollowUpRef.current = { fetchAnchors: queued.fetchAnchors || isAnchorSave, reload: true }`. Before `runningRef.current` releases at the end of the active run, drain `queuedFollowUpRef` sequentially (running `refreshValuationD1({ targets: ['anchors'] })` if `fetchAnchors` is set, then `loadAll()`).

### 3.3 Section B: Semantic `<table>` Structure & Data Binding Map (`CoreBenchmarksSection.tsx`)

- **Outer Wrapper:** `<div data-testid="d1-panel">` wraps the `CoreBenchmarksSection` card so existing panel-scoped queries continue to resolve.
- **Native Semantic HTML `<table>`:**
  - Single `<table className="min-w-full">` with one shared `<thead>` (8 columns) and multiple `<tbody>` elements:
    1. `<tbody data-testid="benchmarks-group-csi">`: Group 1 sub-header `<tr colSpan={8}>` + 5 `<tr data-testid="d1-row-${row.series_key}">` rows.
    2. `<tbody data-testid="benchmarks-group-hsi-header">`: Group 2 sub-header `<tr colSpan={8}>` carrying the Hang Seng dual-source title/note + paired `<span data-testid="d1-hsi-gate">` (`<GatePill gate={hsi.veto_gate} />` + `{hsi.uses_manual && <Pill tone="primary">{t('d1.hsi.usesManual')}</Pill>}`) + `<span data-testid="d1-hsi-pause">`.
    3. **Two `<tbody data-testid="d1-source-${row.series_key}">` elements** (`d1-source-hsi_official` and `d1-source-hsi_danjuan`): each `<tbody>` renders the source's primary 8-cell metric `<tr>` plus an optional full-width detail `<tr>` (`<td colSpan={8}>`) whenever secondary metadata exists (`row.in_use === 'manual'` showing `<div data-testid="d1-auto-${row.series_key}">` with `autoLine` or `t('d1.hsi.autoNone')` `"Automatic: no value yet"` when `!row.auto`; `row.manual && row.in_use !== 'manual' && row.auto` showing `<div data-testid="d1-manual-${row.series_key}">` + `standby`; the month-end note: `d1.hsi.monthlySeries` when `auto.frequency === 'monthly'` (B73, source 1 is one official point per month), else `d1.hsi.monthEnd` when `latest_point_source === 'hsi_month_end'`; `gap` uncertainty band; `notUsed` / `noUsable` / `gapRecheck` / `splitRecheck` warning `Notice` blocks).
    4. `<tbody data-testid="benchmarks-group-other">`: Group 3 sub-header `<th colSpan={8}>` + `<tr data-testid="benchmark-row-${snap.ticker}">` rows for non-CSI benchmarks (filtering out `isD1CsiBenchmarkSnapshot` only when `Boolean(panel && panel.csi.length > 0)` so snapshot CSI rows still appear as a fallback if `GET /valuation/d1` fails).
- **Dynamic Veto Line Display (No Hardcoded Line):** Read `hsiVetoLine = panel.method.veto_rules?.hsi.line ?? null`; format per-source Hang Seng veto-line status using `{{line}}` from `panel.method.veto_rules.hsi.line` (or generic `benchmarks.hsiVetoBelow` / `benchmarks.hsiVetoAtOrAbove` keys without hardcoded numerals when `veto_rules` is omitted in minimal test fixtures).

| Column | Group 1: CSI Core Indexes (`panel.csi`, 5 rows) | Group 2: Hang Seng Dual-Source (`panel.hsi.sources`, 2 `<tbody data-testid="d1-source-...">` groups) | Group 3: Other Market Benchmarks (non-CSI `tracked_index` + `US_ETF` holdings) | Format / Precision |
|---|---|---|---|---|
| **Index / Benchmark** | `useReadingName()(row)` + mono `row.code` + optional `Linked {{linked_ticker}}` badge from companion `CN_INDEX` snapshot | `d1.hsi.official` / `d1.hsi.danjuan` + frequency `Pill` (`Monthly` when `latest_point_source === 'hsi_month_end'` or `frequency === 'monthly'`, else `Daily` / `Weekly`) | `snap.display_name \|\| snap.ticker` + optional `Linked {{snap.linked_ticker}}` sub-label (omitted when `null`, e.g. `3033.HK`) | Text + mono code |
| **PE-TTM** | `shownValue(row)` → `num2(shown.value.pe_ttm, lang)` (muted if `!shown.inUse`, else `<Missing />`) | `shownValue(row)` → `num2(shown.value.pe_ttm, lang)` (muted if `!shown.inUse`, else `<Missing />`) | `snap.pe_ttm != null ? num2(snap.pe_ttm, lang) : '—'` (or `Fwd` / `sec_yield` via `num2` for bond/forward-only ETFs) | **2 decimals (`num2`)**, right-aligned mono |
| **PB** | `companionSnap?.pb_ratio != null ? num2(companionSnap.pb_ratio, lang) : '—'` | `'—'` | `snap.pb_ratio != null ? num2(snap.pb_ratio, lang) : '—'` (`'—'` for `S&P500` & `Nasdaq100`) | **2 decimals (`num2`)**, right-aligned mono |
| **10Y / Hist %ile** | `data-testid="d1-pct-${row.series_key}"`: `pct2(shown.value.percentile)` + `{row.is_manual && <Pill>Manual</Pill>}` + `RecheckPill` (else `<Missing why={reason(row.not_in_use_reason)} />`) | `data-testid="d1-pct-${row.series_key}"`: `pct2(shown.value.percentile)` + `{(row.is_manual \|\| (shown && !row.auto && !!row.manual)) && <Pill>Manual</Pill>}` + `RecheckPill` (else `<Missing />`) | `<PctText snap={snap} />` (D1-aware; see §4.2) | **2 decimals (`pct2`)**, mono |
| **Sample · Years** | `row.auto ? sampleYears(sample_count, actual_years.toFixed(1)) + shortHistory pill : <Missing />` | `row.auto ? sampleYears(sample_count, actual_years.toFixed(1)) : <Missing />`; in monthly mode `d1.hsi.sampleMonths`, because `sample_count` then counts months | `'—'` (`PctText` in col 4 already renders years) | Mono count + `1` decimal yr (D1) / `'—'` (Group 3) |
| **Gate / Signal** | `<GatePill gate={row.veto_gate} />` + DCA multiplier (`1×`, `0× · pause`, or `Veto check only`) | Per-source veto-line status (`row.at_or_above_veto_line === null ? <Missing /> : at_or_above_veto_line ? hsiVetoAtOrAbove : hsiVetoBelow`); paired aggregate gate & DCA pause live in Group 2 sub-header | `<SignalPill signal={snap.valuation_signal} signalBasis={snap.signal_basis} />` | Design-system `Pill` / `SignalPill` |
| **Source · As of** | `dayText(shown?.value.as_of_date, lang)` + `ExpiredPill` + `csindex` / `manual.source_label` + `AttemptNote` | `d1.hsi.asOf` + `ExpiredPill` + `manual.source_label` + `manual.notes` + `AttemptNote` | `<DataSourceCell source={snap.data_source} />` + `snap.is_stale` warning (`benchmarks.staleAsOf`) | Localized date + caption |
| **Manual Value** | When `row.in_use !== 'auto' \|\| row.manual`: standby line + `[Enter a value]` / `[Edit manual value]` (only if `in_use !== 'auto'`) + `[Clear manual value]` | Always rendered on both HSI rows: `[Enter a value]` / `[Edit manual value]` + `{row.manual && [Clear manual value]}` | `'—'` | `ActionBtn` → `D1ManualModal` |

### 3.4 Exact Column-by-Column CSV Export Contract (`toCsv`)

Rows are exported in **exact visual page order**:
1. **Core Indexes & Market Benchmarks**:
   - When `panel` has D1 rows (`panel.csi.length > 0 || panel.hsi.sources.length > 0`): 5 CSI D1 rows → 2 unmerged Hang Seng dual-source rows (`hsi_official`, `hsi_danjuan`) → Group 3 non-CSI `trackedRows`.
   - Fallback when `panel` is `null` or both `panel.csi` and `panel.hsi.sources` are empty: `trackedRows` from `snapshots` (using D1-overlaid snapshot fields for any `percentile_method === 'd1'` row).
2. **Holdings** (`holdingRows`).
3. **Watchlist** (`watchlistEntries` in display order, paired with their `row_kind === 'watchlist'` snapshot if present).

Header row (21 columns, unchanged):
`Snapshot Date,Ticker,Name,Kind,Asset Class,PE TTM,PE Forward,PB,PEG,FCF Yield,Dividend Yield,EV/EBITDA,SEC Yield,Percentile,Percentile Metric,Years,Signal,Signal Basis,Estimable,Data Source,Notes`

| CSV Column | 1. CSI D1 Row (`D1CsiRow` + optional companion `CN_INDEX` snapshot) | 2. Hang Seng Dual-Source Row (`D1HsiSource`, 2 unmerged rows) | 3. Snapshot Row (`percentile_method === 'd1'` fallback or watched `CN_INDEX`) | 4. Non-D1 Benchmark / Holding / Watchlist Snapshot Row |
|---|---|---|---|---|
| `Snapshot Date` | `inUseVal?.as_of_date ?? panel.evaluated_for` | `inUseVal?.as_of_date ?? panel.evaluated_for` | `r.snapshot_date` | `r.snapshot_date` (or `''` if unrefreshed watch item) |
| `Ticker` | `row.code` (`000300`, `000905`, `000016`, `931139`, `000510`) | `row.series_key` (`hsi_official`, `hsi_danjuan`) | `r.ticker` | `r.ticker` (`entry.ticker`) |
| `Name` | `nameOf(row)` | `nameOf(row)` | `r.display_name ?? ''` | `r.display_name ?? ''` (`entry.display_name`) |
| `Kind` | `'tracked_index'` | `'tracked_index'` | `r.row_kind` | `r.row_kind` (`'watchlist'`) |
| `Asset Class` | `'CN_INDEX'` | `'HK_INDEX'` | `r.asset_class` | `r.asset_class` (`entry.asset_type`) |
| `PE TTM` | `inUseVal ? inUseVal.pe_ttm.toFixed(2) : ''` | `inUseVal ? inUseVal.pe_ttm.toFixed(2) : ''` | `r.pe_ttm != null ? r.pe_ttm.toFixed(2) : ''` | `r.pe_ttm ?? ''` |
| `PE Forward` | `''` | `''` | `''` | `r.pe_forward ?? ''` |
| `PB` | `companionSnap?.pb_ratio != null ? companionSnap.pb_ratio.toFixed(2) : ''` | `''` | `r.pb_ratio != null ? r.pb_ratio.toFixed(2) : ''` | `r.pb_ratio ?? ''` |
| `PEG` .. `SEC Yield` (5 cols) | `''`, `''`, `''`, `''`, `''` | `''`, `''`, `''`, `''`, `''` | `''`, `''`, `''`, `''`, `''` | `r.peg_ratio ?? ''`, `r.fcf_yield ?? ''`, `r.dividend_yield ?? ''`, `r.ev_ebitda ?? ''`, `r.sec_yield ?? ''` |
| `Percentile` | `inUseVal ? inUseVal.percentile.toFixed(2) : ''` | `inUseVal ? inUseVal.percentile.toFixed(2) : ''` | `r.percentile_value != null ? r.percentile_value.toFixed(2) : ''` | `r.percentile_value ?? ''` |
| `Percentile Metric` | `inUseVal ? 'pe_ttm' : ''` | `inUseVal ? 'pe_ttm' : ''` | `r.percentile_value != null ? (r.percentile_metric ?? 'pe_ttm') : ''` | `r.percentile_metric ?? ''` |
| `Years` | `inUseVal && row.auto ? row.auto.actual_years.toFixed(1) : ''` | `inUseVal && row.auto ? row.auto.actual_years.toFixed(1) : ''` | `r.percentile_value != null && r.pct_years != null ? r.pct_years : ''` | `r.pct_years ?? ''` |
| `Signal` | `row.veto_gate` (`'pass'` \| `'vetoed'` \| `'incomplete'`) | `row.at_or_above_veto_line === null ? 'incomplete' : (row.at_or_above_veto_line ? 'vetoed' : 'pass')` (**per-source, never merged**) | `r.d1_veto_gate ?? r.valuation_signal ?? ''` | `r.valuation_signal ?? ''` |
| `Signal Basis` | `inUseVal ? (row.is_manual ? 'd1_manual' : 'd1_auto') : (row.not_in_use_reason ?? 'no_value')` | `inUseVal ? (row.is_manual ? 'd1_manual' : 'd1_auto') : (row.not_in_use_reason ?? 'no_value')` | `r.percentile_value != null ? (r.signal_basis ?? '') : (r.d1_not_in_use_reason ?? 'no_value')` | `r.signal_basis ?? ''` |
| `Estimable` | `true` | `true` | `r.is_estimable` | `r.is_estimable` (`false` if unrefreshed watch item) |
| `Data Source` | `inUseVal ? (row.is_manual ? row.manual!.source_label : row.auto!.data_source) : ''` | `inUseVal ? (row.is_manual ? row.manual!.source_label : row.auto!.data_source) : ''` | `r.data_source ?? ''` | `r.data_source ?? ''` |
| `Notes` | `row.is_manual ? (row.manual?.notes ?? '') : (companionSnap?.notes ?? '')` | `row.is_manual ? (row.manual?.notes ?? '') : ''` | `r.notes ?? ''` | `r.notes ?? entry?.note ?? ''` |

*(Note: `inUseVal = row.in_use ? row[row.in_use] : null`. When `row.in_use === null`, `PE TTM` and `Percentile` export blank `''` and `Signal Basis` exports the exact `not_in_use_reason`, so expired or disabled readings are never exported as current usable figures.)*

### 3.5 Section C: Demo Data Markers & Static Domain Constants

- **Must NEVER be hardcoded in UI components**: PE-TTM, Forward PE, PB, yields, percentiles, decision-line thresholds (`panel.method.decision_lines`, `panel.method.veto_rules`), sample counts, dates, `us10y`, `rate_adjustment_factor`, `usd_cny`, `linked_ticker`, and `band_position` values.
- **Static domain lookup keys (not display prose, never translated)**: `csi_000300`..`hsi_danjuan`, `CN_INDEX` / `HK_INDEX` / `US_INDEX` / `US_ETF` / `US_STOCK` / `US_BOND_ETF`, `LOW` / `FAIR` / `ELEVATED` / `HIGH` / `N/A`, and backend fallback marker `'降级判断'`.

### 3.6 Section D: Component Reference Diagram

```text
Valuation.tsx (/valuation)
├── Page Header
│   ├── Breadcrumb + Title ("Valuation Dashboard" / "估值看板") + Subtitle
│   └── Actions: [Last Refresh Timestamp] · [Export CSV (Page Order)] · [Refresh Data (Sequential: D1 → Snapshots)]
├── Combined Status & Error Banners
│   ├── ActionErrorBanner (data-testid="d1-action-error") / Load error banner
│   └── Unified Refresh Notice (offers inline D1-only [Force re-fetch index valuation] after skipped, partial, or failed D1 run)
├── Macro & Freshness Status Strip
│   └── Snapshot Status Dot + Count │ US 10Y & Rate-Adjust Factor (B66 "—" if fallback) │ Signals Flagged + USD/CNY footer
├── Section 1: CoreBenchmarksSection.tsx (<div data-testid="d1-panel">)
│   ├── D1NearLines (target="csindex") ──► [Fetch again] (POST /valuation/d1/refresh {force_refresh:true, targets:["csindex"]})
│   ├── D1NearLines (target="hsi")     ──► [Fetch again] (POST /valuation/d1/refresh {force_refresh:true, targets:["hsi"]})
│   ├── Single Native HTML <table> (8 columns)
│   │   ├── <tbody data-testid="benchmarks-group-csi">: Sub-header + 5 <tr data-testid="d1-row-..."> CSI rows (with PB & linked_ticker)
│   │   ├── <tbody data-testid="benchmarks-group-hsi-header">: Sub-header + [d1-hsi-gate] + [d1-hsi-pause]
│   │   ├── <tbody data-testid="d1-source-hsi_official">: Primary metric <tr> + optional detail/notice <tr>
│   │   ├── <tbody data-testid="d1-source-hsi_danjuan">:  Primary metric <tr> + optional detail/notice <tr>
│   │   └── <tbody data-testid="benchmarks-group-other">: Sub-header + <tr data-testid="benchmark-row-..."> (3033.HK, S&P500 PB="—", etc.)
│   └── CalendarCheck Disclosure (data-testid="d1-calendar") + Unified Methodology Footnote
├── Section 2: AnchorCards.tsx ("Valuation Anchors")
│   └── [+ Add anchor] + Grid of AnchorCard items (data-testid="d1-anchor-...")
├── Section 3: ValuationHoldingsSection.tsx ("Holdings")
│   ├── Estimable Holdings Table (PEHist + D1-aware PctText + SignalPill)
│   ├── Ratio-Managed Sub-table (data-testid="valuation-ratio-managed", bilingual groupNameCn)
│   └── Untracked Holdings Chips
├── Section 4: ValuationWatchlistSection.tsx ("Watchlist")
│   └── [+ Add Watch Item] + WatchlistTable (D1-aware PctText: never false "Accumulating" on D1 rows)
└── Root-Mounted Modals (outside loading branches — never unmounted; saves during refresh queue follow-up reload)
    ├── D1ManualModal
    ├── AnchorModal
    └── AddWatchlistModal
```

---

## 4. i18n, Copy & Data Quality Contract (Section E)

### 4.1 Bilingual Keys (`ux-command-center/src/i18n/locales/{en,zh-CN}/valuation.json`)

All copy follows `docs/i18n-glossary.md` (`PE-TTM`, `PB`, `ETF`, `3033.HK`, `USD/CNY` remain in
English in both locales; decision-line numbers come from API `method` fields rather than hardcoded
prose).

**New / Updated Keys in `valuation.json`:**

| Key | English (`en`) | 简体中文 (`zh-CN`) |
|---|---|---|
| `sections.coreBenchmarksTitle` | `"Core Indexes & Market Benchmarks"` | `"核心指数与市场基准"` |
| `sections.coreBenchmarksHint` | `"10-year PE-TTM percentiles, dual-source Hang Seng governance, and global market proxies"` | `"10年PE-TTM历史分位、恒生双源否决闸与全球市场基准"` |
| `sections.anchorsHint` | `"Security-specific invalidation and recovery lines"` | `"单标的证伪线与恢复线跟踪"` |
| `benchmarks.groups.csi` | `"A-Share Core Indexes (10-Year Window)"` | `"A股核心宽基（10年窗口）"` |
| `benchmarks.groups.hsi` | `"Hang Seng Index · Two Independent Sources (never merged or averaged)"` | `"恒生指数 · 双独立数据源（不合并、不取平均）"` |
| `benchmarks.groups.other` | `"Global & Sector Market Benchmarks"` | `"海外及行业市场基准"` |
| `benchmarks.cols.index` | `"Index / Benchmark"` | `"指数 / 基准"` |
| `benchmarks.cols.peTtm` | `"PE-TTM"` | `"PE-TTM"` |
| `benchmarks.cols.pb` | `"PB"` | `"PB"` |
| `benchmarks.cols.percentile` | `"10Y / Hist %ile"` | `"10年 / 历史%位"` |
| `benchmarks.cols.sample` | `"Sample · Years"` | `"样本 · 年数"` |
| `benchmarks.cols.governance` | `"Gate / Signal"` | `"否决闸 / 信号"` |
| `benchmarks.cols.sourceAsOf` | `"Source · As of"` | `"来源 · 截至"` |
| `benchmarks.cols.manual` | `"Manual Value"` | `"手动值"` |
| `benchmarks.linkedFund` | `"Linked {{ticker}}"` | `"关联 {{ticker}}"` |
| `benchmarks.hsiVetoBelow` | `"Below veto line"` | `"低于否决线"` |
| `benchmarks.hsiVetoBelowLine` | `"< {{line}}% veto line"` | `"低于{{line}}%否决线"` |
| `benchmarks.hsiVetoAtOrAbove` | `"At or above veto line"` | `"触及否决线"` |
| `benchmarks.hsiVetoAtOrAboveLine` | `"≥ {{line}}% veto line"` | `"触及{{line}}%否决线"` |
| `benchmarks.staleAsOf` | `"Not updated · as of {{date}}"` | `"未更新 · 截至 {{date}}"` |
| `benchmarks.footnote` | `"CSI and Hang Seng percentiles use the strict 10-year window (share of trading days with PE-TTM ≤ current). Hang Seng sources are evaluated as a pair and never averaged. Global & sector benchmarks use historical proxy percentiles and research-reference thresholds; under 1 year shows \"Accumulating\"."` | `"中证宽基与恒生指数采用严格10年窗口口径（PE-TTM不高于当前值的交易日占比）；恒生双数据源成对判定否决闸，绝不合并或取平均。海外及行业基准采用代理历史分位与研究参考阈值，不满1年显示「积累中」。"` |
| `d1.empty` | `"No index valuation reading yet. Click \"Refresh Data\" to fetch."` | `"暂无指数估值读数，请点击顶部「刷新数据」取数。"` |
| `d1.reason.d1_unavailable` | `"index valuation service unavailable"` | `"指数估值服务暂不可用"` |
| `refresh.phaseD1` | `"Refreshing index percentiles (1/2) — this can take up to 5 minutes…"` | `"正在刷新指数分位（1/2），最长约需5分钟…"` |
| `refresh.phaseD1Only` | `"Refreshing index percentiles — this can take up to 5 minutes…"` | `"正在刷新指数分位，最长约需5分钟…"` |
| `refresh.phaseSnapshots` | `"Refreshing holdings & benchmarks (2/2)…"` | `"正在刷新持仓与基准快照（2/2）…"` |
| `refresh.combinedSummary` | `"Index valuation: {{d1}} · Snapshots: {{snapshots}}"` | `"指数估值：{{d1}} · 快照：{{snapshots}}"` |
| `refresh.forceD1Action` | `"Force re-fetch index valuation"` | `"强制重取指数估值"` |
| `refresh.retryD1Action` | `"Retry index valuation"` | `"重试指数估值"` |

**Retired Keys to Remove Cleanly from `en/valuation.json` and `zh-CN/valuation.json`:**
- Entire `trackedIndex` subtree (`trackedIndex.empty`, `trackedIndex.cols.*`, `trackedIndex.footnote`, `trackedIndex.staleAsOf` [replaced by `benchmarks.staleAsOf`], `trackedIndex.seeD1`).
- `sections.benchmarkTitle` and `sections.benchmarkHint` (replaced by `sections.coreBenchmarksTitle` and `sections.coreBenchmarksHint`).
- `d1.refresh`, `d1.refreshing`, `d1.show`, `d1.hide`, `d1.summaryGate`, `d1.summaryRecheck`, `d1.title`, `d1.subtitle`, `d1.loading`, `d1.csi.title`, `d1.hsi.title`, `d1.hsi.note`, and `d1.cols.{index,percentile,sample,dca,asOf,manual}` (verify zero remaining callers across `ux-command-center/` via `grep` before removing).

**`errors.json` (`en` & `zh-CN`):**
- Keep every existing key under `errors:valuation.*` and `errors:valuation.d1.*` 100% intact.

### 4.2 `PctText` D1 Contract, Number Precision & Currency Rules

- **D1-Aware `PctText` (`valuationShared.tsx`) — No False `"Accumulating"`**:
  - When `snap.percentile_method === 'd1'`:
    1. If `snap.percentile_value != null`: **always render the 2-decimal percentile** regardless of `snap.pct_years`! Specifically, if `snap.pct_years != null && snap.pct_years > 0`, render `t('percentileYears', { pct: pct2(snap.percentile_value), years: Math.round(snap.pct_years) })`; if `snap.pct_years == null` (e.g., a manual-only D1 override where `auto` is `null`), render `pct2(snap.percentile_value)` directly (`55.50%`).
    2. If `snap.percentile_value == null`: render `<Missing why={reason(snap.d1_not_in_use_reason)} />` (`— <localized reason>`, including `d1_unavailable`), **never** `"Accumulating"`.
  - When `snap.percentile_method !== 'd1'` (standard holdings, non-D1 benchmarks, non-D1 watchlist items): keep existing `< 1 year → Accumulating` behavior.
- **Multiples (`pe_ttm`, `pb_ratio`) in `CoreBenchmarksSection`**: Always 2 decimals via `num2(val, lang)`. Unknown/unpopulated values (`S&P500` PB, `Nasdaq100` PB, Hang Seng PB) render `'—'`, never `0`.
- **Currency Contract**: Anchor `price`, `denominator.value`, and `target_price` remain native-currency figures via `useNativeMoney()` (`'—'` when `price_currency` is `null`); `USD/CNY` footer reads stored `macro.usd_cny`.

---

## 5. Verification & Regression Test Plan

*(Tests, fixtures and comments use synthetic codes such as `"000001"` or `"DEMO_SSE50"`.)*

### 5.1 Backend Tests (`pytest`)

1. **`tests/services/valuation/test_collector.py`**:
   - Assert `3033.HK` is collected via `HK_BENCHMARK_PROXIES` with `row_kind == "tracked_index"`, `asset_class == "HK_INDEX"`, and `linked_ticker is None`.
   - Assert parent-index proxy mapping in `FUND_TO_INDEX_MAP` deduplicates by `index_name` (1 CSIndex fetch for `上证50` per `refresh_all()` even when multiple feeder codes map to `上证50`) and sets `linked_ticker` to the held feeder code when there is one.
   - Assert `_collect_tracked_us_index` keeps `pb_ratio` as `None` (`"pb_ratio" not in metrics or metrics["pb_ratio"] is None`) even when `fetch_yfinance_us_stock` returns a non-null ETF vendor `pb_ratio` (`1.72`).
2. **`tests/services/test_watchers_valuation_reviews.py`**:
   - A held feeder fund (synthetic code) is judged by its parent index: `live_state == "triggered"`, `trigger_source == "valuation_high"` when that index is `HIGH`, whatever the signal of an unrelated benchmark such as `3033.HK`.
3. **`tests/api/test_valuation_routes.py`**:
   - Verify `connect_writable_with_retry` + guaranteed `close()` on `read_only=True` connectors across `POST /valuation/refresh` (`200 OK`, `429 rate_limited`, and raised exception), `PUT /valuation/reference/{ticker}/{metric}`, `DELETE /valuation/watchlist/{ticker}`, and `POST /valuation/watchlist` (including verifying `_backfill_cn_index_history_task` closes its writable connection after inserting history).

### 5.2 Frontend Tests (`Vitest`)

1. **Update `ux-command-center/tests/valuation-d1-panel.test.tsx`**:
   - Trigger top-level `/Refresh Data/` button; keep `data-testid="d1-panel"` and `<tbody data-testid="d1-source-...">` assertions intact, including `"Automatic: no value yet"`, expired-manual pill when `auto` is `null`, 45-day `hsi_month_end`, `D1NearLines` per-target `[Fetch again]`, `CalendarCheck`, manual override & anchor modals, and bilingual error texts (including `d1.reason.d1_unavailable`).
   - Update watched `CN_INDEX` test: verify a watched D1 `CN_INDEX` row renders its 2-decimal percentile (including manual-only `pct_years: null` → `55.50%`, and `percentile_value: null, d1_not_in_use_reason: 'd1_unavailable'` → `— index valuation service unavailable`, never `"Accumulating"` and never `"See Core Index Valuation above"`).
2. **Update `ux-command-center/tests/valuation-export.test.tsx`**:
   - Verify CSV rows follow **exact page order** (Core Indexes & Market Benchmarks → Holdings → Watchlist) and match §3.4's column contract: CSI rows export `Signal = veto_gate` and 2-decimal percentiles (or blank + reason when `in_use === null`), Hang Seng exports 2 unmerged rows with each source's own veto-line signal (`pass` / `vetoed` / `incomplete`), and `"See Core Index Valuation above"` is gone.
3. **Add `ux-command-center/tests/valuation-consolidation.test.tsx`**:
   - **Single Refresh Button & Sequential Ordering**: Assert 1 refresh button; use a deferred promise on `POST /valuation/d1/refresh` to prove `POST /valuation/refresh` does not start until D1 resolves, and verify the `"up to 5 minutes"` phase notice renders during Step 1.
   - **Mocked HTTP `409`, `429`, `200 + status: "error"`, and D1-Only Inline Retry**: Using mocked HTTP `fetch` responses (not `new Error('429')`), verify Step 2 `HTTP 409`, Step 2 `HTTP 429` (`{ detail: "rate limit: 3 refreshes per day" }`), and Step 2 `HTTP 200` with `{ status: "error", refreshed_count: 0, failed: [{ ticker: "all", error: "boom" }] }` each render their exact error message (never `"Refreshed 0 items"`); verify D1-only `[Force re-fetch index valuation]` appears after `skipped`, `partial`, and `503` D1 runs and sends only `POST /valuation/d1/refresh` `{ force_refresh: true }`.
   - **Queued Save During Active Refresh**: While a deferred refresh is in flight, save an `AnchorModal` (or `D1ManualModal`) form; assert `"Anchor saved."` shows immediately and the queued `{ targets: ['anchors'] }` + reload fires once the active refresh completes.
   - **Unified Semantic `<table>`, Zero Duplicate CSI, Principle 5 HSI & US PB `'—'`**: Assert 1 `<table>` inside `d1-panel` containing 5 CSI rows (enriched with PB & `Linked 000001`), 2 unmerged `<tbody data-testid="d1-source-...">` Hang Seng groups with paired `d1-hsi-gate` & `d1-hsi-pause`, and Group 3 benchmarks (`3033.HK` unlinked, `S&P500` PE `27.84` and PB `'—'`).

### 5.3 Mandatory Quality & Release Gates

```bash
# 1. Static architecture, i18n, button-handler & mark_dirty [k] ratchets
bash scripts/verify.sh

# 2. Explicit ≤ 400-line check for frontend files (verify.sh [e] only scans src/)
wc -l ux-command-center/pages/Valuation.tsx ux-command-center/components/valuation/*.ts*

# 3. Backend unit, watcher & route suites
.venv/bin/pytest tests/services/valuation/ tests/services/test_watchers_valuation_reviews.py tests/api/test_valuation_routes.py -q

# 4. Frontend TypeScript, Vitest (including ratio-management suites) & production build
cd ux-command-center && npx tsc --noEmit && npx vitest run tests/valuation-d1-panel.test.tsx tests/valuation-export.test.tsx tests/valuation-consolidation.test.tsx tests/ratio-management.test.tsx tests/ratio-management-regressions.test.tsx && npm run build

# 5. Dangling-link check
.venv/bin/python scripts/check-dangling-links.py
```

- **Bilingual Visual Smoke Verification**: Load `http://localhost:5003/valuation` in `en` and `zh-CN` (`./dev.sh start`) and verify single refresh button, unified semantic benchmark `<table>`, Valuation Anchors card, Holdings (including ratio-managed sub-table), Watchlist, and zero raw i18n keys.

---

## 6. Spec Notes & Validation Checklist

### 6.1 Spec Supersession Notes

- When the frontend implementation lands, add a 1-line supersession banner above Sections `D.1`, `D.2`, and `D.5` item 2 of `docs/api-specs/valuation-d1-engine.md` pointing to `docs/api-specs/valuation-consolidation.md` (Sections A, B, C, E, and F of `valuation-d1-engine.md` remain authoritative for the D1 engine and endpoints).

### 6.2 Validation Checklist

**Backend Validation:**
- [ ] All four write routes in `src/api/routes/valuation.py` (plus `_backfill_cn_index_history_task`) use `connect_writable_with_retry`, close writable handles in `finally:` / context managers, and retain `mark_dirty()` in each `async def` route body (`verify.sh [k]` clean)
- [ ] `collector.py` resolves feeder funds through their parent index (1 fetch per unique index), decouples `3033.HK` (`linked_ticker = None`), and keeps `pb_ratio = None` on `S&P500` & `Nasdaq100`
- [ ] `valuation_reviews` opens a live `triggered / valuation_high` decision for a held feeder fund when its parent index is `HIGH`

**Frontend & i18n Validation:**
- [ ] Every file in `pages/Valuation.tsx` and `components/valuation/*.ts*` verified `≤ 400` lines via `wc -l` and registered in `ux-command-center/i18n-converted-files.json` (retired files removed)
- [ ] `d1Parts.tsx`, `d1Types.ts`, and `typedNumber.ts` exports 100% preserved for `CockpitValuationCard` and all non-valuation callers
- [ ] Single `Refresh Data` button runs sequential `D1` → `snapshots`, checks HTTP status via `ValuationRefreshError.status`, treats `200 + status: "error"` as failure, offers D1-only retry on `skipped`/`partial`/failed D1 runs, and queues follow-up reloads on modal saves during active refresh
- [ ] Single semantic `<table>` inside `data-testid="d1-panel"` renders 5 CSI rows, 2 unmerged `<tbody data-testid="d1-source-...">` Hang Seng sources with paired governance, and Group 3 benchmarks (`S&P500` PB `'—'`) at 2-decimal multiples
- [ ] `PctText` handles `percentile_method === 'd1'` (including `pct_years === null` manual rows and `d1_unavailable` / `not_in_use_reason` null rows) without false `"Accumulating"`
- [ ] CSV export outputs rows in exact page order matching §3.4's column-by-column contract
- [ ] Unused `trackedIndex.*`, `sections.benchmark*`, and collapsible `D1Panel` i18n keys retired cleanly; `d1.reason.d1_unavailable` added in `en` and `zh-CN`
- [ ] `verify.sh`, `pytest`, `tsc --noEmit`, `vitest` (incl. `ratio-management*.test.tsx`), and `npm run build` all exit `0`
- [ ] Bilingual (`en` + `zh-CN`) `/valuation` smoke screenshots verified on `localhost:5003`
