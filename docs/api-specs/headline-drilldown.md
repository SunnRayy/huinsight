# API & UX Spec: Headline Figure Drill-Down (P2)

> Feature: click any of the three headline return figures — Lifetime Gain, Unrealized P&L, or XIRR — on Dashboard, Performance, or WealthOS to open an in-place drill-down drawer explaining scope (portfolio vs subset), exact asset breakdown, period/cash-flow breakdown, and penny reconciliation back to the headline.
> Status: Ready — Pending independent review
> Backlog: P2 (Roadmap 2B)
> Last Updated: 2026-12-24

**One source per figure.** The drill-down domain package (`src/services/drilldown/`, zero FastAPI/UI imports) composes the exact same underlying calculation engines as the headline KPI cards (`compute_portfolio_pnl` + `PnlInR` + `summary_totals_in_r`, `build_investment_returns` + `build_latest_point`, `fixed_asset_returns.wealth_return`, `build_lifetime_bridge`, `build_asset_xirr`). No parallel calculation path. Phase 3A MCP can wrap these functions directly.

**No new top-level menu (Rule 25).** Deepens existing KPI cards on Dashboard (`HeroKpis`), Performance (`Overview` + `ReturnsTab`), and WealthOS via one shared `HeadlineDrilldownDrawer` built on `components/operations/ModalShell`.

**Reporting currency (Rule 2 / DCY).** All three endpoints support `?currency=CNY|USD` (or `user_profile.reporting_currency`) via `reporting_context(usd=True)` + `with_envelope` (returning `X-Reporting-Currency` response header). Native-first in R via `PnlInR` and `inputs_in_r` / `flow_in_r`; unknown amounts are `null` with `*_reason`, never `0`. Zero `*_cny` output keys or quoted `*_cny` string literals (`test_field_renames_clean.py`). Registered in `tests/api/money_endpoints.py` (`MONEY_ENDPOINTS`: `lifetime-gain` and `unrealized-pnl` in Tier A, `xirr` in Tier B).

Every example figure below is synthetic (`ACME`).

---

## Section A: API Contract

New thin router `src/api/routes/headline_drilldown.py`, `APIRouter(prefix="/performance/drilldown", tags=["Performance"])`, mounted in `ALL_ROUTERS` in `src/api/main.py` (reachable both bare and under `/api`). All three endpoints are read-only GET routes.

| Method | Path | Purpose |
|---|---|---|
| GET | `/performance/drilldown/lifetime-gain` | Scope, active/closed asset reconciliation, yearly period gain + bridge for Lifetime Gain |
| GET | `/performance/drilldown/unrealized-pnl` | Scope, losses/gains/cash/uncosted buckets, class & holding-vintage breakdown for Unrealized P&L |
| GET | `/performance/drilldown/xirr` | Scope reconciliation to net worth, investment bridge, yearly/monthly periods, external flows, and transaction-basis by-account/asset XIRR |

### Common Query Parameters & Validation
- `period`: `"all_time" | "last_36m" | "last_12m"` (matching `/performance/summary` and `/performance/returns`; invalid value returns HTTP `422` with Rule 12 `api_error_response(..., context="headline_drilldown", status_code=422)` — NOT FastAPI `Literal` `{"detail": ...}`, so error responses stay envelope-free per `test_money_envelope_golden.py`).
- `include_non_rebalanceable`: `bool` (default `false`).
- `surface` (XIRR only): `"returns" | "dashboard" | "wealthos"` (default `"returns"`; invalid returns `422` via `api_error_response`).
- Unhandled exceptions: `return api_error_response(exc, context="headline_drilldown")` (HTTP 500/503, Rule 12, never `str(e)`, never empty 200).
- Every 200 response carries the standard `with_envelope` currency metadata (`reporting_currency`, `fx_rate`, `fx_as_of`, etc.) and opens **at most one readonly DB connection** (`test_one_connection_per_request`).
- **Missing Returns inputs (e.g. minimal fixture / pre-balance-sheet DB):** All three endpoints return HTTP 200 cleanly with `periods: []`, `bridge_to_headline: null`, and `xirr_pct: null` + `xirr_reason` (never 500, never fake `0`).

