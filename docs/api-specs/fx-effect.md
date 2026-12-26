# API Spec: Currency Effect

> Feature: how much of the portfolio's change came from exchange-rate moves, by period, account, class and asset; split out of P&L, Monthly Attribution and the AI context (Program DCY WS-3 engine and endpoints, WS-4 frontend and AI)
> Status: Ready. §A10 (amendment 2026-11-22 c, "currency effect in R", WS-5b session 3) **Accepted**
> 2026-11-22 (Fable planner; lead accepted; the owner ruled A10.13); A10.14 (insurance as a constant-value estimate, the owner 2026-11-22)
> Last Updated: 2026-11-22

Program: `docs/archive/2026-11-17-dual-currency-program.md` §2.3–2.4, WS-3, WS-4. Decision record:
ADR-030 (formula, sign, D1–D9). Depends on `fx-rate.md` (rates) and `native-values.md` (native amounts,
exposure config). Phase 1 reports in CNY only.

Terms (formula symbols as in ADR-030 §3): **currency effect** = `V0·(r1 − r0) + Σ F_i·(r1 − r_i)`;
**price effect** = `(V1 − V0 − Σ F_i)·r1`; **total change** = their sum. Positive = gain in CNY.
**Exact method**: native values and dated flows are known. **Estimate method**: monthly balances
only, `V_s·Δr + (V_e − V_s)·Δr/2` per month. **Group**: one account group from
`config/fx_exposure.yaml` (`native-values.md` §A4). **Not included**: CNY funds holding foreign assets (QDII).

---

## Section A: Contract

### A1. Periods (D8)

| `period` | t0 | t1 |
|---|---|---|
| `this_month` | last day of the previous month | now |
| `ytd` | 31 Dec of the previous year | now |
| `1y` | last day of the month 12 months before this month's t0 | now |
| `all` (default) | before the first foreign flow (V0 = 0) | now |
| `since_last_sync` | the previous sync with an `fx_snapshot` | the latest sync with one |
| custom `from`/`to` | `from` must be a month end; `to` a month end or omitted (= now) | |

**Now** means: V1 = native of current foreign holdings rows (`native-values.md` A1 terms); r1 = the
rate those rows carry (the latest sync's run rate). If current rows carry different rates, r1 = the
newest `fx_daily` row and `problems` gets `mixed_valuation_rates`. r0 and every r_i come from
`fx.rate(pair, date)` (D1; `fx-rate.md` A4). The workbook month-end rate is never used in a formula.

### A2. Inputs per group

| Group (config key) | Method | V0 at a month end | V1 | Flows F_i |
|---|---|---|---|---|
| `us_brokers` | exact | Σ workbook payload `month_end_native_columns` for that month (`balance_sheet_monthly`, label = first day, values = month end) | Σ native of current rows of `holdings_sources` (Consolidated wins over its brokers, as in net worth) | `investment_external_flows` with `original_currency = 'USD'`, `source` in `flow_sources`, `event_date` in `(t0, t1]`; `F = original_amount` (positive = money in) |
| `rsu` | exact | same, its columns | current `RSU_Excel` rows | same, `source = 'RSU'` |
| `usd_deposits`, `usd_bonds`, `hkd_deposit` | estimate | each asset's `native_column` | last month end's `native_column` (no newer native exists; FS rows are stored as CNY, `src/database/mapping_seeds.py:26-29`) | none (balances only) |

- A month-end column absent from that month's payload: V0 = 0 when the group had no flow on or before
  t0 (account not yet open), otherwise the group is `null` with reason `missing_native`.
- **Since last sync:** V0, r0 and t0 come from the previous sync's `metrics.fx_snapshot` (new, written
  by `record_sync_metrics`, `src/services/sync_metrics_log.py:113`):
  `{"as_of": "2026-11-10", "rates": {"USDCNY": {"rate", "date"}, "HKDCNY": {...}}, "groups":
  {"us_brokers": {"native": 12345.67}, ...}, "assets": {"US_STK_VTI": {"native": 2345.67}, ...}}`.
  Flows are those dated after the earlier snapshot's `as_of` up to the later one's. Until two sync rows
  carry a snapshot the period is `null` with reason `no_previous_sync_snapshot`.
- **Asset level** (`group_by=asset|class`), exact groups only: per asset, V0 = quantity of the
  asset's current non-legacy row on or before t0 (`_latest_snapshot_by_asset`,
  `src/services/attribution.py:115`) × `market_daily` close within 7 days before t0, else `null`
  (`missing_native`; daily prices for USD tickers are sparse before 2026-01). F_i = the asset's buys
  and sells from `select_transaction_sources` (`src/services/transaction_source_selector.py:35`),
  native amount `abs(amount_net)` signed by `LOWER(type)` (AGENTS.md Rule 26; RSU sign inverted),
  else `quantity × price_unit`; r_i at the trade date. **Remainder row:** group effect − Σ its asset
  effects, shown as `CASH_USD` "USD cash and unassigned" for `us_brokers` and "RSU unassigned" for
  `rsu`. By construction Σ rows = group effect (acceptance 2).
- **Not included:** CNY-currency holdings of `not_included.holdings_sources` whose sub class is in
  `not_included.sub_classes` (13 funds today: 10 `US Equity`, 3 `HK ETF`). Reported as a CNY value and
  count, never split.

### A3. `GET /performance/fx-effect`

| Method | Path | Description |
|---|---|---|
| GET | `/performance/fx-effect?period=all&group_by=total` | Currency effect for one period |
| GET | `/performance/fx-effect?from=2025-12-31&to=2026-10-31&group_by=account` | Custom month-end range |

`group_by` ∈ `total` (default), `account`, `class`, `asset`. 400 (`api_error_response`,
`src/api/routes/_errors.py:54`) when `from`/`to` is not a month end, `from >= to`, or both `period`
and `from` are given. New router `src/api/routes/fx_effect.py`, added to `ALL_ROUTERS`
(`src/api/main.py:258`). Read-only; engine in `src/services/fx_effect/` (files under 400 lines).

```typescript
type FxEffectReason = "missing_rate" | "missing_native" | "no_previous_sync_snapshot"
  | "not_configured" | "period_not_supported" | "not_included";

interface RateRef { pair: "USDCNY" | "HKDCNY"; date: string; rate: number; source: string; }

interface Effect {
  currency_effect: number | null;   // CNY, 2 dp; positive = gain
  price_effect: number | null;      // CNY, (V1 − V0 − ΣF)·r1; null on estimate rows (A9 item 16)
  total_change: number | null;      // currency_effect + price_effect; null on estimate rows
  price_reason: "balance_only" | "constant_value" | FxEffectReason | null;  // why price/total are null (A9 item 16; constant_value A10.14)
  price_scope?: string[];           // total row only: the exact groups the price/total cover
  method: "exact" | "estimate" | "mixed" | null;
  reason: FxEffectReason | null;    // set when the effect is null
}

interface FxEffectRow extends Effect {
  key: string;                      // group key, top class, or asset_id
  label: string; label_cn: string | null;
  group: string;                    // owning group key
  currency: "USD" | "HKD";
  native_start: number | null; native_end: number | null;
  net_flows_native: number | null;  // Σ F_i
  value_end: number | null;         // V1 · r1 (was value_end_cny; renamed in WS-5b-3a, A10.8)
  is_remainder: boolean;
}

interface FxEffectResponse {
  period: "this_month" | "ytd" | "1y" | "all" | "since_last_sync" | "custom";
  from_date: string | null; to_date: string;
  reporting_currency: "CNY";
  rates: Record<"USDCNY" | "HKDCNY",
    { start: RateRef | null; end: RateRef | null; change_pct: number | null }>;
  total: Effect & { complete: boolean; missing: string[] };  // sum of known rows; missing = group keys with null
  rows: FxEffectRow[];               // empty for group_by=total
  not_included: { value: number; asset_count: number };   // was value_cny (A10.8)
  reconciliation: FxReconciliation | null;   // period=all only (A4)
  problems: string[];                // config problems, mixed_valuation_rates
  computed_at: string;
}
```

