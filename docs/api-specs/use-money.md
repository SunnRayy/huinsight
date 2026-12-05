# use-money: the frontend reporting-currency switch (Program DCY WS-6)

> Status: **Accepted 2026-12-04.** Proposed 2026-12-02 (Fable); lead accepted L1–L7 as recommended. The owner ruled: O1 a new goal defaults to the view currency; O3 "in … terms" labels only in the USD view; O2 glossary rows used as written until the owner rules them in one pass at the 6-5 localhost check.
>
> Plan: `docs/archive/2026-11-17-dual-currency-program.md` §2.5 ("Frontend", "Text outputs"), WS-6 row (:234),
> acceptance 5–7 (:248–252). Contracts this spec consumes, unchanged: `reporting-currency.md` A1, A2, A4–A6 and
> Section B; `money-conversion-layer.md` §A9; `field-renames-cny.md` (rows 1–32, A4 kept names);
> `returns-in-usd.md` A1.5, A4.3; `goals-target-currency.md` G2, G3, G8, G10 item 6, G11;
> `fx-effect.md` A9.16, A10; `text-outputs-currency.md` T2, T3–T9, T11, T16, T18 (O1–O5).
> Briefs: `docs/archive/2026-11-17-dcy-worker-briefs.md`, section "WS-6".

Line numbers are HEAD `1dcd5bbe` (2026-12-02). Files the open 5e-2b session edits (`PipelinePanel.tsx`,
`AssetAudit.tsx`, `TierAudit.tsx`, `types.ts`, `taxonomy-pages.test.tsx`) will shift: grep before editing.

---

## 0. What exists, what this spec adds

**Exists (WS-5a to WS-5e):**
- Every money endpoint answers in the served currency R (CNY or USD) when asked. 39 `MONEY_ENDPOINTS` rows are
  `usd_ready=True` today; 45 when WS-5e ends (`tests/api/money_endpoints.py:48-99`, briefs "Done when (WS-5e)").
- The envelope: body keys `reporting_currency`, `fx_rate`, `fx_as_of`, `currency_meta` on object bodies; headers
  `X-Reporting-Currency`, `X-FX-Rate`, `X-FX-As-Of` on every non-error response of an envelope route, the only
  carrier for array bodies (`reporting-currency.md` A5). CORS exposes them (`src/api/main.py:253-254`).
- `authFetch` and `createAuthSSE` pass every `/api/` URL through `withCurrencyParam`
  (`src/services/authFetch.ts:17`, `:36`; `src/services/reportingCurrency.ts:25-52`). Nothing calls
  `setRequestCurrency`, so no request carries `currency=` and the backend serves the stored profile (NULL → CNY).
- `GET/PUT /settings/reporting-currency` (`src/api/routes/settings.py:2241-2280`), body
  `{reporting_currency, stored, requested_from, supported, usd_rate_available}` (`reporting-currency.md` A2).
  The frontend has no function for it.
- The frontend toggle is display-only: `useCurrency` (`src/context/useCurrency.tsx`, 129 lines) keeps the choice in
  localStorage `uis-reporting-currency` (:17), fetches `/market/fx-rate` (:70) and divides CNY by the rate in
  `convertFromCNY` (:97-100). Every API module returns `res.json()` and drops the headers.

**This spec adds:** how a page learns a response's served currency (U1); one formatter, `useMoney`, bound to it
(U2); the real switch (U3); the removal of every divide-by-rate path (U4); unknowns as "—" with a reason (U5);
labels (U6); i18n (U7); charts (U8); the renamed and added fields pages must read (U9); page groups for parallel
workers (U10); tests (U11).

**Out of scope:** backend changes (none needed; L4 is the one exception the lead may choose), the integrity checks
and dead-code deletion of WS-7 (`dual-currency-integrity.md`), number formatting of non-money figures (quantities,
prices, percentages that do not depend on the currency, token counts, LLM cost in USD, dates).

---

## U1. How a page learns the served currency

**U1.1 New module `ux-command-center/src/services/servedCurrency.ts` (< 120 lines, no React).**

```typescript
export type ServedReason = null | 'endpoint_not_converted' | 'rate_unavailable' | 'cny_by_design';
export interface Served {
  currency: 'CNY' | 'USD';      // what the figures of this response are in
  fxRate: number | null;        // X-FX-Rate / fx_rate: today's USD/CNY of the request
  fxAsOf: string | null;        // X-FX-As-Of / fx_as_of
  fxBasis: string | null;       // currency_meta.fx_basis (object bodies only), else null
  requested: 'CNY' | 'USD' | null;  // getRequestCurrency() when the request was sent
  reason: ServedReason;         // currency_meta.reason (object bodies only), else null
  known: boolean;               // false: no envelope found (non-envelope route, test mock)
}
export const CNY_UNKNOWN: Served;      // {currency: 'CNY', …, known: false}
export const STORED_CNY: Served;       // {currency: 'CNY', reason: 'cny_by_design', known: true}
export function withServed<T>(res: Response, data: T): T;   // tags data (object or array), returns it
export async function readServed<T>(res: Response): Promise<T>;  // = withServed(res, await res.json())
export function servedOf(data: unknown): Served;            // the tag, or CNY_UNKNOWN
export function sameServed(a: Served, b: Served): boolean;  // currency equal and both known
```

Rules:
1. **Source order.** Header `X-Reporting-Currency` first (present on object and array bodies of every envelope
   route); body `reporting_currency` second; neither → `CNY_UNKNOWN`. `fxRate`/`fxAsOf` the same way.
   `reason` and `fxBasis` only from `currency_meta` (headers carry neither).
2. **Tag with a module-level `WeakMap<object, Served>`**, never a property on the data. Bodies keep their shape,
   `JSON.stringify` and vitest `toEqual` are unaffected, test mocks need no change. A `null` or primitive body is
   not tagged (`servedOf` → `CNY_UNKNOWN`).
3. **A copy loses the tag.** `[...arr].sort()`, `.map`, `{...obj}` return untagged values. A page reads
   `servedOf(resp)` **right after the await** and keeps it in state next to the data
   (`setServed(servedOf(resp))`). An API function that repacks a body (`portfolio.ts:30-44`
   `getCompassAllocation` returns `{rows, meta}`) tags what it returns: `return withServed(res, {rows, meta})`.
4. **Requested ≠ served.** When `requested` is `'USD'` and `currency` is `'CNY'`, the block shows the note of U6.3.
   For array bodies the reason is not known (no header carries it): the note uses the generic wording.