### A1. `GET /performance/drilldown/lifetime-gain`

```typescript
interface LifetimeGainDrilldownResponse {
  metric: "lifetime_gain";
  period: "all_time" | "last_36m" | "last_12m";
  start_date: string | null;
  snapshot_date: string | null;
  headline: {
    lifetime_pl: number | null;
    lifetime_pl_reason: string | null;
    unrealized_pl: number | null;
    unrealized_pl_reason: string | null;
    realized_pl: number | null;
    realized_pl_reason: string | null;
    cost_basis: number | null;
    cost_basis_reason: string | null;
    net_worth: number | null;
    net_worth_reason: string | null;
  };
  scope: {
    key: "rebalanceable_portfolio" | "full_portfolio";
    include_non_rebalanceable: boolean;
    included_groups: string[];      // e.g. ["active_costed", "closed_realized", "cash_flat"]
    excluded_groups: string[];      // e.g. ["non_rebalanceable", "uncosted_balance_only", "fx_translation"]
    fx_basis: "constant_fx_price_only";
    period_note: "all_time_cumulative" | "period_realized_plus_open_unrealized";
  };
  by_status: {
    active_costed: { count: number; unrealized: number | null; unrealized_reason?: string | null; realized: number | null; realized_reason?: string | null; lifetime: number | null; lifetime_reason?: string | null };
    closed: { count: number; realized: number | null; realized_reason?: string | null; lifetime: number | null; lifetime_reason?: string | null };
    cash_flat: { count: number; market_value: number | null; market_value_reason?: string | null; realized: number | null; realized_reason?: string | null };
    uncosted: { count: number; market_value: number | null; market_value_reason?: string | null; realized: number | null; realized_reason?: string | null };
    excluded_by_toggle: { count: number; market_value: number | null; market_value_reason?: string | null; realized: number | null; realized_reason?: string | null };
  };
  assets: Array<{
    asset_id: string;
    name: string;
    top_class: string;
    top_class_cn: string | null;
    sub_class: string;
    status: "ACTIVE" | "CLOSED";
    treatment: string;              // "traded" | "manual" | "cash" | ...
    market_value: number | null;
    market_value_reason?: string | null;
    cost_basis: number | null;
    cost_basis_reason?: string | null;
    unrealized: number | null;
    unrealized_reason?: string | null;
    realized: number | null;
    realized_reason?: string | null;
    lifetime: number | null;
    lifetime_reason?: string | null;
    native_currency: string | null;
    realized_currency: string | null;
    unrealized_native: number | null;
    realized_native: number | null;
    share_of_lifetime_pct: number | null; // null if headline lifetime_pl is 0 or null
    first_acquired: string | null;
    has_manual_data: boolean;
  }>;
  uncosted_assets: Array<{
    asset_id: string; name: string; top_class: string; top_class_cn: string | null;
    market_value: number | null; market_value_reason?: string | null;
    realized: number | null; realized_reason?: string | null;
    reason: "balance_only" | "ledger_incomplete" | "no_cost_basis";
  }>;
  excluded_assets: Array<{
    asset_id: string; name: string; top_class: string; top_class_cn: string | null;
    market_value: number | null; market_value_reason?: string | null;
    realized: number | null; realized_reason?: string | null; reason: "non_rebalanceable";
  }>;
  periods: {
    basis: "investment_accounts_monthly";
    years: Array<{
      year: number;
      start_date: string;
      end_date: string;
      opening_value: number | null;
      net_external_flow: number | null;
      investment_gain: number | null;
      closing_value: number | null;
      month_count: number;
    }>;
    unavailable_reason: string | null; // e.g. "missing_rate" | "no_monthly_inputs" | null
    bridge_to_headline: {           // present when period == "all_time" and bridge available; else null
      period_start: string | null;
      as_of: string | null;
      last_month_end: string | null;
      today: string | null;
      returns_investment_gain: number | null;
      overview_lifetime_pl: number | null;
      lines: Array<{ key: string; label?: string; amount: number | null }>;
    } | null;
    bridge_unavailable_reason: string | null; // "computation_failed" | bridge.reason | null
  };
  reconciliation: {
    assets_sum: number | null;     // sum of in-scope assets.lifetime + uncosted_realized + excluded_by_name_realized (exact match to summary_totals_in_r)
    headline_amount: number | null;
    difference: number | null;
    reconciled: boolean;            // true when both non-null and abs(difference) <= 0.05
  };
}
```

