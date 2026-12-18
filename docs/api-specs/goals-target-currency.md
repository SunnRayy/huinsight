# Spec: Goals with a Target Currency; Forecast, North Star and Contributions in the Reporting Currency

> Feature: a goal carries its own currency (`target_currency`, D6, default CNY); goal progress, probability,
> the North Star glide path and the forecast levers are evaluated in the goal's currency and shown in the
> served reporting currency R at today's rate; the generic projection, contributions (workbook ledger, RSU,
> classified flows) and the North Star panel are served in R (Program DCY Phase 2, WS-5d)
> Status: Accepted 2026-11-23 (Fable planner; lead-reviewed). The owner ruled G10: a goal is judged in its own currency
> (existing goals become CNY; probability and years don't change with the toggle; a USD goal uses the USD-terms
> return); Projections in the USD view default to the USD-terms return and volatility, labelled. New zh wording
> goes to `docs/i18n-glossary.md` for the owner's ruling.
> Last Updated: 2026-11-23

Program: `docs/archive/2026-11-17-dual-currency-program.md` §2.5 (rows "Contributions, income and expense,
balance sheet" and "Goals, forecast"), §3 row WS-5d, §4 D6. Decision record: ADR-030 §4 and the amendment of
2026-11-22 (items 2–8). Companions: `money-conversion-layer.md` (A2, A4, A7, §A9 items 2, 4, 6),
`reporting-currency.md` (A5 envelope, A6 unknown-rate behaviour), `returns-in-usd.md` (A1 account returns in R,
A4.1 account risk in R, A5 `preload_rates`), `field-renames-cny.md` row 26, `attribution.md` amendment
2026-11-23 (AM.5 uses §G5 here). Existing contracts this amends: `docs/api-specs/north-star.md`,
`docs/api-specs/forecast.md`. Line numbers are as of `c2477cbd`; workers grep before editing.

Terms: as in `money-conversion-layer.md`. Also:
- **G**: a goal's `target_currency`. **R**: the served reporting currency. **u(t)**: USDCNY on day t,
  `ctx.rate("USDCNY", t)`; **u_today**: `ctx.today_rate("USDCNY").rate` (the envelope's `fx_rate`).
- **Rate basis T ("today")**: native amount → R at u_today. **Rate basis D ("dated")**: native amount → R at
  the amount's own date (a flow date, or a ledger month's last day capped at today).
- **Goal-bound figure**: a figure that answers "will I reach this goal": progress, probability, years to
  target, required CAGR, and the amounts that feed them.

---

## Section A: Contract

### G0. What exists today (audit, 2026-11-23; mirror read-only, structure and counts only)

| Surface | Route | Service | Currency today |
|---|---|---|---|
| Goals CRUD | `GET/POST /analytics/goals`, `PUT/DELETE /analytics/goals/{id}` (`src/api/routes/analytics.py:202-301`) | `src/financial_analysis/goals.py` | CNY implied; no currency column |
| Goal probability | `GET /analytics/goals/{id}/probability` (`analytics.py:304-372`) | `calculate_goal_probability` (`goals.py:243`), `forecast_basis` | CNY |
| Generic projection | `GET /analytics/projection`, `/projection/defaults` (`analytics.py:14-128`) | `monte_carlo.calculate_portfolio_projection` (initial value = Σ latest `market_value`, `monte_carlo.py:173-197`), `projection_defaults.forecast_basis` (`:200-228`: `build_investment_returns(db)`, `build_investment_risk`, no `ctx`), `avg_monthly_investment` (`:236`) | CNY; query params `annual_contribution`, `goal_target` are CNY |
| Forecast levers | `GET /forecast/levers` (`src/api/routes/forecast.py:23`) | `src/services/forecast_levers.py:88` | CNY |
| North Star panel | `GET /north-star/panel?monthly_contribution=` (`src/api/routes/north_star.py:112`) | `north_star_panel` (`src/services/north_star.py:45`): `contribution_metrics`, `time_in_market`, `list_unforced_errors`, `glide_path` (`north_star_glide.py:341-473`) | CNY; `monthly_contribution` param CNY |
| Contributions | `GET /north-star/contributions` (`north_star.py:296`) | `contributions_summary` (`north_star_flows.py:1149`) → `contribution_metrics` (`:1321`), `contributions_summary_v2` (`investment_contributions.py:177`), `rsu_vest_gross_ttm` / `rsu_retained_ttm` (`rsu_contributions.py:134, 363`) | CNY: transactions at **today's** rate (`_amount_to_cny`, `north_star_flows.py:196-221`); ledger as entered; RSU at today's rate |
| Flow lists, tag writes | `/north-star/flows/unclassified`, `/classified`, `PUT /flows/tag`, `PUT /flows/tag/bulk` (`north_star.py:183-330`) | `north_star_flows.py` | `amount_cny` (row 26) |
| North Star target | — | `goal_resolver.resolve_north_star_goal` (`src/services/goal_resolver.py:51-82`): the active retirement goal, else `north_star.target_net_worth_cny` from config (labelled fallback) | CNY |

- `goals` (`src/database/schema.sql:489`, also `ensure_goals_table`, `goals.py:74-91`): `target_amount`,
  `target_date`, legacy `current_amount` and `monthly_contribution` (not authoritative since 2026-07-26), no
  currency. The mirror holds **1** goal.
- Every goal-bound computation is linear in its money inputs: the glide path (`future_value`,
  `months_to_target`, `_required_cagr`) and the Monte Carlo (multiplicative returns, additive contributions)
  give the same years, CAGR and probability when every money input is scaled by one constant.
- The frontend computes progress itself as `live.current_amount / target_amount`
  (`ux-command-center/pages/Analytics.tsx:172`): wrong as soon as G ≠ R. G3 moves it to the backend.
- `income_expense_monthly` (the workbook ledger): 84 months, 2019-11 → 2026-10; 4 `_USD` sibling columns,
  each paired with a CNY twin of the same name without the suffix, and the owner's rate column (reference
  only, D1). Every ledger month end is after the first stored rate (2019-10-25).
