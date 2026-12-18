# API Spec: What changed since the last sync

> Feature: after a sync, say why net worth, P&L and the forecast date moved: market, currency, money
> moved in or out, balances, new or removed assets, reclassification; and, for the forecast, which input.
> Status: **Draft for the owner's review** (BACKLOG P1; the owner 2026-12-17: next feature, spec first).
> Last Updated: 2026-12-17

The owner has asked this by hand after syncs ("forecast 11.6 → 13.4 years", "net worth +6.86%"). Today the
answer needs an agent and the database. The figures already exist at each sync: the headline totals
and each asset's native value with the rates (`sync_metrics_log.metrics`: `all_assets`, `rebalanceable`,
`fx_snapshot`, written since 2026-11-20). Two more things are recorded per sync (A3): each asset's class
and the forecast inputs.

**One source per number.** The currency line is the currency effect of `GET /fx-effect?period=since_last_sync`
(ADR-030, `fx-effect.md`), not a second formula. The two net-worth ends are the two syncs' recorded
`net_worth`, the same figure the Dashboard showed after each sync. The forecast years come from
`forecast_levers._years_to_target`, the function behind `GET /forecast/levers`.

---

## Section A: API Contract

### A1. Endpoint

`GET /performance/since-last-sync?include_non_rebalanceable=false`

- `include_non_rebalanceable` (bool, default `false`): the same scope switch as the Dashboard KPI.
  `false` = `metrics.rebalanceable`, `true` = `metrics.all_assets`.
- The two points: **start** = the previous sync row (`trigger` in `sync`, `agent`) whose metrics carry
  `fx_snapshot`; **end** = the latest such row. The same pair `fx-effect` uses for `since_last_sync`.
- The response is in the served currency R with the standard envelope (`reporting_currency`, `fx_rate`,
  `fx_as_of`; `use-money.md`). Each end converts at its own sync's rate (`metrics.fx_used.USDCNY`), so in
  the USD view the change of CNY assets includes their currency effect, as `fx-effect.md` A10 defines it.
- Errors follow AGENTS.md Rule 12 (`ApiErrorResponse`): never `200` with empty data on failure.
- Not enough history is not an error: `200` with the parts `null` and a reason (A4).

### A2. Response

