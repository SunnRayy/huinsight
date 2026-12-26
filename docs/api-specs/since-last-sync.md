# API Spec: What changed since the last sync

> Feature: after a sync, say why net worth, P&L and the forecast date moved: market, currency, money
> moved in or out, balances, insurance value, new or removed assets, reclassification; and, for the
> forecast, which input.
> Status: **Approved 2026-12-19** (the owner ruled D1–D5 and four guardrails; BACKLOG P1). Building.
> Last Updated: 2026-12-19

The question after a sync is why the headline figures moved. Without this card the answer needs a
database query by hand. Each sync already records the headline totals and each asset's
native value with the rates (`sync_metrics_log.metrics`: `all_assets`, `rebalanceable`, `fx_snapshot`,
written since 2026-11-20). A3.1 adds per asset its class and scope flag, the insurance value, and the
forecast inputs.

**One source per number.**
- Every per-asset currency and price effect comes from the fx-effect asset engine
  (`src/services/fx_effect/assets.py` `asset_calc`, ADR-030, `fx-effect.md`) between the two snapshot
  points. No second formula.
- With `include_non_rebalanceable=true`, the response's currency line equals the currency effect of
  `GET /performance/fx-effect?period=since_last_sync` for the same pair of syncs, once both snapshots
  carry the insurance group (A3.1; until then the USD view differs by the insurance's currency
  effect, which fx-effect holds constant). That parity is tested in both views. `/fx-effect` has no rebalanceable scope: there its figure covers every
  exposure group, so the default scope differs from it by design (D4).
- The recorded net worth stays the Dashboard figure. The bridge's two ends are the snapshot sums, and a
  `valuation_basis` line ties them to the recorded figure (D3).
- The forecast years come from `forecast_levers._years_to_target`, the function behind
  `GET /forecast/levers`.

## Decisions (the owner, 2026-12-19)

| # | Decision | Ruling |
|---|---|---|
| D1 | Placement (revised 2026-12-19 after the owner's localhost review) | Sync History only: a full-width check under the Pipeline and Source Freshness panels, above the run list, always showing the latest pair. Not on the Dashboard (a sync check, not a home-page figure). "By asset" starts collapsed. |
| D2 | Start point | The latest earlier snapshot sync on an earlier **run day** (`fx_snapshot.as_of`); else the previous run. Only `trigger IN ('sync','agent')`. |
| D3 | Ends and residual | Snapshot sums at each sync's own rates. A `valuation_basis` line shows recorded − sum. Insurance steps are `constant_value`. `not_attributed` above max(¥1, 0.1%) is a `bridge_gap`. |
| D4 | Scope and currency | Default rebalanceable. Native-first USD view. Cash and money-market non-trade change goes to `balances`. QDII currency effect is 0 with a note row. Parity with `/fx-effect` only at all assets. |
| D5 | Forecast | Steps NW → contribution → return → target. `contribution_status` has three states. Inputs in G with `evaluation_currency`. A change of G gives `forecast: null`. |

Guardrails:
1. Dates and flow bounds come from `fx_snapshot.as_of`, never `metrics.snapshot_date`. `last_snapshots()`
   gets the same trigger filter.
2. A3.1 writes the constant-value (insurance) group into the snapshot without changing
   `fx_effect/constant_value.py`.
3. The scope flag reuses the headline-metrics rule.
4. `return_basis` includes `unavailable`. `forecast_base` holds only G. The endpoint is registered in
   `tests/api/money_endpoints.py` with its own golden.

---

## Section A: API Contract

### A1. Endpoint

`GET /performance/since-last-sync?include_non_rebalanceable=false`

- `include_non_rebalanceable` (bool, default `false`): the app's portfolio scope switch (the Dashboard KPI's).
  `false` = `rebalanceable`, `true` = `all_assets`.
- `currency` (optional): the standard reporting-currency choice. The response carries the standard
  envelope (`reporting_currency`, `fx_rate`, `fx_as_of`, `currency_meta`; `use-money.md`).
- Errors follow AGENTS.md Rule 12 (`ApiErrorResponse`). A failure is never `200` with empty data.
- Not enough history is not an error. It returns `200` with the parts `null` and a reason (A4).
- Read-only: one connection, nothing written.