- `cash_flow_tags`: transaction tags (external contribution, internal transfer, income reinvested) and FS-cash
  delta tags. Of the FS-cash candidates, the workbook USD deposits (4) and the HKD deposit (1) are exposure
  assets (`config/fx_exposure.yaml`): their stored CNY delta mixes the balance change and the owner's rate move.

### G1. Storage: `goals.target_currency` (migration V218, additive, reversible)

`src/database/migrations/218_goals_target_currency.sql` (take the next free number after the attribution
amendment's V217), a V218 block in `run_migrations` (`src/database/connector.py`), mirrored in the `goals`
CREATE of `src/database/schema.sql:489-503` **and** of `ensure_goals_table` (`goals.py:74-91`):

```sql
ALTER TABLE goals ADD COLUMN IF NOT EXISTS target_currency VARCHAR DEFAULT 'CNY';
```

- **Existing goals are CNY** (D6): DuckDB fills existing rows with the default when it adds the column; the
  worker proves it on a temp DB with a pre-V218 `goals` row. Unlike `user_profile.reporting_currency` (V216,
  NULL = "never chosen"), a goal's currency is a fact about the amount the owner typed, and every existing
  amount was typed in CNY, so the default is stored, not implied. Readers still treat NULL as CNY (a row
  written by an old binary between deploys).
- Allowed values: `CNY`, `USD` (the two view currencies). HKD is an exposure, not a view (plan §2.6): refused.
- Reversal: `ALTER TABLE goals DROP COLUMN target_currency` and remove the V218 block (no data is lost: the
  amounts are untouched). Retention: one column on a table of a few rows (AGENTS.md Rule 25).
- The legacy columns `current_amount` and `monthly_contribution` are in G (as typed at creation). They stay
  legacy: never converted, never used.
- `config/verification.yaml` `north_star.target_net_worth_cny` (the resolver's labelled fallback) is CNY by
  its name: the resolver reports `target_currency: "CNY"` for it.

### G2. Goals API

**Request bodies** (`GoalCreate`, `GoalUpdate`, `analytics.py:173-202`):

```typescript
interface GoalCreate { /* existing fields */ target_currency?: "CNY" | "USD"; }   // default "CNY"
interface GoalUpdate { /* existing fields */ target_currency?: "CNY" | "USD"; }
```

| Case | Result |
|---|---|
| `target_currency` not `CNY`/`USD` (after trim and upper-case) | 422 `{"error": {"code": "ERR_GOAL_CURRENCY", "message": "Goal currency must be CNY or USD"}}` (Rule 12 helper) |
| PUT with `target_currency` that differs from the stored one **and no `target_amount`** | 422 `ERR_GOAL_CURRENCY` "Changing a goal's currency needs its target amount in the new currency". Relabelling ¥15,000,000 as $15,000,000 is never silent; the system does not convert a goal on the owner's behalf (the amount is the owner's) |
| POST/PUT success | the goal as stored, with `target_currency`; no envelope (these routes use `get_writable_db`; their only money fields are the goal's own amounts in G) |

**`GET /analytics/goals`** takes `ctx = Depends(reporting_context(usd=True))` and carries the envelope
(array body: headers only, `reporting-currency.md` A5). Each item:

```typescript
interface GoalItem {
  /* existing: id, name, target_amount, target_date, goal_type, status, notes, created_at, months_remaining,
     legacy current_amount, monthly_contribution (in G) */
  target_currency: "CNY" | "USD";        // G; target_amount is in G, as typed
  target_in_view: number | null;         // target_amount → R at today's rate (identity when G = R)
  target_in_view_reason: "missing_rate" | null;
  progress_pct: number | null;           // G3; null with progress_reason
  progress_reason: "missing_rate" | "missing_native" | null;
  live: {                                 // portfolio-level, in R (unchanged keys)
    current_amount: number | null;        // liquid net worth in R (G4.1), null with current_amount_reason
    monthly_contribution: number | null;  // contribution run-rate in R (G5.4); null with run_rate_status as today
    run_rate_status: string;
  };
}
```

### G3. Progress

`progress_pct = 100 × P0_G ÷ target_amount`, where `P0_G` is the liquid net worth computed **in G** (G4.1 with a
context for G). It does not depend on R. In the view currency the same ratio is
`live.current_amount ÷ target_in_view` once every foreign row carries today's rate (right after a sync); the
backend value is the one shown (WS-6 stops dividing in the frontend). Not clamped at 100 (the frontend clamps
the bar, as today). `P0_G` unknown → `progress_pct` null with its reason.

**Worked example (synthetic; G9 item 3).** Liquid holdings: $50,000 of USD assets and ¥300,000 of CNY assets;
u_today 7.00. Goal A: ¥1,000,000 (G = CNY). Goal B: $100,000 (G = USD).

| | CNY view | USD view |
|---|---|---|
| `live.current_amount` | 650,000.00 | 50,000 + 300,000 ÷ 7 = 92,857.14 |
| Goal A `target_in_view` / `progress_pct` | 1,000,000.00 / 65.00 | 142,857.14 / 65.00 |
| Goal B `target_in_view` / `progress_pct` | 700,000.00 / 92.86 | 100,000.00 / 92.86 |

If the dollar then falls to 6.60 with no price move: Goal A's progress falls to 63.00 (the portfolio is
worth fewer yuan), Goal B's rises to 95.45 (worth more dollars). That is the point of a goal currency.

### G4. Goal-bound figures are evaluated in the goal's currency

A goal is a target in G, so whether it is reached is a question in G. Every goal-bound computation builds one
**goal context** for G (`goal_context(ctx, G)`: `ctx` itself when G = R, else a `ReportingContext` for G on
the same connection and the same today rate; if G = USD and no stored rate exists, the goal-bound figures are
null with `missing_rate`) and runs the existing engine on inputs in G:

| Input | In G |
|---|---|
| Principal P0 (`_default_net_worth`, `north_star_glide.py:200-224`) | liquid net worth in G (G4.1) |
| Contribution run-rate (`_contribution_run_rate`, `:279-338`) | the run-rate in G (G5.4) |
| Expected return, volatility (`forecast_basis`, `projection_defaults.py:200-228`) | the account TWR and volatility **in G terms**: `build_investment_returns(db, ctx=gctx)`, `build_investment_risk(db, ctx=gctx)` (`returns-in-usd.md` A1, A4.1). For a CNY goal: exactly today's figures |
| Target | `target_amount` (in G) |
| Scenario amounts from the request (`monthly_contribution` of `/north-star/panel`) | the request value is in R (G8) → G at today's rate |

Outputs: years to target, required CAGR, probability and every percentage are reported **as computed in G**,
identical in both views. Money outputs (`current_nw`, `target`, `monthly_contribution`, `run_rate_monthly`,
`current_run_rate_monthly`, `headline.contribution_monthly`, the levers' amounts) are the G figures converted
to R at today's rate (`ctx.to_r(x, G)` with `on=None`), and the block states it: `amounts_rate_basis: "today"`,
`target_currency`, `evaluation_currency: G`. This is the plan's "projection runs in R with the rate held at
today's level, stated on the page" (§2.5): one computation, one conversion of its result; never a second
computation in R that could disagree.

Applies to: `GET /analytics/goals/{id}/probability`, `glide_path` (in `/north-star/panel`), `GET /forecast/levers`.
The North Star goal comes from `resolve_north_star_goal`, which gains `target_currency` (G1).

**G4.1 Liquid net worth in a currency.** `_default_net_worth(db, *, ctx=None)`: the same asset set (the
`fetch_included_asset_ids` filter, `LATEST_SNAPSHOT_CTE`, `is_shadow = FALSE`) summed in `ctx.currency` by
`money/holdings_value.py` (native first, `money-conversion-layer.md` §A9 item 2): rows in that currency at
`market_value_native`, others at `market_value` (CNY) → that currency at today's rate. `ctx` None → CNY,
unchanged. A row of currency R with no native value → null, `missing_native`. The same helper gives the Monte
Carlo initial value (`monte_carlo.py:173-197`, G6).

Consequence (tests G9 item 4): in the USD view a CNY goal's probability, years and CAGR equal the CNY view's
exactly; its money fields equal the CNY view's ÷ u_today.

### G5. Contributions in R

**Rule: each field keeps the rate basis its CNY value already has.** The CNY view does not change, so a field
whose CNY value uses today's rate is served on basis T, and a field whose CNY value is an amount recorded at
its own date (the owner's ledger, an FS balance delta) is served on basis D. Native first throughout.

**G5.1 The workbook ledger in R** (new `src/services/ie_ledger_in_r.py`, about 120 lines; WS-5e reuses it for
income and expense). `payload_in_r(payload, mapping, month, ctx) → (dict, reason)` returns a copy of a
month's payload in which each CNY leaf column holds its R value, so `role_totals`, `destination_buckets` and
the existing sums run unchanged on it:

| Column | R = CNY | R = USD |
|---|---|---|
| CNY column with a `_USD` sibling (`<name>_USD`, mapped `currency='USD'`) | as stored (identity) | the sibling value (native first; never CNY ÷ u) |
| CNY column without a sibling | as stored | CNY ÷ u(month end), month end = the ledger month's last day, capped at today (`returns_in_r.month_end`) |
| `_USD` columns themselves | contribute nothing (as today) | contribute nothing |
| The owner's rate column | ignored (D1) | ignored |

- A sibling absent or null while its CNY twin is non-zero, or one side zero and the other not → the month is
  unknown in R (`missing_native`), as `returns-in-usd.md` A1.1. A month whose u(month end) is unknown →
  `missing_rate`. A `_USD` key with no CNY twin and a non-zero value → `ledger_sibling_unpaired`, month unknown.
- Rates are preloaded once per request over the months used (`ctx.preload_rates`).

**G5.2 Fields of `GET /north-star/contributions`** (and the same values wherever they are reused):

| Field | CNY view (unchanged) | Basis in R | R = USD |
|---|---|---|---|
| `investment.*` (`contributions_summary_v2`: `series[]`, `gross_invested_ttm`, `redemptions_ttm`, `net_external_ttm`, `income_basis_ttm`, `expense_basis_ttm`, `undeployed_cash_ttm`, `by_destination_ttm`, …) | ledger as entered | D | over `payload_in_r` per month; a window with an unknown month → its money fields null with `investment.unavailable_reason` |
| `investment.savings_rate_ttm`, `investment_rate_ttm` | ratios | — | recomputed from the R amounts (they may differ slightly from the CNY ratios: months are converted at different rates) |
| `investment.rsu_retained_ttm`, `rsu.retained_ttm`, `rsu.vest_gross_ttm` | USD lots × u_today | T | the lots' native USD (identity); a CNY lot ÷ u_today |
| `rsu.retained_shares`, `oversold_shares`, windows | counts, months | — | unchanged |
| `ytd_sum`, `trailing_12m_sum`, `monthly_series[]`, `by_classification` (tag-based, `contribution_metrics`) | transaction rows: USD × u_today; FS-cash rows: the stored CNY delta | T for transaction rows, D for FS-cash rows | per row (G5.3), then summed |
| `unclassified_count` | count | — | unchanged |

`contributions_summary_v2(db, window_months=12, *, ctx=None)` calls `rsu_retained_ttm(..., ctx=ctx)`;
`contributions_summary` passes its `ctx` everywhere (today `contributions_summary_v2` is called without it).

**G5.3 A flow row in R** (`_candidate_universe`, `list_unclassified_flows`, `list_classified_flows`,
`contribution_metrics`, `tag_flow_manual` / `tag_flows_bulk` results):

| Row | R = CNY (unchanged) | R = USD |
|---|---|---|
| a transaction | `abs(amount_net)` × u_today if USD, else as is | USD: `abs(amount_net)` (identity); CNY: `abs(amount_net)` ÷ u_today |
| an FS-cash delta of a CNY asset | the stored CNY delta | CNY delta ÷ u(month end of the later month) |
| an FS-cash delta of a workbook exposure asset (USD deposits, HKD deposit) | the stored CNY delta | the delta of its **native** column between the two month ends, → R at the later month end (USD identity; HKD × HKDCNY ÷ USDCNY) |
| an income-expense row (classified list) | amount null (as today) | null |

Direction stays as today (magnitudes for transactions, Rule 26; genuine sign for FS-cash deltas).
**Writers stay CNY:** `classify_flows_heuristic`, the stored `cash_flow_tags.amount_cny`, the matching tolerance
`_AMOUNT_TOLERANCE_CNY` and `flow_contamination_status` (its ¥50,000 trigger) compute in CNY with `cny_context`
whatever the request's currency, so tagging and statuses never depend on the view. Only the response's
`amount` is in R.

**G5.4 The contribution run-rate in a currency.** `_contribution_run_rate(db, *, ctx=None)` =
`(net_external_ttm + rsu_retained_ttm) / 12` from the G5.2 figures **in that context's currency** (so it equals
the Contributions page's own figures ÷ 12 in each view: derived, not a second source). The sanity guard
(run-rate > 60% of trailing gross income) compares it with `_trailing_12m_gross_income(db, ctx=ctx)` over
`payload_in_r`; a ratio, so view-independent to rounding. `ctx` None → CNY, unchanged.

**Worked example (synthetic; G9 item 6).** One ledger month, month end u = 7.10: a fund-platform investment
column ¥7,100 (no sibling) and a broker deposit column ¥14,600 with its `_USD` sibling $2,000 (the owner's rate
7.30). In USD: $1,000.00 + $2,000.00 = **$3,000.00** gross invested (not 21,700 ÷ 7.10 = 3,056.34). RSU retained
in the window: 10 shares at $150 vest price → CNY view 1,500 × u_today (7.00) = ¥10,500.00; USD view $1,500.00.

### G6. The generic projection in R

`GET /analytics/projection` and `/projection/defaults` are not bound to a goal; they run in R:

| Field / input | R = CNY (unchanged) | R = USD |
|---|---|---|
| initial value (`monte_carlo.py:173-197`) | Σ latest CNY, rebalanceable filter | the same set in R (G4.1 helper with the exclusion list) |
| `annual_return`, `annual_volatility` defaults (`forecast_basis`) | CNY-terms account TWR and volatility | the same functions with `ctx`: **USD-terms** account TWR and volatility (`returns-in-usd.md` A1, A4.1), labelled "in USD terms" (owner question G10.2) |
| `annual_contribution`, `goal_target` query params | CNY | in R (G8) |
| bands `p10…p90`, `goal_probability` | CNY | in R / as computed |
| `avg_monthly_investment_12m`, `_36m` | ledger as entered | `avg_monthly_investment(db, since, ctx=ctx)` over `payload_in_r` (D) |
| `suggested_contribution_run_rate` | run-rate | G5.4 in R |
| `return_basis`, `window_start`, `window_end`, `month_count` | provenance | unchanged keys; the window is the same; `return_basis` values unchanged; new `return_currency: R` |

The rate is held at today's level for the future (no rate forecast, plan §2.6): the projection's only use of a
rate is the conversion of today's inputs. `forecast_basis(db, *, ctx=None)`: `ctx` None → today's CNY result.
`calculate_portfolio_metrics`'s projection caller (`analytics.py`, flagged by `returns-in-usd.md` A4.2) passes
`ctx` only through `forecast_basis`.

### G7. `GET /north-star/panel` in R

| Block | In R |
|---|---|
| `contributions` (`contribution_metrics`) | G5.3 / G5.2 tag-based rows |
| `glide_path` | G4: evaluated in the North Star goal's G; money in R at today's rate; `assumptions` gains `target_currency`, `evaluation_currency`, `amounts_rate_basis: "today"`, `return_currency` (= G) |
| `time_in_market` | shares and counts only, computed from CNY values: unchanged in both views (a uniform per-date conversion leaves shares unchanged; stated, not converted) |
| `unforced_errors` | `est_cost_cny` stays CNY by its name (owner-entered, `field-renames-cny.md` A4); its display conversion is WS-5e's (`text-outputs-currency.md` / mistakes log) |

### G8. Money in request parameters

`/north-star/panel?monthly_contribution=`, `/analytics/projection?annual_contribution=&goal_target=` are amounts
in the request's **served** currency R: the frontend sends what it shows, formatted with the served currency of
the response it shows (WS-6). A served CNY after a USD request (`rate_unavailable`, `reporting-currency.md` A6)
happens only when no stored USDCNY row exists at all, so the frontend is then showing CNY and sends CNY: the
rule holds. The response echoes the input in R (as today, in CNY). Goal-bound uses convert it to G at today's rate.

### G9a. Registry and scope

`tests/api/money_endpoints.py` gains Tier C rows (each flipped by its session, brief WS-5d):

| Row | Session |
|---|---|
| `("/north-star/contributions", {}, "C", …)`, `("/north-star/flows/unclassified", {}, "C", …)`, `("/north-star/flows/classified", {}, "C", …)` | 5d-2 |
| `("/attribution/monthly", {"month": <fixture month>}, "C", …)`, `("/attribution/asset/<fixture asset>", {}, "C", …)`, `("/attribution/summary", {}, "C", …)` | 5d-3 |
| `("/analytics/goals", {}, "C", …)` (array: headers), `("/analytics/goals/<fixture id>/probability", {}, "C", …)` | 5d-4 |
| `("/analytics/projection", {}, "C", …)`, `("/analytics/projection/defaults", {}, "C", …)`, `("/forecast/levers", {}, "C", …)`, `("/north-star/panel", {}, "C", …)` | 5d-5 |

Out of scope: `/analytics/cashflow-trends` and `/cashflow-forecast` (income and expense, WS-5e); the mistakes
log and `est_cost_cny` display (WS-5e); AI context, Compass markdown and prompts that mention goals or
contributions (WS-5e, `text-outputs-currency.md`); every frontend change, including the goal form's currency
selector and the progress bar reading `progress_pct` (WS-6, G11).

---

## Section C: Tests (acceptance)

Temp DBs (`tests/_db_isolation.py`), synthetic numbers, rates pinned with `tests/services/money/_fx_helpers.py`
(`seed_rate_path`), live chain refused.

**G9. Tests.**
1. **CNY unchanged.** Before any edit of a session, CNY goldens of that session's registry rows on a synthetic
   fixture (`tests/api/_tier_c_fixture.py`: two USD assets with natives, CNY assets, a QDII fund, a
   rebalanceable filter case, a 14-month ledger with one `_USD` sibling, RSU vests and a sale, transaction and
   FS-cash tags including an exposure asset, one CNY goal of type retirement), captured with the lead's OK.
   After the session the CNY bodies equal them except row 26's rename and the additive keys of G2, G4, G6.
   Existing tests keep their numbers: `tests/services/test_north_star*.py`, `test_goal_resolver*.py`,
   `test_forecast_levers*.py`, `tests/financial_analysis/test_goals*.py`, `test_monte_carlo*.py`,
   `test_projection*.py`, `tests/services/test_investment_contributions*.py`, `test_rsu_contributions*.py`,
   `tests/owner_regression/` (as applicable).
2. **Migration V218**: a pre-V218 `goals` row reads `target_currency 'CNY'` after migrating; running twice is a
   no-op; schema.sql and `ensure_goals_table` create the column on a fresh DB.
3. **Progress**: the G3 table to the cent in both views, and the 6.60 follow-up (63.00 / 95.45).
4. **Goal-bound invariance**: for a CNY goal, `/goals/{id}/probability`, `glide_path` years / CAGR grid and
   `/forecast/levers` years are identical in both views; money fields equal CNY ÷ u_today to the cent. For a
   USD goal in the CNY view: computed in USD (USD-terms TWR from a synthetic account), money × u_today.
5. **Writes**: POST default CNY; POST USD stored; bad currency 422 `ERR_GOAL_CURRENCY`; PUT currency change
   without amount 422; PUT with both succeeds; the resolver reports `target_currency`.
6. **Ledger in R**: the G5 worked example ($3,000.00, not 3,056.34); a missing sibling → `missing_native`; an
   unpaired `_USD` key → `ledger_sibling_unpaired`; a month without a rate → `missing_rate`; `savings_rate_ttm`
   from R amounts; RSU retained $1,500.00 in USD and ¥10,500.00 in CNY.
7. **Flow rows**: a USD transaction row × u_today = its CNY figure exactly; a CNY FS-cash delta ÷ the month-end
   rate; a USD-deposit FS-cash delta = its native delta (not CNY ÷ u); the stored tag amount after a USD-view
   `PUT /flows/tag` is the CNY figure (writers stay CNY); `flow_contamination_status` identical in both views.
8. **Run-rate**: = (`investment.net_external_ttm` + `rsu.retained_ttm`) ÷ 12 of the same view's
   `/north-star/contributions`, to the cent; the sanity guard fires on the same synthetic case in both views.
9. **Projection**: initial value in USD = `/dashboard/kpi`-style liquid sum in R for the same filter; defaults
   with `return_currency "USD"` use the USD-terms TWR of the fixture account; params read as R.
10. **Envelope**: each flipped row carries it (`/analytics/goals` in headers); with no stored rate, USD requests
    are served CNY with `rate_unavailable` and goal-bound USD-goal figures are null with `missing_rate`.

---

## G10. Open questions (owner or lead)

1. **Goals evaluated in their own currency** (G4): a CNY goal's probability, years and required CAGR stay the
   CNY figures in the USD view (amounts shown at today's rate); a USD goal is evaluated in USD terms (USD
   net worth, USD contributions, USD-terms return). *Recommendation: yes. The alternative (evaluate in the view
   currency) makes the same goal's probability change when the owner flips the toggle.*
2. **Generic projection in the USD view** (G6): default return and volatility = the account's USD-terms TWR
   and volatility (as the Returns tab shows in USD), labelled; or keep the CNY-terms basis in both views?
   *Recommendation: USD-terms, labelled "in USD terms", so the page quotes the same return the Returns tab
   shows. Note: a USD-terms past return includes the past rate trend; the future rate is still held flat.*
3. **Rate basis per contribution field** (G5, lead): each field keeps the basis its CNY value has (today's rate
   for transaction rows and RSU; the month-end rate for ledger and FS-cash amounts)? *Recommendation: yes; it
   keeps every CNY number and gives each USD figure the same meaning.*
4. **Changing a goal's currency** (G2, lead): require the new target amount in the same request? *Recommendation: yes.*
5. **HKD goals** (G1): not allowed (HKD is no view currency). *Recommendation: yes.*
6. **Wording** (WS-6, the owner): EN/zh-CN for "Goal currency" / "目标币种", "Shown in USD at today's rate (7.10,
   2026-11-20)" / "按今日汇率（7.10，2026-11-20）以美元显示", "Evaluated in CNY" / "按人民币评估"; added to
   `docs/i18n-glossary.md` marked "⚠ needs owner ruling".

## G11. Frontend (WS-6, for reference)

Goal form: a CNY/USD selector next to the amount (default the goal's currency; new goals default to the view
currency, to be confirmed in G10 item 6's ruling); the progress bar and percentage read `progress_pct`; the card
shows `target_amount` in G and, when G ≠ R, `target_in_view` with the "at today's rate" line; Your Path and the
levers state `evaluation_currency`. `useMoney()` formats every other amount with the served currency.

## Validation Checklist

- [ ] 5d-2: `payload_in_r`; contributions, RSU, flow rows in R; row 26 renamed; three registry rows flipped
- [ ] 5d-3: attribution read path uses `contributions_summary_v2(ctx)` for `*_ttm` (attribution.md AM.5)
- [ ] 5d-4: V218; goals CRUD with `target_currency`; progress; probability in G; resolver; two rows flipped
- [ ] 5d-5: glide path and levers in G; projection and defaults in R; panel; four rows flipped
- [ ] CNY goldens identical (renames and additive keys aside); `--check-integrity` 18/18 before and after