### A2. `GET /performance/drilldown/unrealized-pnl`

```typescript
interface UnrealizedPnlDrilldownResponse {
  metric: "unrealized_pnl";
  period: "all_time" | "last_36m" | "last_12m";
  snapshot_date: string | null;
  headline: {
    unrealized_pl: number | null;
    unrealized_pl_reason: string | null;
    unrealized_pct: number | null;          // unrealized_pl / cost_basis * 100
    non_cash_unrealized_pct: number | null; // unrealized_pl / non_cash_cost_basis * 100
    cost_basis: number | null;
    cost_basis_reason: string | null;
    non_cash_cost_basis: number | null;
    non_cash_cost_basis_reason: string | null;
    measurable_value: number | null;
    measurable_value_reason: string | null;
    net_worth: number | null;
    net_worth_reason: string | null;
  };
  scope: {
    key: "rebalanceable_portfolio" | "full_portfolio";
    include_non_rebalanceable: boolean;
    included_groups: string[];
    excluded_groups: string[];
    fx_basis: "constant_fx_price_only";
    denominator_includes_cash: boolean;     // true — explains dilution vs non_cash_unrealized_pct
  };
  buckets: {
    losses: UnrealizedBucket;       // sorted most negative unrealized first
    gains: UnrealizedBucket;        // sorted largest positive unrealized first
    flat_cash: UnrealizedBucket;    // unrealized == 0 (cash / flat costed positions)
    unknown: UnrealizedBucket;      // costed active positions whose unrealized is unknown in R (missing_rate/missing_native)
  };
  uncosted_assets: Array<{
    asset_id: string; name: string; top_class: string; top_class_cn: string | null;
    market_value: number | null; market_value_reason?: string | null;
    realized: number | null; reason: "balance_only" | "ledger_incomplete" | "no_cost_basis";
  }>;
  excluded_assets: Array<{
    asset_id: string; name: string; top_class: string; top_class_cn: string | null;
    market_value: number | null; market_value_reason?: string | null;
    realized: number | null; reason: "non_rebalanceable";
  }>;
  by_class: Array<{
    top_class: string; top_class_cn: string | null;
    cost_basis: number | null; cost_basis_reason?: string | null;
    market_value: number | null; market_value_reason?: string | null;
    unrealized: number | null; unrealized_reason?: string | null; unrealized_pct: number | null;
    loss_count: number; gain_count: number;
  }>;
  by_vintage: Array<{               // grouped by first_acquired year (or "unknown")
    year: string;
    count: number;
    cost_basis: number | null; cost_basis_reason?: string | null;
    market_value: number | null; market_value_reason?: string | null;
    unrealized: number | null; unrealized_reason?: string | null; unrealized_pct: number | null;
  }>;
  reconciliation: {
    gains_plus_losses: number | null;
    headline_amount: number | null;
    difference: number | null;
    reconciled: boolean;
  };
}

interface UnrealizedBucket {
  count: number;
  total_unrealized: number | null;
  total_unrealized_reason?: string | null;
  cost_basis: number | null;
  cost_basis_reason?: string | null;
  market_value: number | null;
  market_value_reason?: string | null;
  assets: Array<{
    asset_id: string; name: string; top_class: string; top_class_cn: string | null;
    sub_class: string; treatment: string;
    cost_basis: number | null; cost_basis_reason?: string | null;
    market_value: number | null; market_value_reason?: string | null;
    unrealized: number | null; unrealized_reason?: string | null; unrealized_pct: number | null;
    native_currency: string | null; unrealized_native: number | null;
    first_acquired: string | null;
  }>;
}
```