**The two syncs (D2, guardrail 1).** The candidates are the `sync_metrics_log` rows with `trigger IN
('sync', 'agent')` whose `metrics.fx_snapshot.as_of` is set, newest `id` first.
- **end**: the newest candidate.
- **start**: the newest earlier candidate whose `as_of` is before the end's (`start_rule:
  "previous_day"`). When there is none, the candidate just before the end (`"previous_run"`).
- `as_of` is the run day the snapshot was taken. It sets both points and the flow window
  `(start.as_of, end.as_of]` (`flow_bounds`). `metrics.snapshot_date`, the newest holdings date, is
  shown and never compared.
- `Inputs.last_snapshots()` (fx-effect `since_last_sync`) applies the same trigger filter but keeps
  the immediately previous run. After a same-day re-run the two endpoints can name different start
  syncs. The response says which rule it used.

### A2. Response

```typescript
interface SinceLastSync {
  start: SyncPoint | null;            // null: fewer than two syncs carry a snapshot
  end: SyncPoint | null;
  start_rule: "previous_day" | "previous_run" | null;
  scope: "rebalanceable" | "all_assets";
  net_worth: NetWorthChange | null;
  net_worth_reason: SinceLastSyncReason | null;
  pnl: PnlChange | null;
  pnl_reason: SinceLastSyncReason | null;
  forecast: ForecastChange | null;
  forecast_reason: SinceLastSyncReason | null;
  problems: string[];                 // e.g. "bridge_gap"; [] when none
  computed_at: string;                // ISO, UTC
  // + envelope: reporting_currency, fx_rate, fx_as_of, currency_meta
}

interface SyncPoint {
  sync_id: number;                    // sync_metrics_log.id
  recorded_at: string;                // ISO, UTC
  as_of: string;                      // YYYY-MM-DD, fx_snapshot.as_of (the run day)
  snapshot_date: string | null;       // metrics.snapshot_date, shown only
  started_by: "owner" | "agent" | "unknown";
  sync_audit_id: string | null;       // metrics.sync_audit_id: the Sync History run that wrote it
  usd_cny: number | null;             // that sync's rate (fx_snapshot.rates.USDCNY.rate)
}

interface NetWorthChange {
  before: number;                     // Σ in-scope snapshot assets at the start sync, in R
  after: number;                      // the same at the end sync
  change: number;                     // after − before
  change_pct: number | null;          // change / before × 100; null when before = 0
  causes: Cause[];                    // fixed order, A3.2; Σ amount + not_attributed = change
  not_attributed: number;             // change − Σ causes: the engine's own check (A3.2 Ends)
  recorded_before: number | null;     // metrics[scope].net_worth (CNY) at that sync's USDCNY, in R
  recorded_after: number | null;
  valuation_basis_before: number | null;   // recorded_before − before
  valuation_basis_after: number | null;    // recorded_after − after
  external_money_in: number | null;   // context, not a cause (A3.2)
  assets: AssetChange[];              // every in-scope asset with a non-zero part, by |change| desc
  new_assets: string[];               // asset_ids in scope at end, absent at start
  removed_assets: string[];           // asset_ids in scope at start, absent at end
  unknown_assets: string[];           // an end's native unknown: left out of both ends (A3.2)
  reclassified: Reclassified[] | null;    // null until both syncs record classes
  reclassified_reason: "classes_not_recorded" | null;
  not_included_note: NotIncludedNote | null;   // QDII funds in scope (D4)
}

interface Cause {
  key: "market" | "currency" | "trades" | "balances" | "constant_value";
  amount: number;                     // R, 2 dp
  asset_count: number;                // assets with a non-zero part in this cause
  reason: "not_recorded" | null;      // constant_value: a snapshot predates A3.1 and the group is in scope
}

interface AssetChange {
  asset_id: string;
  name: string;                       // holdings display name (QDII and insurance too)
  name_cn: string | null;             // a remainder row's Chinese label; null for an asset
  top_class: string | null;           // at the end sync (start sync for a removed asset)
  status: "continuing" | "new" | "removed" | "traded";   // traded: in neither snapshot
  method: "exact" | "estimate" | "constant" | "not_included";
  value_before: number;               // R
  value_after: number;
  change: number;
  market: number | null;              // exact and not_included only
  currency: number;                   // 0 for not_included (D4) and for E = R
  trades: number | null;              // exact and not_included only
  balances: number | null;            // estimate groups and cash-like assets
  constant_value: number | null;      // constant-value groups only
}

