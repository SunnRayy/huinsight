# Spec: Tier D Surfaces and Text Outputs in the Reporting Currency

> Feature: the last money surfaces of Program DCY Phase 2 (WS-5e). The workbook pages (balance sheet, income and
> expense, the cash-flow trend and forecast) and the mistakes log and loss-review context are served in the
> reporting currency R. Audit and data-quality pages serve their live holdings sums in R; stored audit records
> (sync reports, source health) and integrity-check values stay CNY by design and say so. Native listings
> (trade log, decisions) state each amount's own currency. Generated text (the AI context, the AI-context
> export, Compass markdown, the asset-analysis and review prompts) is written in R and says so. Stored briefs,
> reviews and analyses keep the currency they were written in and state it. Also settles the WS-5e rows of
> `field-renames-cny.md` (28–32).
> Status: Accepted 2026-11-29 (Fable; lead-reviewed; the owner ruled O1–O4, see the status line). Rulings (T18):
> - O1 (the owner): convert where possible. Live holdings sums on audit pages are served in R (T9.1; rows 28–29 renamed);
>   stored audit records and integrity-check values stay CNY with `cny_by_design` (T9.2, T9.3; row 30 kept).
> - O2 (the owner): yes. The mistake's cost converts at the `error_date` rate; the form edits the CNY amount (T6).
> - O3 (the owner): yes. AI outputs follow the view; the scheduled brief follows the profile; stored outputs keep their written currency (T10–T12).
> - O4 (the owner): yes. USD cash-flow averages are "—" while any month in the window is unknown (T5).
> - O5 (the owner): the worker adds the strings to the glossary marked "⚠ needs owner ruling"; the owner rules on the wording later.
> - Lead: L1–L7, L9 and L10 accepted as proposed; L8 replaced by O1 (rows 28–29 convert, row 30 stays CNY).
> Last Updated: 2026-11-29