### A3. `GET /performance/drilldown/xirr`

```typescript
interface XirrDrilldownResponse {
  metric: "xirr";
  surface: "returns" | "dashboard" | "wealthos";
  period: string;
  start_date: string | null;
  end_date: string | null;
  headline: {
    xirr_pct: number | null;
    xirr_reason: string | null;
    twr_pct: number | null;
    accounts_only_xirr_pct: number | null; // differs from xirr_pct only on wealthos + include_non_rebalanceable=true
    opening_value: number | null;
    net_external_flow: number | null;
    investment_gain: number | null;
    closing_value: number | null;
    flow_count: number;
  };
  scope: {
    key: "investment_accounts" | "investment_accounts_and_fixed_assets";
    include_non_rebalanceable: boolean;
    toggle_applies: boolean;               // false on dashboard/returns, true on wealthos
    included_accounts: string[];           // ["Schwab", "IBKR", "TTFund", "RSU", "Paper Gold"]
    excluded_groups: string[];             // ["Household Cash", "Bank Wealth", "Fixed Income", "Pension", "Insurance", ("Real Estate")]
    scope_reconciliation: {                // directly from build_latest_point — answers "is this portfolio-level?"
      investment_accounts: number | null;
      investment_accounts_reason?: string | null;
      net_worth: number | null;
      net_worth_reason?: string | null;
      outside_total: number | null;
      outside_total_reason?: string | null;
      outside: Array<{ asset_class: string; asset_class_cn: string | null; value: number | null; value_reason?: string | null }>;
      excluded_from_net_worth: number | null;
      excluded_from_net_worth_reason?: string | null;
    } | null;
  };
  periods: Array<{
    year: number;
    start_date: string;
    end_date: string;
    opening_value: number | null;
    net_external_flow: number | null;
    investment_gain: number | null;
    closing_value: number | null;
    twr_pct: number | null;
    xirr_pct: number | null;
    flow_count: number;
    month_count: number;
    months: Array<{
      month: string;                       // YYYY-MM
      opening_value: number | null;
      net_external_flow: number | null;
      investment_gain: number | null;
      closing_value: number | null;
      twr_pct: number | null;
    }>;
  }>;
  periods_unavailable_reason: string | null;
  flows_by_source: Array<{
    source: string;
    inflows: number | null;
    inflows_reason?: string | null;
    outflows: number | null;
    outflows_reason?: string | null;
    net_flow: number | null;
    net_flow_reason?: string | null;
    count: number;
  }>;
  top_flows: Array<{                       // top 20 by |amount| or newest flows in window
    event_date: string;
    source: string;
    kind: string;
    amount: number | null;
    amount_reason?: string | null;
    original_amount: number | null;
    original_currency: string | null;
    evidence_status: string | null;
  }>;
  by_account_xirr: {
    basis: "transaction_constant_fx";      // explicitly distinguishes from dated-flow account XIRR
    portfolio_xirr_pct: number | null;
    covered_pct: number | null;
    accounts: Array<{ name: string; xirr_pct: number | null; covered_pct: number | null; asset_count: number }>;
    classes: Array<{ name: string; xirr_pct: number | null; covered_pct: number | null; asset_count: number }>;
    assets: Array<{ asset_id: string; name: string; top_class: string; top_class_cn: string | null; xirr_pct: number | null; market_value: number | null; market_value_reason?: string | null }>;
  } | null;
  by_account_xirr_unavailable_reason: string | null;
  fixed_asset_adjustment: {                // non-null only when surface == "wealthos" and include_non_rebalanceable == true
    accounts_only_xirr_pct: number | null;
    with_fixed_xirr_pct: number | null;
    fixed_assets_count: number;
  } | null;
  reconciliation: {
    periods_gain_sum: number | null;
    bridge_gain: number | null;
    gain_difference: number | null;
    periods_flow_sum: number | null;
    bridge_flow: number | null;
    flow_difference: number | null;
    reconciled: boolean;
  };
}
```