5. **Missing envelope in development.** `servedOf` on an untagged value logs one `console.warn` per call site
   (`import.meta.env.DEV` only) so a forgotten `readServed` is visible; production stays silent.
6. **Which API functions change.** Every function of `src/services/api/*.ts` that reads a route of
   `MONEY_ENDPOINTS`, `CNY_BY_DESIGN` or the text outputs replaces `return res.json()` with
   `return readServed(res)` (or `withServed` when it repacks). Map (HEAD):

| Route(s) | Function file:line |
|---|---|
| `/dashboard/kpi` | `core.ts:69` |
| `/dashboard/allocation`, `/compass/summary`, `/compass/allocation`, `/compass/markdown`, `/wealthos/assets`, `/wealthos/summary` | `portfolio.ts:11, 17, 34, 47, 53, 59` |
| `/performance/history`, `/risk/metrics`, `/risk/correlation`, `/performance/summary`, `/performance/returns` (×2), `/performance/lifetime-bridge`, `/performance/fx-effect`, `/fx-effect/series`, `/performance/gains`, `/performance/by-class`, `/performance/risk-metrics`, `/performance/movers` (×2) | `performance.ts:46, 60, 70, 86, 92, 179, 117, 124, 129, 147, 163, 201, 206, 217` |
| `/north-star/panel`, `/flows/unclassified`, `/unforced-errors` (GETs), `/flows/classified`, `/contributions` | `north-star.ts:14, 37, 56-124 (GETs only), 133, 171` |
| `/attribution/monthly`, `/asset/{id}`, `/summary` | `attribution.ts:18, 38, 48` |
| `/balance-sheet/*`, `/income-expense/*`, `/analytics/projection(/defaults)`, cash-flow trends and forecast, `/analytics/goals`, `/goals/{id}/probability` | `financials.ts:13, 17, 28, 32, 43, 49, 53, 57, 61, 88` |
| `/forecast/levers` | `forecast.ts:17` |
| `/operations/portfolio-audit`, `/asset-class-audit`, `/asset-case-file`, `/sync-history/{id}`, `/pipeline` | `management.ts:33, 39, 45, 57, 63` |
| `/taxonomy/audit` | `taxonomy.ts:89` |
| `/settings/sources/health` | `settings.ts:120` |
| `/audit/v2/*` | `market.ts:85-105` |
| `/reviews/value-trap/{id}/context` | `value-trap.ts:77` |
| `/ai-advisor/context/preview`, `/context/render`, `/brief/latest`, `/review/latest`, `/analyze*` | `ai-advisor.ts:44, 54, 66, 112, 230-264` (group 4b only, after 5e-4/5e-5) |

Not changed: `/market/fx-rate` (`market.ts:21, 42`, a rate, read by the provider), POST/PUT/DELETE functions whose
response is not displayed as money, `downloadAiContext` (`market.ts:67-69`, a file; its text states R itself,
`text-outputs-currency.md` T12).

**U1.2 Arithmetic across two responses.** A figure computed in the page from two responses is known only when
`sameServed(a, b)`; otherwise it is unknown with reason `currency_mismatch` (U5). Sites at HEAD:
- `pages/Dashboard.tsx:209` `delta30d = kpi.net_worth − baseline.value` (kpi vs `/performance/history`), and
  `:210` `pct30d`.
- `pages/dashboard/HeroKpis.tsx:110-112` months of cash = kpi `cash_available` ÷ cash-flow `trends.avg_expense`.
- `pages/Analytics.tsx:171` goal progress = `live.current_amount ÷ target_amount` (replaced by `progress_pct`, U9).
- `pages/IncomeExpense.tsx:154-160` averages over `history` months (one response; U5.3 rule).
With the remount of U3.4 both responses of a page are fetched after the same switch, so a mismatch means a race;
the rule keeps it from ever printing a wrong number.

---

## U2. `useMoney` and `MoneyValue`

**U2.1 New file `ux-command-center/src/utils/useMoney.tsx` (< 200 lines).**

```typescript
export type UnknownReason = 'missing_rate' | 'missing_native' | 'rate_unavailable' | 'computation_failed'
  | 'not_computed' | 'foreign_column_unpaired' | 'ledger_sibling_unpaired' | 'no_snapshot_date'
  | 'column_not_converted' | 'currency_mismatch' | string;
export interface FmtOpts { decimals?: number; compact?: boolean; signed?: boolean;
  signStyle?: 'inline' | 'prefix'; }
export interface Money {
  served: Served; currency: 'CNY' | 'USD'; symbol: '¥' | '$';
  currencyName: string;                       // t('common:money.currencyName.CNY|USD')
  str(v: number | null | undefined, o?: FmtOpts): string;            // null/undefined/NaN → '—'
  node(v: number | null | undefined, reason?: UnknownReason | null, o?: FmtOpts): JSX.Element;
  axis(v: number): string;                    // compact, for chart axes (U8)
  inTerms: string | null;                     // "in USD terms" when currency ≠ 'CNY' (O3), else null
}
export function useMoney(served: Served): Money;
export function useNativeMoney(): (v: number | null | undefined, code: string | null, o?: FmtOpts) => string;
```

- `str` wraps `formatMoneyStr(v, lang, {symbol, …})` (`src/utils/formatMoney.ts`). Grouping and decimals follow
  the UI language; the symbol follows the served currency; the two axes stay independent (`format.tsx:66-69`).
  The symbol is a prefix with no space and compact magnitudes are locale-derived (glossary conventions,
  `docs/i18n-glossary.md:136-147`). Default `signStyle` is `'inline'`, as `formatCNY` (`format.tsx:47`); the
  Dashboard family passes `'prefix'`, as `makeFmtCNY` does today (`HeroKpis.tsx:33`), so its output is unchanged.
- `node` renders `<span className="money-value">…</span>` (the demo-mode blur class). For an unknown value it renders
  `<MoneyValue>` (U2.2).
- `useMoney(STORED_CNY)` is the formatter for stored CNY records (CNY by design, U6.2).
- `useNativeMoney()` formats a per-row native amount with that row's currency: symbol map `CNY ¥`, `USD $`,
  `HKD HK$`; any other code → `CODE ` prefix with a space. It moves `DecisionsLogTable.tsx:27-28`'s local map
  into `formatMoney.ts` as `symbolFor(code)`.