```typescript
interface SinceLastSync {
  start: SyncPoint | null;            // null: fewer than two syncs carry a snapshot
  end: SyncPoint | null;
  scope: "rebalanceable" | "all_assets";
  net_worth: NetWorthChange | null;
  net_worth_reason: SinceLastSyncReason | null;
  pnl: PnlChange | null;
  pnl_reason: SinceLastSyncReason | null;
  forecast: ForecastChange | null;
  forecast_reason: SinceLastSyncReason | null;
  computed_at: string;                // ISO
  // + envelope: reporting_currency, fx_rate, fx_as_of
}

interface SyncPoint {
  recorded_at: string;                // ISO, UTC
  snapshot_date: string;              // YYYY-MM-DD (metrics.snapshot_date)
  started_by: "owner" | "agent" | "unknown";   // A8 helper
  usd_cny: number | null;             // that sync's rate (metrics.fx_used.USDCNY.rate)
}

interface NetWorthChange {
  before: number;                     // start sync's net_worth in R
  after: number;                      // end sync's net_worth in R
  change: number;                     // after − before
  change_pct: number | null;          // change / before × 100; null when before = 0
  causes: Cause[];                    // fixed order (A3.2); Σ amount + not_attributed = change
  not_attributed: number;             // change − Σ causes; shown, never hidden (≈ 0 expected)
  external_money_in: number | null;   // context, not a cause: Σ investment_external_flows in the window
  assets: AssetChange[];              // every asset in either snapshot, by |change| desc
  new_assets: string[];               // asset_ids absent at start
  removed_assets: string[];           // asset_ids absent at end
  reclassified: Reclassified[] | null;   // null until both syncs record classes (A3.1)
}

interface Cause {
  key: "market" | "currency" | "trades" | "balances" | "constant_value";
  amount: number | null;              // R; null with reason when a part is unknown
  reason: SinceLastSyncReason | null;
  asset_count: number;
}

interface AssetChange {
  asset_id: string;
  name: string;                       // registry display name
  name_cn: string | null;
  top_class: string | null;           // class at the end sync (start sync for a removed asset)
  status: "continuing" | "new" | "removed";
  method: "exact" | "estimate" | "constant";   // fx-effect method of its group
  value_before: number | null;
  value_after: number | null;
  change: number | null;
  market: number | null;              // price effect (exact only)
  currency: number | null;            // currency effect
  trades: number | null;              // Σ F_i · r_i, money moved into (+) or out of (−) the asset
  balance: number | null;             // estimate method: change − currency (no price split exists)
}

interface Reclassified {
  asset_id: string;
  name: string;
  from_class: string;
  to_class: string;
  value: number;                      // its value at the end sync, R
  moves_scope: boolean;               // it entered or left the rebalanceable scope
}

interface PnlChange {
  lifetime: { before: number; after: number; change: number };
  unrealized: { before: number; after: number; change: number };
  realized: { before: number; after: number; change: number };
}

interface ForecastChange {
  years_before: number | null;        // null: unreachable on that sync's inputs
  years_after: number | null;
  change: number | null;              // years_after − years_before
  crossing_year_before: number | null;   // calendar year of the p50 crossing
  crossing_year_after: number | null;
  steps: ForecastStep[];              // fixed order (A3.3); Σ step.change = change when all known
  inputs_before: ForecastInputs;
  inputs_after: ForecastInputs;
}

interface ForecastStep {
  key: "net_worth" | "contribution" | "return" | "target";
  change: number | null;              // years; negative = sooner
  reason: "unreachable" | null;
}

interface ForecastInputs {           // as GET /forecast/levers base, in R at that sync's rate
  current_nw: number | null;
  monthly_contribution: number;
  contribution_assumed: boolean;      // run_rate_status ≠ "available" (B20)
  expected_return: number | null;
  volatility: number | null;
  return_basis: "measured" | "assumption";
  target: number | null;
}

type SinceLastSyncReason =
  | "no_previous_sync_snapshot"       // fewer than two syncs with fx_snapshot
  | "classes_not_recorded"            // a sync before A3.1 shipped
  | "forecast_not_recorded"           // a sync before A3.1 shipped
  | "missing_native" | "no_rate";     // fx-effect reasons, passed through
```

Example (synthetic demo persona, not owner data):

```json
{
  "start": {"recorded_at": "2026-12-05T08:00:00", "snapshot_date": "2026-12-05", "started_by": "owner", "usd_cny": 7.12},
  "end":   {"recorded_at": "2026-12-12T08:00:00", "snapshot_date": "2026-12-12", "started_by": "agent", "usd_cny": 7.08},
  "scope": "rebalanceable",
  "net_worth": {
    "before": 2400000.00, "after": 2465000.00, "change": 65000.00, "change_pct": 2.71,
    "causes": [
      {"key": "market", "amount": 52000.00, "reason": null, "asset_count": 9},
      {"key": "currency", "amount": -6300.00, "reason": null, "asset_count": 14},
      {"key": "trades", "amount": 20000.00, "reason": null, "asset_count": 3},
      {"key": "balances", "amount": -700.00, "reason": null, "asset_count": 11},
      {"key": "constant_value", "amount": 0.00, "reason": null, "asset_count": 1}
    ],
    "not_attributed": 0.00,
    "external_money_in": 20000.00,
    "assets": [
      {"asset_id": "US_STK_VTI", "name": "Vanguard Total Stock Market ETF", "name_cn": null,
       "top_class": "Equity", "status": "continuing", "method": "exact",
       "value_before": 710000.00, "value_after": 742000.00, "change": 32000.00,
       "market": 36100.00, "currency": -4100.00, "trades": 0.00, "balance": null}
    ],
    "new_assets": ["US_STK_SGOV"], "removed_assets": [], "reclassified": null
  },
  "net_worth_reason": null,
  "pnl": {"lifetime": {"before": 310000.00, "after": 355700.00, "change": 45700.00},
          "unrealized": {"before": 250000.00, "after": 295700.00, "change": 45700.00},
          "realized": {"before": 60000.00, "after": 60000.00, "change": 0.00}},
  "pnl_reason": null,
  "forecast": null,
  "forecast_reason": "forecast_not_recorded",
  "computed_at": "2026-12-17T09:00:00Z",
  "reporting_currency": "CNY", "fx_rate": 7.08, "fx_as_of": "2026-12-12"
}
```