---

## Section B: UX Surfaces & Controls (Rule 19 + Rule 25)

One shared component tree under `ux-command-center/components/drilldown/`:
- `HeadlineDrilldownDrawer.tsx` (wraps `ModalShell` `width={920}`, handles loading, Rule 12 error banner + retry button, `<ServedCnyNote />`, Escape-to-close, scope banner, and reconciliation badge)
- `LifetimeGainDrilldown.tsx` (Status summary strip + tabs: **By Asset** with Active/Closed/All chip filter, search, and reconciliation footer; **By Period & Bridge** with yearly table + `LifetimeBridge` lines; **Uncosted & Excluded** disclosure)
- `UnrealizedPnlDrilldown.tsx` (Losses/Gains/Cash-Flat/Uncosted strip + **Unrealized Losses** expanded by default + **Unrealized Gains** + **By Class** + **By Holding Vintage** + denominator note explaining `unrealized_pct` vs `non_cash_unrealized_pct`)
- `XirrDrilldown.tsx` (Scope Reconciliation bar showing Investment Accounts vs Outside Accounts = Net Worth + Investment Bridge + **By Period** yearly table with expandable months + **External Flows** by source + **By Account / Asset XIRR** with explicit `transaction_constant_fx` methodology note)

Entry points wired into existing KPI cards (all real `<button type="button" onClick={...}>` handlers per Rule 19):
1. `pages/Performance.tsx`: Unrealized P&L KPI card (`unrealized_pnl`), Lifetime P&L KPI card (`lifetime_gain`), Waterfall hero headline (`lifetime_gain`).
2. `components/performance/ReturnsTab.tsx`: MWR (XIRR) KPI card (`xirr`, `surface="returns"`) + Investment Gain bridge block (`xirr`, `surface="returns"` — matching Returns' exact investment-account bridge & yearly period breakdown).
3. `pages/WealthOS.tsx`: Total Lifetime Gain card (`lifetime_gain`) and Annualized Return card (`xirr`, `surface="wealthos"`).
4. `pages/dashboard/HeroKpis.tsx`: XIRR sub-metric inside Net Worth card gets a compact scope label (`Inv. accts` / `投资账户`) and click trigger opening `xirr` (`surface="dashboard"`).

---

## Section C: Verification & Gates

1. Backend unit & reconciliation tests (`tests/services/test_headline_drilldown.py`):
   - Penny reconciliation (`abs(diff) <= 0.05`) for all 3 metrics across active + closed + cash + balance-only + excluded assets, and yearly period sums == bridge totals.
   - Dual-currency CNY & USD tests (native-first, missing FX → `null` + `*_reason`, never `0`).
   - B48 untouched (no per-asset `fx-effect` for `1y`/`ytd`).
2. API route & contract tests (`tests/api/test_headline_drilldown.py`, `test_money_registry_complete.py`, `test_money_envelope_golden.py`, `test_field_renames_clean.py`, `test_rule12_error_contract.py`).
3. Frontend Vitest tests (`ux-command-center/tests/headline-drilldown.test.tsx`):
   - All 3 drawer panels render scope banner, reconciliation bar, asset/period tables, error state + retry, EN/zh-CN i18n keys.
   - Entry-point triggers open the drawer with exact metric/period/surface params.
4. `bash scripts/verify.sh` exits `0`, zero edits to Phase 1D hot files (`src/api/routes/performance.py`, `src/services/pnl/*`, `src/services/attribution*.py`, `src/services/north_star_flows*.py`).