**U2.2 New component `ux-command-center/components/MoneyValue.tsx` (< 60 lines).** Props `{value, reason, money,
opts?}`. Known → `money.str(value, opts)` in a `money-value` span. Unknown → `—` (`EMPTY_VALUE`,
`formatMoney.ts`) followed by the design-system `InfoTip` (`ux-command-center/design-system/curated/components/InfoTip`,
re-exported by `components/operations/`) with `t('common:money.unknown.<reason>')`, falling back to
`common:money.unknown.generic`. Never `¥0`, `$0`, `0` or `NaN`.

**U2.3 What `useMoney` does not do.** It never converts. There is no rate in the frontend except the rate note
of U3.5 and the goal labels of U6.4, which print a rate the backend served.

---

## U3. The switch

**U3.1 Provider rewrite, `src/context/useCurrency.tsx`** (same file and export names; about 130 lines after).
- On mount, in parallel: `SettingsAPI.getReportingCurrency()` (new, `GET /settings/reporting-currency`) and the
  existing `/market/fx-rate` fetch (:69-87, kept for the rate note).
- **One-time carry-over** (`reporting-currency.md` A1): when the GET answers `stored: null` and localStorage
  `uis-reporting-currency` is `'USD'`, PUT `USD` once. After the GET (and the PUT, if any) remove the key whatever
  the outcome. The key is never written again.
- State: `currency` = the GET's `reporting_currency` (CNY until it answers); `usdAvailable` = `usd_rate_available`.
  After the GET: `setRequestCurrency(currency)` (**only from session 6-5**, L3).
- `setCurrency(c)`: PUT `{reporting_currency: c}`; on 200 → `setRequestCurrency(c)`, state, `switchEpoch + 1`; on
  error → state unchanged, `switchError` set (shown under the control). USD is disabled while
  `usdAvailable === false`, with the existing reason texts (`common:currency.rateUnavailable.*`).
- Context type after: `{currency, setCurrency, switchEpoch, switchError, usdAvailable, rateStatus,
  rateUnavailableReason, rateIsStale, rateAsOf, usdCnyRate}`. `usdCnyRate` stays only for the rate note.
  `convertFromCNY` and `currencySymbol` are removed in session 6-5 (U4). `CNY_ONLY` (:113-123) keeps the test
  fallback with the new fields.
- New in `src/services/api/settings.ts`: `getReportingCurrency()` and `putReportingCurrency(c)`, typed
  `ReportingCurrencySetting` in the group-1 block of `types.ts`.

**U3.2 Sidebar** (`components/Layout.tsx:48`, `:216-232`) and **Settings** (`components/settings/CurrencyCard.tsx:7`)
call the new `setCurrency`; disabled state and reason unchanged; the rate note drops "approx" (U7.2).

**U3.3 `withCurrencyParam` is unchanged.** An explicit `currency=` in a URL still wins (`reportingCurrency.ts:47`).

**U3.4 Refetch on a switch: remount.** `App.tsx`: `<Suspense key={switchEpoch} …>` around `<Routes>` (L2). Every page
unmounts and fetches again with the new `currency=`; tabs and filters held in the URL survive; unsaved form state
does not (the switch is rare and sits outside any form). `switchEpoch` changes only on a successful PUT, so the
start-up GET causes no second fetch.

**U3.5 Rate note.** Layout and CurrencyCard keep `1 USD = {{rate}} CNY · as of {{date}}` from `/market/fx-rate`.
When a response's `fxBasis` is `config_fallback`, the block it belongs to shows "configured rate, not a market rate"
(O5 string; `reporting-currency.md` A6).

---

## U4. Removal of the divide-by-rate paths (callers by file:line)

Order: sessions 6-1 to 6-4 move every caller to `useMoney`; session 6-5 removes `convertFromCNY`,
`currencySymbol` and the remaining helpers' callers, then turns the request currency on. WS-7 deletes the helpers
that have no caller left (`dual-currency-integrity.md` I7).

| Helper | Definition | Callers (HEAD) → replacement |
|---|---|---|
| `convertFromCNY`, `currencySymbol` | `useCurrency.tsx:97-102` | `HeroKpis.tsx:103,106`; `AllocationCard.tsx:34-35`; `DashboardCards.tsx:151-152`; `NetWorthTrend.tsx:27-28,31`; `Compass.tsx:105,143-144`; `MonthlyAttribution.tsx:127,146-156,331-340`; `CashFlowClassification.tsx:157,163-172`; `ContributionsRSU.tsx:116-117,127,240`; `FanChart.tsx:71-72,81,184,213`; `format.tsx:84-90` → `useMoney(served)` of the block's response |
| `useFormatCurrency` / `useFormatCurrencyStr` | `format.tsx:72-93` | `Performance.tsx:53` (and its ~25 uses :193-673); `BalanceSheet.tsx:34`; `ReturnsTab.tsx:11`; `LifetimeBridge.tsx:10`; `AnswerSection.tsx:99`; `ContributionsRSU.tsx:126`; `AdvancedSimulation.tsx:30`; `WhereToFocus.tsx:83`; `ReturnsInputs.tsx:182` → `useMoney` |
| `formatCNY` (always ¥) | `format.tsx:55` | `WealthOS.tsx:131-338` (12 sites); `IncomeExpense.tsx:248-251,312-315,382`; `Analytics.tsx:200,204,209`; `TierAudit.tsx:160,200,227,248`; `AssetAudit.tsx:273`; `DataSourceManager.tsx:462`; `SourceHealthDashboard.tsx:154` → `useMoney(served)`, or `useMoney(STORED_CNY)` for the last two |
| `fmtCNY` (operations, ¥ default) | `formatMoney.ts:264-270`, re-export `components/operations/index.ts:19` | `Audit.tsx:138,174`; `AssetAudit.tsx:87,348`; `AssetClassAudit.tsx:99,174`; `TransactionBrowser.tsx:359` → `useMoney` (`Audit.tsx:138` `db_value`: `STORED_CNY`; `TransactionBrowser.tsx:359`: `useNativeMoney` with `selected.currency`) |
| `makeFmtCNY`, HeroKpis `fmtCNY` | `HeroKpis.tsx:26-58` | `HeroKpis.tsx:106`; `AllocationCard.tsx:35`; `DashboardCards.tsx:152,257`; `NetWorthTrend.tsx:28,88-90` → `useMoney(served).str(v, {compact, signed, signStyle: 'prefix'})` |
| local formatters with a literal `¥` | — | `IncomeExpense.tsx:62` `fmtStr`; `MistakesTable.tsx:38` (`symbol: '¥'`); `AssetCaseFile.tsx:346`; `Compass.tsx:146` (symbol map), `:189` (markdown); `fxEffect.ts:35` `formatFxAmount`; `ContextBlocks.tsx:16-18`; `DashboardCharts.tsx:124` (axis default `¥…M`); `BalanceSheet.tsx:173` (tooltip); `ImportWorkbench.tsx:341,345` (`toLocaleString`, no symbol) → `useMoney` / `STORED_CNY` / `useNativeMoney` as U10 lists per file |

