# API Spec: Monthly Attribution (Attribution & Flows Program WS-1)

> Feature: Monthly per-asset Δ market-value decomposition — price vs trades vs transfers vs income ("这个月的变动是行情还是资金流").
> Status: SPEC LOCKED 2026-07-19 — implementation pending (WS-1)
> Plan: internal implementation notes
> Last Updated: 2026-11-23 (Program DCY WS-5d amendment, at the end: attribution per reporting currency,
> `attribution_monthly_in_r`, events native; Proposed). 2026-11-20 (Program DCY WS-3c: `fx_effect`, dated FX, V214/V215,
> `fx_rate_missing`; contract in `docs/api-specs/fx-effect.md` A7). Earlier: 2026-07-20
> owner round-2 review (dq_reason, month_to range, source_transition guard, flows null-vs-zero)

---

## Overview

Per month × per asset, decompose the change in market value:

```
Δmv = price_effect + fx_effect + trade_effect + transfer_effect + income_effect + residual
```

`fx_effect` (currency effect, Program DCY WS-3c, `fx-effect.md` A7) may be `null`: then it is
not separated and `price_effect` holds the combined price-and-currency term, so the identity
holds with `null` read as 0. It is `0` on CNY assets.

Rolled up at read time to sub-class / top-class / total via `taxonomy_classes`
(COALESCE parent pattern — NOT `asset_registry.is_rebalanceable`, Rule 7).
Flow semantics REUSE `cash_flow_tags` classifications so Attribution, North Star
Contributions, and the flows backfill reconcile to the same numbers.

**Owner decisions (2026-07-19 kickoff)**: UI granularity floor = per-asset
drill-down; history starts 2026-01 (reader-era only).

**Validation fixture**: the June 2026 total must reproduce the manual price and net-flow
decomposition from the 2026-07-19 investigation.

## Computation model (normative)

- **Month boundaries**: calendar months. Per-asset `mv_start` = market_value at
  the asset's own `MAX(snapshot_date)` ≤ last day of previous month; `mv_end` =
  the asset's own `MAX(snapshot_date)` within the month. NEVER global
  `MAX(snapshot_date)` (Rule 3). Assets first seen mid-month: `mv_start = 0`.
- **Each month end has its own quantity (2026-12-14, B52;** `attribution_close.ledger_quantities`**).** For a
  month end before today, a market-priced asset holds what its source's trade ledger says for that day, when the
  ledger is proven: a snapshot of the same source, on or after the month end and no later than the end of the next
  month, equals the ledger of its own day (0.01 units, provisional rows left out). `Consolidated`: its brokers'
  ledgers together against a `Consolidated` snapshot. A history-floor (PIS) row: the ledger of the asset's one
  reader source, any later snapshot; the row then counts as that reader's, so no `source_transition`. Not proven →
  the snapshot's quantity rolled forward over later trades (P9). The sync message names each quantity changed this way.
- **Each month end has its own price (2026-12-14, B50;** `attribution_close.price_at_boundary`**).** The rules
  above give the quantity only. For a month end before today, a
  market-priced asset (US, RSU, CN fund, gold) is worth quantity × the newest `market_daily` close at most
  7 days before the month end × the month end's dated `fx_daily` rate. History-floor (PIS) rows are priced the
  same way. The current month's end keeps the live rows, so it equals today's net worth. Never repriced:
  money funds (price 1), balances, insurance, property, workbook estimates. A row keeps its own value, and
  the sync names the asset in a warning, when there is no close (`no_close`) or rate (`no_rate`), the row's
  currency is not the market's (`currency`), or the close is outside 0.5 to 2 times the row's own native
  price (`unit_guard`). Closes are completed and corrected by sync step `P3.c_close_history`.
- **price_effect excludes dividends**: closes are as traded, so a fund's price falls on its ex-dividend day;
  the dividend is income of `CASH_USD` (balance-type assets, below).
- **price_effect** = `qty_start × (p_end − p_start)` plus, for each mid-month
  qty event (buy/sell/vest/reinvested dividend — transfer legs excluded, see transfer_effect),
  `qty_event × (p_end − p_event)` — i.e. revaluation of held + acquired
  quantity to the asset's month-end price. `p_start`/`p_end` are **IMPLIED**
  prices (`mv / qty` from the boundary valuation rows, always CNY — no FX
  needed for this term), NOT `market_price_unit` (native currency, and can
  carry a different qty/price convention across a valuation-tier boundary —
  see source_transition guard below). `p_event` is the transaction's own
  native price converted to CNY via transaction-date FX before comparing to
  `p_end`. `transfer_effect` still values quantity via native
  `market_price_unit × FX` (a lookup, not a delta — unaffected by the
  convention-mismatch problem the implied-price switch fixes).
- **price_effect / fx_effect split (2026-11-20, DCY WS-3c)** — for a foreign-currency
  asset with native prices `p0 = native_start/qty0`, `p1 = native_end/qty1` and the
  boundary rows' own rates `r0`, `r1` (`Σ market_value / Σ market_value_native` of the
  summed rows, so `p·r` is exactly the stored CNY unit value):
  `price_effect = qty0·(p1 − p0)·r1 + Σ sq·(p1 − e)·r1`,
  `fx_effect = qty0·p0·(r1 − r0) + Σ sq·e·(r1 − r_i)`; their sum equals the combined
  CNY term above. `e` is the event's price in the asset's currency, `r_i` the
  `fx_daily` rate on the trade date (`fx.rate`, 5-day lookback). A needed `r0`/`r1`
  unknown (e.g. a row whose `market_value` holds raw USD, rate NULL since V213) or a
  `source_transition` → `fx_effect = null`, `price_effect` keeps the combined term.
  **Workbook exposure assets** (estimate groups of `config/fx_exposure.yaml`, stored
  in CNY): `fx_effect` = the fx_effect engine's monthly estimate for the asset
  (`fx-effect.md` A2); it is taken out of `price_effect` when the held-quantity term
  exists (these rows are qty 1, so the term carries the whole balance change), else out
  of the residual; `null` when the estimate is unknown.