Synthetic example (persona, the ADR-030 worked example): $10,000 bought at 7.30, unchanged price, now 6.60:

```json
{"period": "all", "from_date": null, "to_date": "2026-11-17", "reporting_currency": "CNY",
 "rates": {"USDCNY": {"start": null, "end": {"pair": "USDCNY", "date": "2026-11-17", "rate": 6.6,
   "source": "live:yfinance"}, "change_pct": null}, "HKDCNY": {"start": null, "end": null, "change_pct": null}},
 "total": {"currency_effect": -7000.0, "price_effect": 0.0, "total_change": -7000.0, "method": "exact",
   "reason": null, "complete": true, "missing": []},
 "rows": [], "not_included": {"value": 0.0, "asset_count": 0}, "reconciliation": null,
 "problems": [], "computed_at": "2026-11-17T10:00:00"}
```

### A4. Reconciliation with the existing FX line (period `all`)

```typescript
interface FxReconciliation {
  bridge_fx: number;                   // (names as renamed in WS-5b-3a, A10.8) usd_flow_fx_effect (src/services/pnl/bridge.py:136-150), the lifetime bridge's FX line (was /performance/summary fx_effect_cny, removed in WS-5b-2)
  exact_groups_currency_effect: number;// Σ us_brokers + rsu currency effect
  rate_source_difference: number;      // Σ F_i·(r_recorded,i − r_daily,i): flow's own fx_cny_per_native vs fx_daily
  difference: number;                  // exact_groups_currency_effect + bridge_fx − rate_source_difference (sign fixed 2026-11-20)
}
```

