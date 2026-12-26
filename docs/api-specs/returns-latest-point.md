# Returns chart: latest point and net-worth reconciliation

> **12-04:** the page no longer shows the net-worth reconciliation (to keep the page concise; the chart
> is not the Dashboard's portfolio trend). The API still returns `scope_reconciliation`;
> nothing on the page reads it.

**Status:** Accepted 2026-12-04 (live tail + reconcile; 0.5.0 holds for it).
**Endpoint:** `GET /performance/returns` (additive keys; `build_investment_returns` and its other callers are unchanged).
**Code:** `src/services/returns_latest.py`, `ux-command-center/components/performance/ReturnsTab.tsx`.

## Problem
The Returns tab's "Investment account value" chart ends at the last confirmed month-end (`twr_as_of`),
which needs a Financial Summary month row plus confirmed TTFund coverage. Weeks can pass before it
moves, so the chart looks stale. Its figure covers only the investment accounts (CN funds, Schwab,
IBKR, RSU, paper gold), so it never matches the Dashboard's net worth, and nothing says why.

## Contract
Two keys are added to the response. All amounts are in the served currency R. An unknown amount is
`null` with a `<field>_reason`, never 0.

```jsonc
"latest_point": {            // null when there are no investment-account holdings, or their newest
  "date": "YYYY-MM-DD",      //   snapshot is not after twr_as_of
  "value": 0.0,              // today's investment-account value: per-asset latest non-shadow holdings
                             //   of the Returns readers (CN_Fund_Excel, Schwab_CSV, Broker_IBKR,
                             //   Consolidated, RSU_Excel, Gold_Excel); ignores the illiquid switch
  "invested": 0.0,           // the series' last "invested" + external flows in (twr_as_of, date], each
                             //   converted at its own date as the series does
  "source": "readers"
},
"scope_reconciliation": {    // null when there are no investment-account holdings
  "investment_accounts": 0.0,        // = latest_point.value
  "excluded_from_net_worth": 0.0,    // investment-account assets the illiquid switch leaves out
  "outside": [{"asset_class": "Cash Checking", "asset_class_cn": "活期", "value": 0.0}],  // in net worth,
                                     //   not in Returns; desc; name_cn from taxonomy_classes (may be null)
  "net_worth": 0.0,                  // equals /dashboard/kpi net_worth with the same switch
  "include_non_rebalanceable": false
}
```

Identity: `net_worth = investment_accounts − excluded_from_net_worth + Σ outside.value` (when every part is known).

## Rules
- The latest point is drawn only, never used in TWR, XIRR, the bridge or AI context. The return
  percentages keep their confirmed month-end window.
- The chart shows it as a dashed segment from the last month-end, labelled as the latest readers'
  value, not yet in returns.
- The reconciliation line sits under the chart: investment accounts + outside items = net worth (Dashboard).