Grep that must be empty after 6-5 (outside tests, `formatMoney.ts`, `useMoney.tsx` and the list of CNY-by-design
sites in U6.2): `convertFromCNY|currencySymbol|useFormatCurrency|formatCNY\(|makeFmtCNY|symbol: '¥'|` + "`¥\$\{`".

---

## U5. Unknowns

**U5.1 Rule.** A `null` money field renders `—` with a reason tooltip, never `$0`, `¥0` or `0`. The reason is the
field's sibling `*_reason` key when the body has one (`currency_reason`, `total_value_reason`,
`current_value_reason`, `current_market_value_reason`, `market_value_reason`, `est_cost_in_view_reason`,
`target_in_view_reason`, `progress_reason`, `forecast_reason`, `unknown_reason`, `unavailable_reason`,
`price_reason`, `twr_unavailable_reason`, `fx_effect_reason`), else the block's reason, else `generic`.
`fxEffect.ts` keeps its own `KNOWN_REASONS`/`fxReasonKey` for the currency-effect reasons (`balance_only`,
`start_before_history`, `not_included_unseparable`, `constant_value`, …) in the `performance` namespace.

**U5.2 Reasons and tooltip text** (new `common:money.unknown.*`; EN / zh-CN; all proposals, added to the glossary
marked ⚠, O2):

| Key | EN | zh-CN |
|---|---|---|
| `missing_rate` | No exchange rate is stored for this date. | 该日期没有已存储的汇率。 |
| `missing_native` | The amount in the asset's own currency is not stored. | 未存储该资产的原币金额。 |
| `rate_unavailable` | No USD/CNY rate is stored, so amounts are shown in CNY. | 未存储美元兑人民币汇率，金额以人民币显示。 |
| `computation_failed` | This figure could not be computed. | 该数值无法计算。 |
| `not_computed` | Not yet computed in this currency. | 尚未按该币种计算。 |
| `foreign_column_unpaired` | A workbook column in another currency has no matching column to convert from. | 工作簿中一列其他币种数据没有可用于折算的对应列。 |
| `ledger_sibling_unpaired` | A ledger line in another currency has no matching line to convert from. | 一条其他币种的账目没有可用于折算的对应条目。 |
| `no_snapshot_date` | The workbook snapshot has no date, so no rate applies. | 工作簿快照没有日期，无法确定汇率。 |
| `column_not_converted` | A workbook total or ratio column; it is not converted. | 工作簿合计或比率列，不做折算。 |
| `currency_mismatch` | Two figures came back in different currencies. Reload the page. | 两个数值的币种不一致，请刷新页面。 |
| `generic` | Value unknown. | 数值未知。 |

`rate_unavailable` is also a block note (U6.3), not only a tooltip. `cny_by_design` is a label (U6.2), not an unknown.

**U5.3 Averages (the owner, O4 of `text-outputs-currency.md`).** An average over a window is unknown while any month in
the window is unknown, with the first unknown month's reason. Served averages already follow it (`trends.avg_*`,
T5). The page-computed averages of `IncomeExpense.tsx:154-160` must follow it too: any month in `filteredChartData`
whose source month carries `currency_reason` → all four averages `null` with that reason.