Program: `docs/archive/2026-11-17-dual-currency-program.md` §2.5 (rows "Contributions, income and expense, balance
sheet", "Owner-entered CNY amounts", "Transactions, trade log, prices"; "Text outputs"), §3 row WS-5e. Decision
record: ADR-030 §4 and the amendment of 2026-11-22 (items 2–8). Companions: `money-conversion-layer.md` (A2, A4,
A6 "Not Tier A", A7, §A9 items 2, 3, 7), `reporting-currency.md` (A3, A5, A6; amended in T2),
`returns-in-usd.md` (A1.1 column rule, A2 foreign columns, A5 `preload_rates`), `goals-target-currency.md`
(G5.1 `payload_in_r`, G7 last row), `fx-effect.md` (A8, A10.10 row "AI context Currency block"),
`field-renames-cny.md` (rows 28–32, amended in T15). Existing contracts this amends: `mistakes-log.md`,
`value-trap-reviews.md`, `loss-review-loop.md`, `operations-pipeline.md`, `ai-advisors.md`. Line numbers are as of
`2012d10c`; workers grep before editing.

Terms: as in `money-conversion-layer.md`. Also:
- **R**: the served reporting currency. **u(t)**: USDCNY on day t (`ctx.rate`); **u_today**: the envelope's `fx_rate`.
- **Basis T / D**: as `goals-target-currency.md`: today's rate, or the amount's own date (a month end capped at today,
  an entry date).
- **CNY by design**: a surface whose money is CNY in every view, for a reason stated here; it says so in its
  envelope (T2). Not the same as "not converted yet" (`endpoint_not_converted`).
- **Written currency**: the R a stored LLM output was generated in. It is history and is never re-converted.

---

## Section A: Contract

### T0. What exists today (audit, 2026-11-29; mirror copy read-only, structure and counts only)

| Surface | Route (file:line) | Service | Currency today |
|---|---|---|---|
| Balance sheet | `GET /balance-sheet/summary`, `/history`, `/dates` (`src/api/routes/balance_sheet.py:24, 69, 106`) | inline: the `balance_sheet_monthly` payload rows as stored | CNY payload; no envelope. The page sums leaf columns by name prefix (`ux-command-center/pages/BalanceSheet.tsx:11-28`) |
| Income and expense | `GET /income-expense/summary`, `/history`, `/dates` (`src/api/routes/income_expense.py:22, 58, 86`) | inline: `income_expense_monthly` payload rows | CNY payload; the page sums leaf columns by prefix (`pages/IncomeExpense.tsx:20-55`) |
| Cash-flow trend | `GET /analytics/cashflow-trends` (`src/api/routes/analytics.py:154`) | `get_cash_flow_analysis` (`src/financial_analysis/cash_flow.py:131`) over `role_totals` with the DB-merged ledger mapping; read by the Dashboard (`pages/Dashboard.tsx:137`) | CNY |
| Cash-flow forecast | `GET /analytics/cashflow-forecast` (`analytics.py:165`) | `get_cash_flow_forecast` (`src/financial_analysis/forecaster.py:86`) with the **code-default** mapping; no frontend caller | CNY |
| Mistakes log | `GET/POST /north-star/unforced-errors`, `PATCH/DELETE …/{id}`, `POST …/{id}/restore` (`src/api/routes/north_star.py:394-525`); also the `unforced_errors` block of `/north-star/panel` (`src/services/north_star.py:56`) | `src/services/mistakes_log.py:48-167` | `est_cost_cny`, owner-entered CNY (kept by `field-renames-cny.md` A4) |
| Loss-review context | `GET /reviews/value-trap/{id}/context`, `POST …/{id}/draft` (`src/api/routes/value_trap.py:420-700`) | `_build_context_payload` | `position.market_value` = Σ CNY `market_value` while `position.currency` is the asset's currency: a USD asset's yuan labelled USD, also in the draft's LLM prompt. Loss figures are percentages |
| Loss reviews list, scans, rulings | `/reviews/value-trap`, `/scans/latest`, `/pending-count`, `PUT /{id}` | `value_trap.py`, `loss_review_loop.py` | percentages and counts only: not money-bearing |
| Decisions | `/decisions/timeline` (`src/api/routes/decisions.py:34`), `/intelligence`, `/alerts`; `/advisor/decisions`, `/advisor/reviews/scoreboard` | `decision_intelligence.py`, `alert_generator.py`, `advisor_pages.py` | timeline trade rows carry native `amount` with **no currency** and a `content` string "BUY 10 units @ 512.3"; `/advisor/decisions` already carries `currency`; insights, drift, alerts, scoreboard: text, percentages, counts |
| Lessons | `insights` rows (category `lesson`), `/ai-advisor/insights*` | `insight_manager.py` | text only |
| Audits and data quality | `/operations/pipeline`, `/portfolio-audit`, `/asset-class-audit`, `/asset-case-file`, `/sync-history`, `/sync-history/{id}` (`src/api/routes/operations.py:222-1028`); `/taxonomy/audit` (`src/api/routes/taxonomy.py:330`); `/settings/sources/health` (`src/api/routes/settings.py:1678`); `/audit/v2/*` (`src/api/routes/audit_v2.py`); `/integrity/status`, `/integrity/audit` | live sums over current `holdings` rows (CNY `market_value`, Rule 2; `market_value_native` and `currency` on every row), stored `sync_audit_reports` (CNY at each sync) and the integrity gate's check values | CNY; `total_value_cny`, `market_value_cny`, `net_value_cny` named; `net_worth_before/after` (detail only) neutral; the `/sync-history` list carries percentages and counts only |
| Pending verification | `GET /ai-advisor/trades/pending-verification` (`src/api/routes/ai_advisor.py:2021`, key `:2173`) | inline | `amount_cny` holds the **native** `trade_logs.amount` (row 31) |
| AI context | `render_context` (`src/services/ai_advisor/context_builder.py:1241`) used by Brief, Review, cross-check, `/ai-advisor/context/render` (`ai_advisor.py:293`); `build_asset_context` (`:586`) for the asset analysis (`src/analysis/pipeline.py:80, 269`) | `build_context_allocation` (`src/services/context_facts.py:15`), `build_portfolio_summary_semantics` and `fetch_wealthos_active_holdings` (`src/services/portfolio_semantics.py:70, 122`; take `ctx` for the rate only, return CNY), `build_investment_returns`, `build_investment_risk` (take `ctx`), `format_account_returns` (`src/services/investment_returns.py:141`, text says "CNY"), `build_currency_block` (`src/services/ai_advisor/fx_context.py:126`, CNY) | literal `¥` at `context_builder.py:492, 498, 564, 568, 735-747`; table header `市值(CNY)` (`:81-82`); asset analysis prompt "市值单位: CNY" (`pipeline.py:269-275`). `ContextBuilder` opens its own read-only connection (`:288`) |
| Stored LLM outputs | `ai_reports` (69 rows: 55 brief, 7 review, 6 cross-check, 1 memo proposal; 2026-03 → 2026-11); `asset_analyses` (19) | `brief_generator.py:162`, `review_generator.py:396` store `{**context_config, "language": lang}` in `context_config_json`; reviews embed the North Star panel in `content_json` and a `¥` markdown block (`review_generator.py:613-655`) | every stored row was generated with a CNY context (WS-5a–5d never gave the builder a context) |
| AI-context export | `GET /export/ai-context` (`src/api/routes/export.py:10`) | `MarkdownContextGenerator` (`src/services/context_generator.py`, 1,057 lines; `ctx` = `context_for_job(db)`, never `usd_ready`, so CNY) | `format_currency` prints `¥`, and `¥0` for `None` (`:96-102`: a fabricated zero); about 20 inline CNY `market_value` sums. **B14**: the route opens `DatabaseConnector()` read-write |
| Compass markdown | `GET /compass/markdown` (`src/api/routes/compass.py:261`) | `get_compass_allocation(...)` called without `ctx` | **percentages only**, no money; a JSON object body with two markdown strings |
| LLM system prompts | `src/services/ai_advisor/prompts.py` | — | no currency word anywhere: the currency reaches the LLM only through the context text |

Data facts (mirror copy, read-only):
- `balance_sheet_monthly`: 84 snapshots (one row each), labels 2019-11-01 → 2026-10-01; 63 payload keys: 32 money
  leaves by the page's prefixes, 12 `_USD` and 1 `_HKD` natives (10 assets, 2 liabilities, 1 HKD), 1 gram column,
  2 rate columns, 5 workbook aggregates (`合计*`), 3 ratio columns (`… %`), the HKD deposit (`HKD存款_HSBC`, which
  the page's prefix list misses, T3.5), `其他负债` (empty), 3 meta keys and 2 legacy or empty keys. Every `_USD`/`_HKD` key has its CNY
  twin. Asset pairs: no month with one side zero. **The two USD liability pairs are in no exposure group**
  (`config/fx_exposure.yaml` lists assets only); one month (2019-11) has a liability pair with one side zero.
- `income_expense_monthly`: 84 months, 2019-11 → 2026-10; 48 keys, all mapped (`ie_column`: 30 summed CNY leaves,
  8 `computed`, 3 `reference`, 4 `_USD`) except 3 meta keys. One month (2026-08) has a `_USD` sibling empty while its
  CNY twin is filled (BACKLOG R10). The DB-merged mapping equals the code default today (0 keys differ).
- `fx_daily` USDCNY 2019-10-25 → 2026-11-21: every snapshot and ledger month end has a stored rate.
- `unforced_errors`: 3 live rows, `est_cost_cny` NULL on all 3, `error_date` 2026-06 → 2026-10.
- `trade_logs`: 2,619 rows; `currency` NULL on 2,576, USD 28, CNY 15.
- `user_profile.reporting_currency` NULL (CNY).
- Current holdings rows (each asset's newest non-shadow snapshot): CNY and USD rows only; `market_value_native` present
  on every row (so 0 `missing_native` on the audit pages today). `transactions.currency` filled on every row.
  `sync_audit_reports`: 213 rows.

### T1. Decision per surface

| Surface | In R? | Rate basis | Why |
|---|---|---|---|
| Balance sheet `/summary`, `/history` | **R** (T3) | D: the snapshot's month end, capped at today; foreign columns native first | Plan §2.5: workbook CNY columns ÷ dated rate, `_USD` siblings used directly. Same rule as `/performance/history` (`returns-in-usd.md` A1.1) |
| Income and expense `/summary`, `/history` | **R** (T4) | D: the ledger month end; `_USD` siblings first | The G5.1 rule (`ie_ledger_in_r.payload_in_r`), shared with Contributions |
| Cash-flow trend and forecast | **R** (T5) | D per month; the forecast holds no rate (it extends the R series) | Totals from the R ledger months, never a CNY total ÷ u |
| `/balance-sheet/dates`, `/income-expense/dates` | not money-bearing | — | dates only |
| Mistakes log | **R display, CNY input kept** (T6) | D: the entry's `error_date` | ADR-030 §4 "Owner-entered CNY amounts: stored as entered; displayed converted at the entry date's rate" |
| Loss-review context and draft | **R** (T7) | T for `position.market_value` (current holdings, native first) | A review surface, not an audit; fixes the CNY-labelled-USD position |
| Loss reviews list, rulings, scans, proposals | unchanged | — | percentages and counts |
| Decisions timeline, `/advisor/decisions`, trade log | **native, currency shown** (T8) | none | Plan §2.5 "Transactions, trade log, prices: always native, with the currency shown" |
| Lessons, insights, memos, alerts, scoreboard | unchanged | — | text, percentages and counts; a lesson that quotes an amount quotes it in its review's written currency |
| Audit and data-quality pages: live holdings sums (pipeline sources, portfolio-audit classes, asset-class audit, case file, Asset Audit and Tier Audit) | **R** (T9.1; O1) | T, per row, native first | A live sum over current rows has a native-first path (`money/holdings_value`); converting it is not a CNY total ÷ u |
| Audit and data-quality pages: stored records and integrity-check values (sync reports, source health, the integrity gate) | **CNY by design** (T9.2, T9.3) | none | What each sync recorded (`sync_audit_reports`, CNY at that sync's rate) has no native path; serving it in R would be a stored CNY total ÷ u. The integrity gate never takes a context (ADR-030 amendment item 3) |
| Pending verification (row 31) | **native**, renamed `amount` | none | the value is `trade_logs.amount`, native |
| AI context (Brief, Review, cross-check, render, asset analysis, loss-review draft) | **R** (T10) | each figure keeps the basis of the endpoint it comes from | Principle 6 (the backend computes in R) and D9 (facts in the context) |
| Stored briefs, reviews, analyses | **written currency, never converted** (T11) | the rate stored with the output | Plan §2.5: "stored briefs and reviews are not rewritten; each shows the currency it was written in" |
| AI-context export | **R** (T12) | as the AI context | the same facts as the AI context in a downloadable file; two currencies for one view would be two sets of numbers |
| Compass markdown | **R shares** (T13) | T (row rates) | percentages only: it states nothing new, but its shares are the Compass page's shares in that view |
| LLM system prompts | unchanged | — | the context's first line states R (T10.2) |
| LLM cost (`/settings/llm-usage`) | unchanged, USD | — | ADR-030 §4 "LLM cost: USD, not portfolio money" |

### T2. Envelope amendment: `reason: "cny_by_design"` (amends `reporting-currency.md` A5, A6)

`currency_meta.reason` gains a value: `null | "endpoint_not_converted" | "rate_unavailable" | "cny_by_design"`.

- `reporting_context(usd=False, cny_by_design=False)` (`src/api/dependencies.py`) and
  `build_context(db, choice, usd_ready=False, today=None, *, cny_by_design=False)` (`src/services/money/reporting.py`):
  with `cny_by_design=True` the served currency is CNY and, when the requested currency is USD, `reason` is
  `"cny_by_design"` (not `endpoint_not_converted`). CNY requested: `reason null`, as today.
- Routes that open their own connection (`audit_v2.py`, `settings.py` source health, `ai_advisor.py`) take
  `currency: Optional[str] = Query(None)` and call `build_context(conn, resolve_choice(conn, currency), …)` on that
  connection (the `reporting-currency.md` A3 writable-route precedent: never a second connection).
- WS-6 shows the reason as a note ("Audit pages show the stored CNY values" / "审计页面显示存储的人民币数值") and formats
  with the served CNY, exactly as for `endpoint_not_converted`.
- A per-row `currency` (an asset's or a trade's own) overrides the envelope for that row's native fields
  (`money-conversion-layer.md` §A9 item 7); this holds for every surface in this spec.
- **Per-field reason on a converted route (amends A6 "a response is never half in one currency").** A route served in
  R that also returns stored CNY figures (T9.2) lists them in a top-level `cny_by_design_fields: string[]` (paths such
  as `"last_run.net_worth_after"`, `"source_reconciliation[].db_value"`), identical in both views; each listed field is
  CNY in every view for the reason `cny_by_design`. Every money field not listed is in the served R. WS-6 formats the
  listed fields in CNY with the T2 note. A list, not `<field>_reason` keys: in this program a `_reason` key means the
  value is null (`holdings_value.with_reason`), and these values are known.

### T3. Balance sheet in R (`/balance-sheet/summary`, `/history`)

**T3.1 Key classes.** New `src/services/workbook_in_r.py` classifies each payload key once per request:

| Class | Keys | CNY view | Non-CNY view |
|---|---|---|---|
| meta | `record_key`, `snapshot_date`, `日期`, `asset_id`, `source_system`; any non-numeric value | as stored | as stored |
| native | ends `_USD` or `_HKD` | as stored | as stored (natives are never converted) |
| quantity | ends `(克)` | as stored | as stored |
| rate | the values of `workbook_rate_columns` (`USD Rate`, `HKD Rate`) | as stored | as stored |
| money leaf | starts with `RMB`, `美元`, `HKD存款_`, `创业股权投资`, `投资资产_`, `固定资产_`, `短期负债_`, `长期负债_`, or is `其他负债` | as stored | the column rule T3.2 |
| everything else numeric (workbook aggregates `合计*`, ratio columns `… %`, legacy and unnamed columns) | — | as stored | `null`; the key is listed once in the response's `columns_not_converted` (Excel aggregates are never inputs, memory "UIS never reads Excel aggregates"; converting one would be a CNY total ÷ u) |

**T3.2 Column rule** (the `returns-in-usd.md` A1.1 rule, `returns_in_r.column_in_r`, at the month end
`month_end(label, ctx.today)`): an asset column listed in `config/fx_exposure.yaml` → its native sibling → R; a
**liability** column `<name>` whose `<name>_USD` (or `_HKD`) key exists → that sibling → R (liabilities are not
exposure and the config lists none; the twin is named the same way as `month_end_native_columns`; lead ruling
T18 L2); any other money leaf → CNY ÷ u(month end). A pair with one side zero → `missing_native`; a foreign-looking
asset key in no group (`unmapped_foreign_column`) or a liability `_USD`/`_HKD` key without a twin, non-zero →
`foreign_column_unpaired`; no rate within 5 days → `missing_rate`. Rates preloaded once per pair over the snapshots
(`returns_in_r.prepare`).

**T3.3 A snapshot unknown in R.** If any money leaf of a snapshot is unknown, **every** money leaf of that snapshot
is `null` (a page that sums leaves must not show a partial total) and the snapshot carries the reason:
`/summary` top-level `currency_reason`; `/history` each `{"snapshot_date", "items", "currency_reason"}`. The keys are
added in the CNY view too (`null`). Rows with no `snapshot_date` (the summary's fallback branch) → `no_snapshot_date`
in a non-CNY view. The error branches (`{"error": …}`) are unchanged and carry no envelope.

```typescript
interface BalanceSheetSummary { /* existing */ currency_reason: null | "missing_native" | "missing_rate"
  | "foreign_column_unpaired" | "no_snapshot_date"; columns_not_converted: string[]; /* + MoneyEnvelope */ }
interface BalanceSheetHistory { snapshots: Array<{ snapshot_date: string; items: Row[];
  currency_reason: BalanceSheetSummary["currency_reason"] }>; columns_not_converted: string[]; /* + MoneyEnvelope */ }
```

**T3.4 Worked example (synthetic; T17 item 2).** Snapshot 2026-10-01, month end 2026-10-31: USDCNY 7.10, HKDCNY 0.91.

| Key | Stored (CNY view) | USD view |
|---|---|---|
| `RMB存款_中行` | 71,000.00 | 10,000.00 |
| `美元存款_Chase` / `_USD` (owner's rate 7.30) | 14,600.00 / 2,000.00 | **2,000.00** (not 14,600 ÷ 7.10 = 2,056.34) / 2,000.00 |
| `HKD存款_HSBC` / `_HKD` | 9,100.00 / 10,000.00 | 10,000 × 0.91 ÷ 7.10 = **1,281.69** / 10,000.00 |
| `短期负债_信用卡_美国信用卡账单` / `_USD` | 730.00 / 100.00 | **100.00** / 100.00 |
| `长期负债_房贷` | 355,000.00 | 50,000.00 |
| `合计总资产` | 94,700.00 | `null`, in `columns_not_converted` |
| `USD Rate` | 7.30 | 7.30 |

**T3.5 Not in scope, found by the audit.** The page's asset prefixes (`BalanceSheet.tsx:14-18`) miss `HKD存款_`, so the
HKD deposit is left out of the page's totals in the 4 months it is non-zero, in both views. A frontend bug, not a
currency one: BACKLOG candidate (lead). The backend list in T3.1 includes it, so WS-6 can read the backend's classes.

### T4. Income and expense in R (`/income-expense/summary`, `/history`)

Per month, through `ie_ledger_in_r.LedgerInR(mapping, ctx, days)` (one preload per request) with the DB-merged
mapping `load_ie_column_mapping(db)` (`src/services/ie_ledger.py:149`):

| Key | CNY view | Non-CNY view |
|---|---|---|
| summed CNY leaf (`invested`, `redemption`, `pass_through`, `income`, `expense`) | as stored | `payload_in_r` value (G5.1: the `_USD` sibling first, else CNY ÷ u(month end)) |
| `_USD` siblings, `reference` columns (`参考_*`: a price per unit or a rate, native) | as stored | as stored |
| `computed` (Excel aggregates), `ignored`, unmapped numeric keys | as stored | `null`, listed in `columns_not_converted` |
| meta | as stored | as stored |

A month unknown in R (`missing_native`, `missing_rate`, `ledger_sibling_unpaired`) → every summed leaf of that month
`null`, `currency_reason` on the month object (`/history`) or top level (`/summary`), as T3.3.

### T5. Cash-flow trend and forecast in R

- `parse_monthly_cash_flows(rows, mapping=None, *, ctx=None)` (`cash_flow.py:14`): each month's totals from
  `LedgerInR.totals` (G5.1); `ctx` None → CNY, unchanged. A month unknown in R → `total_income`, `total_expense`,
  `net` `null` and `reason` on that month.
- `calculate_trends(monthly)` over the R months. **Any unknown month in the window** → `avg_income`, `avg_expense`,
  `avg_net`, `savings_rate` `null` and `trends.unavailable_reason` = the first month's reason (the G5.2 rule for a
  window; owner ruling O4). `months_analyzed`, `latest_month` unchanged; `latest_*` from the last month (null if
  it is unknown). `savings_rate` is recomputed from the R averages.
- `get_cash_flow_analysis(db, *, ctx=None)`, `get_cash_flow_forecast(db, months=6, *, ctx=None)`. The forecast fits
  the R monthly series; an unknown month → the three forecast arrays `null` with `forecast_reason`. No rate is
  forecast (plan §2.6): a USD forecast extends USD months. **The forecast moves to the DB-merged mapping**
  (`load_ie_column_mapping(db)`, as `cash_flow.py:150` already does); identical on the mirror today (lead ruling L3).
- Routes: `reporting_context(usd=True)`, `with_envelope`.

### T6. The mistakes log in R (owner-entered; amends `mistakes-log.md`)

- Stored and input names stay: `unforced_errors.est_cost_cny`, request bodies `est_cost_cny`, `cost_edit_history`
  (`field-renames-cny.md` A4). Every read item gains:

```typescript
interface UnforcedError { /* existing, est_cost_cny unchanged (CNY as typed) */
  est_cost_in_view: number | null;          // est_cost_cny → R at error_date (basis D); = est_cost_cny in CNY
  est_cost_in_view_reason: "missing_rate" | null;   // null cost stays null with no reason (nothing entered)
}
```

- Rate date = `error_date` (capped at today): the cost is the loss as at the mistake (owner ruling O2). Rates
  preloaded once over the listed dates. New `src/services/mistakes_in_r.py` (about 60 lines):
  `with_cost_in_view(items, ctx)`; `list_unforced_errors(db, *, ctx=None)` calls it (`mistakes_log.py` grows by a call).
- `GET /north-star/unforced-errors`: `reporting_context(usd=True)`; array body, envelope in headers. The panel's
  `unforced_errors` block (`north_star.py:56`) passes the panel's `ctx`. Write responses (POST, PATCH, DELETE,
  restore) return the entry as stored plus `est_cost_in_view` in CNY (they hold a writer; no envelope; the
  `goals-target-currency.md` G2 precedent). The form keeps editing `est_cost_cny` in CNY (WS-6 labels it).
- Worked example (T17 item 6): `est_cost_cny` 7,100.00, `error_date` 2026-06-30, USDCNY(06-30) 7.10, today 6.60 →
  USD view `est_cost_in_view` **1,000.00** (not 7,100 ÷ 6.60 = 1,075.76); CNY view 7,100.00.

### T7. Loss-review context in R (amends `value-trap-reviews.md`, `loss-review-loop.md`)

`_build_context_payload(review_id, db, *, ctx=None)` (`value_trap.py:420`): `position.market_value` = the asset's
current rows in R through `money/holdings_value` (`r_sums_sql`, `value_in_r`: native first, basis T); null with
`market_value_reason`. New key `position.value_currency` (R). `qty`, `cost_price_unit`, `market_price_unit`, `price`,
lot detail and decision history stay native; `position.currency` stays the asset's own. `GET …/{id}/context`:
`reporting_context(usd=True)`, `with_envelope`. `POST …/{id}/draft` resolves the same choice on its connection and
passes the R payload, so the prompt's position is in R and says so (`value_currency` is in the JSON it sends).
Percentages (`unrealized_return_pct`, thresholds) are unchanged in both views.

### T8. Native listings state their currency

- `/decisions/timeline` trade items: `metadata.currency` = shared provenance chain
  `decision_definitions.trade_currency_sql` (`trade_logs.currency` → linked `transactions.currency` →
  latest `holdings.currency` → `asset_registry.base_currency` when no holdings exist), else `null`
  (never assumed CNY); `content` becomes `"{action} {qty} units @ {price} {currency}"` (the currency
  omitted when null). `metadata.amount` unchanged (native). No envelope: a native listing is not
  money-bearing (`reporting-currency.md` Terms).
- Row 31: `/ai-advisor/trades/pending-verification` `amount_cny` → `amount` (native, with `currency`
  from `trade_logs.currency` → linked `transactions.currency`, else `null`), as `field-renames-cny.md` row 31.
- `/advisor/decisions`, `/ai-advisor/trades`: native with `currency` resolved via `trade_currency_sql`
  (holdings before `asset_registry.base_currency`, never assumed CNY).
- `/operations/asset-case-file` `source_trace` events quote stored figures in their `description`: each event gains
  `currency`, the currency of the amount it quotes: a transaction event the transaction's own (`transactions.currency`,
  `amount_net` is native), a snapshot event `"CNY"` (it prints the stored `market_value`), a sync-run event `null` (no
  amount). The case file's current value is in R (T9.1).

### T9. Audit and data-quality pages: live sums in R, stored records CNY by design (O1)

The owner's ruling O1 (2026-11-29): convert where possible. A **live** sum over current holdings rows has a native-first
path and is served in R; a **stored** audit record (what a sync recorded) and an integrity-check value stay CNY with
the reason `cny_by_design`. Never a stored CNY total ÷ u.

**T9.1 Live holdings sums in R** (basis T; each row native first: a row whose currency is R gives its
`market_value_native`, any other row its CNY `market_value` → R at today's rate; a row of currency R with no native and
a non-zero CNY value → `missing_native`). New `src/services/audit_in_r.py` (< 200 lines) holds the R logic:
`row_value_in_r(ctx, market_value, native, currency) -> RValue` (`holdings_value.value_in_r` over the one row's sums,
so the rule lives in one place), the per-route helpers below, and the `cny_by_design_fields` lists of T9.2. Each query
adds `market_value_native` (and `currency` where missing) to its SELECT; the CNY view's values are the stored figures,
byte-identical.

| Route | Field in R | How | Unknown |
|---|---|---|---|
| `/operations/pipeline` | `sources[].total_value` (row 28, renamed from `total_value_cny`) | `r_sums_sql(ctx, "h")` appended to the freshness query (grouped by source); `value_in_r` per source | `null` + `total_value_reason` |
| `/operations/portfolio-audit` | `asset_classes[].current_value` | `r_sums_sql(ctx, "active")` appended to `class_rows` (the CTE's name qualifies its columns; grouped by class and source); `RTotal` per class across its sources; the list sorted with `holdings_value.sort_key` (unknown last) | `null` + `current_value_reason` |
| `/operations/asset-class-audit` | `total_value`; `groups[].assets[].market_value` | `market_value_native` added to `_latest_active_cte()` (shared with portfolio-audit); `row_value_in_r` per asset row (the reader-source groups and the legacy-influence group alike); `RTotal` for `total_value`; each asset gains `value_currency` (R): its `currency` stays the asset's own (the page uses it for the shares line) | `null` + `market_value_reason` / `total_value_reason` |
| `/operations/asset-case-file` | `current_state.current_market_value` | `market_value_native`, `currency` added to the holdings query; `row_value_in_r` on the active row (the newest row, shadowed or not, as today); `current_state.value_currency` (R) | `null` + `current_market_value_reason` |
| `/taxonomy/audit` | `assets[].market_value` (row 29, renamed from `market_value_cny`) | `market_value_native` added to `ranked_holdings` (selected last, so the positional indexes do not shift); `row_value_in_r` per asset | `null` + `market_value_reason` |

Unchanged in both views: quantities, counts, dates, statuses, `market_price` with `price_currency` (native),
percentages (`net_worth_change_pct`, `value_delta_pct`). The routes take `reporting_context(usd=True)` and return
`with_envelope`. A stored row with a NULL `market_value` on the asset-class audit and the case file is `null` +
`missing_value` in both views (BACKLOG B23, 12-05; it was served as `0.0`), still flagged `value_issue`, and makes
`total_value` unknown. `/taxonomy/audit` keeps an asset with no holdings row as `null` without a reason (absent).

**T9.2 Stored figures on a converted route** stay CNY and are listed in `cny_by_design_fields` (T2):

| Route | `cny_by_design_fields` | Why stored |
|---|---|---|
| `/operations/pipeline` | `last_run.net_worth_after` | the last sync record's net worth |
| `/operations/portfolio-audit` | `source_reconciliation[].db_value`, `source_reconciliation[].prior_value`, `integrity_grouped[].fails[].actual`, `integrity_grouped[].fails[].thr`, `sync_changelog[].detail` | per-source values from `by_source_after/before`; the integrity gate's check values (strings, some CNY) |

The asset-class audit, the case file (its `source_trace` events carry their own `currency`, T8) and `/taxonomy/audit`
have no stored money field and omit the key; it exists only on the two routes above.

**T9.3 CNY by design** (every figure stored CNY or computed by the integrity gate in CNY). Each route declares
`cny_by_design` (T2) and returns its values unchanged; `*_cny` names stay (CNY by definition, `field-renames-cny.md`
A1):

| Route | Money in it |
|---|---|
| `/operations/sync-history/{run_id}` | `net_worth_before/after`, `by_source_before/after` (sync records) |
| `/settings/sources/health` | `net_value_cny` = the last sync record's per-source value (`settings_manager.get_source_health`, `by_source_after`): a stored audit figure (row 30, kept). The four envelope keys are added to `SourceHealthResponse` (a `response_model` drops unknown keys) |
| `/audit/v2/reports`, `/audit/v2/latest`, `/audit/v2/reports/{id}` | stored sync audit reports |
| `/audit/v2/integrity`, `/integrity/status`, `/integrity/audit` | the integrity gate's live check values (`actual_value`, `threshold` strings; some hold CNY amounts) |
| `POST /audit/v2/on-demand` | the reader-validation audit (`src/validation/sync_audit.run_on_demand_audit`): pipeline-side, CNY; tested directly, not a registry row |

Array bodies carry the headers only; a `null` body (`/audit/v2/latest` with no report) carries nothing.

**T9.4 Not money-bearing.** `/operations/sync-history` (the list): `net_worth_delta` is `net_worth_change_pct`, a
percentage; the rest are counts, dates and statuses. No envelope (it was listed in T9 as proposed in error).

**T9.5 What the code does not allow (O1 "where possible").** The integrity checks' values cannot be served in R: they
are computed by `run_integrity_checks` (`src/validation/data_integrity_gate.py`) in CNY and returned as strings, and
giving the gate a context is excluded by ADR-030 amendment item 3 ("Pipeline stays CNY": sync phases, writers, stored
tables and integrity checks). The same holds for the on-demand reader audit. They stay CNY by design (T9.2, T9.3).
Every other live holdings sum on the audit pages has a native-first path and is converted.

### T10. The AI context in R

**T10.1 One context per builder.** `ContextBuilder` gains `_ctx` (a `ReportingContext` on its own connection).
`use_currency(builder, raw_currency=None)` (in new `src/services/ai_advisor/context_money.py`, re-exported by
`context_builder.py` like `use_language`) builds it: `build_context(builder._db, resolve_choice(builder._db,
raw_currency), usd_ready=True)`; not called → CNY (`cny_context`), so every existing caller and test is unchanged.
Callers: `/context/render`, `/context/preview` (query `currency`), `BriefGenerator.generate(..., currency=None)`,
`ReviewGenerator` (same), the cross-check, the asset analysis (`pipeline.py:80`). A scheduled brief sends no currency:
profile → CNY (D7). After `close()` the context is never used again (the generators already close before the LLM call).

**T10.2 The amounts line.** `render_context` starts the text with one line (both views; lead ruling L7):

```
EN: Amounts in USD; USD/CNY 6.6000 (2026-11-20, stored). Trade prices and trade amounts are in each asset's own currency.
zh: 金额单位：美元；美元兑人民币 6.6000（2026-11-20，已存储）。交易价格和交易金额为各资产本身的币种。
```
With `fx_basis` `config_fallback` (CNY only): "configured rate, not a market rate" / "配置汇率，非市场汇率", no date.

**T10.3 Figures.** `context_money.Money(ctx, language)`: `fmt(x)` = the R symbol + `{x:,.0f}` (`¥` output
byte-identical to today in the CNY view); an unknown value prints `unknown (reason)` / `未知（reason）` (the
`fx_context` wording). Block by block:

| Block (`context_builder.py`) | In R |
|---|---|
| Allocation lines, excluded classes (`:485-498`) | `build_context_allocation(db, *, ctx=None)` (`context_facts.py`): class sums in R through `r_sums_sql`/`value_in_r`, shares from the R sums; the export uses the same function |
| Performance block (`:715-751`) | new `src/services/portfolio_semantics_in_r.py`: `summary_semantics_in_r(db, include_non_rebalanceable, ctx)` = `pnl/in_r.summary_totals_in_r` over the same id set as `build_portfolio_summary_semantics` (CNY view: that function itself) |
| Holdings table (`:532-570`) | `active_holdings_in_r(rows, ctx)` in the same file: each row's `market_value`, `lifetime_pl`, `cost_basis` through `PnlInR`; ratios recomputed from the R figures (`money-conversion-layer.md` §A9 item 4); the header reads `市值({R})` / `Market Value ({R})`; the "residual cost under 100" guard compares the R cost with 100 in R units (lead ruling L9) |
| Account returns (`format_account_returns`) | `format_account_returns(result, *, currency="CNY")`: "…; CNY." becomes "…; in USD terms." in the USD view; values from `build_investment_returns(db, ctx=ctx)` (the USD-terms TWR, `returns-in-usd.md` A1) |
| Account risk | `build_investment_risk(db, account_result=…, ctx=ctx)`; percentages, text unchanged |
| Currency block (`fx_context.build_currency_block`) | gains `ctx`: `compute_fx_effect(…, ctx=ctx)`; effects printed with `fmt`; "foreign exposure" = rows whose native ≠ R, share of the R net worth; the rate header and rate changes stay USD/CNY (a rate); USD "all time" prints `unknown (…)` (`fx-effect.md` A10.13 item 2). Replaces `fx-effect.md` A10.10's row "AI context Currency block stays CNY" |
| Transactions, review trades, memos, market, valuation, technical | native or no money: unchanged |
| Loss-review counts | counts: unchanged |

**T10.4 Asset analysis (row 32).** `build_asset_context` position: `market_value_cny` → `market_value` (in R, native
first) plus `value_currency` (R); `market_value_note` reads "market_value is in {R}" for any asset whose currency ≠ R;
the allocation share from R values. `pipeline.py:269-275` prints "市值单位: {R}" and the R symbol. The stored
`asset_analyses.portfolio_context` JSON of new rows carries the renamed keys and `reporting_currency`; old rows keep
`market_value_cny` (history; the only reader of stored rows, `src/analysis/trigger.py:42-75`, reads
`valuation_signal` only).

### T11. Stored LLM outputs keep their written currency

- Generation stores, beside `language`, `reporting_currency`, `fx_rate`, `fx_as_of` (the context's envelope values)
  in `ai_reports.context_config_json` (brief `brief_generator.py:162`; review `review_generator.py:396`; cross-check;
  memo proposal) and in `asset_analyses.portfolio_context`. **No migration**: the `language` precedent.
- Read routes (`/ai-advisor/brief/latest`, `/brief/{id}`, `/brief/history`, `/review/latest`, `/review/{id}`,
  `/review/history`, `/analyze/{id}`, `/analyze/history`) add `written_currency` (the stored key, else `"CNY"`: every
  row before WS-5e was generated in CNY, T0), `written_fx_rate`, `written_fx_as_of` (null for old rows). No envelope:
  nothing is served in R. Content, markdown, prompt and raw response are returned exactly as stored.
- The review's deterministic North Star block (`_render_north_star_markdown`) gets the generation's `Money` and the
  panel built with the generation's `ctx` (`north_star_panel(ns_db, ctx=…)`), so its `¥` becomes the written
  currency's symbol; the panel stored in `content_json["north_star"]` is in the written currency (its own envelope
  keys are stored with it).
- `PUT /review/{id}` (owner edits) never changes `written_currency`.
- Insights (lessons) promoted from a review keep their text; no currency key is added (T1).

### T12. The AI-context export in R (`GET /export/ai-context`)

- The route takes `currency: Optional[str] = Query(None)`; the generator's context is
  `build_context(db, resolve_choice(db, currency), usd_ready=True)` on the route's connection; the response headers
  carry `X-Reporting-Currency`, `X-FX-Rate`, `X-FX-As-Of`. **B14 is not fixed here** (the read-write
  `DatabaseConnector()`); the session works on whatever connection the route opens, so B14's later change is local.
- New `src/services/context_export_in_r.py` (< 400 lines): the export's money source. Per asset from
  `PnlInR.asset(a)` over the generator's engine map (value, cost, unrealized, realized, lifetime); class and
  allocation sums from `build_context_allocation(db, ctx=ctx)`; liabilities from `workbook_in_r` (T3: leaf liability
  columns of the newest snapshot in R at its month end); `fmt` from `context_money`. `context_generator.py` replaces
  its sources with calls into it (net growth: a few lines; the file is 1,057).
- Text: the header gains the T10.2 line; `FX_EFFECT_NOTE` (`:18`) names R ("converted at today's USD/CNY" →
  "converted into {R} at today's rate"); 2.4's account/class XIRR text keeps "price-only" (`returns-in-usd.md` C9
  item 1) with "non-{R} flows at today's rate".
- **`format_currency(None)` prints `—`, not `¥0`** (a fabricated zero, failure class #7) in both views (lead L4).

### T13. Compass markdown

`GET /compass/markdown` takes `reporting_context(usd=True)`, calls `get_compass_allocation(..., ctx=ctx)` (the
route-calls-route rule, `reporting-currency.md` A3) and returns `with_envelope` (an object body; this corrects
`reporting-currency.md` A5's "headers only" for it). The tables hold percentages only and gain no line: in either view
they equal the Compass page's shares (`money-conversion-layer.md` §A9 item 4).

### T14. What stays as it is

LLM system prompts (`prompts.py`); `/settings/llm-usage` (USD); `/ai-advisor/context/preview` returns token counts
only (it takes `currency` so the estimate renders the same text, no envelope); `/ai-advisor/position-deltas`
(quantities); `/ai-advisor/behavioral-metrics/*` (shares); `/manual-pnl` and the Returns input reviews (settled in
`field-renames-cny.md` A4: CNY by name, no envelope); the sync result's `info_messages` and FX lines (pipeline text,
English only: BACKLOG P9 leftover, not WS-5e: changing them touches `src/sync/orchestrator.py`).

### T15. `field-renames-cny.md` rows 28–32, as settled here (amendment, accepted 2026-11-29 with O1)

| # | Field | Settled | Why |
|---|---|---|---|
| 28 | `/operations/pipeline` `sources[].total_value_cny` | → `total_value`, **in R** (T9.1) | a live sum over current rows, native first (O1); producer `operations.py:884, 909`; consumers `types.ts:1296`, `components/operations/PipelinePanel.tsx:175`, `tests/api/test_operations_pipeline.py:122` |
| 29 | `/taxonomy/audit` `assets[].market_value_cny` | → `market_value`, **in R** (T9.1) | a live per-asset value (O1); producer `taxonomy.py:337, 380, 419`; consumers `types.ts:739`, `pages/AssetAudit.tsx:36, 87, 213, 317`, `pages/TierAudit.tsx:26, 115, 128, 209, 248`, `ux-command-center/tests/taxonomy-pages.test.tsx:36-38, 161`, `tests/api/test_taxonomy_routes.py:211` (a comment) |
| 30 | `/settings/sources/health` `net_value_cny` | **kept** (CNY by definition, T9.3) | the last sync record's stored per-source value, not a live figure; serving it in R would be a stored CNY total ÷ u |
| 31 | `/ai-advisor/trades/pending-verification` `amount_cny` | → `amount`, native, not converted | as written |
| 32 | AI context positions `market_value_cny` | → `market_value` (in R) + `value_currency` | T10.4 |

`field-renames-cny.md` A5's WS-5e line becomes "4 (rows 28, 29, 31, 32); 1 kept as CNY by definition (row 30)".
Line numbers as of `9a9c3c91`; the session greps before editing.

### T16. Registry and scope

`tests/api/money_endpoints.py` gains three things (WS-7 asserts each):
- **`MONEY_ENDPOINTS` Tier D rows**, flipped by their session: `/balance-sheet/summary`, `/balance-sheet/history`,
  `/income-expense/summary`, `/income-expense/history`, `/analytics/cashflow-trends`, `/analytics/cashflow-forecast`
  (5e-1); `/operations/pipeline`, `/operations/portfolio-audit`, `/operations/asset-class-audit?class=<fixture
  class>`, `/operations/asset-case-file?asset_id=<fixture id>`, `/taxonomy/audit` (5e-2b, T9.1);
  `/north-star/unforced-errors` (array), `/reviews/value-trap/<fixture id>/context` (5e-3); `/compass/markdown`
  (5e-6). **14 rows; 45 in all** (31 + 14).
- **`CNY_BY_DESIGN = [(path, params, tier)]`**: the T9.3 GET routes (**8 rows**: `/operations/sync-history/<fixture
  run id>`, `/settings/sources/health`, `/audit/v2/reports`, `/audit/v2/latest`, `/audit/v2/reports/<fixture id>`,
  `/audit/v2/integrity`, `/integrity/status`, `/integrity/audit`; the POST on-demand audit is tested directly; the
  `/sync-history` list is not money-bearing, T9.4). Test: a USD request is served CNY with `reason "cny_by_design"`;
  a CNY request has `reason null`.
- **`CNY_BY_DESIGN_FIELDS = {path: [field paths]}`** for the two mixed routes of T9.2. Test: each listed field's
  value is identical in the USD and CNY views; the key is identical in both views.
- **`TEXT_OUTPUTS = [(method, path, params_or_body, usd_ready)]`**: `GET /export/ai-context`, `POST
  /ai-advisor/context/render`. Test: the T10.2 line names the served currency; the headers (export) or envelope
  (render) agree with it.
- `ADDITIVE_KEYS` gains `currency_reason`, `columns_not_converted`, `est_cost_in_view`, `est_cost_in_view_reason`,
  `value_currency`, `market_value_reason`, `written_currency`, `written_fx_rate`, `written_fx_as_of`, `forecast_reason`,
  `cny_by_design_fields`, `total_value_reason`, `current_value_reason`, `current_market_value_reason`, and the T8
  `currency` of the case file's `source_trace` events.

Out of scope: every frontend change apart from the renames' consumers (rows 28, 29, 31: one step, no alias,
`field-renames-cny.md` A2) (WS-6: formatting with the served currency, the `cny_by_design` note, the
mistake form's "CNY as typed" label, the brief's "written in" label, BalanceSheet/IncomeExpense reading
`currency_reason`); the integrity checks (WS-7); B14; the T3.5 prefix bug.

---

## Section C: Tests (acceptance)

Temp DBs (`tests/_db_isolation.py`), synthetic numbers, rates pinned with `tests/services/money/_fx_helpers.py`,
the live chain refused, LLM clients mocked. **T17.**

1. **CNY unchanged.** Before 5e-1's first edit, `tests/api/_tier_d_fixture.py` (three balance-sheet snapshots with a
   CNY leaf, a USD deposit pair, an HKD pair, a USD liability pair, `合计总资产`, a ratio and both rate columns, a gram
   column; three ledger months with one `_USD` pair and a `computed` column; a mistakes-log entry with a cost; a loss
   review on a USD asset; trade logs with and without `currency`; two `sync_audit_reports` rows (latest and prior);
   current holdings in two classes with a USD row with its native, a USD row whose native is NULL in a second
   class, and CNY rows, from two sources) and CNY goldens of every Tier D and `CNY_BY_DESIGN` row, captured with the
   lead's OK. Before 5e-4, CNY text goldens of
   `render_context` (Brief and Review configs, both languages) and of the export on the fixture. After each session the
   CNY bodies equal the goldens apart from `ADDITIVE_KEYS`, the renames of rows 28, 29 and 31, T8's currencies, and in text the
   T10.2 line and T12's `—` for `None`. Existing suites keep their numbers (`tests/financial_analysis/test_cash_flow*.py`,
   `test_forecaster*.py`, `tests/services/test_mistakes_log*.py`, `tests/api/test_value_trap*.py`,
   `tests/services/ai_advisor/`, `tests/services/test_context_generator*.py`).
2. **Balance sheet**: the T3.4 table to the cent; a liability pair with one side zero → the snapshot's leaves all null
   with `missing_native`; an unlisted asset `_USD` key, non-zero → `foreign_column_unpaired`; natives, grams and rates
   unchanged; `columns_not_converted` lists the aggregate and the ratio; never a leaf = CNY ÷ u where a sibling exists.
3. **Income and expense**: the G5 worked example through `/income-expense/history` ($1,000.00 + $2,000.00); a
   `computed` column null in USD; a `reference` column unchanged; an unknown month nulls only that month.
4. **Cash flow**: trends from R months (`savings_rate` from R averages); one unknown month → averages null with
   `unavailable_reason`; forecast null with `forecast_reason`; the forecast reads the DB-merged mapping (an override
   applied in the fixture changes it in both views alike).
5. **Envelope**: every flipped row carries it (arrays in headers); no stored rate → USD requests served CNY with
   `rate_unavailable`; `CNY_BY_DESIGN` rows → `cny_by_design`; the T9.2 routes' converted fields carry `reason null`
   with their stored fields listed.
6. **Mistakes log**: the T6 example; a null cost → `est_cost_in_view` null with no reason; no rate near `error_date`
   → `missing_rate`; the panel's block carries the same values; a USD-view PATCH stores the typed CNY unchanged.
7. **Loss-review context**: a USD asset's `position.market_value` in USD = its native value (not CNY ÷ u); in CNY
   the old figure; `value_currency`; the draft's prompt JSON (mocked LLM) holds the R value.
8. **Natives**: timeline trade `currency` from the row, else the registry, else null; row 31 `amount` present, no
   `amount_cny`, value unchanged (C1–C4 of `field-renames-cny.md`).
9. **AI context**: a synthetic portfolio (USD rows at rate r, CNY rows): USD-view net worth line × r = the CNY line
   to the unit; the holdings header names R; account returns say "in USD terms"; the Currency block's exposure in
   the USD view lists CNY; an unknown figure prints `unknown (…)`, never `$0`; the T10.2 line in EN and zh-CN.
10. **Stored outputs**: a brief generated in USD (mocked LLM) stores `reporting_currency "USD"`, `fx_rate`, `fx_as_of`;
    `/brief/latest` returns `written_currency "USD"` even for a CNY request and content as stored; an old row without
    the key reads `written_currency "CNY"`, `written_fx_rate null`; the review's North Star block uses `$`.
11. **Export**: liabilities in USD from the native siblings; per-asset rows from `PnlInR`; `None` prints `—`;
    headers match the text's first line.
12. **Integrity**: `--check-integrity` 18/18 before and after each session (no check path is touched).
13. **Audit pages in R (T9.1, T9.2)**: synthetic rows, USDCNY 7.10: a USD row with native $1,000.00 and stored CNY
    7,300.00 (the sync's rate) and a CNY row of ¥7,100.00 in one class and source → USD view `total_value` /
    `current_value` **2,000.00** (not 14,400 ÷ 7.10 = 2,028.17); CNY view 14,400.00 as stored. The class with the
    native-less USD row → `null` with `missing_native` on its class, its source and its asset row, and on the
    asset-class `total_value`; the other class stays known. `cny_by_design_fields` values (`last_run.net_worth_after`,
    `source_reconciliation[].db_value`) identical in both views; `market_price` and quantities unchanged; renames 28–29
    grep clean in `src/`, `ux-command-center/` and `tests/` (C1–C4 of `field-renames-cny.md`); vitest's audit page
    fixtures use the new keys.

## T18. Rulings (2026-11-29)

**Owner:**
1. **O1 Audit pages: convert where possible** (T9). Live holdings sums are served in R: Operations (pipeline sources,
   portfolio-audit classes, the asset-class audit, the case file's current value), Asset Audit and Tier Audit (rows
   28–29 renamed, T15). Stored audit records keep CNY with `cny_by_design`: source health (row 30), sync reports, the
   sync-history detail, any persisted CNY snapshot; never a stored CNY total ÷ rate. Integrity-check values stay CNY
   (T9.5). *Replaces the proposal "all audit pages CNY by design" and the proposed L8.*
2. **O2 Mistake cost** (T6): converted at the mistake's date (`error_date`) rate; the form edits the CNY amount.
3. **O3 AI outputs** (T10–T12): follow the view; the scheduled brief follows the saved profile; stored briefs,
   reviews and analyses keep and state their written currency.
4. **O4 Cash-flow averages** (T5): in the USD view "—" with the reason while any month in the window is unknown
   (today 2026-08, BACKLOG R10).
5. **O5 Wording** (WS-6): the worker adds these strings to the glossary marked "⚠ needs owner ruling"; the owner rules later:
   "Amounts in {currency}" / "金额单位：{currency}"; "Audit pages show the stored CNY values" / "审计页面显示存储的人民币数值"
   (now shown on the T9.3 routes and beside the T9.2 fields: "Stored at sync, in CNY" / "同步时存储，人民币" added for
   those fields); "Written in {currency}" / "以{currency}撰写"; "Cost as typed (CNY) · {amount} at the rate of {date}" /
   "录入金额（人民币）· 按{date}汇率折合{amount}"; "configured rate, not a market rate" / "配置汇率，非市场汇率".

**Lead:** L1 (`cny_by_design` and `CNY_BY_DESIGN`), L2 (USD liabilities paired by name), L3 (the forecast on the
DB-merged mapping), L4 (`format_currency(None)` → `—`), L5 (written currency stored without a migration), L6 (Compass
markdown envelope), L7 (the amounts line in both views), L9 (the "cost under 100" guard in R units) and L10 (T3.5 and
the loss-review mislabel to BACKLOG; B22 holds T3.5) accepted as proposed. **L8 replaced by O1**: rows 28–29 convert,
row 30 stays CNY (T15). The T2 per-field list (`cny_by_design_fields`) follows from O1 and is the planner's choice
over `<field>_reason` keys; the lead may overrule it before 5e-2b.

## Validation Checklist

- [ ] 5e-1: `workbook_in_r.py`; six Tier D rows flipped; T3.4 and G5 examples; CNY goldens identical
- [ ] 5e-2a: `cny_by_design`; 8 `CNY_BY_DESIGN` rows; row 31 renamed; timeline and case-file event currency
- [ ] 5e-2b: audit live sums in R (T9.1); rows 28–29 renamed; five Tier D rows flipped; `cny_by_design_fields` on two routes
- [ ] 5e-3: mistakes log and loss-review context in R; two rows flipped
- [ ] 5e-4: AI context in R; CNY text goldens identical apart from the T10.2 line
- [ ] 5e-5: stored outputs carry `written_currency`; generators in R; row 32
- [ ] 5e-6: export in R; Compass markdown row flipped; `TEXT_OUTPUTS`
- [ ] `--check-integrity` 18/18 before and after each session; `./dev.sh verify --full` green; `bash scripts/verify.sh` exit 0