interface Reclassified {
  asset_id: string;
  name: string;
  from_class: string;
  to_class: string;
  value: number;                      // its value at the end sync, R
  moves_scope: boolean;               // its rebalanceable flag differs between the syncs
}

interface NotIncludedNote {
  count: number;                      // in-scope QDII funds at either end
  value_after: number;                // their value at the end sync, R
}

interface PnlChange {                 // CNY view only (A3.4)
  lifetime: { before: number; after: number; change: number };
  unrealized: { before: number; after: number; change: number };
  realized: { before: number; after: number; change: number };
}

interface ForecastChange {
  evaluation_currency: "CNY" | "USD";     // G of both syncs (same, else forecast is null)
  years_before: number | null;            // null: unreachable or an input unavailable
  years_after: number | null;
  change: number | null;                  // years_after − years_before
  crossing_year_before: number | null;    // calendar year of as_of + crossing_years.p50 years
  crossing_year_after: number | null;
  steps: ForecastStep[];                  // fixed order (A3.3)
  inputs_before: ForecastInputs;
  inputs_after: ForecastInputs;
}

interface ForecastStep {
  key: "net_worth" | "contribution" | "return" | "target";
  change: number | null;              // years; negative = sooner
  reason: "unreachable" | null;       // this or an earlier step has no years
}

interface ForecastInputs {           // as recorded at that sync, in G (never converted to R)
  current_nw: number | null;
  monthly_contribution: number;       // the scenario's amount: 0 unless status is "available"
  contribution_status: "available" | "assumed" | "unavailable";
  expected_return: number | null;
  volatility: number | null;
  return_basis: "measured" | "assumption" | "unavailable";
  target: number | null;
}

type SinceLastSyncReason =
  | "no_previous_sync_snapshot"       // fewer than two candidate syncs
  | "forecast_not_recorded"           // a sync before A3.1 shipped
  | "evaluation_currency_changed"     // G differs between the two syncs (D5)
  | "stored_cny_only";                // pnl in a USD view (A3.4)