`usd_flow_fx_effect` = Σ (`amount_cny` − `original_amount` × today's rate), positive when the dollar
falls; so the currency effect is its **negation** (acceptance 3). `difference` must be within
1 yuan; otherwise the endpoint still answers and `problems` gets `reconciliation_gap`. Note: the
bridge covers USD flows after `coverage_start` of all sources; the exact groups must list every USD
flow source, or the gap shows here.

### A5. `GET /performance/fx-effect/series`

`?months=12` (1–60, default 12). One item per calendar month, oldest first, the current month last
with `partial: true`:

```typescript
interface FxEffectMonth {
  month: string;                     // "2026-10"
  usd_rate_start: RateRef | null; usd_rate_end: RateRef | null;
  currency_effect: number | null;    // Σ groups, CNY
  by_group: Record<string, number | null>;
  method: "exact" | "estimate" | "mixed" | null;
  partial: boolean;
  workbook_usd_rate: number | null;  // payload "USD Rate" for that month (D1: reference only)
  rate_diff_pct: number | null;      // (workbook / usd_rate_end − 1) × 100, 2 dp
  rate_diff_flag: boolean;           // |rate_diff_pct| > workbook_rate_tolerance_pct (0.5)
}
```

### A6. Additions to existing endpoints

| Endpoint (file:line) | New fields | Values |
|---|---|---|
| `/performance/summary` (`src/api/routes/performance.py:173-227`) | `fx_effect: number|null`, `fx_effect_reason`, `total_including_fx: number|null` | `fx_effect` = total currency effect, period `all`; `total_including_fx` = the response's lifetime P&L + `fx_effect`. Any other `period` → both `null`, reason `period_not_supported` (summary periods are rolling days, `:100-109`). `fx_effect_cny` was removed in Phase 2 (WS-5b-2, `field-renames-cny.md` A3 row 6). In the USD view all three are computed in R (A10.9, WS-5b-3a; the interim `null` of `money-conversion-layer.md` §A9 item 5 is gone); the same on gains, by-class and WealthOS assets |
| `/performance/gains` (`:229-361`), `/wealthos/assets` (`src/api/routes/data.py:499`; builder `src/services/pnl/wealthos.py:82`) | per asset `fx_effect`, `fx_effect_reason`, `total_including_fx` | asset-level period `all` (A2); CNY assets `0` (a measured zero: they carry no currency risk); not-included funds `null`, `not_included`; `CASH_USD` carries the remainder |
| `/performance/by-class` (`:363+`) | per top and sub class `fx_effect`, `total_including_fx` | Σ its assets' values; `null` if any member is `null` other than `not_included` |
| `/market/fx-rate` | see `fx-rate.md` A6 | |

**Value-based unrealized becomes price-based** (the one existing figure that changes, plan acceptance 4):
`src/services/pnl/engine.py:200-203` and `src/services/pnl/aggregate.py:66` compute
`market_value − cost_basis`; WS-3 changes them to the `calculate_unrealized_pl_values` rule
(`src/services/pnl_math.py:20-64`, native gain × today's rate), as gains/by-class already do
(`performance.py:441-452`). Same for Brinson (`src/financial_analysis/attribution.py:154-207`).
`src/services/context_generator.py:693` moves in WS-4b. The worker reports the summary's unrealized
before/after on the mirror (`output/dcy/`, gitignored) and updates the parity tests
(`tests/api/test_performance_summary_engine_parity.py`, `test_gains_analysis_engine_parity.py`,
`test_by_class_engine_parity.py`, `test_wealthos_assets_engine_parity.py`,
`tests/services/pnl/test_lifetime_bridge.py`).

### A7. Monthly Attribution gains `fx_effect` (D5)

Today trades and vests use today's rate (`_fx_rate`, `src/services/attribution.py:71-78`, used at
`:382`) and the currency move sits inside `price_effect` (`:376`, `:423`) and `residual` (`:425-427`).
New split in `compute_month_raw` (`:281-465`), with native unit prices `p0 = native_start/qty0`,
`p1 = native_end/qty1`, `r0`/`r1` = the `fx_rate` of the start/end rows (so the split adds up to the
stored values), and per event signed quantity `sq`, native price `e`, rate `r_i = fx.rate(trade date)`:

```
price_effect  = qty0·(p1 − p0)·r1   + Σ sq·(p1 − e)·r1
fx_effect     = qty0·p0·(r1 − r0)   + Σ sq·e·(r1 − r_i)
trade_effect  = Σ ±|amount_net|·r_i          (was × today's rate)
income_effect = Σ vest qty·e·r_i              (was × today's rate)
transfer_effect: transfer qty × p1 × r1       (was × today's rate)
identity: mv_end − mv_start = price + fx + trade + transfer + income + residual
```

- CNY assets: `r = 1`, `fx_effect = 0`. Workbook exposure assets: `fx_effect` = their monthly estimate
  (A2), taken out of what would otherwise be residual.
- r0 or r1 unknown → `fx_effect = NULL` and `price_effect` keeps the combined term (today's behaviour).
  An r_i unknown → that event's terms go to `residual`; `_derive_dq_reason` (`:516`) gains reason
  `fx_rate_missing` (EN/zh-CN `汇率缺失`).
- Migrations: **V214** `CREATE TABLE IF NOT EXISTS attribution_monthly_archive_v1 AS SELECT * FROM
  attribution_monthly` (run before any recompute; kept until release 0.5.0, then dropped by a
  migration with the owner's OK; **V230** drops it, the owner's OK 12-18, once the one-time recompute has run); **V215** `ALTER TABLE attribution_monthly ADD COLUMN IF NOT EXISTS
  fx_effect DECIMAL(20,2)`. Mirrored in `schema.sql`.
- One full recompute from `HISTORY_FLOOR_MONTH` (2026-01) in the post-P8 attribution slot
  (`orchestrator.py` attribution recompute before `record_sync_metrics`, `:1993-1997`), guarded by a
  `sync_state` flag `dcy_attribution_recomputed_v1`; afterwards the slot keeps its current-and-previous-month scope.
- API (`src/api/routes/attribution.py` `/monthly` `:51`, `/asset/{id}` `:103`, `/summary` `:123`):
  every effects object gains `fx_effect: number|null`; range totals sum it. `docs/api-specs/attribution.md`
  identity line is amended by WS-3.

### A8. AI context (WS-4b, D9)

In `_build_performance_context` (`src/services/ai_advisor/context_builder.py:711-747`, used by Brief and
Review through `render_context` `:1236`), one block, facts only, labels in `_LABELS` (`:89`) EN and zh-CN:

```
Currency (USD/CNY 6.6000, 2026-11-17, live):
  rate change: 1M −0.7%, YTD −7.1%, 1Y −6.3%
  foreign exposure: USD 21% and HKD 1% of net worth; not included (QDII funds): 3%
  currency effect: this month −¥1,200; YTD −¥18,000; all time −¥25,000 (estimate for deposits and bonds)
  asset P&L figures are in local-currency price terms; the currency effect is reported separately.
```

A `null` value prints `unknown (reason)`. No instruction or suggestion about hedging is added to any
prompt. `FX_EFFECT_NOTE` (`src/services/context_generator.py:16-21`, used `:793`, `:863`) is reworded to
point at this block; `:693` becomes price-based (A6).

---

### A9. Amendments from the build (WS-3a, 2026-11-20)

Binding for WS-3b, WS-4 and later; the code in `src/services/fx_effect/` follows them.

1. A4 sign: `difference_cny = exact + bridge − rate_source_difference_cny` (exact + bridge = Σ F·(r_recorded − r_daily)).
2. Exact groups, blank month-end column: 0 when the group had no flow by then or the column never held a
   value before that month; otherwise `missing_native` (a second broker or employer opened later).
3. Estimate groups: a blank native column with a non-zero CNY column is `missing_native`; a missing workbook
   month is unknown once the column has held a value; past the newest workbook month the latest balance is
   carried forward. With ΣF = 0 the price effect is (V1 − V0)·r1, i.e. the balance change including deposits.
4. Asset level: transfer legs whose quantities cancel within the period are not flows.
5. r1 without `fx_date` (rows share one rate but are undated): r1 = newest stored row, problem `undated_valuation_rate`.
6. Series envelope: `{months, reporting_currency, items, problems, computed_at}`. Snapshot assets carry
   `group`. `RateRef.date` may be null (configured-fallback rate).
7. Extra problem codes: `reconciliation_unavailable`, `external_flows_unavailable`, config problems as `code:group`.
8. Bad requests (`to` without `from`, future `to`, unknown period or group_by, months outside 1–60) → 400
   `ERR_FX_EFFECT_REQUEST`.
9. `group_by=class` rows are per (group, top class); remainder rows stay their own rows (one currency per row).
10. Not included (QDII): current `CN_Fund_Excel` funds with `asset_registry.asset_class` in
    `not_included.sub_classes` and a non-zero value.
11. (WS-3b, lead ruling 2026-11-20) Lifetime P&L follows the price-based unrealized by definition. Where
    a USD row's stored rate differs from `fx.latest`, lifetime moves by qty × price × (today − row rate); after
    a sync on WS-2b code the two rates are the same. The lifetime bridge values a known-cost asset at cost +
    unrealized (`bridge.overview_value`) so it keeps closing.
12. Gains and by-class on a period other than all: the A6 fields are null with `period_not_supported`. Every
    null carries a reason (`fx_effect_reason` on class rows too). An incomplete total is null with the first
    unknown group's reason, never a partial sum. The RSU remainder appears in no per-asset list.
13. (WS-3c) A7 `r0`/`r1` = `Σ market_value / Σ market_value_native` of the boundary rows, used only
    when every summed row with a native amount has a stored `fx_rate` (one currency); then `p·r` is
    the stored CNY unit value and price + fx equals the old combined term exactly. A rate is needed
    only where a term uses it (held term: r0 and r1; revalued events: r1).
14. (WS-3c) Workbook exposure assets are stored as qty 1 at value, so their currency move sat in the
    held-quantity **price** term, not the residual: the estimate is taken out of `price_effect` when
    that term exists, else out of the residual. Transfers keep the row's native `market_price_unit`
    and use r1, else the dated month-end rate. `fx_effect: null` means "not separated" (price holds
    the combined term); groups, ranges and totals are null when any member is, and their
    `price_effect` then carries the members' known fx (`attribution.md`). No reason field is stored.
15. (WS-3c) V214 is not mirrored in `schema.sql` (it runs before the migrations and would make the
    copy a no-op); V215 and `attribution_monthly` itself are. V214 is recorded only when the archive
    holds every row; the one-time recompute waits for it.
16. (Lead ruling 2026-11-20, after the WS-4 screenshots; supersedes the price-effect part of item 3.)
    **Estimate groups report the currency effect only.** Monthly balances cannot separate a price move
    from money paid in or out, so for `method = "estimate"` rows (`usd_deposits`, `usd_bonds`,
    `hkd_deposit`, and their asset rows) `price_effect` and `total_change` are `null` with
    `price_reason: "balance_only"`; `currency_effect` is unchanged (V0·(r1 − r0) + carried balances).
    The **total row** keeps `currency_effect` = Σ all groups, and gives `price_effect` / `total_change` =
    Σ **exact** groups only, with `price_scope: [<exact group keys>]` (null and `price_reason` when an
    exact group is unknown). Same rule per month in `/series` and for `group_by=class|asset`.
    Frontend: the headline shows Currency effect and "Price effect (brokers and RSU)" / "价格影响（券商与 RSU）";
    no third headline figure (the label 含汇率合计 belongs only to `total_including_fx` = lifetime P&L +
    currency effect, A6). The by-account column for `total_change` reads "Change in CNY" / "人民币计变动"
    (⚠ needs owner ruling) and shows "—" with the reason on estimate rows. The Dashboard card shows the
    currency effect and the rate only. The A6 fields and the reconciliation (A4, exact groups) do not change.

---

### A10. Amendment 2026-11-22 (c): the currency effect in the reporting currency R (WS-5b session 3)

**Status:** Accepted 2026-11-22 (Fable planner). Binding for WS-5b sessions 3a and 3b. The owner ruled 2026-11-22: (1) paper gold counts as a CNY position in the USD view, as in Phase 1, with a note on the page; (2) USD "All time" is partial and the summary `fx_effect` is null with `start_before_history`; (4) 5b-3b ships in 0.5.0, right after 3a. The lead accepted (3) the additive sync-time `build_fx_snapshot` extension and (5) the `exposure_rates` key in the CNY golden recapture. Builds on ADR-030 §3 (the identity holds "in either reporting currency"), the ADR-030 amendment of
2026-11-22 (items 2, 5–8), `money-conversion-layer.md` A2, A4 and §A9 items 5 and 7, and
`field-renames-cny.md` rows 8–13. **The CNY view does not change:** every number in the CNY body stays
as it is. The CNY body changes only by the renames (A10.8) and one added key, `exposure_rates` (A10.8).

Data facts this design rests on (mirror, read-only, 2026-11-22; structure only):
- `fx_daily` holds both pairs, business days, from 2019-10-25.
- `investment_external_flows` holds CNY flows for the fund platform (source `TTFund`, from 2019-12) and
  for gold (source `Gold`, from 2025-03). Each has `original_amount` = `amount_cny` and
  `fx_cny_per_native` = 1. There are no external flows for insurance or for the workbook balances.
- `transactions` for `CN_Fund_Excel` start in 2018-03 (buy, sell, dividend_reinvest, dividend_cash,
  transfer_in/out), so some trades are older than the first stored rate. `Gold_Excel` trades start 2025-03.
- `holdings` snapshots for `CN_Fund_Excel`, `Gold_Excel` and `Insurance_Excel` start in 2026-01/02
  (older rows are PIS legacy). `market_daily` closes for the current CN fund codes start 2024-12-31 for one fund only; most start 2026-03-26..29, three QDII funds 2025-11/12 (corrected 2026-11-22 by the 3b worker's check).
- `balance_sheet_monthly` has a CNY month-end column for the whole fund platform (QDII funds included,
  no column per fund), one for gold, and one per Financial Summary CNY item, from 2019-11.
- The current CNY rows are fund-platform funds (the QDII ones among them), gold, insurance and the
  Financial Summary CNY items.

#### A10.1 Exposure in R

Each position has an **exposure currency** E:
1. A workbook asset listed in an `accounts` estimate group (`usd_deposits`, `usd_bonds`, `hkd_deposit`)
   has that group's currency, although it is stored as CNY.
2. A not-included fund (A9.10, QDII) has **no** exposure currency in either view. It is shown, never
   split (D2): its NAV already contains a foreign-currency move that the data cannot separate. For a USD
   reader, treating it as a CNY position would report a currency gain on it, offset by an equal "price"
   loss inside its NAV. That is a split we cannot measure.
3. Every other position has its `holdings.currency`.

**The response for R lists the groups whose exposure currency is not R.** A position with E = R has a
currency effect of 0 by definition (ADR-030 §3). Its group is not listed, and the P&L fields show a
measured `0` for it (A10.9).

| Group | CNY view (Phase 1, unchanged) | USD view |
|---|---|---|
| `us_brokers`, `rsu` (exact) | listed | not listed (E = R) |
| `usd_deposits`, `usd_bonds` (estimate) | listed | not listed (E = R) |
| `hkd_deposit` (estimate) | listed, rate HKDCNY | listed, rate HKD→USD = HKDCNY ÷ USDCNY, both legs on the same date (A10.2) |
| `cn_funds` (exact, new, A10.3) | not listed (E = R) | listed |
| `gold` (exact, new) | not listed (E = R) | listed |
| `cny_balances` (estimate, new) | not listed (E = R) | listed |
| QDII funds | `not_included` | `not_included` (value in R) |

#### A10.2 Rates into R and the sign

`r_E→R(t)`, in units of R per 1 unit of E. The legs are `fx.rate` rows (5-day lookback, D1), memoised
through `Inputs.rate`. The rule is the same as `convert` / `cross_rate` (`money-conversion-layer.md` A4):

| E → R | r(t) | Leg missing |
|---|---|---|
| USD → CNY | `USDCNY(t)` | `missing_rate` |
| HKD → CNY | `HKDCNY(t)` | `missing_rate` |
| CNY → USD | `1 ÷ USDCNY(t)`. Computed as a division: `F·(r1 − r_i)` = `F ÷ u1 − F ÷ u_i` | `missing_rate` |
| HKD → USD | `HKDCNY(t) ÷ USDCNY(t)`, both legs on the same date t. The ref date is the older leg's date | either leg → `missing_rate` |
| E = R | 1 (not computed, not listed) | — |

- **At the *now* point**, `u1` is the USDCNY end rate of A1 (the one rate the current USD rows carry,
  `Inputs.end_rate`), and HKDCNY is the HKDCNY end rate. If `u1` is not `ctx.today_rate("USDCNY")`
  (the envelope's `fx_rate`), `problems` gets `mixed_valuation_rates`
  (`money-conversion-layer.md` A4). After a sync the two rates are the same.
- **Sign:** positive = a gain in R. For a USD reader, a rising CNY (USDCNY falls) is a currency **gain** on
  CNY positions. For a CNY reader, the same move is a loss on USD positions. The formulas of ADR-030 §3 and
  `methods.exact` / `methods.estimate` are used unchanged, with r = r_E→R.
- Amounts are in R, 2 dp. Natives (`native_start`, `native_end`, `net_flows_native`) stay in E.

#### A10.3 The CNY groups (USD view)

Configured in a new top-level section `cny_accounts` of `config/fx_exposure.yaml`. The section has the
same shape as `accounts`, and the currency is implicitly CNY: the loader accepts CNY only here. Persona
twin in `config/fx_exposure.example.yaml`:

```yaml
cny_accounts:          # exposure for a USD reader (fx-effect.md A10); currency CNY
  cn_funds:            # exact: fund platform month ends, dated platform money in and out
    holdings_sources: [CN_Fund_Excel]
    flow_sources: [TTFund]
    month_end_native_columns: [Fund_Platform_CNY]
    subtract_not_included: true        # QDII funds inside the platform are taken out (A10.4)
  gold:
    holdings_sources: [Gold_Excel]
    flow_sources: [Gold]
    month_end_native_columns: [Paper_Gold_CNY]
  cny_balances:        # estimate: monthly balances only; native column = the CNY column
    assets:
      - {asset_id: CASH_CNY_BankA, cny_column: CNY_Cash_BankA}
      - {asset_id: WM_BankA_CNY, cny_column: Wealth_Product_BankA}
```

| Group | Method | V at a month end | V now | Flows F_i (CNY) |
|---|---|---|---|---|
| `cn_funds` | exact | Σ `month_end_native_columns` of that month (the CNY column is the native amount), A2 and A9 item 2 rules | Σ `market_value_native` of current `CN_Fund_Excel` CNY rows | `investment_external_flows`, `original_currency = 'CNY'`, `source` in `flow_sources`, in `(t0, t1]` |
| `gold` | exact | same, its column | current `Gold_Excel` rows | same, `source = 'Gold'` |
| `cny_balances` | estimate | each asset's `cny_column`. `native_column` is optional here and defaults to `cny_column` | latest month end carried forward (A9 item 3) | none |

- Then minus the QDII part for `cn_funds` (A10.4).
- **`all` for an exact CNY group.** The Phase 1 origin is "before the first flow, V0 = 0". It is valid only
  when the group held nothing before its first external flow. A trade of one of its `holdings_sources`
  dated before the first flow, or a non-zero month-end column at a month end before the first flow, makes
  the group's `all` `null` with reason **`start_before_history`**. The fund platform trips this rule: it
  holds funds bought before both its first recorded flow and the first stored rate. Asset rows keep their
  own origin (A10.5). Gold passes: its first trade and first flow fall on the same day.
- **Estimate CNY balances, `all`:** as Phase 1. The grid starts at the month end before the first workbook
  month, and the first balance enters at half a month's move (an estimate, labelled `estimate`).
- **Asset level (`group_by=asset|class`).** `cn_funds` and `gold` get one row per asset, by the A2 asset
  rule: quantity at a month end × the `market_daily` close within 7 days. Trades come from
  `select_transaction_sources`, in CNY, at the trade date's rate into R. `dividend_cash` is not a flow,
  as in Phase 1: its effect stays in the remainder. The QDII funds have no rows. **Remainder row**: group
  − Σ asset rows. Its key is `<group>:unassigned`, with labels "Fund platform cash and unassigned" /
  "基金平台现金及未分配" and "Gold unassigned" / "黄金未分配". It appears in no per-asset P&L list (as
  for the RSU remainder, A9 item 12). `cny_balances`: one estimate row per asset, as in Phase 1.
- **CNY asset rows: no silent zero.** An asset with a trade on or before a month-end t0 and no non-legacy
  holdings row on or before t0 has `V(t0)` unknown (`missing_native`), never 0. Phase 1's "no row = not
  held" is kept only for USD groups (so no CNY number moves). The worker reports, without changing them,
  whether any Phase 1 USD group would trip this rule. Session 3b fills these quantities where it can
  (A10.11).
- **Labels** (EN / zh-CN, added to `docs/i18n-glossary.md` marked "⚠ needs owner ruling"): `cn_funds`
  "CNY funds" / "人民币基金"; `gold` "Gold (CNY)" / "黄金（人民币）"; `cny_balances` "CNY balances" /
  "人民币余额".

#### A10.4 QDII inside the fund platform (`subtract_not_included`)

The platform's month-end column and its flows include the QDII funds. The group is therefore the
account minus the QDII part. Both parts use the exact method, which is linear in V and F, so the
subtraction is exact:

```
cn_funds  =  exact(platform V0, V1, platform flows)  −  Σ_QDII exact(V0_q, V1_q, trades_q)
```

Each QDII term is computed by the asset rule (A10.3), with the same points and rates. Buying a QDII fund
inside the platform is a flow out of the non-QDII part: the QDII trades are its flows. If any QDII term is
unknown (no quantity or no close at t0, a trade with no rate), `cn_funds` is `null` with reason
**`not_included_unseparable`**. A figure that still contains the QDII funds is never served. At the *now*
point and at a sync snapshot (A10.7), V_q is the native amount of the fund's current row.

**What this gives on the current data.** Until session 3b, the QDII quantities are known only from the
first fund snapshot (2026-01). So `cn_funds` is known for `this_month`, for `since_last_sync` (once two
snapshots carry the CNY groups), for custom periods from 2026-01-31, and for series months from 2026-02.
With 3b, the quantities are known back to the 1y start, but `ytd` and `1y` need each QDII fund's close near those starts. Sync step `P3.d_boundary_prices` (C11, 2026-12-14; `fx_effect/boundary_prices.py`) fetches exactly the closes the calculation stopped on, so both are known after one sync. `all` stays unknown
(`start_before_history`).

#### A10.5 Identities in R

1. **Per row, in every view:** `price + currency = total change in R`, exactly, as in Phase 1
   (`methods.finish`, where the total is the sum of the rounded parts). Total change in R =
   `V1·r1 − V0·r0 − Σ F_i·r_i`.
2. **Σ asset rows + remainder = group**, per exact CNY group (A2, as in Phase 1). Σ estimate asset rows
   = group.
3. **Price parity between views** (exact groups): price effect = native gain × r1, so
   `price_USD × u1 = price_CNY` for a group computed in both views over the same points. It holds to the
   cent before rounding, and within 0.01 per row after rounding.
4. **View bridge** (synthetic tests only, A10.12 item 5). Over a set of exact positions P computed in both
   views (including the E = R positions the bodies leave out), let `W0` = Σ V0·c0 and `G_i` = F_i·c_i be
   their CNY values at the dated CNY rates c (c = USDCNY for USD, 1 for CNY). Then:
   ```
   CE_USD(P) = CE_CNY(P) ÷ u1 + W0·(1/u1 − 1/u0) + Σ G_i·(1/u1 − 1/u_i)
   ```
   It follows from identity 3 and the definition. It proves that both views use the same values, flows and
   rates. It is not an independent source, so it is not a response field.
5. **No additivity across periods.** The currency effect of two consecutive periods differs from the
   effect of the joined period by `price₀₁·(r2 − r1)/r1`. A test must not assume that months add up to a
   period.

#### A10.6 Reconciliation in R

The A4 reconciliation compares the exact USD groups with `usd_flow_fx_effect`. That is a CNY quantity of
the bridge, and the bridge moves to WS-5c (`money-conversion-layer.md` §A9 item 1). **It stays CNY-only.**
In the USD view, `reconciliation` is `null` and `problems` gets **`reconciliation_cny_only`**. The CNY view
is unchanged (period `all` only, A4).

No second, independent source exists in R. The CNY flows carry `fx_cny_per_native = 1` and no recorded USD
amount. What replaces the reconciliation in R is the checks of A10.5: identities 1–2 in the engine tests,
identity 3 and the view bridge in the synthetic tests, and the account-level identity integrity check of
WS-7 (`dual-currency-integrity.md`, to write).

#### A10.7 Periods and the sync snapshot

The periods (A1) are the same in both views. `since_last_sync` needs the CNY groups' natives and the QDII
natives in `metrics.fx_snapshot`. `build_fx_snapshot` (`src/services/fx_effect/snapshot.py`) is extended
in two ways:
- `groups` gains the `cny_accounts` groups.
- `assets` gains their assets and the not-included funds, with `"group": "not_included"`.

The values are natives (CNY), and no reporting context is involved (ADR-030 amendment item 3). The change
is additive (a JSON key, no migration). It runs at sync time, so it needs the lead's OK (A10.13 question
3). Until two snapshots carry them, the CNY groups in `since_last_sync` are `null`
(`no_previous_sync_snapshot`). The USD and HKD groups behave as in Phase 1.

#### A10.8 Contract changes (types, A3 and A5 amended)

Renames 8–13 (`field-renames-cny.md` A3), with no alias: `not_included.value_cny` → `value`,
`rows[].value_end_cny` → `value_end`, `reconciliation.bridge_fx_cny` → `bridge_fx`,
`rate_source_difference_cny` → `rate_source_difference`, `difference_cny` → `difference`.
`reporting_currency` (both endpoints) = the served R (§A9 item 7). The route takes
`Depends(reporting_context(usd=True))`, and the engine takes keyword-only `ctx`
(`None` → `cny_context`, A3 of `money-conversion-layer.md`). With no stored USDCNY row, a USD request
is served in CNY with `reason: "rate_unavailable"`, and its body equals the CNY body.

```typescript
type FxEffectReason = "missing_rate" | "missing_native" | "no_previous_sync_snapshot" | "not_configured"
  | "period_not_supported" | "not_included"
  | "start_before_history"          // A10.3: exact group held value before its first flow / first rate
  | "not_included_unseparable";     // A10.4: QDII part of the fund platform unknown at a point

type Ccy = "CNY" | "USD" | "HKD";

interface ExposureRate {             // units of R per 1 unit of the exposure currency
  start: number | null; end: number | null;           // 10 dp
  start_date: string | null; end_date: string | null; // older leg's date for a cross rate
  change_pct: number | null;                          // (end / start − 1) × 100, 2 dp
  legs: string[];                                     // e.g. ["USDCNY"] or ["HKDCNY", "USDCNY"]
}

interface FxEffectRow extends Effect {   // Effect amounts: in R, 2 dp
  key: string; label: string; label_cn: string | null; group: string;
  currency: Ccy;                         // the row's exposure currency (never R)
  native_start: number | null; native_end: number | null; net_flows_native: number | null;  // in `currency`
  value_end: number | null;              // V1 · r1, in R (was value_end_cny)
  is_remainder: boolean;
}

interface FxReconciliation {             // CNY view, period all only (A4); null in the USD view
  bridge_fx: number; exact_groups_currency_effect: number;
  rate_source_difference: number; difference: number;
}

interface FxEffectResponse {
  period: ...; from_date: string | null; to_date: string;
  reporting_currency: "CNY" | "USD";     // served R; equals the envelope's
  rates: Record<"USDCNY" | "HKDCNY", { start: RateRef | null; end: RateRef | null; change_pct: number | null }>;  // unchanged (rates, not money)
  exposure_rates: Partial<Record<Ccy, ExposureRate>>;  // NEW, both views: one entry per exposure currency listed (never R)
  total: Effect & { complete: boolean; missing: string[]; price_scope: string[] };
  rows: FxEffectRow[];
  not_included: { value: number | null; asset_count: number };  // in R: Σ QDII CNY values ÷ u1 in USD
  reconciliation: FxReconciliation | null;
  problems: string[];                    // + reconciliation_cny_only, unassigned_exposure
  computed_at: string;
}
```

- **`exposure_rates`** is the only added key. In the CNY view: `USD` from USDCNY and `HKD` from HKDCNY,
  values equal to `rates`. In the USD view: `CNY` = 1/USDCNY and `HKD` = HKDCNY/USDCNY. It lets the page
  say "CNY +10.6% against USD" without computing it in the frontend (principle 6). The WS-5a goldens are
  recaptured for the renamed keys and this key only, with the lead's OK. The C3 diff shows that, and no
  value moves.
- **`price_scope`** in the USD view lists the exact CNY groups (`cn_funds`, `gold`). The headline label
  "Price effect ({scope})" and the column "Change in {R}" / "{R}计变动" are WS-6 wording.
- **Coverage.** A current row with a non-zero value whose exposure currency is not R, which is in no
  group and is not a not-included fund, is **unassigned**. Then `problems` gets `unassigned_exposure`,
  and the total gets `complete: false` with `"unassigned"` in `missing`. In the USD view this catches a
  new workbook CNY item or an insurance row nobody configured. The rule applies in both views. If the
  mirror has an unassigned row in the CNY view, the worker escalates (a CNY figure would change).
- **Series (`/series`, A5) in R:** `currency_effect` and `by_group` are in R, over the listed groups.
  `currency_effect` is still Σ known groups. A `null` in `by_group` marks the month partial: the frontend
  shows "Partial" from it, with no new key. `usd_rate_start/end`, `workbook_usd_rate`, `rate_diff_pct` and
  `rate_diff_flag` are rates: they are the same in both views. No reconciliation.

#### A10.9 The P&L fields in R (`fx_effect`, `total_including_fx`; replaces §A9 item 5's interim null)

`summary_fields` and `asset_effects` (`src/services/fx_effect/pnl_fields.py`) take `ctx` and call the
engine in R, period `all`, one call per request as now:
- **Summary:** `fx_effect` = the total currency effect in R when the total is complete, else `null` with
  the first unknown group's reason (A9 item 12). `total_including_fx` = lifetime in R (5b-2) +
  `fx_effect`. On the current data the USD view is `null` with `start_before_history` (`cn_funds`).
- **Per asset**, in this order:
  1. a not-included fund → `null` / `not_included`;
  2. an asset with an effect row → that row;
  3. exposure currency (A10.1) = R → a measured `0` (CNY view: CNY assets; USD view: USD assets and the
     workbook USD deposits and bonds);
  4. otherwise `null` / `not_configured`.

  In the CNY view this order gives exactly the Phase 1 values. The exposure currency is looked up from
  the config, so a workbook USD deposit stored as CNY counts as USD.
- **By class:** Σ members, as A9 item 12.
- The interim reason `currency_effect_not_converted` is removed from code, tests and
  `money-conversion-layer.md` §A9 item 5 (struck through, with a pointer here).

#### A10.10 What stays CNY-only or unknown, with the reason

| Item | Served in the USD view | Reason |
|---|---|---|
| Reconciliation with the bridge FX line (A4) | `null`, problem `reconciliation_cny_only` | `usd_flow_fx_effect` is a CNY quantity; there is no independent second source in R (A10.6) |
| Fund platform, period `all` | `null`, `start_before_history` (so the summary `fx_effect` is `null`) | The platform held funds before its first recorded flow and before the first stored rate. A start of zero would book the opening holdings as price gain |
| Fund platform, `ytd` / `1y` / older custom and series months | `null`, `not_included_unseparable` until 3b | QDII quantities are unknown before the first fund snapshot (A10.4). 3b rolls the quantities back; sync step P3.c completes the closes of every fund (B50), P3.d fetches any still missing (C11) |
| QDII funds | `not_included` (value in R) | D2: currency inside the NAV, not separable |
| CNY groups in `since_last_sync` | `null`, `no_previous_sync_snapshot` until two snapshots carry them | A10.7 |
| AI context Currency block (A8) | stays CNY; reads the renamed `not_included.value`, `value_end` | Text in R is WS-5e (`text-outputs-currency.md`). `fx_context.py` keeps calling the engine without `ctx` |
| Monthly Attribution `fx_effect` (A7) | not converted here | WS-5d (`attribution_monthly` per currency) |

#### A10.11 Session 3b: quantities before the first fund snapshot

This is a separate step. It adds a derivation and its own check. For a fund-platform asset with no
non-legacy holdings row on or before a month-end t0, the quantity at t0 is derived as follows:

```
q(t0) = q(S₁) − Σ signed quantity of its reader transactions in (t0, S₁]
```

Here S₁ is the asset's first non-legacy snapshot. The signs are buy, adjustment_buy, dividend_reinvest
and transfer_in positive; sell and transfer_out negative. The transactions come from
`select_transaction_sources`. The result is **accepted only if** two checks pass:
- Rolling forward from q(t0) through the same transactions reproduces the quantity of every later
  snapshot of that asset within 0.01 units.
- q(t0) ≥ −0.01. A value in (−0.01, 0) counts as 0.

Otherwise the quantity is unknown (`missing_native`). The value is q(t0) × the `market_daily` close
within 7 days of t0. No close → unknown. This applies to the QDII terms (A10.4) and to the `cn_funds`
asset rows. It is read-only and in a new file (`src/services/fx_effect/quantity_roll.py`). It reads
`transactions` and `holdings` only. Nothing is stored.

#### A10.12 Acceptance tests (synthetic; temp DBs; rates pinned with `tests/services/money/_fx_helpers.py`)

1. **Mirrored worked example.** Synthetic setup: ¥73,000 paid into the fund platform on a day with
   USDCNY 7.30, NAV unchanged, today 6.60, period `all`.
   - USD view, `cn_funds`: currency `73000/6.60 − 73000/7.30 = +1060.61`, price `0.00`, total `+1060.61`;
     `value_end` 11,060.61.
   - CNY view: no CNY group listed; the fund's P&L `fx_effect` = `0`.
   - The ADR example ($10,000 at 7.30 → 6.60) in the USD view: `us_brokers` is not listed and the asset's
     `fx_effect` = `0`.
2. **CNY estimate.** A balance of ¥70,000 → ¥77,000 over one month, USDCNY 7.00 → 6.25 (CNY→USD 1/7 →
   0.16). Currency `70000·(0.16 − 1/7) + 7000·(0.16 − 1/7)/2 = 1200.00 + 60.00 = +1260.00`; price and
   total `null`, `balance_only`.
3. **HKD cross.** HKD 10,000 constant, HKDCNY 0.92 → 0.85, USDCNY 7.20 → 6.80:
   - CNY view: `−700.00`.
   - USD view: `10000·(0.85/6.80 − 0.92/7.20) = −27.78`; `value_end` 1,250.00 = CNY `value_end` 8,500 ÷ 6.80.
   - The HKDCNY leg missing at a grid point that holds a balance → `missing_rate`. Same for the USDCNY leg.
4. **Exact CNY group with QDII.** Platform V0 ¥140,000 at t0 (USDCNY 7.00), one flow +¥13,000 at 6.50,
   V1 ¥160,000 now (6.40). It contains a QDII fund worth ¥14,000 at t0 and ¥15,000 now, with no trades.
   - Account: currency 1,906.25, price 1,093.75.
   - QDII: currency 187.50, price 156.25.
   - `cn_funds`: currency **1,718.75**, price **937.50**, total **2,656.25**. This equals computing the
     group without the QDII fund directly (V 126,000 → 145,000, F 13,000).
   - The QDII close at t0 missing → `not_included_unseparable`.
   - Asset rows + remainder = group, to the cent.
5. **View bridge and price parity** (A10.5 items 3–4) on a two-position synthetic portfolio (one USD
   exact, one CNY exact, dated flows in both). Cases: period `all` and one month-end period. Run every
   configured group in both views through the engine's group function, including E = R groups (currency
   0), not through the response. Then `CE_USD = CE_CNY/u1 + W0·(1/u1 − 1/u0) + Σ G_i·(1/u1 − 1/u_i)`
   within 0.01 per position, and `price_USD × u1 = price_CNY` per group.
6. **Sign.** USDCNY falling → positive USD-view effect on a CNY position and negative CNY-view effect on a
   USD position.
7. **Unknown, never 0:**
   - `cn_funds` with a trade before its first flow → `all` `null` / `start_before_history`; gold passes.
   - A CNY asset with a trade before t0 and no row on or before t0 → `missing_native`.
   - An unassigned CNY row in the USD view → `complete: false`, `"unassigned"` in `missing`,
     `unassigned_exposure`.
   - Summary USD `fx_effect` `null` with the group's reason.
   - Per asset in the USD view: USD asset `0`, workbook USD deposit `0`, CN fund its row, QDII
     `not_included`, unconfigured CNY asset `not_configured`. The CNY view is unchanged for each.
8. **CNY view unchanged.** Every Phase 1 test passes with only the renamed keys changed. The goldens differ
   by the renamed keys and `exposure_rates` only (renames spec C3). The five engine parity tests (A6 list)
   pass with unchanged numbers.
9. **Envelope.**
   - Body `reporting_currency` = envelope `reporting_currency` = `"USD"`, with no `EnvelopeCollision`.
   - With no stored rate, the USD request is served in CNY with `rate_unavailable`, and its body equals
     the CNY body.
   - `reconciliation` is `null` with `reconciliation_cny_only` in USD, and unchanged in CNY.
   - The registry rows for both endpoints are `usd_ready=True`.
10. **`since_last_sync`.** Snapshots without `cny_accounts` entries → CNY groups `null` /
    `no_previous_sync_snapshot`. With them → known. A snapshot built by `build_fx_snapshot` carries the
    CNY groups and QDII natives.
11. **Series in R.** Each month's `by_group` in R. A month with `cn_funds` unknown has a `null` in
    `by_group`, and `currency_effect` = Σ known. The rate fields are equal in both views.
12. **3b roll.**
    - The derived quantity reproduces every later snapshot → accepted, and the QDII term known for `ytd`.
    - A later snapshot off by 1 unit → `missing_native`.
    - A negative derived quantity beyond −0.01 → `missing_native`.
    - No close within 7 days → `missing_native`.
13. **Renames** C1–C4 of `field-renames-cny.md` for rows 8–13. No literal rates (`test_no_literal_rates.py`).
    The endpoints do not write.

#### A10.13 Open questions (owner or lead)

1. **Gold in the USD view (the owner).** Paper gold is priced in CNY, but its CNY price follows the USD gold price
   × USDCNY, like QDII. Proposed: treat it by its pricing currency, CNY, as Phase 1 does (in the CNY view
   it is a measured 0). The USD view then shows a currency gain on gold when CNY rises, offset inside its
   CNY price. The alternative is `not_included` in both views, which changes Phase 1 (gold's `fx_effect`
   0 → `null`). Recommendation: keep it CNY for now and say so on the page.
2. **All time in the USD view (the owner).** The fund platform's `all` is unknown (A10.10), so the USD view shows
   "All time: —, partial" and the summary `fx_effect` is `null`. Recommendation: accept this. A later data
   step (a BACKLOG item, not 5b-3) could backfill QDII NAV history and start `all` at the first stored rate.
3. **Snapshot extension at sync time (lead).** A10.7 adds keys to what `record_sync_metrics` writes.
   Recommendation: allow it in 5b-3a as an additive change with its own test. Without it, `since_last_sync`
   is `null` for the CNY groups in the USD view.
4. **Session 3b (the owner).** 3b makes `ytd` and `1y` known for the fund platform. Without it they stay `null`.
   Recommendation: build 3b right after 3a, in the same release.

#### A10.14 Amendment 2026-11-22 (the owner's ruling): the insurance policy as a constant-value estimate

In the USD view the insurance policy (the one CNY row in no group, which made the USD total
`complete: false` with `unassigned_exposure`) joins as an **estimate held at its insurance reader's
latest value, constant over the period**. The Financial Summary column for it is not used (it differs
from the policy's own value). The CNY view does not change (E = R: the group is never listed there).
- **Config.** A `cny_accounts` group with `holdings_sources` and `value: latest_constant` (no `assets`,
  CNY only; anything else is `invalid_group`). Persona twin in `config/fx_exposure.example.yaml`:
  `insurance: {holdings_sources: [Insurance_Excel], value: latest_constant}`. Coverage (A10.8) matches
  its rows by source, as for an exact group.
- **Value.** `V` = Σ the group's current CNY rows (each asset's latest non-shadow snapshot, as net
  worth uses), even when that snapshot is older than the period end. The body has no field for a
  value date, so the age is not shown. A row with a quantity and no value → `null` /
  `missing_native`, never 0. No row, or a value of 0 → a measured `0` in every period.
- **Effect.** The estimate method (A9 item 3) on the period's grid with `V` at every point, so the
  currency effect = `V·(r1 − r0)`, summed per segment, with r = 1/USDCNY (A10.2). A rate missing at a
  grid point → `missing_rate`. `method: "estimate"`; `price_effect` and `total_change` are `null` with
  the new `price_reason` **`constant_value`**. Not in `price_scope`. Asset rows: one per policy with a
  non-zero or unknown value; they add up to the group.
- **Periods.** `all` → `null` / `start_before_history` (when the policy began to hold value is not in
  the data). `since_last_sync` uses `V` and the two snapshots' rates; no stored value is needed, so
  `build_fx_snapshot` leaves the group out (no sync-time change).
- **Labels** (⚠ needs owner ruling, `docs/i18n-glossary.md`): group "Insurance (CNY)" / "保险（人民币）";
  method "Estimate (latest value held constant)" / "估算（按最新价值保持不变）"; reason `constant_value`.

## Section B: Frontend (WS-4a)

| Place | Change | Data |
|---|---|---|
| Dashboard `pages/dashboard/HeroKpis.tsx` (FX strip `:249-279`) | KPI card "Currency effect" with YTD figure, rate and date; strip reads `/market/fx-rate` instead of `/valuation/macro` `usd_cny` | `/performance/fx-effect?period=ytd`, `/market/fx-rate` |
| Performance (`pages/Performance.tsx`, note `:506-512`) | New `components/performance/CurrencySection.tsx` replaces the note: period chips (D8), total + price + currency, by-account table, monthly bar chart (recharts) with workbook-rate flag, reconciliation line, not-included line | `/performance/fx-effect`, `/series` |
| WealthOS (`pages/WealthOS.tsx`) and Performance asset table | Optional columns "Currency effect", "Total incl. currency" (off by default) | `/wealthos/assets`, `/performance/gains` |
| Monthly Attribution (`pages/MonthlyAttribution.tsx`) | `fx_effect` column and waterfall bar; dq reason `fx_rate_missing` | attribution API |
| `src/context/useCurrency.tsx:17` | Remove `FALLBACK_RATE`; rate `null` → USD toggle disabled with "Rate unavailable" | `/market/fx-rate` |

Types in `ux-command-center/src/services/api/types.ts` (`PerformanceSummaryResponse` `:245-256`).
Every string EN and zh-CN (`portfolio`, `reports`, `performance` namespaces); new terms added to
`docs/i18n-glossary.md` marked "⚠ needs owner ruling":

| EN | zh-CN |
|---|---|
| Currency effect / Price effect / Total incl. currency | 汇率影响 / 价格影响 / 含汇率合计 |
| This month / Year to date / 1 year / All time / Since last sync | 本月 / 今年以来 / 近1年 / 全部 / 自上次同步 |
| Rate unavailable / Value in USD unknown | 汇率暂缺 / 美元金额未知 |
| Estimate (monthly balances) | 估算（按月末余额） |
| Not included: CNY funds holding foreign assets (QDII) | 未计入：持有境外资产的人民币基金（QDII） |
| live / official | 实时 / 官方 |

A `null` effect renders `—` with its reason as a tooltip; `complete: false` shows "Partial: {groups}"
/ "部分：{groups}". Signs: a loss in the loss colour with a minus sign. `docs/USER-GUIDE.md` gains a
"Currency effect" section (what it is, the worked example, estimate vs exact, QDII).

---

## Section C: Tests (acceptance)

1. Worked example (A3) through the engine: price 0, currency −7,000, total −7,000; a CNY-only portfolio
   gives 0 everywhere.
2. Σ asset rows + remainder = group effect; price + currency = total, for every period (plan acceptance 2).
3. Synthetic flows with recorded rates equal to `fx_daily`: currency effect = −`usd_flow_fx_effect`;
   with different recorded rates, `difference` ≈ 0 after `rate_source_difference` (acceptance 3).
4. Estimate: balance 1,000 → 1,200 USD, rate 7.0 → 6.9: effect = 1,000·(−0.1) + 200·(−0.1)/2 = −110.
5. Nulls: missing r_i → group `missing_rate`; second sync snapshot absent → `no_previous_sync_snapshot`;
   summary `period=12m` → `period_not_supported`; total `complete: false` lists the group.
6. 400 cases for `from`/`to`; series bounds; `rate_diff_flag` at 0.6% true, 0.4% false.
7. Attribution: identity holds per row; a month with an unknown end rate keeps the old combined price
   term and `fx_effect` NULL; V214 archive created once and never overwritten.
8. Unrealized before/after documented; parity tests updated; no other existing P&L field changes.
9. No endpoint here writes; temp DBs only; no literal rates (`test_no_literal_rates.py`).
10. Frontend: `./dev.sh smoke` screenshots of Dashboard, Performance, WealthOS, Monthly Attribution in
    EN and zh-CN; vitest for `CurrencySection` null and partial states.
11. Phase 2 (WS-5b session 3, the currency effect in R): A10.12 items 1–13.