### A3. Computation

**A3.1 Recorded at each sync** (`record_sync_metrics`, additive keys in `metrics`; no migration):

- `fx_snapshot.assets[aid].top_class` and `.rebalanceable`: the canonical class (AGENTS.md Rule 7
  pattern, `taxonomy_classes.is_rebalanceable`, never `asset_registry.is_rebalanceable`).
- `forecast_base`: the `GET /forecast/levers` base inputs and result at that sync, in the goal's
  evaluation currency G as the engine holds them (`current_nw`, `monthly_contribution`, `run_rate_status`,
  `expected_return`, `volatility`, `return_basis`, `target`, `years_to_target`, `crossing_years.p50`,
  `evaluation_currency`). A failure records nothing and never fails the sync.

**A3.2 Net worth.** Per asset in either snapshot, take the row of the fx-effect asset engine
(`src/services/fx_effect/assets.py` `asset_calc`) for the period, over **every** snapshot group,
CNY groups included (their currency effect is 0). With ADR-030's terms, V0/V1 native values, r0/r1
rates, F_i dated trades at r_i:

| Cause | Per asset | Groups |
|---|---|---|
| `market` | price effect `(V1 − V0 − ΣF)·r1` | exact |
| `currency` | `V0·(r1 − r0) + ΣF·(r1 − r_i)` | all |
| `trades` | `ΣF·r_i` | exact |
| `balances` | `(V1·r1 − V0·r0) − currency` | estimate (balance only, no price split) |
| `constant_value` | `V1·r1 − V0·r0` | constant-value groups (insurance, A10.14) |