```

Example (synthetic demo persona, not owner data):

```json
{
  "start": {"sync_id": 41, "recorded_at": "2026-12-05T08:00:00+00:00", "as_of": "2026-12-05",
            "snapshot_date": "2026-12-04", "started_by": "owner", "usd_cny": 7.12, "sync_audit_id": "a1f0…"},
  "end":   {"sync_id": 44, "recorded_at": "2026-12-12T08:00:00+00:00", "as_of": "2026-12-12",
            "snapshot_date": "2026-12-11", "started_by": "agent", "usd_cny": 7.08, "sync_audit_id": "b7c2…"},
  "start_rule": "previous_day",
  "scope": "rebalanceable",
  "net_worth": {
    "before": 2000000.00, "after": 2050000.00, "change": 50000.00, "change_pct": 2.50,
    "causes": [
      {"key": "market", "amount": 40000.00, "asset_count": 9, "reason": null},
      {"key": "currency", "amount": -5000.00, "asset_count": 14, "reason": null},
      {"key": "trades", "amount": 16000.00, "asset_count": 3, "reason": null},
      {"key": "balances", "amount": -1000.00, "asset_count": 11, "reason": null},
      {"key": "constant_value", "amount": 0.00, "asset_count": 0, "reason": null}
    ],
    "not_attributed": 0.00,
    "recorded_before": 2002000.00, "recorded_after": 2053000.00,
    "valuation_basis_before": 2000.00, "valuation_basis_after": 3000.00,
    "external_money_in": 16000.00,
    "assets": [
      {"asset_id": "US_STK_VTI", "name": "Vanguard Total Stock Market ETF", "top_class": "Equity",
       "status": "continuing", "method": "exact",
       "value_before": 600000.00, "value_after": 630000.00, "change": 30000.00,
       "market": 34000.00, "currency": -4000.00, "trades": 0.00, "balances": null,
       "constant_value": null}
    ],
    "new_assets": ["US_STK_SGOV"], "removed_assets": [], "unknown_assets": [],
    "reclassified": [], "reclassified_reason": null,
    "not_included_note": {"count": 1, "value_after": 50000.00}
  },
  "net_worth_reason": null,
  "pnl": {"lifetime": {"before": 300000.00, "after": 340000.00, "change": 40000.00},
          "unrealized": {"before": 250000.00, "after": 290000.00, "change": 40000.00},
          "realized": {"before": 50000.00, "after": 50000.00, "change": 0.00}},
  "pnl_reason": null,
  "forecast": {
    "evaluation_currency": "CNY", "years_before": 10.0, "years_after": 12.0, "change": 2.0,
    "crossing_year_before": 2036, "crossing_year_after": 2038,
    "steps": [{"key": "net_worth", "change": -0.5, "reason": null},
              {"key": "contribution", "change": 3.0, "reason": null},
              {"key": "return", "change": -0.5, "reason": null},
              {"key": "target", "change": 0.0, "reason": null}],
    "inputs_before": {"current_nw": 2000000.00, "monthly_contribution": 10000.00,
                      "contribution_status": "available", "expected_return": 0.07,
                      "volatility": 0.12, "return_basis": "measured", "target": 10000000.00},
    "inputs_after": {"current_nw": 2050000.00, "monthly_contribution": 0.00,
                     "contribution_status": "assumed", "expected_return": 0.075,
                     "volatility": 0.12, "return_basis": "measured", "target": 10000000.00}
  },
  "forecast_reason": null,
  "problems": [],
  "computed_at": "2026-12-12T09:00:00+00:00",
  "reporting_currency": "CNY", "fx_rate": 7.08, "fx_as_of": "2026-12-12"
}
```

### A3. Computation

**A3.1 Recorded at each sync.** `record_sync_metrics` adds keys to `metrics`. No migration. A failure
records nothing and never fails the sync.

- `fx_snapshot.assets[aid].top_class`: the asset's top class.
- `fx_snapshot.assets[aid].rebalanceable`: does the asset count in `metrics.rebalanceable`?
  - Use the headline-metrics rule exactly (guardrail 3): `fetch_non_rebalanceable_asset_ids(db)` plus
    the name filter (`pnl.aggregate.is_excluded_value(asset, ids, apply_name_filter=True)`), applied
    to the same `compute_portfolio_pnl` assets the sync's headline figures came from.
  - An asset absent from that portfolio uses the same rule on its taxonomy class (`Inputs.classes`).
  - Never the bare `taxonomy_classes.is_rebalanceable`.
- The constant-value groups (guardrail 2: insurance, `value: latest_constant`) enter the snapshot like
  an estimate group:
  - `groups[key].native` = Σ `constant_value.latest_values`;
  - `assets[aid]` = `{native, group}` per asset.
  - The fx-effect engine never reads them (`group_calc` handles a constant group before any snapshot
    lookup), so `/fx-effect` is unchanged.
- `forecast_base`: the base scenario of `GET /forecast/levers` at that sync, in the goal currency G
  only (guardrail 4):
  - it uses `goals_in_r.goal_inputs` with the CNY context as the carrier and never a request's R;
  - keys: `current_nw`, `current_nw_reason`, `monthly_contribution`, `run_rate_status`,
    `expected_return`, `volatility`, `return_basis`, `target`, `years_to_target`, `crossing_years`,
    `evaluation_currency`.

**A3.2 Net worth.** The asset engine runs between `snapshot_point(start)` and `snapshot_point(end)` over
every exposure group, CNY groups included, in the served R (`Inputs(r=R)`). Native values V0/V1 come
from the snapshots; r0/r1 are the snapshot's own rates (`rate_in_r`); F_i are the dated trades at r_i.
For an asset, `value_before = V0·r0`, `value_after = V1·r1`, `change = value_after − value_before`.

| Asset kind | market | currency | trades | balances | constant_value |
|---|---|---|---|---|---|
| exact group (`asset_calc`) | price effect | currency effect | Σ F_i·r_i of its trades | — | — |
| exact group, cash-like | — | currency effect | Σ F_i·r_i of its trades | price effect | — |
| exact group, remainder row | — | currency effect | group flows − Σ assets' trades | price effect | — |
| estimate group (`estimate_asset`) | — | currency effect | — | change − currency | — |
| constant-value group | — | `constant_calc` on the end snapshot's value | — | — | change − currency |
| not included (QDII, `group: not_included`) | price + currency effect | 0 | Σ F_i·r_i of its trades | — | — |

- Each asset's parts add up to its `change` up to rounding. That is the identity of ADR-030 §3:
  `V1·r1 − V0·r0 = currency + price + ΣF·r_i`. The exact and QDII parts are each computed, never the
  leftover, so an asset with no trade in the window shows trades 0 and what does not add up stays in
  `not_attributed`. Estimate and insurance rows have one part that is the difference by nature (a
  balance cannot split a price from a flow).
- **Cash-like assets** (D4) are `CASH_*` ids, or a registry class in the attribution cash classes
  (`Cash`, `Cash Checking`, `Cash Deposit`, `Bank Wealth`) or a money-market fund
  (`MONEY_FUND_CLASSES`: `Money Market`, `货币市场`; units accrue at a NAV of 1). They have no price
  move of their own, so their non-trade change is a balance move.
- **QDII funds** (D4) are never split for currency (fx-effect A10.1). Their dollar exposure stays inside
  `market` in both views, and `not_included_note` gives their count and value.
- **Which assets.** The exact groups' universe is `_universe`: the snapshot assets of the group plus
  those traded in the window, without the group's cash asset. The group's remainder row (group − Σ
  assets: the account's cash, `CASH_USD` for the US brokers, and anything unassigned) is kept as a
  cash-like line, so an exact group adds up to its group total, as on `/fx-effect`. It follows its
  cash asset's scope flag, else it is in scope when any asset of its group is. Estimate and constant
  groups use their configured assets; the QDII funds are the snapshot's `not_included` assets, and a
  fund either snapshot holds as `not_included` is never also a row of its exact group (one line per
  fund after a reclassification). Rows with no value at either end and no move are left out of
  `assets` (an empty remainder too).
- **Window edge.** Trades are those in `(start.as_of, end.as_of]` (the fx-effect bounds). A trade dated
  on `start.as_of` that the start snapshot did not yet hold shows as market, not trades; a same-day
  re-run (`previous_run`) has an empty window, so its moves are all market and balances.
- **Scope.** An asset is in scope when its `rebalanceable` flag is true at the end sync; for a removed
  asset, at the start sync. A snapshot without flags (before A3.1) uses the live rule of A3.1.
  `all_assets` keeps every asset.
- **Ends.** `before` and `after` are the in-scope sums of `value_before` and `value_after`. The causes
  are the in-scope sums of the parts. `not_attributed = change − Σ causes`: rounding when the engine
  is consistent, so it checks the parts. When `|not_attributed| > max(1, 0.1% of |before|)` in R,
  `problems` gets `bridge_gap`. The size of `valuation_basis` is the check against the recorded figure.
- **Unknown natives.** An asset whose native or rate is unknown at either end (`calc.known` false) is
  listed in `unknown_assets` and left out of both ends and every cause. Never 0. Its value shows up in
  `valuation_basis`.
- **Insurance before A3.1.** When a constant-value group is missing from either snapshot's `groups`,
  its assets are left out of both ends. The `constant_value` cause says `reason: "not_recorded"` when
  the group would count (`all_assets`, or a policy flagged rebalanceable), so the default (rebalanceable) view
  says nothing about an out-of-scope group.
- **valuation_basis.** `recorded_*` is `metrics[scope].net_worth` (stored CNY) at that sync's
  `USDCNY` (identity in the CNY view). USD reader rows were stored at that same run rate, so for them
  the conversion is exact. `valuation_basis_* = recorded_* − before|after` is mostly:
  - the estimate groups' workbook rate against the sync's rate;
  - assets outside every exposure group;
  - the unknown assets above.
- **external_money_in.** Σ `investment_external_flows.original_amount` dated in the window, each at its
  date's rate into R (`dated_rate_in_r`). Context only, not a cause: money moved between accounts is
  not new money. `null` when the table is missing.

**A3.3 Forecast.**
- Each sync's `forecast_base` gives
  `years = _years_to_target(current_nw, monthly_contribution, expected_return, volatility, target)`.
- When the two syncs' `evaluation_currency` differ, the forecast is `null` with reason
  `evaluation_currency_changed`. Years in two currencies are not compared.
- The steps swap one input from before to after, each from the previous step's result, in this fixed
  order: `net_worth`, `contribution`, `return` (return and volatility together), `target`. They sum
  to the total change. The card states the order; another order gives other steps with the same total.
- A step whose years are `null` (unreachable, or an input unavailable) has `change: null` with reason
  `unreachable`, and so do the steps after it.
- `contribution_status` comes from `run_rate_status`:
  - `available` → `available`;
  - `missing_rate` → `unavailable` (no rate for G: nothing is known);
  - any other value → `assumed` (the scenario's 0, B20).

**A3.4 P&L.** `before` and `after` of `lifetime_pl`, `unrealized_pl` and `realized_pl` come from the two
syncs' `metrics[scope]`, in the CNY view. The syncs record them in CNY only, and a USD-terms P&L is
price-based (ADR-030 §3), not CNY ÷ rate. So the USD view returns `pnl: null` with reason
`stored_cny_only`. There is no split by cause: the net-worth causes explain the move, and P&L also
moves with cost basis on sales.

### A4. Availability

| Part | Needs | Until then |
|---|---|---|
| `net_worth` | two candidate syncs (since 2026-11-20) | `no_previous_sync_snapshot` |
| `reclassified` | both syncs with A3.1 classes | `null`, `reclassified_reason: "classes_not_recorded"` |
| `constant_value` | both syncs with the insurance group (A3.1) | amount 0, `reason: "not_recorded"` |
| `forecast` | both syncs with `forecast_base` | `forecast_not_recorded` |
| `pnl` | two candidate syncs, CNY view | `no_previous_sync_snapshot` / `stored_cny_only` |

---

## Section B: Data Binding Map

| UI element | Field | Format |
|---|---|---|
| Header range (right) | `start.as_of`, `end.as_of` | "Dec 5 → Dec 12" / "12月5日 → 12月12日"; same-day pair: times added |
| Status pill | `problems` has `bridge_gap` | warning "Gap" / 有差额; else success "Reconciled" / 已对齐 |
| Scope pill | `scope` | "Rebalanceable" / 可再平衡, "All assets" / 全部资产 |
| Header subline | `start_rule == "previous_run"` | "compared with the run before (no earlier day)"; else the card's one-line purpose |
| "Agent" pill | `end.started_by == "agent"` | the Sync History chip (A8) |
| Net worth Δ KPI | `net_worth.change`, `change_pct`, `after` | money in R, signed; sub "+2.50% · now ¥X"; info tip = the valuation line |
| Cause rows | `causes[].amount` | money in R, signed, tabular; bar ≤ 180px ∝ abs(amount) in the status colours; hidden when 0 and count 0 |
| Insurance not recorded | `constant_value.reason` | "insurance value not recorded at the earlier sync" |
| Valuation line | `valuation_basis_after`, `recorded_after` | "Dashboard net worth ¥X (workbook rates and accounts outside the split: ¥Y)" |
| Gap notice | `not_attributed` when `problems` has `bridge_gap` | warning `Notice`, money in R |
| New money note | `external_money_in` | "of which ¥16,000 new money" |
| QDII note | `not_included_note` | info tip on the Market row: "N QDII funds: currency not split, inside market" |
| New / removed / reclassified pills | `new_assets`, `removed_assets`, `reclassified` | names (first 6, then +N); none = "none" in words |
| Unknown notice | `unknown_assets` | warning `Notice`: "N assets without a value at a sync are not split" |
| By asset (collapsed) | `assets[]` (top 10 by abs(change), then all) | `Disclosure` + `OpsTable`: name, status pill, change and its parts |
| P&L Δ KPI | `pnl.lifetime.change` | money in R, signed; USD view: muted "CNY only" with the reason sentence |
| Forecast Δ KPI | `change`, `years_before` → `years_after` | "+2.0 yrs", sub "10.0 → 12.0 years" and the steps; not recorded: muted "Not recorded yet" + reason |
| Forecast steps | `steps[].change` | 1 dp years, signed; minus = sooner (up colour) |
| Contribution state | `inputs_*.contribution_status` | in the forecast info tip: "(assumed)" / "(unavailable)" as on the Forecast page (B20) |
| Goal currency | `forecast.evaluation_currency` when ≠ R | in the forecast info tip: "evaluated in USD" |
| Unknown part | `*_reason` | one sentence; never 0 or a dash standing for a figure |

---

## Section C: Demo Data Markers

- Placeholders to be replaced by bindings: every amount, percent, year and date in the mockup.
- Static: cause labels and their order, the step-order sentence, the section titles.
- With fewer than two syncs, the public demo shows the `no_previous_sync_snapshot` sentence.

---

## Section D: Component Reference

`SinceLastSyncCard` is a full-width check on Sync History (`/import`), between the Pipeline and Source
Freshness panels and the run list (D1). It always shows the latest pair of syncs, so the run list's
default Meaningful filter (which hides quiet runs) never hides it. It reloads after Refresh Runs and
after Sync Now (`refreshKey`), and a newer request always wins over an older one. It is not on the
Dashboard.

```
┌ ⇄ Since Last Sync                       Dec 5 → Dec 12 [RECONCILED] [REBALANCEABLE] [AGENT] ┐
│   Net worth, P&L and forecast between the last two syncs                                      │
├───────────────────────────────────────────────────────────────────────────────────────────────┤
│ ┌ NET WORTH Δ ⓘ ──────┐ ┌ P&L Δ ─────────────────┐ ┌ FORECAST Δ ⓘ ────────────────────────┐ │
│ │ +¥50,000            │ │ +¥40,000               │ │ +2.0 yrs                              │ │
│ │ +2.50% · now ¥2.05M │ │ Lifetime P&L           │ │ 10.0 → 12.0 years                     │ │
│ └─────────────────────┘ └────────────────────────┘ │ Net worth −0.5 · Contribution +3.0 …  │ │
│                                                     └───────────────────────────────────────┘ │
│ CAUSES                                                                                        │
│   Market ⓘ           ▬▬▬▬▬▬▬▬▬▬▬▬     +¥40,000                                               │
│   Trades and money   ▬▬▬▬▬             +¥16,000   (of which ¥16,000 new money)               │
│   Currency           ▬▬                 −¥5,000                                               │
│   Balances           ▏                  −¥1,000                                               │
│ NEW [T-Bill ETF]   REMOVED none   RECLASSIFIED none                                           │
│ Dashboard net worth ¥2,053,000 (workbook rates and accounts outside the split: +¥3,000)      │
├───────────────────────────────────────────────────────────────────────────────────────────────┤
│ ▸ BY ASSET (20)                                                                               │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```

Styling: the Operations primitives and tokens only (`components/operations/`: `Card`, `CardHeader`,
`OpsKpi` dense, `Pill`, `Notice`, `InfoTip`, `Disclosure`, `OpsTable`, `ChipBtn`), Day and Night. Cause
bars are at most 180px wide in `color-success` / `color-danger` at 70% on a `fill-neutral-soft` track;
amounts are mono and tabular, signed, gains up colour and losses down colour. A forecast minus (sooner)
uses the up colour. `Notice` appears only for a bridge gap or unknown assets.
---

## Section E: Data Quality Requirements

- Language: bilingual (EN / 简体中文) through i18n keys.
  - Cause labels zh: 市场, 汇率, 买卖与资金, 余额变动, 保险价值更新.
  - Steps zh: 净资产, 月投入, 收益, 目标.
- Currency: R follows the reporting-currency switch. Stored figures stay CNY (CLAUDE.md data rule 2).
  The forecast inputs stay in G.
- Precision: money 2 dp in the API and whole units on the card; percent 2 dp; years 2 dp in the API
  and 1 dp on the card.
- Signs: always shown on changes. Unknown = `null` + reason, never 0 (failure class #7).
- No owner figures in this spec, its tests or worker briefs (the API spec folder ships publicly).

## Validation Checklist

- [ ] Backend `tests/services/since_last_sync/` uses a synthetic fixture with a USD exact group,
      a cash asset, an estimate group, insurance, a QDII fund, and a new and a removed asset. Checks:
      - causes + not_attributed = change, in both views;
      - currency = the `/fx-effect` `since_last_sync` currency effect at `all_assets` (CNY and USD);
      - the D2 start rule;
      - the trigger filter;
      - forecast steps sum to the change;
      - the G guard.
- [ ] `tests/api/money_endpoints.py` row and its own golden (`performance_since_last_sync.json`).
- [ ] Integrity: on a read-only production copy, `not_attributed` within max(¥1, 0.1%) for the last two
      syncs in four combinations (scope × currency), and the `valuation_basis` ratio to the recorded
      figure; counts and ratios only in the report.
- [ ] Frontend: the card renders each reason state; zh-CN labels; USD view; By asset collapsed; the
      Dashboard does not show it; Sync History shows it above the run list.
- [ ] Evidence: localhost screenshots of Sync History (Day and Night, EN and zh-CN) and the Dashboard.