- **trade_effect** = Σ buy `amount_net` − Σ sell `amount_net` (CNY at
  **transaction-date FX**: `|amount_net| × r_i` of the transaction currency; until
  2026-11-20 this was today's rate). A reinvested dividend is not a trade (since B54, 2026-12-16): see
  income_effect. An event whose
  `r_i` is unknown contributes no term: its value stays in `residual` (dq reason
  `fx_rate_missing`). No constant or today's-rate fallback exists any more.
- **transfer_effect** = Σ transfer_in qty × month-end price − Σ transfer_out
  qty × month-end price (ACAT legs carry amount=0; value them at the receiving
  asset's month-end price so the two legs net ≈ 0 at total level). The price is the
  row's native `market_price_unit` (end row, else start row); for a foreign asset the
  rate is `r1`, else the `fx_daily` rate at month end (today for the current month).
- **income_effect** = vest events (qty × vest price × `r_i` of the vest date) and reinvested dividends
  (`dividend_reinvest`: qty × the reinvestment price × `r_i`, its `|amount_net|` when there is no price; B54).
  The fund's price falls by the dividend on the ex-date (price_effect of the units held), and the new units
  are what came back, so price + income is the total return. Cash dividends move value
  to cash assets, not the paying asset — they appear in the cash asset's flows,
  not here.
- **residual** = Δmv − Σ(effects). `dq_flag = |residual| >
  max(1% × max(|mv_start|, |mv_end|), ¥500)` → data-quality flag per
  asset-month (surfaced in UI + summary).
- **source_transition guard** (2026-07-20 owner round-2 review): price terms
  use IMPLIED prices — `mv/qty` from the boundary valuation rows — never
  `market_price_unit` (native currency; mv is always CNY, never mix). If the
  mv_start and mv_end boundary rows come from incompatible valuation tiers
  (a PIS/legacy-only boundary vs a reader boundary — ADR-003 tiers) OR their
  implied unit prices disagree by more than one order of magnitude even
  within the same tier (a qty/price convention mismatch), `price_effect` is
  forced to `0` for that asset-month, the whole delta lands in `residual`,
  and `dq_flag = TRUE` regardless of the residual threshold. Verified root
  cause of the Jan–Feb 2026 PIS→reader transition dq spike (e.g. Feb-2026
  US_STK_AGG: price_effect was −398,403.95 / residual +601,603.46 purely
  from this mismatch — now price_effect=0, residual carries the full delta,
  labeled `source_transition`). Balance kinds use one rule for both tables
  (`attribution_balance.guarded_transition`): broker cash and bonds only on a history-floor row at one end;
  an insurance policy whose value is the same at both ends is not guarded (B54).
- **dq_reason / dq_detail** (read-time, no schema change): for any
  `dq_flag=true` row at `level=asset` (and every row from
  `GET /attribution/asset/{asset_id}`), the engine derives a `dq_reason`
  string plus a machine-readable `dq_detail` by checking, in order:
  1. `source_transition` — see guard above (checked first — the root cause
     even if post-boundary transactions also happen to exist).
  1b. `fx_rate_missing` (2026-11-20) — an event of the month has no dated rate, so
     its terms stayed in the residual. `dq_reason` "汇率缺失 — N 笔交易无当日汇率
     (FX rate missing for N transaction(s))"; `dq_detail.missing_rate_tx_count` = N.
  1c. `money_move_unrecorded` (2026-12-14, B52) — a money fund moved by more than its records and interest
     explain; the rest is in `transfer_effect` and the flag stays.
  1a. `policy_value_updated` (2026-12-14) — an insurance policy's recorded value changed,
     appeared or was replaced; never a market price move.
  2. `snapshot_lag` — transactions exist after mv_end's own snapshot date,
     within the month (the classic "Excel/reader data is a few days stale"
     case, e.g. 纸黄金 buys landing after the last Gold_Excel snapshot).
  3. `first_seen` — no snapshot ≤ month start (`mv_start=0` is a true
     absence, not a zero-value snapshot).
  4. `stale_end_snapshot` — the snapshot that gave mv_end its QUANTITY (the price is the
     month end's own, B50) exists but is >7 days
     before month-end with no explaining transactions (case 2 covers it
     otherwise).
  5. `unexplained` — dq_flag stays set, generic reason (no known root
     cause yet).
  Rollup rows (`sub_class`/`top_class`/`total`) always carry
  `dq_reason: null, dq_detail: null` — a reason is only meaningful for a
  single asset. Non-flagged asset rows also carry `null` for both (present
  keys, not omitted).
- **Balance-type assets** (2026-12-14, B44; `src/services/attribution_balance.py`): an asset stored
  as a balance has no price, so `price_effect = 0` and the move less `fx_effect` is classified from
  evidence. The same rules apply in the R store. What the evidence cannot settle stays in `residual`.

  | Kind | Assets | Rule |
  |---|---|---|
  | bank cash | `CASH_*` of the Financial Summary, `Wealth_CMB` | `fs_cash_delta` tag: `external_contribution`, `internal_transfer` → transfer; `income_reinvested` → income. No tag → residual, flagged when abs(Δmv) ≥ ¥1,000 (the size that can be tagged) |
  | broker cash | `CASH_USD` | the co-authority brokers' ledger of the calendar month, each movement at its own rate: buy, sell → trade; dividend, tax, interest → income; deposits, withdrawals → transfer |
  | bond | `Bond_*` of the Financial Summary | at most 1% of `mv_start` → income (interest); larger → transfer (invested or withdrawn). Interest inside a month with a money movement is not separated |
  | money fund | CN funds of class `Money Market` | trades as usual. When the recorded buys contradict the unit balance and the opposite direction fits it, they are money out (the importer gives a top-up and a use the same type). A leftover of at most 0.5% of the units → income (interest). When neither direction fits, the buys are not used and the rest of the move → transfer, with the flag `money_move_unrecorded` (B52). A history-floor row of a fund with no record by then counts as not held |
  | policy | `INS_*` | residual, reason `policy_value_updated` |

  The 10× implied-price guard does not apply to broker cash and bonds: a tenfold balance is a movement.
- **Positions closed without a zero row** (2026-12-14, B44): every snapshot of the PIS family, `AIA`
  and `Insurance_Excel` lists all positions. A row that is not in its source's newest snapshot on or
  before the boundary is closed there. A history-floor asset takes the newest floor row only; `PIS`
  and `PIS_Historical` are copies of one baseline and are never added.
- **Savings metrics** (derived ONLY from `cash_flow_tags`):
  `external_in`, `external_out`, `net_external` per month;
  `投资比例` = net external flowing into rebalanceable assets ÷ total external inflows.

## Storage

Migration **V80**: table `attribution_monthly`
(`month DATE` first-of-month, `asset_id`, `mv_start`, `mv_end`, `price_effect`,
`trade_effect`, `transfer_effect`, `income_effect`, `residual`,
`dq_flag BOOLEAN`, `computed_at TIMESTAMP`), unique `(month, asset_id)`.
Recompute is idempotent per month (delete month partition + rewrite).
Trigger: post-sync advisory step (non-blocking, after P8 — same slot pattern as
reference export) + on-demand recompute endpoint.

**DCY WS-3c (2026-11-20).** Migration **V214** `attribution_monthly_archive_v1` = a copy of
every row as computed before the split (`CREATE TABLE IF NOT EXISTS … AS SELECT *`; created
once, never overwritten; recorded only when it holds as many rows as `attribution_monthly`;
not in `schema.sql`, which runs before the migrations). Retention: one fixed snapshot, kept
until release 0.5.0, then dropped by a migration with the owner's OK (V230, 12-18). **V215** adds
`fx_effect DECIMAL(20,2)` (nullable; mirrored in `schema.sql`). The post-P8 slot
(`attribution.recompute_after_sync`) recomputes every month from 2026-01 once, after V214 is
recorded, then sets the `sync_state` flag `dcy_attribution_recomputed_v1`; it then keeps its
current-and-previous-month scope. Without V214 it postpones the full recompute with a sync
warning.

**Older months (2026-12-14, B52)**: each sync compares the stored opening and closes of every month with what the data say now
(1 CNY per asset). The earliest month that differs, e.g. after a snapshot proved an older quantity or a trade date was
corrected in a workbook, is where the recompute starts; otherwise it covers the current and previous month.

---

## Section A: API Contract

### Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/attribution/monthly` | One month's decomposition at a roll-up level |
| GET | `/api/attribution/asset/{asset_id}` | Per-asset attribution history |
| GET | `/api/attribution/summary` | Multi-month totals series + savings metrics |
| POST | `/api/attribution/recompute` | Recompute N months (write — MUST `mark_dirty()`) |

### GET /api/attribution/monthly

Query: `month=YYYY-MM` (required), `month_to=YYYY-MM` (optional, inclusive —
aggregates the whole `[month, month_to]` range; same ≥2026-01 floor as
`month`; 400 if invalid, before the floor, or before `month`),
`level=asset|sub_class|top_class|total` (default `sub_class`),
`include_non_rebalanceable=true|false` (default true).

```json
{
  "month": "2026-06",
  "level": "sub_class",
  "rows": [
    {
      "key": "US Equity",
      "top_class": "Equity",
      "mv_start": 0,
      "mv_end": 0,
      "delta": 0,
      "price_effect": 0,
      "fx_effect": 0,
      "trade_effect": 0,
      "transfer_effect": 0,
      "income_effect": 0,
      "residual": 0,
      "dq_flag": false,
      "dq_reason": null,
      "dq_detail": null,
      "asset_count": 12
    }
  ],
  "totals": { "delta": 0, "price_effect": 0, "fx_effect": 0, "trade_effect": 0,
              "transfer_effect": 0, "income_effect": 0, "residual": 0 },
  "dq_flagged_assets": ["CN_FUND_000002"],
  "computed_at": "2026-07-19T14:00:00"
}
```

`level=asset` adds `asset_id`, `asset_name`, `sub_class`, `top_class` per
row (drill-down floor) and a populated `dq_reason`/`dq_detail` when
`dq_flag=true` (see Computation model → dq_reason above), e.g.:

```json
{
  "asset_id": "ALTS_Paper_Gold", "dq_flag": true,
  "dq_reason": "月末快照 2026-06-15 早于 2 笔交易 (共 ¥20,000) — Excel/reader 数据滞后",
  "dq_detail": {
    "kind": "snapshot_lag", "snapshot_end_date": "2026-06-15",
    "post_snapshot_tx_count": 2, "post_snapshot_tx_sum": 20000.0
  }
}
```
`dq_detail.kind` ∈ `source_transition | policy_value_updated | money_move_unrecorded | fx_rate_missing | snapshot_lag | first_seen |
stale_end_snapshot | unexplained`.

**Range mode** (`month_to` present, even if equal to `month`): `month` in
the response becomes `"YYYY-MM..YYYY-MM"`. Rows are aggregated per key
across the range: `mv_start` = the first month's `mv_start`, `mv_end` = the
last month's `mv_end` (NOT summed — see Computation model), all five effects
+ `residual` summed, `dq_flag` = OR across months, `dq_reason`/`dq_detail`
(asset-level only) come from the worst-residual flagged month in the range.
Rollup levels (`sub_class`/`top_class`/`total`) aggregate the same way, via
the per-asset range aggregate (never a flat SQL `SUM` across months, which
would double-count intermediate mv_start/mv_end values). Asset-level rows
keep `sub_class`/`top_class`.

**`fx_effect` in groups (2026-11-20).** A rollup row, a range row and `totals` carry
`fx_effect: null` when any member asset (or month) has `null` — never a partial sum — and
their `price_effect` then also carries the members' known `fx_effect`, so
`delta = price + fx + trade + transfer + income + residual` holds on every row with `null`
read as 0. With every member known, `fx_effect` is the sum and `price_effect` the plain sum.

### GET /api/attribution/asset/{asset_id}

Query: `months=N` (default 6, max 18 — history floor 2026-01).
Returns the same row shape, one element per month, newest first, plus the
underlying qty events for the expanded month (`events`: date, type, qty,
amount_native, currency, price: native magnitudes, renamed from `amount_cny` in WS-5d session 3, AM.7). Each month also carries `dq_reason`/`dq_detail` when
flagged (same derivation as `/monthly`, computed at read time).

### GET /api/attribution/summary

Query: `months=N` (default 12, capped at history start 2026-01).

```json
{
  "months": [
    {
      "month": "2026-06",
      "delta": -134000.0,
      "price_effect": -122000.0,
      "fx_effect": 0,
      "trade_effect": 0,
      "transfer_effect": 0,
      "income_effect": 0,
      "residual": 0,
      "flows": { "external_in": 0, "external_out": -12000.0, "net_external": -12000.0 },
      "savings_rate": null,
      "invest_ratio": null,
      "dq_count": 0
    },
    {
      "month": "2026-05",
      "delta": 4200.0, "price_effect": 4200.0, "fx_effect": null, "trade_effect": 0,
      "transfer_effect": 0, "income_effect": 0, "residual": 0,
      "flows": null,
      "savings_rate": null, "invest_ratio": null, "dq_count": 0
    }
  ],
  "savings_rate_ttm": 0.571429,
  "investment_rate_ttm": 0.357143,
  "income_basis_ttm": 420000.00,
  "expense_basis_ttm": 180000.00,
  "undeployed_cash_ttm": 42000.00,
  "net_external_ttm": 150000.00,
  "rsu_retained_ttm": 48000.00,
  "internal_realloc_ttm": 50000.00,
  "gross_invested_ttm": 200000.00,
  "income_ttm": 600000.00,
  "window_start_month": "2025-08",
  "window_end_month": "2026-07"
}
```

`savings_rate` / `invest_ratio` are `null` when the month has no classified
external flows (no fabricated zeros — Rule 12 adjacent).

**Response-level `*_ttm` fields (V7.6.0, ADR-025):** trailing-12-DATA-month
contribution/savings figures sourced from
`investment_contributions.contributions_summary_v2` (月度收支 `投资理财`
ledger — the contributions/savings authority), NOT from the per-month
`flows`/`invest_ratio` above (cash_flow_tags-derived). **Never sum the two
sources.** The window is anchored to the latest ledger DATA month (the Excel
lags real time), so `window_start_month`/`window_end_month` are returned
explicitly. Per-month `savings_rate` inside `months[]` stays `null` by
design (per-month rates are meaningless under lump-sum investing — ADR-025
§2). `savings_rate_ttm` is `null` when the ledger has no income basis in the
window; the money fields default to `0.0` and the window months to `null`
on an empty `income_expense_monthly`.

**`savings_rate_ttm` changed meaning on 2026-08-01** (ADR-025 Amendment,
owner-approved, plan §WS-D/E/G). It is now a true savings rate —
`(income_basis_ttm − expense_basis_ttm) / income_basis_ttm`, **60.25%** on live
data. What this field used to carry (net new money invested ÷ income, 15.94%
as shipped) is now the separate `investment_rate_ttm`, **41.56%**.

`income_ttm` in this payload keeps its meaning (the Excel-equivalent
`总收入合计`) but is now DERIVED by Huinsight from the ledger's leaf columns rather
than read out of the workbook's own aggregate — no Excel-computed value is a
calculation input anywhere (owner ruling: 所有 excel 里的计算/合计值都不应该被
Huinsight 读取使用). It is not the denominator of either rate.

**Two rates, both echoed here (2026-08-01).** They measure different things and
are ~19pp apart on live data, so a consumer must never render one under the
other's label:

| field | meaning | live |
|---|---|---|
| `savings_rate_ttm` | everything not spent — `(income_basis − expense_basis) / income_basis` | 60.25% |
| `investment_rate_ttm` | the share that reached an investment account — `(net_external + rsu_retained) / income_basis` | 41.56% |
| `undeployed_cash_ttm` | their difference in CNY — saved but not yet deployed | ¥42,000 |

`income_basis_ttm` is the denominator of both: `Σ(role='income')` over the
ledger's leaf columns. It excludes redemptions (asset→cash conversion, already
subtracted from `net_external_ttm` — leaving them in penalised the same money
twice) and both ends of the 报销 / 工作开支 round trip (`role='pass_through'`).
`expense_basis_ttm` excludes `role='invested'` — investing is not spending, even
though the workbook's own `总支出` bundles them.

The empty-data default set carries exactly this key set — the response shape
does not depend on whether the ledger has rows
(`test_get_summary_ttm_shape_is_identical_on_empty_data`).

`GET /north-star/contributions` exposes the same figures plus the per-month
series under `investment.*` (see `docs/api-specs/north-star.md`).

**`flows` is `null`, not a zero-valued object** (2026-07-20 owner round-2
review, Item E), when a month has ZERO classified `cash_flow_tags` rows —
`{external_in: 0, external_out: 0, net_external: 0}` was misleading (reads
as "confirmed no money moved" when it actually means "nothing has been
classified yet"). `flows` is only a numeric object when at least one
`cash_flow_tags` row with `classification='external_contribution'` exists
for that month; `income_effect` is unaffected (always the real computed
value). Frontend should render "—" when `flows` is `null`.

### POST /api/attribution/recompute

Body: `{ "months": 6 }`. Recomputes newest N months. Response: per-month row
counts + dq counts. MUST call `mark_dirty()` (cloud GCS flush — V7.3.0 lesson).

### Errors

All endpoints use the Rule-12 `ApiErrorResponse` helper
(`src/api/routes/_errors.py`). No silent `[]`-with-200: a month before
2026-01 → 400; unknown asset → 404; recompute failure → 500 with detail.
Router MUST be added to `ALL_ROUTERS` in `src/api/main.py` (parity guard —
2026-07-17 incident class).

---

## Section B: Frontend

New Reports page "Monthly Attribution" (Analytics area): month picker,
level toggle (top-class default → sub-class → per-asset drill-down),
waterfall/stacked-bar of the five effects, dq-flag badges, and a summary
strip reusing the classified-flows Contributions numbers. Currency display via
`useCurrency` context (NOT hardcoded ¥ — V7.4.0 lesson; there is no
`useFormatCurrency`).

---

## Amendment 2026-11-23: Monthly Attribution per reporting currency (Program DCY WS-5d)

**Status:** Accepted 2026-11-23 (Fable planner; lead-reviewed). The owner ruled AM.11: USD rows are written at sync time into `attribution_monthly_in_r`; QDII keeps its whole move in price and is `fx_not_included`, as on the Currency card. Lead: early months whose USD rows lack a native show asset rows with totals null (unknown is unknown); events' `amount_native` is the unsigned size, unconverted. The V214 archive drop waits for WS-7 and the owner's explicit OK then.
Program: `docs/archive/2026-11-17-dual-currency-program.md` §2.5 (row "Monthly attribution: computed per
currency; `attribution_monthly` keyed by `reporting_currency`"), §3 row WS-5d. Decision record: ADR-030 §3,
§4 and the amendment of 2026-11-22 (items 2–8). Companions: `fx-effect.md` A7, A9 items 13–16 (the Phase 1
split this generalises), A10.1–A10.2 (exposure and rates in R); `money-conversion-layer.md` A2, A4, §A9 items
2, 4, 6; `reporting-currency.md` A5, A6; `returns-in-usd.md` A5 (dated rates per flow, `preload_rates`);
`field-renames-cny.md` row 27 (amended here, AM.7); `goals-target-currency.md` §G5 (the ledger rule the
summary's `*_ttm` fields use). Line numbers are as of `c2477cbd`; workers grep before editing.

**The CNY view does not change.** `attribution_monthly`, its recompute, the stored CNY numbers and every CNY
body stay as they are, except the event rename of AM.7 and the additive keys of AM.6 (each `0`, `null` or
`true` in the CNY view).

Terms: as in `money-conversion-layer.md`. Also:
- **R**: the served reporting currency. **N**: an asset's currency (`holdings.currency` of its boundary rows).
- **c(t)**: units of R per unit of N on day t. R = CNY: today's Phase 1 rates (the boundary rows' own rate,
  `fx-effect.md` A9 item 13; `fx_daily` for events). R = USD: `1` for N = USD; `1 ÷ USDCNY(t)` for N = CNY
  (a division, as `fx-effect.md` A10.2); `HKDCNY(t) ÷ USDCNY(t)` for N = HKD, both legs on day t.
- **Boundary days**: `t0` = the last day of the previous month; `t1` = `min(month end, today)` (the
  existing `rate_day`, `src/services/attribution.py:323`).

### AM.0 What exists today (audit, 2026-11-23; mirror read-only, structure and counts only)

| Item | Fact |
|---|---|
| Write path | `compute_month_raw` (`src/services/attribution.py:279-393`) → `asset_effects` (`src/services/attribution_fx.py:94-176`) per asset; `compute_month` deletes and rewrites one month (`:396-419`); the post-P8 slot `recompute_after_sync` (`:446-475`, called from `src/sync/orchestrator.py:2007-2009`) recomputes the current and previous month; `POST /attribution/recompute` (`src/api/routes/attribution.py:135`) |
| Store | `attribution_monthly` (`src/database/schema.sql:1153-1173`): `UNIQUE(month, asset_id)`, CNY, `fx_effect` nullable since V215. 11 months (2026-01 → 2026-11), about 61 assets a month. The V214 archive exists; the one-time DCY recompute flag is set |
| Readers | only `src/services/attribution.py` (`get_monthly` `:669`, `get_asset_history` `:975`, `get_summary` `:1036`); no other module reads the table |
| Routes | `/monthly` (`attribution.py:51`), `/asset/{asset_id}` (`:103`), `/summary` (`:123`): `get_db`, no `ReportingContext`, no envelope |
| Rates | `fx_daily` covers 2019-10-25 → today; every boundary day and trade day of the 2026-01 floor has a stored rate |
| Natives | every current row has `market_value_native`. Superseded USD rows **without** a native value exist in 2026-01 (one broker source and the legacy PIS family) and in 2026-02/03 (legacy PIS only). The CNY view never needs them (it values from `market_value`); the USD view does (AM.2) |
| Events (`/asset/{id}`) | `events[].amount_cny` = `e["amount_net"]` (`attribution.py:1026`), the raw `transactions.amount_net`: **native** (USD for the two brokers and RSU, CNY elsewhere) and **signed by each reader's convention** (AGENTS.md Rule 26: broker buys negative, RSU sells negative, fund and gold rows always positive). It is mislabelled in both respects. No frontend code renders `events` (`getAssetAttributionHistory`, `ux-command-center/src/services/api/attribution.ts:39`, has no caller) |
| dq text | `snapshot_lag`'s `dq_reason` prints `¥` before `SUM(ABS(amount_net))` (`attribution.py:569-585`), a native sum: a USD asset's dollars are shown as yuan |

### AM.1 Storage: a sibling table per non-CNY currency (migration V217, additive, reversible)

`attribution_monthly` keeps the CNY rows exactly as they are. The USD rows go to a new table, so the existing
`UNIQUE(month, asset_id)` constraint (which DuckDB cannot alter in place) and every CNY reader stay untouched.

`src/database/migrations/217_attribution_monthly_in_r.sql` (take the next free number at build time), a V217
block in `run_migrations` (`src/database/connector.py`, after V216 `:2085-2094`), mirrored in
`src/database/schema.sql` next to `attribution_monthly` (a `CREATE … IF NOT EXISTS`, safe to mirror, unlike V214):

```sql
CREATE SEQUENCE IF NOT EXISTS seq_attribution_monthly_in_r_id START 1;
CREATE TABLE IF NOT EXISTS attribution_monthly_in_r (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_attribution_monthly_in_r_id'),
    reporting_currency VARCHAR NOT NULL,          -- 'USD' (CNY rows live in attribution_monthly)
    month DATE NOT NULL,
    asset_id VARCHAR(50) NOT NULL,
    mv_start DECIMAL(20,2), mv_end DECIMAL(20,2),
    price_effect DECIMAL(20,2), fx_effect DECIMAL(20,2), trade_effect DECIMAL(20,2),
    transfer_effect DECIMAL(20,2), income_effect DECIMAL(20,2), residual DECIMAL(20,2),
    dq_flag BOOLEAN NOT NULL DEFAULT FALSE,
    fx_basis VARCHAR,          -- NULL = measured; 'not_separated' | 'not_included' (AM.3)
    unknown_reason VARCHAR,    -- NULL | 'missing_rate' | 'missing_native' (AM.2); money columns NULL when set
    usd_cny_start DECIMAL(20,10), usd_cny_end DECIMAL(20,10),   -- USDCNY at t0, t1 (audit; NULL if unknown)
    computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (reporting_currency, month, asset_id)
);
```

- **Keyed by `reporting_currency`** (plan §2.5): the column is there so a later currency adds rows, not a
  table. The loader accepts only `'USD'` today; CNY is never written here (one store per number).
- **A derived cache**, like `attribution_monthly`: recomputed per month, idempotent (delete the month's USD
  partition, rewrite). Reversal = drop the table (nothing reads it except this module) and remove the V217 block.
- **Retention** (AGENTS.md Rule 25): one row per asset-month, about 61 a month today, the same growth as
  `attribution_monthly`; no pruning.
- **No archive** is needed: the table is new.

**The V214 archive** (`attribution_monthly_archive_v1`): `fx-effect.md` A7 keeps it "until release 0.5.0, then
dropped by a migration with the owner's OK". **Dropped by V230** (BACKLOG P9, the owner's OK 12-18), gated on the one-time
recompute flag `dcy_attribution_recomputed_v1`; the pre-deploy cloud snapshot holds the last copy.

### AM.2 The computation in R (USD rows)

`compute_month_raw(db, month, *, currency="CNY", today=None, exposure=None)`: `"CNY"` is today's code path,
unchanged. `"USD"` runs the same per-asset loop with these differences; the identity
`mv_end − mv_start = price + fx + trade + transfer + income + residual` holds per row in R, with `null` read as 0.

| Term | R = CNY (unchanged) | R = USD |
|---|---|---|
| `mv_start`, `mv_end` | Σ `market_value` of the boundary rows | **native first**: N = USD → Σ `market_value_native` (identity); N = CNY → Σ `market_value` × c(t0) or c(t1), i.e. ÷ USDCNY at the boundary day. Never a USD asset's CNY value ÷ u |
| unit prices `p0`, `p1` | native (`native / qty`, A9 item 13) | the same native prices |
| boundary rates `c0`, `c1` | the boundary rows' own rate (`Σ market_value / Σ native`) | c(t0), c(t1) of AM terms (N = USD: 1) |
| `price_effect` | `q0·(p1 − p0)·c1 + Σ sq·(p1 − e)·c1` | same formula with the R rates |
| `fx_effect` | `q0·p0·(c1 − c0) + Σ sq·e·(c1 − c_i)` | same; N = R gives 0 |
| `trade_effect` | `Σ ±|amount_net| · r_i` (event currency → CNY at the trade day) | `Σ ±|amount_net| · c_ev(t_i)`: event currency → R at the trade day (USD event: identity; CNY event: ÷ USDCNY(t_i)). Direction from `LOWER(transaction_type)`, never the stored sign (Rule 26) |
| `income_effect` | vest qty · e · r_i | vest qty · e · c_ev(t_i) |
| `transfer_effect` | qty · native price · r1 (else dated month-end rate) | qty · native price · c1 (else c at the month end) |
| dq threshold | `max(1% · max(|mv_start|, |mv_end|), ¥500)` | `max(1% · …, 500 ÷ USDCNY(t1))`: the CNY constant at the **row's own** end rate, not today's, so a stored flag does not change daily (a stated exception to `money-conversion-layer.md` §A9 item 6, which is for request-time statuses) |
| `source_transition` guard, FS-cash tag absorption (`:363-377`) | as today | identical rules (native and classification based) |

**Rates.** Every dated rate goes through one memoised book per month (`RateBook` gains a target currency:
`RateBook(db, to="USD")`, R per unit of the event's or asset's currency; CNY → CNY stays 1). Before the loop,
the book preloads USDCNY (and HKDCNY when an HKD asset is present) for `[t0 − 5 days, t1]` in one query, as
`ReportingContext.preload_rates` does (`returns-in-usd.md` A5). Pipeline code takes no `ReportingContext`
(`money-conversion-layer.md` A3): the book is the writer's own, and it never uses the configured fallback.

**Workbook exposure assets** (stored as CNY, qty 1, `config/fx_exposure.yaml`). Their currency is their
**exposure** currency E (`fx-effect.md` A10.1), not `holdings.currency`:

| Asset | R = CNY (unchanged) | R = USD |
|---|---|---|
| USD deposits, USD bonds (E = USD = R) | `fx_effect` = the estimate engine's monthly figure, taken out of the held-quantity price term (A9 item 14) | `mv_*` = the native column's month-end value (`native_column` of the payload month; carried forward past the newest workbook month, `fx-effect.md` A9 item 3); `fx_effect` = 0; price = the held term on natives |
| HKD deposit (E = HKD) | as above, HKDCNY | `mv_*` = native HKD × c(t) (HKD → USD); `fx_effect` = the estimate engine in R (`fx-effect.md` A10.1 lists `hkd_deposit` in the USD view), taken out of the price term as in A9 item 14 |
| `cny_balances` assets (E = CNY) | CNY assets: `fx_effect` 0 | `mv_*` = CNY ÷ u at the boundary; `fx_effect` = the estimate engine's monthly figure in R for that asset (`estimate_asset` with the USD exposure listing), taken out of the price term |
| Every other CNY-stored workbook asset not listed in an estimate group | CNY asset | the general CNY rule of the table above (qty-1 balance: `fx_effect = mv0 · (c1 − c0)`, the balance change in price at c1) |

`exposure_estimates` (`attribution_fx.py:181-212`) gains `currency=` and reads the estimate groups listed for
that R (A10.1: `usd_deposits`, `usd_bonds`, `hkd_deposit` for CNY; `hkd_deposit`, `cny_balances` for USD).
The insurance group's constant-value estimate (`fx-effect.md` A10.14) is a group figure of the fx-effect page,
not an attribution input: insurance rows follow the general CNY rule (they have monthly snapshots from 2026-01).

**Unknown.** A row is **unknown** in R, stored with `unknown_reason` and every money column NULL, when:
- a boundary day of a CNY or HKD asset has no rate in 5 days (`missing_rate`); or
- a USD asset's boundary rows hold a value but no native amount (`combine_native` returns `None` for the
  native, `attribution_fx.py:63-90`) (`missing_native`). The CNY figure ÷ u is never used instead.
An unknown **event** rate keeps today's rule: the event's terms stay in the residual and count toward
`fx_rate_missing`. The worker reports, without values, the number of USD-view rows per month that are
unknown on a copy of the mirror (AM.0: 2026-01 to 2026-03 are expected to have some).

### AM.3 QDII funds in the USD view (`fx_basis = 'not_included'`)

A CNY fund listed as not included (`fx-effect.md` A9 item 10, A10.1 item 2) has no exposure currency in
either view: its NAV already holds a foreign-currency move the data cannot separate. In the CNY view it is a
CNY asset with `fx_effect` 0, as today. In the USD view treating it as a CNY position would report a currency
gain or loss on it, offset by an opposite move inside its NAV: the split A10.1 refuses. So in the USD view:

- `fx_effect` NULL with `fx_basis = 'not_included'`; `price_effect` holds the combined term (what the formula
  of AM.2 would split), so the row identity holds.
- **Roll-ups do not turn null because of it** (unlike `not_separated`, `fx-effect.md` A9 item 14): a group,
  range or total sums the known `fx_effect` of its other members and reports `fx_not_included: <n>`, the count
  of not-included member assets. Its `price_effect` already holds their combined term. With any
  `not_separated` member the old rule applies (`fx_effect` null, price carries the known fx).
- Owner ruling needed (AM.11 question 1). Alternative: treat QDII funds as CNY positions in the USD view (a
  currency effect is then reported on them).

### AM.4 When the USD rows are written

- `compute_month(db, month)` writes the CNY month (unchanged), then the USD month
  (`compute_month_in_r(db, month, "USD")`, delete-and-rewrite of that month's USD partition). A USD failure is
  logged and returned as a warning; it never fails the CNY write or the sync. No stored USDCNY row at all →
  the USD month is skipped with a warning.
- **One-time backfill**: `recompute_after_sync` computes every USD month from `HISTORY_FLOOR_MONTH` once,
  guarded by a new `sync_state` flag `dcy_attribution_usd_v1` (the `dcy_attribution_recomputed_v1` pattern,
  `attribution.py:436-475`); afterwards current and previous month, as for CNY.
- `POST /attribution/recompute` recomputes both currencies for the requested months; its response gains
  `usd_rows` and `usd_unknown` counts per month. It still calls `mark_dirty()`.
- Cost: the slot does the work twice. The worker measures the CNY slot and the two-currency slot on a mirror
  copy and reports both times (target: under 2.5× the CNY time).
- This changes what a sync writes (a pipeline-adjacent step, plan §3 escalation): the lead tells the owner before merge.

### AM.5 The read path in R

The three GET routes take `ctx = Depends(reporting_context(usd=True))` and `with_envelope`. R = CNY reads
`attribution_monthly` exactly as today. R = USD reads `attribution_monthly_in_r WHERE reporting_currency = 'USD'`
through the **same** roll-up code (`_get_monthly_single`, `_get_monthly_range`, `get_asset_history`,
`get_summary` take the table and currency from one small helper; no second copy of the SQL). The `level`,
`month_to`, `include_non_rebalanceable` and history-floor rules are unchanged.

| Situation (USD view) | Response |
|---|---|
| The month has USD rows | as the CNY shape, amounts in R |
| The month has CNY rows but no USD rows yet (not computed since deploy) | 200, `rows: []`, `totals: null`, `available: false`, `unavailable_reason: "not_computed"`; the frontend says "not yet computed in USD; it is computed at the next sync" |
| A member row is unknown (AM.2) | that asset row's money fields null with its `unknown_reason`; every group, range row and total containing it has `delta` and all effects null, `unknown_reason` (the first member's) and `unknown_assets: <n>`. Never a partial sum (`fx-effect.md` A9 item 12) |
| No stored rate at all | served CNY with `reason: "rate_unavailable"` (`reporting-currency.md` A6) |

**`/attribution/summary`** in R:
- `months[]`: from the store of the view, same SQL shape, with the AM.3 and unknown rules per month.
- `flows` (classified `cash_flow_tags`, `attribution.py:1077-1093`): the CNY view sums the **stored** tag
  amounts (`cash_flow_tags.amount_cny`, recorded at tagging time). In USD each tag is converted on the same
  basis as attribution, **dated**: a tag whose source is a USD transaction → that transaction's native
  magnitude (identity), with the stored tag's sign; any other tag → stored CNY ÷ USDCNY(`flow_date`); an
  FS-cash delta of a workbook exposure asset (AM.2 table) → its native-column delta. `invest_ratio` from the R
  amounts. A tag whose rate is unknown → that month's `flows` null with `flows_reason: "missing_rate"`.
- `*_ttm` fields: `contributions_summary_v2(db, ctx=ctx)` in R (`goals-target-currency.md` §G5: workbook
  ledger at each month end's rate, `_USD` siblings used directly; RSU retained native). `savings_rate_ttm` and
  `investment_rate_ttm` are recomputed from the R amounts.

**`/attribution/asset/{asset_id}`** in R: the stored months from the view's store; `events` are native in
both views (AM.7). A USD request for an asset with no USD rows but CNY rows → `available: false`,
`unavailable_reason: "not_computed"`; no rows in either store → 404 as today.

### AM.6 Contract changes (types)

Additive keys, in **both** views so the shape does not depend on the currency:

```typescript
interface AttributionRow {            // + on rows, totals, range rows and summary months
  fx_not_included: number;            // count of not-included (QDII) member assets; 0 in the CNY view
  unknown_reason: "missing_rate" | "missing_native" | null;   // null in the CNY view
  unknown_assets: number;             // 0 in the CNY view
}
interface AttributionMonthlyResponse { available: boolean; unavailable_reason: "not_computed" | null; }
interface AttributionSummaryMonth   { flows_reason: "missing_rate" | null; }
```

Money fields of a row become `number | null` in the type (they are never null in the CNY view). The envelope
(`reporting_currency`, `fx_rate`, `fx_as_of`, `currency_meta`) is added to the three bodies.

### AM.7 Attribution events: native, magnitude, with their currency (settles `field-renames-cny.md` row 27)

Settled by reading the code (AM.0): `events[].amount_cny` is neither CNY nor a direction. Like row 31 of
`field-renames-cny.md` (a native mislabel, renamed and **not converted**), and because transactions are always
shown native (ADR-030 §4):

| Old | New | Value |
|---|---|---|
| `amount_cny` | **`amount_native`** (a qualifier, A1 of `field-renames-cny.md`: the bare `amount` would read as R) | `abs(amount_net)`: the magnitude; the direction is `type` (Rule 26 pattern 1) |
| — | **`currency`** (new) | the transaction's own currency (`transactions.currency`) |
| `price` | `price` (kept) | native price, in `currency` |

The same in both views. **This changes values in the CNY view** for broker buys and RSU sells (the sign is
dropped); no frontend code reads them. Lead decision (AM.11 question 2). Consumers: `types.ts`
`AttributionAssetEvent` (about `:3049-3055`), `tests/api/test_attribution_routes.py`, this spec's
`/asset/{asset_id}` paragraph.

**dq text.** `snapshot_lag`'s `dq_detail` gains `post_snapshot_tx_currency` (the single currency of those
transactions, or null when they mix currencies, in which case `post_snapshot_tx_sum` is null too); the
`dq_reason` text uses that currency's symbol instead of a fixed `¥`. Native in both views.

### AM.8 Worked example (synthetic; tests AM.10 item 2)

One month. USDCNY: t0 7.20, a trade day 7.15, t1 7.10.

*A USD stock*: 100 shares, $50 → $55, no events; its CNY boundary rows carry 7.20 and 7.10.

| | CNY view | USD view |
|---|---|---|
| `mv_start` → `mv_end` | 36,000.00 → 39,050.00 | 5,000.00 → 5,500.00 |
| `price_effect` | 100 × 5 × 7.10 = 3,550.00 | 500.00 |
| `fx_effect` | 100 × 50 × (7.10 − 7.20) = −500.00 | 0.00 |
| price parity | — | 500.00 × 7.10 = 3,550.00 (AM.10 item 3) |

*A CNY fund*: 1,000 units, ¥10.00 → ¥10.50; buys 100 units at ¥10.20 (¥1,020) on the trade day.

| | CNY view | USD view |
|---|---|---|
| `mv_start` → `mv_end` | 10,000.00 → 11,550.00 | 10,000 ÷ 7.20 = 1,388.89 → 11,550 ÷ 7.10 = 1,626.76 |
| `price_effect` | 1,000 × 0.50 + 100 × 0.30 = 530.00 | 530 ÷ 7.10 = 74.65 |
| `fx_effect` | 0.00 | 10,000 × (1/7.10 − 1/7.20) + 1,020 × (1/7.10 − 1/7.15) = 19.56 + 1.00 = 20.57 |
| `trade_effect` | 1,020.00 | 1,020 ÷ 7.15 = 142.66 |
| `residual` | 0.00 | −0.01 (the rounded parts; exact before rounding) |

Total in USD: `delta` 737.87 = price 574.65 + fx 20.57 + trade 142.66 + residual −0.01. The USD reader gains
on the CNY fund because the yuan rose against the dollar.

*A QDII fund* in the USD view: ¥7,000 → ¥7,350, no events, USDCNY 7.00 → 7.20 at its boundaries:
`mv` 1,000.00 → 1,020.83, `price_effect` 20.83 (combined), `fx_effect` null, `fx_basis 'not_included'`; the
total's `fx_effect` stays the sum of the others and `fx_not_included` is 1.

### AM.9 What stays CNY-only

| Item | Why |
|---|---|
| `attribution_monthly` and its CNY recompute | the existing store; CNY by definition (ADR-030 amendment item 3) |
| The V214 archive | a fixed CNY snapshot (AM.1) |
| `_derive_dq_reason` kinds and order | derived from snapshots and transactions, not money; the same in both views |
| Brinson attribution (`src/financial_analysis/attribution.py`, `/performance/attribution`) | not Monthly Attribution; already price-based (`fx-effect.md` A6). In R it is a WS-5e item if any |

### AM.10 Acceptance tests (synthetic; temp DBs; rates pinned with `tests/services/money/_fx_helpers.py` `seed_rate_path`)

1. **CNY unchanged.** Before any edit, CNY goldens of `/attribution/monthly` (two levels, one range),
   `/attribution/asset/{id}` and `/attribution/summary` on a new synthetic fixture (`tests/api/_attribution_fixture.py`:
   a USD stock, a CNY fund, a QDII fund, a USD deposit exposure asset, an FS-cash asset with a tag, three
   months), captured with the lead's OK. After the session the CNY bodies equal them except the AM.6 additive
   keys and the AM.7 event fields. `tests/services/test_attribution*.py`, `test_attribution_fx.py`,
   `test_attribution_fs_cash.py`, `tests/financial_analysis/test_attribution*.py` keep their numbers.
2. AM.8 in both views, every field to the cent, the row identity exact.
3. Price parity: USD asset `price_USD × c1_CNY = price_CNY`; CNY asset `price_USD × u1 = price_CNY` (to the
   cent before rounding, within 0.01 after).
4. Chaining: month m's USD `mv_end` = month m+1's `mv_start` for an asset whose rows did not change.
5. Exposure assets: a USD deposit in USD has `fx_effect` 0 and `mv` = its native column (not CNY ÷ u); an HKD
   deposit carries the A10 estimate in R; a `cny_balances` asset carries its estimate in R.
6. QDII: AM.3 roll-up rule; a `not_separated` member still nulls the group.
7. Unknown: a CNY asset with no rate in 5 days of t0 → row `missing_rate`, the total null with
   `unknown_assets 1`; a USD asset whose boundary row has no native → `missing_native`; never CNY ÷ u.
8. Store: USD rows are written by `compute_month` and by the one-time backfill (flag set once); a raising USD
   path leaves the CNY rows written and returns a warning; no stored rate → skipped with a warning.
9. API: `available: false` / `not_computed` for a month with CNY rows only; envelope present; served CNY with
   `rate_unavailable` when no stored rate exists.
10. Summary: `flows` in USD with a USD-transaction tag (native identity) and a CNY tag (÷ dated rate);
    `*_ttm` as `goals-target-currency.md` G9 item 6.
11. Events: `amount_native` is the magnitude for a broker buy stored negative; `currency` present; no
    `amount_cny` key; the `snapshot_lag` text uses `$` for a USD asset.
12. Integrity: `--check-integrity` 18/18 before and after; the gate's attribution-adjacent check
    (`data_integrity_gate.py:339`, `_latest_snapshot_by_asset`) unchanged.

### AM.11 Open questions (owner or lead)

1. **QDII in the USD view** (AM.3): whole move in `price_effect`, marked not included, the totals' currency
   effect excluding them (as the Currency page does)? *Recommendation: yes; it is the A10.1 rule.*
2. **Event amounts** (AM.7, lead): rename to `amount_native` with `currency` and report the magnitude (a
   value change in the CNY view; nothing renders it)? *Recommendation: yes.*
3. **Unknown early months in USD** (AM.2): show the asset rows and null the totals of months where a USD
   asset has no native value (expected 2026-01 to 2026-03 on the mirror), rather than guess or hide the
   months? *Recommendation: yes; the worker reports the count first.*
4. **V214 archive** (AM.1): drop it in the 0.5.0 release migration after a cloud backup? *Recommendation: yes,
   in WS-7, with the owner's explicit OK at that time.*
5. **Sync-time write** (AM.4, lead → the owner): the attribution slot also writes the USD rows (about twice the
   slot's time). *Recommendation: accept; the alternative, computing at request time, would recompute up to
   12 months per summary request.*
