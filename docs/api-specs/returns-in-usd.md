# Spec: Returns, Risk and Net-Worth History in the Reporting Currency

> Feature: the Tier B figures served in the reporting currency R: month-end net-worth history, account
> TWR / XIRR and their bridge and series, account and household risk, the per-asset XIRR roll-ups, the
> lifetime bridge, and `/wealthos/summary` (Program DCY Phase 2, WS-5c)
> Status: Accepted 2026-11-23 (written by the Fable planner; lead-reviewed). The owner ruled C9: XIRR roll-ups stay
> price-only (identical in both views); `/risk/correlation` stays in CNY terms, labelled; the USD view uses
> the same 3% risk-free assumption, labelled; Risk Matrix model volatilities unchanged. Lead: the lifetime
> bridge uses one formula with `fx_opening` in both views.
> Last Updated: 2026-11-23

Program: `docs/archive/2026-11-17-dual-currency-program.md` §2.3, §2.5 (row "Net-worth history, account
TWR / XIRR, risk"), §3 row WS-5c, acceptance 5. Decision record: ADR-030 §3, §4 and the amendment of
2026-11-22 (items 2–8). Companions: `money-conversion-layer.md` (A2, A4, A7 row 3, §A9 items 1–4 and 6),
`reporting-currency.md` (A5 envelope, A6 unknown-rate behaviour), `field-renames-cny.md` rows 14–24,
`fx-effect.md` A4, A10.2, A10.5, A10.6. Line numbers below are as of `22dd4d12`; workers grep before editing.

Terms: as in `money-conversion-layer.md`. Also:
- **u(t)**: USDCNY on date t, `ctx.rate("USDCNY", t)` (newest row in `[t − 5 days, t]`, `fx-rate.md` A1).
  **u_today**: `ctx.today_rate("USDCNY").rate`, the envelope's `fx_rate`.
- **Account window**: the qualified Returns window of `load_investment_return_inputs`
  (`src/financial_analysis/twr.py:183-299`): month-end values of the six `INVESTMENT_VALUE_COLUMNS` of
  `balance_sheet_monthly` and the dated `investment_external_flows`, gated by `investment_twr_source`.
- **Foreign column**: a balance-sheet payload column whose exposure currency is USD or HKD (A2), with its
  native **sibling** column (`<column>_USD`, or the configured `native_column`).

---

## Section A: Contract

### A0. What exists today (audit, 2026-11-23)

| Endpoint | Route | Service | Inputs | Envelope today |
|---|---|---|---|---|
| `GET /performance/returns` | `src/api/routes/performance.py:588` | `build_investment_returns` (`src/services/investment_returns.py:8`) → `calculate_portfolio_twr` (`twr.py:302`), `calculate_investment_account_xirr` (`src/financial_analysis/xirr.py:278`) | account window, CNY: payload columns as stored, flows `amount_cny` | none (no `ctx`) |
| `GET /performance/risk-metrics` | `performance.py:661` | `build_investment_risk` (`src/services/investment_risk.py:74`) → `risk_from_inputs` | the same account inputs; monthly Modified Dietz returns; body has `currency: "CNY"` | none |
| `GET /performance/history` | `src/api/routes/data.py:520` | inline | household: payload `合计总资产` per month (− the non-rebalanceable adjustment when filtered) + one current point Σ latest `holdings.market_value` | none; **array** body |
| `GET /risk/metrics` | `data.py:613` | inline + `calculate_portfolio_metrics` (`src/financial_analysis/metrics.py:126`) over `get_portfolio_value_series` (`src/financial_analysis/snapshot_provider.py:6`) | class weights from current holdings; model volatilities (DSA price history); historical volatility / Sharpe from the household series | none |
| `GET /risk/correlation` | `data.py:808` | `_correlation_grid.py` | class returns from holdings history; no money in the body | none |
| `GET /performance/lifetime-bridge` | `performance.py:908` | `build_lifetime_bridge` (`src/services/pnl/bridge.py:180`) | P&L engine (today's rate) vs account window (dated); 14 `*_cny` names | `reporting_context()`, CNY, `endpoint_not_converted` |
| `GET /wealthos/summary` | `data.py:445` | `get_performance_summary` (P&L, already in R since 5b-2) + `build_investment_returns` | embeds `account_returns` and `annualized_return = mwr_xirr` | `reporting_context()`, CNY |

Data facts (mirror, read-only, 2026-11-23; structure and counts only):
- `fx_daily`: USDCNY and HKDCNY, 1,764 business-day rows each, **2019-10-25** → today; 4 `live:*` rows.
- `balance_sheet_monthly`: 84 months, labels 2019-11-01 → 2026-10-01; `合计总资产` present in every month.
  The account window is 2019-11-30 → 2026-10-31. **Every dated lookup the window needs is on or after the
  first stored rate**, so nothing on the current data falls before history; the rule in A1.4 is for other DBs.
- Of the six account columns, the four USD ones (two brokers, two RSU columns) carry a `_USD` sibling in
  every month in which the CNY column is non-zero (0 months without), and no month has one side zero and the
  other not. The fund-platform and paper-gold columns are CNY with no sibling. The stored CNY of the USD
  columns is at the owner's month-end rate, which differs from `fx_daily` by more than 0.5% in 7 of 66
  non-zero column-months (D1: reference only).
- The payload holds 12 distinct `_USD` keys (10 assets, 2 liabilities) and an HKD deposit with its native.
- `investment_external_flows`: USD flows (Schwab, IBKR, RSU; 47) carry `original_amount` and a recorded
  `fx_cny_per_native`; CNY flows (TTFund, Gold; 2,160) carry `original_amount = amount_cny`, rate 1.
  460 distinct event dates in all.
- `holdings`: superseded rows before 2026-02 are PIS legacy or restated; 68 superseded USD rows have no
  native value. Current rows all have one.

### A1. Account returns in R (`/performance/returns`, `/wealthos/summary.account_returns`)

**A1.1 Inputs in R.** The qualification is unchanged: `load_investment_return_inputs` decides the window,
the review state and the fingerprint exactly as today, in both views. In R ≠ CNY the qualified inputs are then
converted point by point (new `src/services/returns_in_r.py`, `inputs_in_r(db, inputs, ctx)`):

| Input | R = CNY | R = USD |
|---|---|---|
| Month-end value, per account column, at the month end t | the stored CNY column (today's value, untouched) | a foreign column: its native sibling (USD → identity; HKD → × HKDCNY(t) ÷ u(t)). A CNY column: CNY ÷ u(t) |
| Month-end value of the account | Σ columns, as `_investment_value` (`twr.py:126`) | Σ the per-column R values (never the CNY total ÷ u) |
| Flow on date t_i | `amount_cny` (the flow's recorded rate) | `original_currency = 'USD'`: `original_amount` (native first). `CNY`: `amount_cny ÷ u(t_i)` |

- Native first (ADR-030 amendment item 8): a USD column's USD value is its sibling, never its CNY figure ÷ u.
  The CNY view keeps the owner's CNY columns and recorded flow amounts, so no CNY number moves.
- A foreign column with a non-zero CNY value and no sibling value (absent or null), or one side zero and the
  other not, makes that month **unknown** in R: the window in R is unavailable with
  `unavailable_reason: "missing_native"` (0 such months on the mirror). A column whose CNY value is 0 and
  whose sibling is absent or null is 0.
- A USD flow with a null `original_amount`: unknown in R, `missing_native`. Never `amount_cny ÷ u`.
- Which account columns are foreign is read from `config/fx_exposure.yaml` (A2), not from a name suffix.

**A1.2 The calculations are unchanged.** `calculate_twr_from_snapshots` (Modified Dietz, chained monthly,
`twr.py:20`), the XIRR vector and solver (`xirr.py:278-343`) and `risk_from_inputs` run on the R inputs as
they are. Refactor (no behaviour change in CNY): `twr_from_inputs(inputs)` and `xirr_from_inputs(inputs)`
become pure functions over an inputs dict; `calculate_portfolio_twr` and `calculate_investment_account_xirr`
stay as thin CNY wrappers with their current keys, because the integrity gate
(`src/validation/data_integrity_gate.py:1167-1169`) and `metrics.py:205` read them. The pure functions return
neutral keys (`start_value`, `end_value`, `net_external_flow`, `investment_gain`, `residual`); the CNY
wrappers add the existing `*_cny` keys for those internal callers only (CNY by definition, no `ctx`).

**A1.3 The body in R.** `build_investment_returns(db, period, *, ctx=None)`; `ctx` None → `cny_context`.
Every window (`all_time`, `last_12m`, `last_36m`, YTD, 1y) is converted with the same `ctx`, so each date's
rate is looked up once per request (A5).

| Field | In R |
|---|---|
| `twr_cumulative`, `twr_annualized`, `twr_ytd`, `twr_1y` | from the R inputs; percentages "in R terms" |
| `mwr_xirr` (and `/wealthos/summary.annualized_return`) | from the R vector |
| `investment_bridge.opening_value`, `net_external_flow`, `investment_gain`, `closing_value` (renames row 22) | R amounts; `investment_gain = closing − opening − net_external_flow` in R |
| `account_series[].value`, `invested` (row 23) | R month-end value; `invested` = opening value in R + Σ R flows to that date (same loop as `investment_returns.py:60-68`) |
| `currency` (row 24) | served R |
| `twr_period_start`, `twr_as_of`, `input_fingerprint`, `review_state`, `history_changed_since_review`, `coverage_status`, `locked_history_corrections` | unchanged (dates, states, counts) |
| `*_unavailable_reason` | today's reasons, plus `missing_native` / `missing_rate` from A1.1 / A1.4 |

`sync_metrics_log.headline_metrics` (`src/services/sync_metrics_log.py:68-95`) calls
`build_investment_returns(db, window)` without `ctx` (CNY) and maps the new response names to its **stored**
keys (`opening_value_cny`, …): stored history keeps its names (renames row 22).

**A1.4 Before the first stored rate, and gaps.** A dated lookup u(t) with no row in `[t − 5, t]` is unknown.
In the USD view the affected window is **unavailable**, `unavailable_reason: "missing_rate"`, with
`missing_rate_from` = the earliest date that had no rate; never a guess, never the fallback (ADR-030 amendment
item 5). That covers every date before 2019-10-25 (`fx.FX_HISTORY_START`) and any later gap over 5 days. A
shorter window (YTD, 1y) that needs no unknown rate stays available. The CNY view never looks up a dated rate
here and is unaffected.

**A1.5 The identity between the views (the checks).** Let u0, u1 be USDCNY at the window's first and last
month end. For a value series converted at those rates:

```
No flows, exact:     (1 + TWR_cny) = (1 + TWR_usd) · u1 / u0          (per month, and chained over the window)
                     (1 + XIRR_cny)^τ = (1 + XIRR_usd)^τ · u1 / u0     τ = days / 365, two-point vector
Constant rate:       TWR_usd = TWR_cny and XIRR_usd = XIRR_cny          (u(t) = u for every t)
With flows:          no exact relation (Modified Dietz weights flows by days; the rate at a flow date enters
                     the numerator and the denominator differently); tests use hand-computed values (C2)
```

The exact form needs CNY values equal to native × u at the same `fx_daily` rates. On the mirror the CNY
view uses the owner's CNY columns (the workbook rate for the USD columns, D1), so the real-data check is made
against a **reference CNY series rebuilt from the same natives and `fx_daily` rates** (test-only helper), not
against the served CNY body. The relation is a check, never a response field.

**A1.6 Worked examples (synthetic; tests C2 items 1–3).**
1. *ADR-030 example as a return.* A USD-only account: $10,000 at 2025-01-31 (u0 = 7.30) and at 2026-01-31
   (u1 = 6.60), no flows. CNY: 73,000 → 66,000, TWR −9.59%, XIRR −9.59% (365 days). USD: TWR 0.00%, XIRR 0.00%.
   Check: 1 × 6.60 / 7.30 = 0.904110 = 1 − 0.095890.
2. *A CNY fund for a USD reader.* ¥70,000 → ¥77,000, u0 = 7.00, u1 = 7.20, no flows. CNY +10.00%; USD:
   10,000 → 10,694.44, +6.94%. Check: 1.10 × 7.00 / 7.20 − 1 = +6.94%.
3. *One month with a flow* (31 days). USD account: V0 $10,000 (u0 7.30), +$1,000 on day 16 (15 days before
   the end, u 7.25), V1 $11,500 (u1 7.20). USD: (11,500 − 10,000 − 1,000) / (10,000 + 1,000 × 15/31) =
   **4.7692%**. CNY on the same natives: 73,000, flow 7,250, 82,800 → (82,800 − 73,000 − 7,250) /
   (73,000 + 7,250 × 15/31) = **3.3330%**. The no-flow formula would give 3.3340%: the 0.001 pp gap is why
   the flow case is tested by value, not by the relation.

### A2. Foreign columns of the balance-sheet payload

One helper (`returns_in_r.foreign_columns(cfg, payload_keys)`) lists the payload columns whose exposure
currency is not CNY, from `config/fx_exposure.yaml` (`native-values.md` A4, `fx-effect.md` A2):
- each estimate asset of an `accounts` group: `(cny_column, native_column, currency)`;
- each `month_end_native_columns` entry of an exact `accounts` group (`us_brokers`, `rsu`): the native column
  and, as its CNY twin, the same name without the `_<currency>` suffix; a native column whose twin is not a
  payload key is an exposure problem (`foreign_column_unpaired`).

Checks, reported in the R body's `problems` (where the endpoint has one) and by the session's mirror check:
- `unmapped_foreign_column`: a payload key ending `_USD` or `_HKD` that is not a liability (`短期负债` /
  `长期负债` prefix) and is in no group, with a non-zero value in a month the response uses. The month is then
  unknown in R (`missing_native`): an unlisted USD asset would otherwise be divided by u as if it were CNY.
- The account columns of `INVESTMENT_VALUE_COLUMNS` that are foreign must be exactly the four USD ones on the
  owner's config; the session checks this on the mirror and escalates otherwise.

### A3. Net-worth history in R (`/performance/history`)

Array body: the envelope travels in the `X-Reporting-Currency`, `X-FX-Rate`, `X-FX-As-Of` headers
(`reporting-currency.md` A5). Item shape unchanged: `{name, value}`.

| Point | R = CNY (unchanged) | R = USD |
|---|---|---|
| Month end m (each payload row) | `合计总资产` (− adjustment when filtered) | `(合计总资产 − Σ_f CNY_f) ÷ u(m) + Σ_f native_f → USD at m`, over the foreign columns f of A2 (USD natives as is; HKD × HKDCNY(m) ÷ u(m)) |
| Rebalanceable filter (`adjust_balance_sheet_payload`) | Σ marked CNY columns | each marked column by the same rule (foreign → its native in R; CNY → ÷ u(m)); the result is subtracted in R |
| Current point | Σ latest `market_value` | Σ in R by `money/holdings_value.py` (§A9 item 2: R rows native, others CNY ÷ u_today), the same figure as `/dashboard/kpi` net worth in R for the same filter |

- The workbook total stays the input it is today (an existing read; this spec adds no new aggregate read).
  In USD only its foreign part is swapped for natives, so the CNY ÷ rate shortcut is never used.
- **Each month at its own month end's rate.** A month with u(m) unknown, or with an unknown foreign native
  (A1.1 rules), is **left out** of the USD array and counted: the response header
  `X-History-Points-Unknown: <n>` and, for the first such month, `X-History-Unknown-Reason:
  missing_rate|missing_native`. A chart shows a gap; it never shows a guessed point. On the mirror n = 0.
- Worked example (C2 item 4): `合计总资产` ¥1,000,000 at a month end, of which a USD deposit column ¥70,000
  with native $10,000 (owner rate 7.00), and u(m) = 6.80 → USD point = 930,000 / 6.80 + 10,000 = **146,764.71**
  (not 1,000,000 / 6.80 = 147,058.82).
- "Native first where natives exist; rows with no native before a date": the month-end points use the
  workbook natives (they exist for every foreign column back to its first non-zero month). Old `holdings` rows
  are **not** used for history in either view (plan §5: restated; 68 superseded USD rows have no native).

### A4. Risk in R

**A4.1 Account risk (`/performance/risk-metrics`, and `build_investment_risk` inside AI paths).**
`build_investment_risk(db, period, account_result=None, *, ctx=None)` computes on the **R inputs** of A1:
monthly Modified Dietz returns in R, `total_return`, `max_drawdown` (on the R index, `drawdown_basis` unchanged),
`volatility_annual`, `sharpe_ratio`, `sortino_ratio`, `calmar_ratio`. Every figure is in R terms; none is
converted from the CNY figure. The fingerprint and window checks (`investment_risk.py:74-86`) compare the
account result of the **same** `ctx`. Body: `currency` = served R (value only, A6 row 25); `risk_free`
unchanged (one fixed annual assumption for both views, C9 question 3). Unknown R inputs → the existing
`risk_from_inputs(None)` shape with `reason: "missing_rate"` or `"missing_native"`.

**A4.2 Household risk (`/risk/metrics`).**

| Field | Source | In R |
|---|---|---|
| class weights (internal) | current holdings | values in R by `holdings_value` (native first); equal to the CNY weights when every foreign row carries u_today (§A9 item 4) |
| `beta`, `div_score` | model over the weights | from the R weights |
| model volatilities (DSA closes, `data.py:690-735`) | price-return volatility of CN funds in their own currency | unchanged in both views (a price model, not a valuation; stated in C9 question 4) |
| `volatility`, `sharpe`, `var_95` and their statuses | `calculate_portfolio_metrics` over `get_portfolio_value_series` | over the **R household series**: the month-end points of A3 plus the current point in R. `get_portfolio_value_series(..., ctx=None)` gains the same per-point conversion; the `合计净资产` fallback (`snapshot_provider.py:32`) is CNY-only: in USD a month without `合计总资产` is unknown and left out |

`calculate_portfolio_metrics` keeps its CNY behaviour for its other callers (`monthly_verifier.py:131`,
`analytics.py:323` projection defaults: WS-5d), which pass no `ctx`. The 10%-of-peak completeness filter
(`metrics.py:168-190`) applies to the R series as is.

**A4.3 `/risk/correlation` stays in CNY terms for 0.5.0** (proposed; owner call, C9 question 2). It carries no
money; it correlates class returns from superseded holdings rows, which are restated and lack natives for 68
USD rows, so a USD version would rest on the data the plan (§5) says not to use. It gets no envelope and no
registry row; its body gains `return_basis: "CNY"` so WS-6 can label it "in CNY terms".

### A5. Rates per flow: lookups and caching

- Every dated rate goes through `ctx.rate(pair, on)` (memoised per request, `money-conversion-layer.md` A2).
  Never `fx.rate` directly in a request path, never `amount × ctx.usd_cny_today()` for a dated amount.
- **Preload.** One request needs up to about 460 flow dates plus 84 month ends per pair, across five TWR/XIRR
  windows. New `ReportingContext.preload_rates(pair, start, end)` (in `reporting.py`, about 25 lines; the file
  is 241 lines) reads `fx_daily` rows in `[start − 5 days, end]` with `rate > 0` in **one** query and fills the
  memo for every calendar day of `[start, end]` by the `fx.rate` rule (newest row on or before the day, at most
  5 days back; unknown otherwise). `inputs_in_r` calls it once per pair over the account window; the
  history and bridge paths over their own range. Its results equal `fx.rate` day by day (C4 item 1).
- No cross-request cache, no stored R series. Rates for past days change only when an official row replaces a
  live one (the last few days), and the fingerprint does not cover `fx_daily`: a USD figure can move by that
  replacement, like every other R figure. Stated, not cached around.
- Cost target: `/performance/returns?currency=USD` on a copy of the mirror issues at most 2 `fx_daily`
  queries per pair and takes under 1.5× the CNY request's time (C4 item 2).

### A6. Field renames and fields that name a currency

The 20 WS-5c rows of `field-renames-cny.md` (rows 14–23; row 24 is value-only), one step, no alias (A2 there):

| Rows | Endpoint | Old → new |
|---|---|---|
| 14–21 | `/performance/lifetime-bridge` | `amount_cny` → `amount`; `net_cny`, `gross_cny` → `net`, `gross`; `overview_lifetime_cny` → `overview_lifetime`; `returns_gain_cny` → `returns_gain`; `after_window_cny`, `to_today_cny`, `before_window_cny`, `remainder_cny` → `after_window`, `to_today`, `before_window`, `remainder`; `fx_cny` → `fx_flows`; `scope_cny` → `outside_scope`; `closing_error_cny`, `unexplained_cny`, `threshold_cny` → `closing_error`, `unexplained`, `threshold` |
| 22–23 | `/performance/returns`, `/wealthos/summary` | `investment_bridge.*_cny` → neutral (four names); `account_series[].value_cny`, `invested_cny` → `value`, `invested` |
| 24 | same | `account_returns.currency` = served R |

Additions by this spec (amend `field-renames-cny.md` in session 5c-2):
- **Row 25 (value only):** `/performance/risk-metrics` `currency: "CNY"` (`investment_risk.py:24`) = served R.
- **New keys:** bridge `by_source[].fx_opening` and the top-level line `fx` = Σ(`fx_flows` + `fx_opening`)
  (A7.2); `/risk/correlation` `return_basis` (A4.3). Additive, golden recapture with the lead's OK.
- Kept: `usd_cny_today` on the bridge (a rate named after its pair); `sync_metrics_log` stored keys.

Nulls with reasons: a money or percentage field that cannot be computed in R is `null`, with the endpoint's
existing reason field (`twr_unavailable_reason`, `mwr_unavailable_reason`, risk `reason`, bridge `reason`)
set to `missing_rate` or `missing_native`. Never 0, never the CNY figure ÷ u.

### A7. Lifetime bridge in R

**A7.1 Two figures, two rate bases.** The **Overview lifetime** in R is the P&L engine's figure in R
(`pnl/in_r.py`, 5b-2): native gain at u_today, i.e. constant FX. The **Returns gain** in R uses the A1 inputs,
dated. The bridge explains the gap line by line; every line is in R:

| Input of `bridge_group` (`bridge.py:101`) | R = CNY (unchanged) | R = USD |
|---|---|---|
| `lifetime`, `value_now` | engine CNY (`lifetime_cny`, `overview_value`) | the asset's R record (`asset_in_r`): lifetime in R; value = cost + unrealized in R for a known-cost asset, else its value in R |
| `v_start`, `v_end`, `v_last` (per group) | payload CNY columns | per column in R at that month end (A1.1) |
| flows, dated (`flows_window`, `flows_post_*`, `flows_dated_all`) | `amount_cny` | A1.1 flow rule |
| flows at today's rate (`flows_today_all`, `monthly_flows`) | USD `original × u_today`, CNY as stored | each flow's native → R at u_today (USD identity; CNY ÷ u_today) |
| ledger (`ledger_pre`, `ledger_all`, `monthly_ledger`) | USD `amount × u_today`, CNY as stored | native → R at u_today |
| `UNEXPLAINED_THRESHOLD_CNY` (5,000), `ITEM_MIN_CNY` (1,000) | as is | ÷ u_today (§A9 item 6); `threshold` reports the R value |

**A7.2 The currency line covers the opening value too.** Today `fx = flows_dated_all − flows_today_all`
and `before_window = v_start − ledger_pre`. A group whose exposure currency is not R and whose opening value
is non-zero would leave the opening value's rate move inside `before_window`. One formula for both views:

```
fx_flows     = Σ flows in R at their dates − Σ the same flows in R at u_today          (today's `fx`)
fx_opening   = V0 in R at t0 − V0 in R at u_today                                      (new; 0 when exposure = R)
before_window = V0 in R at u_today − ledger_pre in R at u_today
fx (line)    = Σ groups (fx_flows + fx_opening)
```

The lines still telescope to `value_now − Σ flows at u_today − ledger_pre` and the remainder keeps its meaning
(money-in records differ, plus engine income). For a group with exposure E ≠ R, `fx_flows + fx_opening =
− currency effect in R` of that group from t0 to today by the exact method (ADR-030 §3 with V0 at t0,
r1 = u_today), using the same natives and rates as `fx-effect.md` A10.2. **CNY view:** the USD groups'
opening value at 2019-11-30 is 0 on the mirror, so every CNY number is unchanged; on a DB where a USD group
was open at the window start, the CNY `before_window` and `fx` lines would move between each other by the
opening value's rate move (their sum, and every other line, unchanged). Lead decision (C9 question 5).

**`unknown_cost` line (BACKLOG C12, the owner 12-05: show it as a line).** The Overview lifetime is Σ unrealized of
known-cost assets + Σ realized of every asset, but an asset of unknown cost has `lifetime` None, so its realized gain
was in the Overview total and in no bridge line (`closing_error` = that gain). The bridge now lists it as
`{key: "unknown_cost", amount}` (Σ realized in R of the in-scope assets whose `lifetime_cny` is None; 0 when there are
none). No headline figure moves. On the 12-05 mirror the line held paper gold (its ledger above its holding), and `closing_error`
went to −¥0.01.

**A7.3 Labels.** The line keys stay. The i18n strings of `overview.bridge.lines.fx` (EN, zh-CN) become
currency-neutral: "Money in and the opening value at each date's rate instead of today's" /
"资金流入和期初值按当日汇率而非今日汇率" (glossary row, marked "⚠ needs owner ruling"). `GROUP_LABELS` unchanged.

**A7.4 Unknown.** In the USD view the bridge is all or nothing: any unknown rate or native the bridge needs →
`{"available": false, "reason": "missing_rate" | "missing_native"}` in the envelope (the current
unavailable shape). A partial bridge would not close.

**A7.5 Reconciliation with Returns and the currency effect.**
- `returns_gain` (Σ groups) = `/performance/returns` `investment_bridge.investment_gain` for `all_time`, in
  each view, to the cent (both from the same R inputs; C2 item 6).
- `v_end`, `v_last` per group summed = `account_series` values at those month ends (R).
- CNY view: `fx-effect.md` A4 reconciliation unchanged (it reads `usd_flow_fx_effect`, which stays as is).
  USD view: no response-level reconciliation (`fx-effect.md` A10.6: `reconciliation_cny_only`); the synthetic
  test C2 item 7 proves `fx_flows + fx_opening = − CE_USD` per group. On the mirror the two are not comparable:
  the bridge's fund group includes the QDII funds that `cn_funds` leaves out, and `cn_funds` "All time" is
  `start_before_history`. Stated in the bridge test, not in the body.

**A7.6 Worked example (USD view; C2 item 5).** One CNY group: `v_start` ¥70,000 at t0 (u0 7.00), one flow
¥7,200 (u 7.20), `v_end = v_last = value_now` ¥80,000, u_today 7.25; ledger: ¥60,000 bought before t0, the
¥7,200 inside the window; no income. Overview lifetime CNY 12,800 → USD 1,765.52.

| Line | CNY | USD |
|---|---|---|
| `returns_gain` | 2,800.00 | 80,000/7.25 − 10,000 − 1,000 = 34.48 |
| `after_window`, `to_today` | 0 | 0 |
| `fx_flows` | 0 | 1,000.00 − 993.10 = 6.90 |
| `fx_opening` | 0 | 10,000.00 − 9,655.17 = 344.83 |
| `before_window` | 10,000.00 | 9,655.17 − 8,275.86 = 1,379.31 |
| `remainder` | 0 | 0 |
| Σ = `overview_lifetime` | 12,800.00 | 1,765.52 |

Currency effect in USD (exact, t0 → today): 70,000 × (1/7.25 − 1/7.00) + 7,200 × (1/7.25 − 1/7.20) = −351.72
= −(6.90 + 344.83).

### A8. `/wealthos/summary` in R

Flips with 5c-2. `total_lifetime_gain` and `remaining_cost_basis` come from `get_performance_summary` with the
request's `ctx` (already in R since 5b-2; `data.py:458-464` passes `ctx` through). `account_returns` =
`build_investment_returns(db, ctx=ctx)` (A1.3), the approved account scope in both toggle positions.

`annualized_return` follows `include_non_rebalanceable` (amended 2026-12-14, BACKLOG C2, the owner;
`src/services/fixed_asset_returns.py`):

| Toggle | `annualized_return` | `annualized_return_scope` |
|---|---|---|
| off (default), or no house held | `account_returns.mwr_xirr` | `investment_accounts` |
| on | XIRR of the same window plus each current fixed asset | `investment_accounts_and_fixed_assets` |

A house adds its entered cost as money in, at the month end of its first holdings row with a value, and its newest
value on or before the window's end. Held before the window: its value there opens the window, with no flow. Insurance
is held at cost = value, so it adds no gain or loss and is left out. The mortgage, its interest and the premiums are not
counted; the card says so and shows the account figure too. In R, each added amount uses its own day's rate. An
unknown figure is `null` with `annualized_return_reason`: `fixed_asset_cost_unknown`, `fixed_asset_value_unknown`,
`missing_rate`, or the account's own reason.

`active_asset_count`, `total_asset_count` unchanged. One connection, one context, one today rate.

### A9. Per-asset XIRR roll-ups

`build_asset_xirr` (`src/services/asset_xirr.py:82`): per-asset XIRR on native flows is price-only and
**identical in both views** (§A9 item 4). The class, account and portfolio roll-ups convert USD flows at one
constant rate (today's): multiplying every flow of a vector by one constant leaves its XIRR unchanged, so a
roll-up in R (USD natives as is, CNY ÷ u_today) **equals the CNY roll-up** to solver precision. WS-5c therefore
changes no roll-up: the function takes `ctx` only to scale its `invested` amounts in R where a caller shows
them (today only the AI-context export, WS-5e text). A dated-rate roll-up (a "USD investor" XIRR per class)
is not built (C9 question 1). Test C2 item 9 pins the invariance.

### A10. Registry and scope

`tests/api/money_endpoints.py` gains Tier B rows, each flipped by its session:

| Row | Tier | Session |
|---|---|---|
| `("/performance/history", {}, "B", …)` (array: headers) | B | 5c-1 |
| `("/risk/metrics", {}, "B", …)` | B | 5c-1 |
| `("/performance/risk-metrics", {}, "B", …)` | B | 5c-2 |
| `("/performance/returns", {}, "B", …)` | B | 5c-2 |
| `("/wealthos/summary", {}, "A", …)` (exists) | A | 5c-2 |
| `("/performance/lifetime-bridge", {}, "A", …)` (exists) | A | 5c-3 |

Out of scope: `/risk/correlation` (A4.3); attribution, contributions, North Star, projections and forecast
defaults (`projection_defaults.py:206-216`, `analytics.py:323`: WS-5d, which then passes `ctx`); AI context and
the export text of account returns (`format_account_returns` says "CNY", `investment_returns.py:104`:
WS-5e, `text-outputs-currency.md`); the frontend labels "in USD terms" (WS-6). The pipeline, the integrity
gate (`data_integrity_gate.py:1118-1210`), `sync_metrics_log` and `monthly_verifier` take no context and stay CNY.

---

## Section C: Tests (acceptance)

Temp DBs (`tests/_db_isolation.py`, or in-memory DuckDB as `tests/financial_analysis/test_estimated_investment_twr.py`
does), synthetic numbers, rates from `tests/services/money/_fx_helpers.py`, live chain refused.

**C1. CNY unchanged (parity).**
1. Before any edit, session 5c-1 adds `tests/api/_returns_fixture.py`: a qualified synthetic account window
   (6 months, two USD columns with siblings, one CNY column, USD and CNY flows, fingerprints set with
   `_valuation_fingerprint` / `_input_fingerprint`), and captures CNY goldens of the six A10 endpoints on it
   with the lead's OK. The WS-5a goldens of `/wealthos/summary` and `/performance/lifetime-bridge` are
   `available: false` bodies and prove nothing about returns maths.
2. Those goldens, `tests/owner_regression/test_returns_baseline.py` (owner inputs, 0.05 pp), `test_twr.py`,
   `test_estimated_investment_twr.py`, `test_xirr.py`, `test_risk_estimates.py`, `test_metrics.py`,
   `test_snapshot_provider.py`, `test_lifetime_bridge.py`, `test_projection_account_basis.py` (renamed keys
   only), `tests/e2e/test_estimated_twr_workbook.py` and the risk endpoint tests stay green with unchanged numbers.
3. Mirror copy (`output/dcy/`): the CNY bodies of the six endpoints at HEAD and after the session are equal
   after the key renames (a JSON diff, reported as "identical" or the differing keys; no values in the report).
4. `--check-integrity` 18/18 before and after; the gate's TWR check (`data_integrity_gate.py:1118-1210`) sees
   the same `calculate_portfolio_twr` result.

**C2. USD on synthetic data with a pinned dated rate path.** A helper `seed_rate_path(conn, {date: rate})`
(in `_fx_helpers.py`) writes business-day rows; tests set the path the example needs.
1. A1.6 example 1 in both views (TWR, XIRR, account series, investment bridge) and the relation of A1.5.
2. A1.6 example 2: a CNY column for a USD reader; the relation holds to 1e-9.
3. A1.6 example 3: 4.7692% / 3.3330% to 4 dp.
4. A3 example: 146,764.71; a month with no rate in 5 days is left out and counted in the header; a foreign
   column with a non-zero CNY value and no sibling → that month left out with `missing_native`; an unlisted
   `_USD` asset key → `unmapped_foreign_column`.
5. A7.6 table, every line to the cent in both views; Σ lines = `overview_lifetime`; `closing_error` 0.
6. `returns_gain` = `investment_bridge.investment_gain` (all time) in each view.
7. Per group with E ≠ R: `fx_flows + fx_opening = − CE_R` (t0 → today, exact method) to the cent.
8. Risk: on a no-flow USD account with a falling rate path, USD monthly returns are 0 → `volatility_annual` 0,
   `max_drawdown` 0, while the CNY view shows the rate path's volatility; with a constant path both views equal.
9. Roll-ups: `build_asset_xirr` class / account / portfolio XIRR equal in both views to 1e-6 (A9).
10. Before history: a window starting at a month end before the first `fx_daily` row → USD `twr_cumulative`
    and `mwr_xirr` null, `missing_rate`, `missing_rate_from` set; the CNY view unchanged; YTD still known when
    its rates exist. No figure is 7.0-based (the config fallback is never used in USD).
11. A USD flow with null `original_amount` → `missing_native`, never `amount_cny ÷ u`.
12. Envelope: each flipped row answers `reporting_currency "USD"`, `fx_rate` = u_today, `reason null`;
    `/performance/history` carries it in headers; with no stored rate, served CNY with `rate_unavailable`.
13. `/wealthos/summary?currency=USD`: `annualized_return` = USD `mwr_xirr`; `account_returns.currency "USD"`.

**C3. Renames.** `field-renames-cny.md` C1–C4 for rows 14–25: new keys present, old absent, frontend fixtures
updated, completeness grep clean.

**C4. Performance.**
1. `preload_rates` equals `fx.rate` for every day of a 60-day synthetic range with weekends, a 7-day gap and a
   live row.
2. `/performance/returns?currency=USD` on the synthetic fixture issues ≤ 2 `fx_daily` queries per pair
   (count `db.execute` calls on `fx_daily`); timing on the mirror copy reported (target < 1.5× CNY).

## C9. Open questions (owner or lead)

1. **Roll-ups** (A9): keep the per-class and per-account XIRR price-only (identical in both views), as asset
   P&L is? *Recommendation: yes; a dated-rate USD roll-up would be a third return concept on one page.*
2. **Correlation** (A4.3): stay in CNY terms for 0.5.0, labelled? *Recommendation: yes; revisit when holdings
   history has trustworthy natives.*
3. **Risk-free rate** (A4.1): one fixed 3% assumption for both views, or a per-currency assumption?
   *Recommendation: one assumption, labelled, in 0.5.0; a per-currency setting is a later item.*
4. **Model volatilities on Risk Matrix** (A4.2): unchanged in USD (price-only per-class model)?
   *Recommendation: yes; the historical overlay already moves to R.*
5. **Bridge opening term** (A7.2, lead): one formula with `fx_opening` in both views (CNY unchanged on the
   mirror), rather than a USD-only formula? *Recommendation: one formula.*

## Validation Checklist

- [ ] 5c-1: `_returns_fixture.py` and CNY goldens captured first; `/performance/history`, `/risk/metrics` in R; `preload_rates`
- [ ] 5c-2: renames rows 22–25; `/performance/returns`, `/performance/risk-metrics`, `/wealthos/summary` flipped
- [ ] 5c-3: renames rows 14–21; `/performance/lifetime-bridge` flipped with `fx_opening`
- [ ] Every synthetic example of A1.6, A3, A7.6 to the cent; CNY bodies identical on the mirror copy
- [ ] `--check-integrity` 18/18 before and after each session; `./dev.sh verify --full` green