Per asset `market + currency + trades` (exact) or `currency + balances` (estimate) equals
`value_after − value_before`. A new asset has V0 = 0; a removed one V1 = 0. The scope filter keeps
assets that are rebalanceable at the end sync (a removed asset: at the start sync).
`not_attributed = change − Σ causes`: assets outside the snapshot (none expected) and rounding. When
`|not_attributed| > max(1, 0.1% of before)` the response adds the problem `bridge_gap` and the card shows it.
`external_money_in`: Σ `investment_external_flows` with `event_date` in the window, each at its own rate
(the Returns bridge's definition). Context only: money moved between accounts is not new money.

**A3.3 Forecast.** Years are `_years_to_target(current_nw, monthly_contribution, expected_return,
volatility, target)` of each sync's `forecast_base`. The steps swap one input from before to after,
in this fixed order, each from the previous step's result: `net_worth`, `contribution`, `return`
(return and volatility together), `target`. Their sum is the total change. The order is stated on
the card; another order gives other steps with the same total. A step whose years are unreachable
is `null` with reason `unreachable`, and so are the steps after it.

**A3.4 P&L.** `before`/`after` of `lifetime_pl`, `unrealized_pl`, `realized_pl` from the two syncs'
`metrics[scope]`. No split by cause: the net-worth causes explain the move, and P&L also moves with
cost basis on sales.

### A4. Availability

| Part | Needs | Until then |
|---|---|---|
| `net_worth` (without `reclassified`) | two syncs with `fx_snapshot` (since 2026-11-20) | `no_previous_sync_snapshot` |
| `reclassified` | two syncs with A3.1 classes | `null` (`classes_not_recorded`) |
| `forecast` | two syncs with `forecast_base` | `forecast_not_recorded` |
| `pnl` | two sync rows | `no_previous_sync_snapshot` |

---

## Section B: Data Binding Map

| UI element | Field | Format |
|---|---|---|
| Card subtitle | `start.recorded_at`, `end.recorded_at` | local date-time, "Dec 5 → Dec 12" / "12月5日 → 12月12日" |
| "Agent" chip on the end point | `end.started_by == "agent"` | same chip as Sync History (A8) |
| Net worth line | `net_worth.change`, `change_pct` | money in R, signed (+¥65,000); percent 2 dp, signed |
| Cause bars | `causes[].amount` | money in R, signed; bar length ∝ abs(amount); hidden when 0 and count 0 |
| Gap note | `not_attributed` when the `bridge_gap` problem is present | money in R |
| New money note | `external_money_in` | money in R, "of which ¥20,000 new money" |
| Asset table | `assets[]` (top 10 by abs(change), expandable) | name (zh name in zh-CN), class, change and its parts |
| New / removed / reclassified chips | `new_assets`, `removed_assets`, `reclassified` | names, count |
| P&L line | `pnl.lifetime.change` | money in R, signed |
| Forecast line | `years_before` → `years_after`, `change` | 1 dp years; "11.6 → 13.4 years (+1.8)" |
| Forecast steps | `steps[].change` | 1 dp years, signed; minus = sooner (green) |
| Contribution assumed | `inputs_*.contribution_assumed` | "(assumed)" as on the Forecast page (B20) |
| Unknown part | `*_reason` | one line in words; never 0 or a dash pretending to be a figure |

---

## Section C: Demo Data Markers

- Placeholders to be replaced by bindings: every amount, percent, year and date in the mockup.
- Static: cause labels and their order, the step order sentence, the section titles.
- The public demo shows the card after its second demo sync; with one sync it shows the
  `no_previous_sync_snapshot` sentence.

---

## Section D: Component Reference

Dashboard card `SinceLastSyncCard` (under the KPI row), the same panel in the Sync History detail of
the latest run.

```
┌ Since last sync · Dec 5 → Dec 12 [Agent] ───────────────────────────────┐
│ Net worth   +¥65,000 (+2.71%)                                           │
│   Market      ████████████████  +¥52,000                                │
│   Trades      ██████            +¥20,000   (of which ¥20,000 new money) │
│   Currency  ██                   −¥6,300                                 │
│   Balances  ▏                      −¥700                                 │
│   New: SGOV · Removed: — · Reclassified: —                              │
│ P&L         +¥45,700                                                    │
│ Forecast    11.6 → 13.4 years (+1.8)                                    │
│   Net worth −0.4 · Contribution +2.6 · Return −0.3 · Target 0.0        │
│   (each input changed in this order)                                    │
│ ▸ By asset                                                              │
└─────────────────────────────────────────────────────────────────────────┘
```

Styling: the design system's card and signed-number tokens (`ui-briefs-use-design-system`); gains in
the up colour, losses in the down colour, forecast minus (sooner) in the up colour.

---

## Section E: Data Quality Requirements

- Language: bilingual (EN / 简体中文) through i18n keys; asset names use `name_cn` in zh-CN when present.
  Cause labels zh: 市场, 汇率, 买卖与资金, 余额变动, 固定估值.
- Currency: R per the reporting-currency switch; stored figures stay CNY (CLAUDE.md data rule 2).
- Precision: money 2 dp in the API, whole units on the card; percent 2 dp; years 1 dp on the card.
- Signs: always shown on changes. Unknown = `null` + reason, never 0 (failure class #7).
- No owner figures in this spec, its tests or worker briefs (the API spec folder ships publicly).

---

## Open questions for the owner

1. Placement: Dashboard card plus the latest run in Sync History (proposed), or Sync History only?
2. Forecast step order: net worth → contribution → return → target (proposed)?
3. Default scope: rebalanceable, as the Dashboard (proposed)?

## Validation Checklist

- [ ] Backend: `pytest tests/api/test_since_last_sync.py` (synthetic two-sync fixture with a new, a
      removed and a USD asset): causes + not_attributed = change; currency = `/fx-effect`
      `since_last_sync` currency effect for the same scope; forecast steps sum to the change.
- [ ] Integrity: on a production copy, `not_attributed` within max(¥1, 0.1%) for the last two syncs.
- [ ] Frontend: card renders each reason state; zh-CN labels; USD view.
- [ ] Evidence: actual response (counts only, no owner figures) and a localhost screenshot path.