**U5.4 Fabricated zeros to remove (failure class #7).**
- `HeroKpis.tsx:110` `avg_expense ?? 0` and `:111` `cash_available ?? 0` → months of cash unknown (`—`) when either
  is null or the two responses differ (U1.2).
- `MonthlyAttribution.tsx:336` `fxUnknown ? 0 : …` in the waterfall → the FX bar is left out and the chart notes
  "not separated" (the existing `fx_effect` NULL wording, glossary row "not separated").
- `MonthlyAttribution.tsx:331-340` `r.mv_start || 0` and `totals.* ` passed through `convertFromCNY` → read the served
  values; a null total is a missing bar, never 0.
- `Analytics.tsx:171` `liveCurrent / g.target_amount` across currencies → `progress_pct` (U9).
- `DataSourceManager.tsx:380` `h.net_value_cny ?? 0` in a sum → the total is unknown when any reader's value is null.

---

## U6. Labels

**U6.1 "in USD terms".** Percentages that depend on the currency carry `money.inTerms` ("in {{currency}} terms" /
"按{{currency}}计") next to the figure or in the card subtitle, in the USD view (O3 for the CNY view):
- Performance: TWR, XIRR, period returns, ytd/1y (`Performance.tsx` returns tab and overview cards;
  `ReturnsTab.tsx`), and the risk metrics (`/performance/risk-metrics`).
- Risk Matrix: volatility, Sharpe, Sortino, Calmar, max drawdown (`/risk/metrics`). The correlation card says
  "in CNY terms" in both views (`returns-in-usd.md` A4.3; L4).
- Analytics/forecast: projection `return_currency` ("in USD terms" when `return_currency` is USD), the levers'
  return row, the North Star panel's return assumption.
- Not labelled: shares and allocation percentages, drift, price-only per-asset returns (identical in both views,
  `returns-in-usd.md` C9), the fixed 3% risk-free label (already stated).

**U6.2 "CNY by design" (stored records, the owner O1 of `text-outputs-currency.md`).** Formatted with `STORED_CNY`; one
note per block, not per figure: "Stored at sync, in CNY" / "同步时存储，人民币" for a stored figure inside a converted
page, "Audit pages show the stored CNY values" / "审计页面显示存储的人民币数值" as a page note. Sites:
- `/operations/pipeline` `last_run.net_worth_after`; `/operations/portfolio-audit` the fields in its
  `cny_by_design_fields` (`source_reconciliation[].db_value`, `.prior_value`, `integrity_grouped[].fails[].actual`,
  `.thr`, `sync_changelog[].detail`): the page reads `cny_by_design_fields` from the body instead of hardcoding.
  Pages: `PipelinePanel.tsx`, `Audit.tsx:138` (and the changelog/integrity blocks).
- The 8 `CNY_BY_DESIGN` routes (`money_endpoints.py:135-144`): `ImportWorkbench.tsx:341,345` (sync-history detail),
  `SourceHealthDashboard.tsx:154` and `DataSourceManager.tsx:462` (sources health), the `/audit/v2/*` and
  `/integrity/*` views in `Audit.tsx`.
- Stored inputs, CNY by name (`field-renames-cny.md` A4): manual P&L (`LogPnlDialog.tsx:190-191`, the
  `staleWarning` stays ¥), flow corrections and FlowReview estimates (`FlowReviewCard.tsx:77`,
  `ReturnsInputs.tsx:182,213`), the mistake's `est_cost_cny` (U6.4).

**U6.3 Requested USD, served CNY.** A block whose `served.requested === 'USD'` and `served.currency === 'CNY'` shows
`common:money.servedCny` ("Shown in CNY: {{reason}}" / "以人民币显示：{{reason}}"), reason text from U5.2
(`rate_unavailable`) or `endpoint_not_converted` ("not yet available in USD" / "暂不支持美元"), or nothing after the
colon for an array body. After WS-5e no money route should answer `endpoint_not_converted`; the smoke counts it
(U11.3).

**U6.4 Per-record wording (strings from the owner's O5 and G10, in the glossary or added there marked ⚠).**
- Amount chip on the Dashboard (`FxHero.tsx:99-101`): "Amounts in {{currency}}" / "金额单位：{{currency}}" replaces
  "Displaying in USD (approx)" and "All portfolio values shown in CNY".
- Mistakes log in USD (`MistakesTable.tsx:38-46`): the cell shows `est_cost_in_view` and the tooltip
  "Cost as typed (CNY) · {{amount}} at the rate of {{date}}" / "录入金额（人民币）· 按{{date}}汇率折合{{amount}}";
  the form (`MistakeForm.tsx:106`) keeps "Estimated cost (¥)" (CNY as typed). `est_cost_in_view` null →
  `est_cost_in_view_reason`.
- Brief, review, analysis (group 4b): "Written in {{currency}}" / "以{{currency}}撰写" from `written_currency`
  (T11) beside the date; rows without it read CNY (T11).
- Goals (`goals-target-currency.md` G10 item 6, G11): "Goal currency" / "目标币种" on the selector beside the target
  amount; "Shown in USD at today's rate ({{rate}}, {{date}})" / "按今日汇率（{{rate}}，{{date}}）以美元显示" when
  `target_currency ≠ R` (rate and date from the response's `fx_rate`/`fx_as_of`); "Evaluated in CNY" /
  "按人民币评估" from `evaluation_currency` on Your Path and the levers.
- Loss-review context (`ContextBlocks.tsx:16-18,51`): `position.market_value` with `position.value_currency`
  (T7) through `useNativeMoney`; null → `market_value_reason`.
- Balance sheet and income and expense: `currency_reason` per snapshot/month (U5); keys in
  `columns_not_converted` render `—` with `column_not_converted`; the HKD-prefix bug at `BalanceSheet.tsx:14-18`
  (B22) is fixed in the same edit (T3.5).

---

## U7. i18n

**U7.1 Parameters.** Two interpolation parameters: `{{symbol}}` (`¥`/`$`, same in both languages) and
`{{currency}}` (`money.currencyName`: EN `CNY`/`USD`, zh-CN `人民币`/`美元`). In the CNY view every
parameterised string renders byte-identical to today (the EN-default test harness and `npm run i18n:check`
parity rely on it; Program BIL).

**U7.2 Existing strings, counted (EN line numbers; zh-CN mirrors each key).**

| # | Key (namespace:line) | Today (EN) | After | CNY view |
|---|---|---|---|---|
| 1 | `incomeExpense:19` `trends.axisThousands` | `¥{{value}}k` | `{{symbol}}{{value}}k` | same |
| 2 | `reports:69` `balanceSheet.…axisThousands` | `¥{{value}}k` | `{{symbol}}{{value}}k` | same |
| 3 | `performance:108` `returns.axisWan` | `¥{{value}}w` | key deleted; the axis uses `money.axis` (locale-derived compact, glossary :136-147) | changes (EN `¥1.2M` style) |
| 4 | `performance:62` `overview.fxEffectHint` | "…of USD assets are measured in USD and converted to CNY at today's USD/CNY rate…" | `{{foreign}}` and `{{currency}}` parameters (foreign = the other currency's name); zh `{{foreign}}资产…按{{foreign}}计量…` | same |
| 5 | `performance:362` `fxEffect.subtitle` | "…Positive = gain in CNY." | "…gain in {{currency}}." | same |
| 6 | `performance:397` `fxEffect.balanceOnlyNote` | "…Change in CNY…" | "…Change in {{currency}}…" (`fx-effect.md` :546) | same |
| 7 | `performance:403` `fxEffect.…total` | "Change in CNY" | "Change in {{currency}}" / "{{currency}}计变动" | same |
| 8–10 | `reports:106, 108, 109` `forecast.…targetCny, currentCny, monthlyInputCny` | "Target (¥)" etc. | "Target ({{symbol}})" etc.; the target's symbol is the goal's `target_currency` | same |
| 11 | `reports:146` `forecast.…monthlyContribution` | "Monthly Contribution ¥" | "Monthly Contribution {{symbol}}" | same |
| 12 | `reports:291` `compass.columns.deltaCny` | "Delta (CNY)" | "Delta ({{currency}})" | same |
| 13 | `operations:52` `assetClassAudit.col.valueCny` | "Value (CNY)" | "Value ({{currency}})" | same |
| 14–15 | `portfolio:24-25` `dashboard.…displayingUsd`, `displayingCny` | "Displaying in USD (approx)", "All portfolio values shown in CNY" | both deleted; `common:money.amountsIn` | changes (O5 wording) |
| 16–18 | `common:7, 8, 11` `currency.rateApprox*` | "approx · 1 USD = …" | "approx · " removed | changes |
| 19 | `common:40` `filters.demoModeTitle` | "Demo mode: blur ¥ amounts" | "Demo mode: blur amounts" | changes |
| 20 | `system:98` `currencyCard.description` | "Display-only conversion for all ¥ values…" | "Amounts are computed in the chosen currency, each at its own date's rate. Stored records stay in CNY." / "金额按所选币种计算，各自按当日汇率折算。已存储的记录保持人民币。" | changes |

20 keys per language, 40 entries. **Kept as they are** (CNY by design, CNY input, a rate, or not portfolio money):
`performance:219, 221` (flow correction input), `:388-394` (group names), `:411`, `:418`, `:424`, `:426`
(`{{value}}` formatted by the caller), `:430`, `:433`, `:442`, `:447`; `portfolio:26, 38, 39, 50, 186, 197`;
`reports:362` (form label, CNY as typed); `system:99-100` (the choice names "¥ CNY", "$ USD"), `:156`, `:416`,
`:470`, `:686`, `:765`, `:767`, `:780`; `common:9, 10, 14`; `valuation:92-93`; `aiAdvisor:67`.

**U7.3 New strings** (EN + zh-CN, 25 keys per language): `common:money.currencyName.{CNY,USD}` (2),
`money.unknown.*` (11, U5.2), `money.inTerms`, `money.amountsIn`, `money.servedCny`, `money.endpointNotConverted`,
`money.storedAtSync`, `money.auditStoredCny`, `money.configuredRate`, `money.writtenIn`, `money.costAsTyped` (9),
and in `reports:forecast` `goalCurrency`, `shownAtTodayRate`, `evaluatedIn` (3). Total touched: 45 keys per
language, which matches the plan's "about 45 strings per language".

**U7.4 Glossary.** Every new term goes to `docs/i18n-glossary.md` in the same commit, marked "⚠ needs owner
ruling" unless already ruled. Open ⚠ rows at HEAD: 27, lines 207–233 (Program DCY currency-effect terms, from
"Price effect (brokers and RSU)" to the lifetime-bridge `fx` line). WS-5e adds the six O5 strings (its "Done
when"); WS-6 adds U5.2's 11 tooltips, "in {{currency}} terms" / "按{{currency}}计", and the currency names. O2 asks
The owner to rule all of them in one pass before 0.5.0.

**U7.5 zh-CN wording rule** (memory "zh collateral wording"): no broker names in new zh strings, none of
开户/出境/换汇/跨境/美股收益.

---

## U8. Charts

- Axes: `money.axis(v)` (compact, served symbol). Sites: `NetWorthTrend.tsx:31`; `DashboardCharts.tsx:124`;
  `ContributionsRSU.tsx:116-117,240`; `FanChart.tsx:71-72,184,213`; `IncomeExpense.tsx:287`;
  `BalanceSheet.tsx` axis (reports:69 key); `Performance.tsx` (performance:108 key, deleted);
  `MonthlyAttribution.tsx:146-151` (local `M`/`K` formatter → `money.axis`); `CashFlowClassification.tsx:167-169`.
- Tooltips: `money.str(v)`. Sites: `ReturnsTab.tsx:72`; `BalanceSheet.tsx:173`; `IncomeExpense.tsx:292`; the
  Recharts `formatter` props in `Performance.tsx`, `NetWorthTrend.tsx`, `DashboardCharts.tsx`,
  `MonthlyAttribution.tsx`.
- A series point whose value is `null` is a gap, not 0 (`connectNulls={false}`); the history route leaves unknown
  months out and counts them in `X-History-Points-Unknown` (`returns-in-usd.md` A3): when the header is non-zero
  the Net Worth Trend card notes "{{count}} months unknown in USD" (new key in `portfolio:dashboard`, group 1).
  That header is read in `performance.ts:46` next to `readServed` (it is in `expose_headers`).
- A chart that mixes two responses (none at HEAD besides U1.2) follows U1.2.

---

## U9. Fields pages must read

**U9.1 Renamed outputs** (`field-renames-cny.md`; the backend renamed them in WS-5b–5e, so these are already the
field names at HEAD; the pages must not reintroduce `*_cny` locals): `provisional_delta` (row 1;
`Compass.tsx:360` local `deltaCNY` → `delta`), `pl_impact` (DashboardCards), `invested`,
`remaining_cost_basis` (WealthOS), fx-effect `value`/`value_end`/`bridge_fx`/`rate_source_difference`/`difference`,
bridge `amount`/`net`/`gross`/`overview_lifetime`/`returns_gain`/`remainder`/`closing_error`/`unexplained`/
`threshold`, returns `opening_value`/`net_external_flow`/`investment_gain`/`closing_value`/`value`/`invested`,
North Star `amount`, attribution `amount_native` + `currency`, row 28 `total_value`, row 29 `market_value`,
row 31 `amount`; row 30 `net_value_cny` kept (CNY by definition). Frontend locals to rename (A4):
`BalanceSheet.tsx:74-224` `value_cny` → `value`.

**U9.2 Additive keys to read.**
- Goals (G2, `ADDITIVE_KEYS` `money_endpoints.py:36-38`): `target_currency`, `target_in_view`,
  `target_in_view_reason`, `progress_pct`, `progress_reason`, `evaluation_currency`, `amounts_rate_basis`,
  `return_currency`. **None of these is in `types.ts` at HEAD** (`Goal` :939, `GoalLive` :933, projection and levers
  types :3244-3360): group 3 adds them in its block. The page reads `progress_pct` for the bar
  (`Analytics.tsx:171`) and stops dividing (G3); create/edit sends `target_currency` (G8, G11).
- Tier D (T16): `currency_reason`, `columns_not_converted`, `forecast_reason`, `est_cost_in_view(_reason)`,
  `value_currency`, `market_value_reason`, `cny_by_design_fields`, `total_value_reason`, `current_value_reason`,
  `current_market_value_reason` (in `types.ts` at HEAD: :829-925, :1179-1355, :2380-2384, :2700).
- Text outputs (T11, after 5e-5): `written_currency`, `written_fx_rate`, `written_fx_as_of`.
- `/risk/correlation`: `return_basis` is **not** in the body at HEAD (see L4).

---

## U10. Page groups

Sessions 6-1 to 6-5 in the briefs. Groups 2, 3 and 4a run in parallel after 6-1; 4b waits for WS-5e; 6-5 is last.
Line counts at HEAD.

| Group / session | Files (lines) | Endpoints read | Depends on |
|---|---|---|---|
| **1 — 6-1 foundation + Dashboard** | new `src/services/servedCurrency.ts`, `src/utils/useMoney.tsx`, `components/MoneyValue.tsx`; `src/context/useCurrency.tsx` (129); `App.tsx` (108); `components/Layout.tsx` (320); `components/settings/CurrencyCard.tsx` (66); `src/utils/formatMoney.ts` (278: `symbolFor`); `src/services/api/*.ts` except `ai-advisor.ts` (U1.1 map); `pages/Dashboard.tsx` (321); `pages/dashboard/HeroKpis.tsx` (259), `FxHero.tsx` (104), `NetWorthTrend.tsx` (138), `AllocationCard.tsx` (134), `DashboardCards.tsx` (447), `DashboardCharts.tsx` (178); `scripts/ui-smoke.mjs` (432) | kpi, allocation, history, risk-metrics, returns, movers, fx-effect, cash-flow trends, compass allocation | WS-5b–5d (done). Runs beside 5e-2b and 5e-4 |
| **2 — 6-2 P&L, returns, Compass, risk** | `pages/Performance.tsx` (902); `components/performance/CurrencySection.tsx` (362), `FxAmount.tsx` (39), `LifetimeBridge.tsx` (77), `ReturnsTab.tsx` (100); `src/utils/fxEffect.ts` (73); `pages/WealthOS.tsx` (357); `components/wealthos/LogPnlDialog.tsx` (245, label only); `pages/Compass.tsx` (618); `pages/RiskMatrix.tsx` (355); `pages/MonthlyAttribution.tsx` (837) | summary, gains, by-class, returns, history, risk, lifetime-bridge, fx-effect (+series), wealthos, compass summary/allocation, correlation, attribution | 6-1 reviewed |
| **3 — 6-3 planning and workbook** | `pages/Analytics.tsx` (425); `components/forecast/AdvancedSimulation.tsx` (136), `AnswerSection.tsx` (210), `ContributionsRSU.tsx` (287), `FanChart.tsx` (238), `WhereToFocus.tsx` (279), `YourPath.tsx` (136, the `evaluation_currency` label only); `pages/CashFlowClassification.tsx` (869); `components/performance/FlowReviewCard.tsx` (112); `components/settings/ReturnsInputs.tsx` (279); `pages/BalanceSheet.tsx` (238); `pages/IncomeExpense.tsx` (391) | goals, probability, projection (+defaults), levers, North Star panel, contributions, flows, balance sheet, income and expense | 6-1 reviewed; 5e-1 (done) |
| **4a — 6-4a records and audits** | `pages/Audit.tsx` (550); `pages/AssetAudit.tsx` (442); `pages/TierAudit.tsx` (305); `pages/AssetClassAudit.tsx` (215); `pages/AssetCaseFile.tsx` (467); `components/operations/PipelinePanel.tsx` (188); `pages/ImportWorkbench.tsx` (502); `pages/TransactionBrowser.tsx` (376); `components/settings/SourceHealthDashboard.tsx` (221); `components/settings/DataSourceManager.tsx` (1,035, two lines); `components/MistakesTable.tsx` (158); `components/MistakeForm.tsx` (153, label only); `components/UnforcedErrors.tsx` (345); `components/value-trap/ContextBlocks.tsx` (408); `pages/ValueTrapReviews.tsx` (942, the context fetch only); `components/advisor/DecisionsLogTable.tsx` (181); `components/ai-advisor/TradeRecorder.tsx` (637, line 560) | audits, pipeline, taxonomy audit, sync history, sources health, transactions, unforced errors, value-trap context, decisions | 6-1 reviewed; **5e-2b reviewed** (its renames and `cny_by_design_fields` on these pages) |
| **4b — 6-4b AI advisor** | `src/services/api/ai-advisor.ts` (357); `pages/advisor/AdvisorBrief.tsx` (491); `components/ai-advisor/ReviewFlow.tsx` (825), `AssetAnalyzer.tsx` (501), `ContextPanel.tsx` (200), `CrossCheckAudit.tsx` (252) | brief/review/analysis reads, context preview/render | **5e-4, 5e-5, 5e-6 reviewed** |
| **5 — 6-5 the flip** | `useCurrency.tsx`, `format.tsx` (111), `reportingCurrency.ts` (52, comment), tests | — | all of the above |

**Count against the plan's estimate** ("about 45 source files, 16 locale files, 21 test files"): 3 new + about 60
existing source files (17 of them API modules with a one-line change each); **22 locale files**, not 16
(11 namespaces × 2; the changes touch 9 namespaces × 2 = 18 files); test files: 17 assert on money output today
(listed in U11.1) plus about 15 that render a money page and need a served-currency mock only if they assert a
symbol, so about 20–25 edited.

**Shared files and ownership (marked-block rule, as WS-5e).**
- `src/services/api/types.ts`: before dispatching groups 2–4 in parallel the lead adds one marked block per
  session at the end of the file (`// --- WS-6 session 6-N --- (only that session adds types between these
  markers)` … `// --- end WS-6 session 6-N ---`). A session adds new types only in its block and edits only the
  interfaces its group's endpoints return. It never edits an interface an open 5e session names.
- Locale JSON has no comments, so ownership is **by top-level section**; workers edit JSON with targeted string
  edits only (no formatter, no rewrite of the whole file):
  - 6-1: `common` (all; it creates `money`), `system:currencyCard`, `portfolio:dashboard`.
  - 6-2: `performance` (all except `returnsInputs`, `flows`), `portfolio:wealthOS`, `reports:riskMatrix`,
    `reports:compass`, `reports:monthlyAttribution`.
  - 6-3: `performance:returnsInputs`, `performance:flows`, `reports:forecast`, `reports:balanceSheet`,
    `incomeExpense` (all), `operations:cashFlowClassification`.
  - 6-4a: `operations` (all other sections), `management:tierAudit`, `system:importWorkbench`,
    `system:sourceHealthDashboard`, `system:dataSourceManager`, `reports:unforcedErrors`,
    `reports:valueTrapReviews`, `aiAdvisor:decisionsLog`, `aiAdvisor:tradeRecorder`.
  - 6-4b: `aiAdvisor` (all other sections).
  A session needing a key outside its sections asks the lead; shared money words live in `common:money` (6-1) and
  are only read by the others.
- `src/utils/formatMoney.ts`, `useMoney.tsx`, `servedCurrency.ts`, `MoneyValue.tsx`, `useCurrency.tsx`: 6-1 and
  6-5 only. A later session that needs a change asks the lead.

---

## U11. Tests

**U11.1 Vitest per group.** Each session's tests run with `npx vitest run <its files>` and the whole suite before
handing back. Existing files that assert money output (update, do not delete assertions):
`HeroKpis.test.tsx` (93), `analytics-batch1` (86), `analytics-batch5` (247), `balance-sheet-batch3` (94),
`currency-formatter` (190), `currency-section` (207), `dashboard-batch2` (140), `dashboard-polish` (92),
`forecast-assumption` (150), `format-parity` (280), `fx-effect-format` (59), `income-expense-batch4` (171),
`mistakes-log` (293), `operations-components` (86), `returns-inputs` (193), `source-health-dashboard` (101),
`taxonomy-pages` (184, 5e-2b is editing it). Also `reporting-currency-param` (78) for 6-5.

New tests:
- 6-1: `served-currency.test.ts` (header first, body second, untagged → `CNY_UNKNOWN`, arrays, copy loses the tag,
  repacked objects); `use-money.test.tsx` (CNY byte-identical to `formatCNY`/`makeFmtCNY` output for a table of
  values in EN and zh-CN, `'inline'` and `'prefix'`; USD `$`; null → `—` + tooltip text; compact axis);
  `currency-switch.test.tsx` (GET at start, carry-over PUT once and key removed, PUT on switch, epoch bump,
  failure leaves state, USD disabled without a rate); Dashboard in both currencies from mocked headers;
  `delta30d` unknown on mismatched responses; months of cash `—` when `avg_expense` is null.
- 6-2 to 6-4: each page renders a USD body (`$`, no `¥` outside the CNY-by-design blocks) and a null field with its
  reason; the CNY render is unchanged (existing snapshot or text assertions stay green without edits, which is
  the check that the CNY view did not move).
- 6-5: `withCurrencyParam` is active after the GET; no `convertFromCNY` export; a USD session end to end with
  mocked fetch (Dashboard + Performance) prints `$` and no figure divided in the frontend (a body value is printed
  as served, to the unit).

**U11.2 Gates per session:** `npm run build`, `npm run i18n:check`, `npx vitest run`, `bash scripts/verify.sh`
(exit 0); backend untouched, so `./dev.sh verify --full` only at 6-5.

**U11.3 Smoke in both currencies** (`./dev.sh smoke`, local servers on the pulled mirror).
- `ui-smoke.mjs` gains `--currency CNY|USD` (default CNY; 6-1). With `USD` it intercepts in the existing
  `page.route('**/api/**')` handler (`ui-smoke.mjs:292-300`): every GET gets `currency=USD` appended (unless
  present), and `GET /api/settings/reporting-currency` is fulfilled with a USD body. No PUT, so the smoke stays
  read-only and the profile is never written (L6).
- The report per route adds: count of visible `¥` and `$` in text nodes, and count of `—` with a tooltip. In USD a
  `¥` is expected only in CNY-by-design blocks (U6.2), rate strings and native listings; the worker explains each
  remaining count. Advisory, not a failure.
- Screenshots EN, zh-CN and Night per group's pages in both currencies, compared side by side with the neighbouring
  cards (design system: `ux-command-center/design-system/curated/README.md`, `src/styles/colors_and_type.css`,
  `components/operations/`). Screenshots hold owner data: `output/ui-smoke/` only, never committed.
- Expected on the mirror in USD: Income & Expense averages "—" (2026-08, U5.3); the fx-effect "All time" partial
  (`fx-effect.md` A10); everything else a `$` figure.

---

## Owner questions

- **O1. Default currency of a new goal.** `goals-target-currency.md` G11 proposes that a new goal defaults to the
  view currency, "to confirm". *Recommendation: yes, the view currency; the selector beside the amount changes it.*
- **O2. Glossary rulings before 0.5.0.** 27 rows are marked "⚠ needs owner ruling" (`docs/i18n-glossary.md:207-233`),
  WS-5e adds the six O5 strings and WS-6 adds about 14 more (U5.2 tooltips, "in {{currency}} terms" /
  "按{{currency}}计", currency names 人民币/美元). *Recommendation: the owner rules them in one pass on the localhost check
  of 6-5, with the screens open; until then they are used as written.*
- **O3. "in CNY terms" in the CNY view.** The plan labels currency-dependent percentages "in USD terms" / "in CNY
  terms". Showing "in CNY terms" in the CNY view changes pages that look the same today.
  *Recommendation: label only in the USD view (CNY stays the unlabelled home view); the correlation card, which is
  CNY in both views, says "in CNY terms" only in the USD view as well.*

## Lead decisions

- **L1. How the served currency reaches a page.** A `WeakMap` tag set by the API function (U1) versus changing
  every API function to return `{data, served}`. *Recommendation: the tag; return types, call sites and the existing
  test mocks stay as they are. The cost is the copy rule (U1.1 rule 3).*
- **L2. Refetch after a switch.** Remount the routes with `key={switchEpoch}` versus adding the currency to each
  page's effect dependencies. *Recommendation: remount; one line, no page can be forgotten.*
- **L3. The flip comes last.** `setRequestCurrency` stays unset until 6-5, when no caller divides any more; before
  that a USD request would be divided twice on pages not yet migrated. Until 6-5 the sidebar switch writes the
  profile (and the backend serves it), so migrated pages already show USD while unmigrated ones divide CNY.
  *Recommendation: accept; nothing is deployed until WS-7, and the smoke's `--currency USD` is the test path. The
  alternative (switch hidden until 6-5) costs a flag and a second edit of Layout and CurrencyCard.*
- **L4. `/risk/correlation` has no `return_basis`.** `returns-in-usd.md` A4.3 says the body gains
  `return_basis: "CNY"`; the route (`src/api/routes/data.py:833`) does not return it. *Recommendation: WS-6 labels
  the card statically (the correlation is CNY by construction) and the key is logged on BACKLOG for WS-7; no
  backend edit in a frontend session.*
- **L5. Locale ownership by top-level section** (U10) instead of one owner per file. *Recommendation: accept;
  per-file ownership would serialise groups 2–4 on `performance.json` and `reports.json`.*
- **L6. USD smoke by request interception** instead of a PUT of the profile. *Recommendation: interception; the
  smoke stays read-only and cannot leave the owner's profile in USD.*
- **L7. Shared money words in `common:money`, owned by 6-1.** *Recommendation: accept; 6-1 writes all of U5.2 and
  U7.3's common keys at once, so groups 2–4 only read them.*

## Code that contradicts an accepted spec (found while writing)

1. `/risk/correlation` lacks `return_basis` (`returns-in-usd.md` A4.3, A6 :241). L4.
2. `types.ts` has none of the WS-5d goal keys (`target_currency`, `progress_pct`, …; `goals-target-currency.md` G2).
   Group 3 adds them.
3. `Analytics.tsx:171` divides `live.current_amount` by `target_amount` (G3 says the frontend stops dividing).
4. `HeroKpis.tsx:110-111` and `MonthlyAttribution.tsx:336` fabricate zeros (ADR-030 §4: unknown is null, never 0).
5. `TransactionBrowser.tsx:359` prints `amount_net` with `¥` although rows carry their own `currency`
   (plan §2.5: transactions always native with the currency shown).
6. `Compass.tsx:189` writes "¥… CNY" into the copied markdown whatever the view. The page builds this markdown
   itself; it does not call `/compass/markdown` (`portfolio.ts:46-49` has no caller), so it does not depend on 5e-6.
7. The plan's "16 locale files" is 22 (U10).
