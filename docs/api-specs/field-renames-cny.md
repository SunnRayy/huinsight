# Spec: `*_cny` Output Field Renames

> Feature: every API output field whose name says CNY (or whose value is a hard-coded `"CNY"`) is renamed
> to a neutral name before its endpoint may serve USD (ADR-030 amendment 2026-11-22 item 7). One list,
> old → new, with the workstream that renames each, the producer and consumers (file:line), and the
> stored inputs that keep their names.
> Status: Ready (written 2026-11-22 by the Fable planner; lead review pending)
> Last Updated: 2026-11-23 (row 25 added by returns-in-usd.md A6; former rows 25–31 are now 26–32); 2026-11-23 rows 26–27 amended by the WS-5d specs (`goals-target-currency.md` G5.3, `attribution.md` AM.7)

Program: `docs/archive/2026-11-17-dual-currency-program.md` §2.5 ("Response contract"). Companions:
`docs/api-specs/reporting-currency.md` A5 (the envelope; "an endpoint may declare `usd=True` only once its
`*_cny` output names are renamed or are CNY by definition"), `docs/api-specs/money-conversion-layer.md`
§A6 (Tier A) and §A9 (amendment 2026-11-22 b: which Tier A rows WS-5b flips). Line numbers are as of
`9020c327`.

---

## Section A: Contract

### A1. Naming rule

- Drop the `_cny` suffix: `invested_cny` → `invested`. The value is in the response's served currency
  (`reporting_currency` in the body or `X-Reporting-Currency`), the same rule every neutral money field of
  the endpoint already follows (`market_value`, `cost_basis`, `unrealized_pl`).
- When the bare name would collide with an existing key of the **same object**, or would read as a rate,
  a qualifier replaces the suffix (A3 marks these). Never `_r`, `_rc` or a currency code.
- A field whose value names a currency (`"currency": "CNY"` on Compass allocation rows,
  `reporting_currency: "CNY"` in the fx-effect body) keeps its name and reports the **served** currency.
- Native fields keep their names and values (`unrealized_pl_native`, `realized_pl_native`, `pl_native`,
  `pnl_currency`, `native_start`, `native_end`, `net_flows_native`): they are never converted.
- Rate fields named after a pair keep their names (`usd_cny_today`, `usd_cny`, `usd_cny_date`,
  `usd_cny_source`, `usd_cny_fallback`, `rates.USDCNY`): they are rates, not money.

### A2. How a rename ships (recommendation: one step, no alias)

Each rename is **one mechanical change** in one worker session: producer, every backend and frontend
consumer, tests, fixtures and the endpoint's spec, together, before or in the same change as the flip to
`reporting_context(usd=True)`. **The old name is not kept alongside for a release.** Reasons:

1. **One consumer, shipped atomically.** The only reader of these responses is this repo's frontend, built
   into the same image as the API (`Dockerfile:6-9`), so the producer and its readers change in one deploy.
   The public `huinsight` release is generated from the same source. No external client exists.
2. **An alias is two fields for one fact** (memory "Two-sources signature bug"), and a `*_cny` key holding
   a USD figure is the lie amendment item 7 forbids. Keeping `invested_cny` next to `invested` would
   require it to be either wrong in the USD view or a second, CNY-only computation.
3. **The consumers are few and listed** (A3, A4): 3 frontend reads, 2 frontend type lines and 6 test files
   for the WS-5b names. A grep proves completeness (C2).

Cost: a browser tab still running the old bundle after a deploy shows "—" for a renamed field until it
reloads, as with any deploy. Acceptable for a single-owner app.

Golden bodies (`tests/api/golden/money_envelope/`) are recaptured for the renamed keys only, with the
lead's OK (`UIS_CAPTURE_MONEY_GOLDENS=1`, `tests/api/test_money_envelope_golden.py:1-12`); the worker shows
that the recaptured file differs from the old one by the key names alone (C3).

### A3. Renames, by workstream

**WS-5b sessions 1–2 (Tier A rows flipped in WS-5b; `money-conversion-layer.md` §A9 item 1):**

| # | Endpoint | Old → new | Producer | Consumers to change |
|---|---|---|---|---|
| 1 | `GET /compass/allocation?include_pending=true` | `provisional_delta_cny` → `provisional_delta` | `src/services/compass_allocation.py:410` | `ux-command-center/src/services/api/types.ts:102`; `ux-command-center/pages/Compass.tsx:360`; `ux-command-center/tests/compass-pending-overlay.test.tsx:64`; `tests/services/test_compass_pending_overlay.py:195-347` (10 asserts); docstring `src/api/routes/compass.py:234`; `docs/api-specs/compass-report.md:124` |
| 2 | `GET /compass/allocation` (both shapes) | `currency: "CNY"` → value = served R (name kept) | `src/services/compass_allocation.py:199-244, 312, 360` | `ux-command-center/pages/Compass.tsx:370` (`formatCurrency(…, row.currency)`; correct in both views once WS-6 serves USD) |
| 3 | `GET /performance/movers` | `pl_impact_cny` → `pl_impact` | `src/api/routes/performance.py:876-938` (row, group sum, sort key) | `types.ts:2110`; `ux-command-center/pages/dashboard/DashboardCards.tsx:297`; `ux-command-center/tests/movers-card.test.tsx:77, 97`; `tests/api/test_performance_movers.py:171-335`; `docs/api-specs/top-movers.md:15-62` |
| 4 | `GET /performance/gains` (per asset) | `invested_cny` → `invested` | `src/api/routes/performance.py:334` | `types.ts:411`; `tests/api/test_gains_analysis_engine_parity.py:185, 190`; `ux-command-center/pages/Performance.tsx:665` (XIRR tooltip; found at rename time, WS-5b-2) |
| 5 | `GET /performance/by-class` (top and sub class) | `invested_cny` → `invested` | `src/api/routes/performance.py:533, 574` | `types.ts:484, 515`; `tests/api/test_by_class_engine_parity.py:281` |
| 6 | `GET /performance/summary` | `fx_effect_cny` → **removed** (superseded by `fx_effect`, `fx-effect.md` A6 "removed in Phase 2"; no frontend reads it) | `src/api/routes/performance.py:214-217` (and `_fx_effect`, `:164-170`, if nothing else calls it) | `types.ts:256` and the comment at `:325`; `tests/api/test_performance_summary_engine_parity.py:272`; `tests/services/fx_effect/test_pnl_fields.py:103`; docstrings `src/services/fx_effect/reconcile.py:3, 27`; `docs/api-specs/returns-owner-actions.md:83`. `usd_flow_fx_effect` itself stays (the reconciliation and the bridge use it) |
| 7 | `GET /wealthos/summary` | `remaining_cost_basis_cny` → `remaining_cost_basis` | `src/api/routes/data.py:496` | `types.ts:167`; `ux-command-center/pages/WealthOS.tsx:135`; `tests/api/test_wealthos_endpoints.py:51`; `tests/api/test_wealthos_summary.py:29`. Renamed in WS-5b session 2 (it formats `/performance/summary`'s `total_cost_basis`); the endpoint flips in WS-5c (§A9 item 1) |

**WS-5b session 3 (currency effect in R; flips `/performance/fx-effect` and `/series`):**

| # | Field (object) | Old → new | Producer | Consumers to change |
|---|---|---|---|---|
| 8 | `not_included.value_cny` | → `not_included.value` | `src/services/fx_effect/engine.py:100` | `types.ts:355`; `ux-command-center/components/performance/CurrencySection.tsx:117`; `ux-command-center/pages/dashboard/HeroKpis.test.tsx:49`; `ux-command-center/tests/currency-section.test.tsx:38, 162`; **backend** `src/services/ai_advisor/fx_context.py:121` |
| 9 | `rows[].value_end_cny` | → `value_end` | `src/services/fx_effect/engine.py:78` (from `Calc.value_end_cny`, `methods.py:199, 226`: internal attribute, may keep its name) | `types.ts:320`; `CurrencySection.tsx:146-148`; `tests/currency-section.test.tsx:23, 30` |
| 10 | `reconciliation.bridge_fx_cny` | → `bridge_fx` | `src/services/fx_effect/reconcile.py:55` | `types.ts:325-326, 331`; `tests/currency-section.test.tsx:163, 179` |
| 11 | `reconciliation.rate_source_difference_cny` | → `rate_source_difference` | `reconcile.py:57` | `types.ts:330`; `CurrencySection.tsx:109`; `tests/currency-section.test.tsx:163, 179` |
| 12 | `reconciliation.difference_cny` | → `difference` | `reconcile.py:58` | `types.ts:331-332`; `CurrencySection.tsx:105, 108`; `tests/currency-section.test.tsx:163, 179` |
| 13 | `reporting_currency: "CNY"` (body, both endpoints) | value = served R (name kept; otherwise `with_envelope` raises `EnvelopeCollision`, `src/services/money/reporting.py:236-241`) | `engine.py:159, 219` | `types.ts` `FxEffectResponse.reporting_currency: "CNY"` widens to `"CNY" \| "USD"` |

`docs/api-specs/fx-effect.md` A3 (types) is amended in the same change.

**WS-5c (flips with Returns; `/performance/lifetime-bridge` and `/wealthos/summary` move there, §A9 item 1):**

| # | Field | Old → new | Producer | Frontend consumer |
|---|---|---|---|---|
| 14 | bridge `lines[].amount_cny`, `items[].amount_cny` | → `amount` | `src/services/pnl/bridge.py:88-97, 129, 277-291` | `types.ts:421, 425`; `components/performance/LifetimeBridge.tsx:42-61` |
| 15 | `items[].net_cny`, `items[].gross_cny` | → `net`, `gross` | `bridge.py:88-89` | `types.ts:427-428` |
| 16 | `overview_lifetime_cny` (top and `by_source[]`) | → `overview_lifetime` | `bridge.py:115, 270, 299` | `types.ts:433, 445`; `LifetimeBridge.tsx:50` |
| 17 | `returns_gain_cny` (top and `by_source[]`) | → `returns_gain` | `bridge.py:116, 264-300` | `types.ts:434, 446` |
| 18 | `by_source[].after_window_cny`, `to_today_cny`, `before_window_cny`, `remainder_cny` | → `after_window`, `to_today`, `before_window`, `remainder` | `bridge.py:117-121, 264-290` | `types.ts:435`; `LifetimeBridge.tsx:56` (remainder only; the others are untyped) |
| 19 | `by_source[].fx_cny` | → `fx_flows` (qualifier: a bare `fx` reads as a rate) | `bridge.py:119, 264-282` | untyped |
| 20 | `by_source[].scope_cny` | → `outside_scope` (qualifier: the top level already has `scope`, a string, `bridge.py:298`) | `bridge.py:271, 285` | untyped |
| 21 | `closing_error_cny`, `unexplained_cny`, `threshold_cny` | → `closing_error`, `unexplained`, `threshold` | `bridge.py:303-305` | `types.ts:449-451`; `LifetimeBridge.tsx:69` |
| 22 | `account_returns.investment_bridge.opening_value_cny`, `net_external_flow_cny`, `investment_gain_cny`, `closing_value_cny` (`/wealthos/summary`, `/performance/returns`) | → `opening_value`, `net_external_flow`, `investment_gain`, `closing_value` | `src/services/investment_returns.py:52-55` (from `src/financial_analysis/twr.py:325-328`, internal) | `types.ts:1006-1009`; `components/performance/ReturnsTab.tsx:57-60`; `tests/performance-batch6.test.tsx:63-64`. **Stored keys stay:** `src/services/sync_metrics_log.py:90-93` writes them into `sync_metrics_log.metrics` (pipeline, CNY by definition): map the new response names to the old stored keys at that write |
| 23 | `account_returns.account_series[].value_cny`, `invested_cny` | → `value`, `invested` | `src/services/investment_returns.py:68` | `types.ts:996`; `ReturnsTab.tsx:74-75`; `tests/performance-batch6.test.tsx:66-67, 282`; `tests/financial_analysis/test_projection_account_basis.py:139-142`; `docs/api-specs/performance-report.md:230` |
| 24 | `account_returns.currency: "CNY"` | value = served R (name kept) | `investment_returns.py:74` | — |
| 25 | `GET /performance/risk-metrics` `currency: "CNY"` | value = served R (name kept). Added by `returns-in-usd.md` A6 (WS-5c session 2); the rows after it were renumbered then | `src/services/investment_risk.py` (`risk_from_inputs`) | — (not typed) |

**WS-5d (attribution, North Star):**

| # | Field | Old → new | Producer | Frontend consumer |
|---|---|---|---|---|
| 26 | North Star flows `amount_cny` (`/north-star/flows/unclassified`, `/classified`, tag results) | → `amount` | `src/services/north_star_flows.py:376, 405, 843, 927, 982, 1004` | `types.ts:2350, 2368, 2391, 2400` (comment); `pages/CashFlowClassification.tsx:68-101, 744`. Request bodies and `cash_flow_tags.amount_cny` (stored) keep the name. Value in R by `goals-target-currency.md` G5.3 (transaction rows at today's rate, FS-cash deltas at the month-end rate; writers stay CNY) |
| 27 | Attribution asset events `amount_cny` (`/attribution/asset/{asset_id}`) | → **`amount_native`**, plus a new `currency` key — **settled 2026-11-23** (`attribution.md` amendment AM.7): the value is `transactions.amount_net`, native and signed by each reader's convention (Rule 26), so it is renamed with a qualifier, reported as the magnitude `abs(amount_net)` and **not converted** (as row 31) | `src/services/attribution.py:1026` | `types.ts` `AttributionAssetEvent` (about `:3049-3055`); no page renders it; `tests/api/test_attribution_routes.py` |

**WS-5e (Tier D surfaces):**

| # | Field | Old → new | Producer | Frontend consumer |
|---|---|---|---|---|
| 28 | `GET /operations/pipeline` `sources[].total_value_cny` | → `total_value`, **in R** (amended 2026-11-29, T15/O1: a live sum over current rows, native first) | `src/api/routes/operations.py:884, 909` | `types.ts:1265`; `components/operations/PipelinePanel.tsx:175` |
| 29 | `GET /taxonomy/audit` `assets[].market_value_cny` | → `market_value`, **in R** (amended 2026-11-29, T15/O1: a live per-asset value) | `src/api/routes/taxonomy.py:419` | `types.ts:710`; `pages/AssetAudit.tsx:36-317`; `pages/TierAudit.tsx:26-248` (local interfaces) |
| 30 | `GET /settings/sources/health` `net_value_cny` | **kept** (amended 2026-11-29, T15/O1): the last sync record's stored per-source value, CNY by definition and by design (`reason "cny_by_design"`); serving it in R would be a stored CNY total ÷ u | `src/api/routes/settings.py:249, 1719-1761` | `types.ts:1825`; `components/settings/SourceHealthDashboard.tsx:154`; `components/settings/DataSourceManager.tsx:380`; `tests/source-health-dashboard.test.tsx:37-78` |
| 31 | `GET /ai-advisor/trades/pending-verification` `amount_cny` | → `amount` (**done 5e-2a, 2026-11-29**) — **the value is native** (`trade_logs.amount` with its `currency`, `src/api/routes/ai_advisor.py:2173-2174`): a mislabel, renamed, **not converted** | `ai_advisor.py:2173` | `types.ts:2000`; `tests/pending-verification-list.test.tsx:52-159` |
| 32 | AI context positions `market_value_cny` | → `market_value` (in R) + `value_currency` (`text-outputs-currency.md` T10.4, T15) | `src/services/ai_advisor/context_builder.py:630` (read by `src/analysis/pipeline.py:269`) | none (prompt text) |

### A4. Names that stay (stored inputs, CNY by definition, rates)

| Name | Where | Why it stays |
|---|---|---|
| `cost_basis_cny`, `realized_pnl_cny` | `manual_asset_pnl` columns (`src/database/connector.py:1696-1704`); `src/api/routes/manual_pnl.py:165-166`; `ux-command-center/src/services/api/manual-pnl.ts:21-54`; `components/wealthos/LogPnlDialog.tsx:41-67` | Owner-entered amounts, stored as entered in CNY (money-conversion-layer.md §A7 "Owner-entered CNY amounts"); the input form states CNY. The P&L endpoints that **use** them convert at the entry date (§A9 item 4) |
| `est_cost_cny` | mistakes log (`src/services/mistakes_log.py:24-232`; `src/services/api/north-star.ts:74-78`; `types.ts:2593-2621`; `components/MistakeForm.tsx`, `MistakesTable.tsx:41`) | Owner-entered; stored as entered. Display conversion is WS-5e's call, the name stays |
| `amount_cny` in `FlowReviewDecision` (`types.ts:989`; `components/performance/FlowReviewCard.tsx:82`), `external_flow_decisions.amount_cny` (`src/financial_analysis/flow_rules.py:214`) | Returns flow review | An owner correction of a stored CNY flow amount |
| `estimate_cny` (`FlowReviewItem`, `types.ts:983`; `flow_rules.py:392`), `before_cny`, `after_cny`, `net_change_cny` (`/performance/twr-rereview`, `src/api/routes/returns_owner.py:65`, `src/financial_analysis/twr_rereview.py:82-104`; `types.ts:939-952`; `components/settings/ReturnsInputs.tsx:218-273`) | Returns input review | They show the stored CNY column `investment_external_flows.amount_cny` under review: CNY by definition. These endpoints carry no envelope (not money-bearing in R) |
| `amount_cny`, `original_amount`, `fx_cny_per_native` columns of `investment_external_flows`; `holdings.market_value` (CNY, AGENTS.md Rule 2); `cash_flow_tags.amount_cny`; `income_expense_monthly` payload keys | stored tables | Pipeline and stored tables stay CNY (ADR-030 amendment item 3) |
| `sync_metrics_log.metrics` keys (`opening_value_cny`, …, `fx_used`) | `src/services/sync_metrics_log.py:90-93` | Stored history |
| `usd_cny_today` (`bridge.py:297`), `usd_cny`, `usd_cny_date`, `usd_cny_source`, `usd_cny_fallback` (`src/api/routes/valuation.py:238-242`; `pages/Valuation.tsx:79, 789`), `rates.USDCNY` / `HKDCNY` (fx-effect) | rates | A rate named after its pair |
| Python attributes (`AssetPnL.market_value_cny`, `cost_basis_cny`, `unrealized_cny`, `realized_cny`, `lifetime_cny`, `src/services/pnl/models.py:98-103`; `Calc.value_end_cny`) | internal | Not output names. They stay CNY (the engine computes native and CNY; R is applied at the formatter, money-conversion-layer.md §A3) |
| Frontend locals (`pages/BalanceSheet.tsx:74-224` `value_cny`, `pages/Compass.tsx:360` `deltaCNY`) | display code | Not API fields; WS-6 renames them with `useMoney()` |

### A5. Counts

| Workstream | Renamed output names | Value-only changes (`currency` fields) | Removed |
|---|---|---|---|
| WS-5b sessions 1–2 | 4 (`provisional_delta_cny`, `pl_impact_cny`, `invested_cny` on two endpoints, `remaining_cost_basis_cny`) | 1 (Compass allocation `currency`) | 1 (`fx_effect_cny`) |
| WS-5b session 3 | 5 (fx-effect: `value_cny`, `value_end_cny`, `bridge_fx_cny`, `rate_source_difference_cny`, `difference_cny`) | 1 (`reporting_currency`) | — |
| WS-5c | 20 (14 lifetime-bridge, 6 Returns) | 2 (`account_returns.currency`, account risk `currency`) | — |
| WS-5d | 2 (`amount_cny` → `amount` on the North Star flow surfaces; `amount_cny` → `amount_native` on attribution events, a native mislabel) | — | — |
| WS-5e | 4 (rows 28, 29, 31, 32); 1 kept as CNY by definition (row 30, `net_value_cny`) (amended 2026-11-29, `text-outputs-currency.md` T15) | — | — |
| Kept (A4) | about 15 stored, input and rate names | | |

The plan's estimate ("10 unique names in routes, 29 in frontend types", §2.5) counted names, not surfaces;
the table above is the authoritative list.

---

## Section C: Tests (acceptance)

1. **Per rename:** the endpoint's body has the new key with the old value (CNY view, synthetic DB) and no
   old key; the frontend test fixtures use the new key; vitest and the backend tests named in A3 pass.
2. **Completeness grep (per session, in the report):** `grep -rn "<old_name>" src tests ux-command-center/src
   ux-command-center/pages ux-command-center/components ux-command-center/tests docs/api-specs` prints only
   the A4 exceptions (stored columns, inputs) and dated changelog lines.
3. **Golden recapture:** for each recaptured golden, `diff` of the old and new file after replacing the old
   key with the new one is empty (key names only, no value moved).
4. **No alias:** no response object contains both an old and a new name (C1 asserts the old one is absent).

## Validation Checklist

- [ ] WS-5b: rows 1–7 done in sessions 1–2 (rows 1–3: 5b-1; rows 4–7: 5b-2), rows 8–13 in session 3, before the matching `usd=True` flip
- [ ] WS-5c: rows 14–25 (stored `sync_metrics_log` keys mapped, not renamed)
- [ ] WS-5d: row 26 (session 5d-2), row 27 (session 5d-3; currency settled 2026-11-23: native, `amount_native` + `currency`)
- [ ] WS-5e: rows 28–32
- [ ] WS-7: `grep -rnE "\"[a-z_]+_cny\"" src/api src/services` shows only A4 names
