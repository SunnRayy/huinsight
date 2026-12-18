# Spec: Money Conversion Layer

> Feature: one place that converts money between currencies and one "today" rate per request:
> `convert(amount, native, date, to)`, `ReportingContext`, how services receive it, the one-rate-everywhere
> rule and its callers, the Tier A endpoint list and the per-kind rules (Program DCY Phase 2: WS-5a builds
> the layer, WS-5r moves the live-rate callers, WS-5b converts Tier A)
> Status: Ready (written 2026-11-22 by the Fable planner; lead-reviewed 2026-11-22). §A9 (amendment 2026-11-22 b,
> rules for WS-5b) Proposed
> Last Updated: 2026-11-22

Program: `docs/archive/2026-11-17-dual-currency-program.md` §2.1 (principles 1, 2, 6, 7), §2.5. Decision
record: ADR-030 §4 and its amendment of 2026-11-22. Companion: `docs/api-specs/reporting-currency.md`
(profile, dependency, envelope, verify.sh `[l]`). Rate store and lookup rules: `fx-rate.md` A1, A4.

Terms: as in `reporting-currency.md`. Also:
- **Native amount**: an amount in its own currency (`holdings.currency`, `transactions.currency`,
  `investment_external_flows.original_currency`).
- **Today's rate (of a request)**: `ctx.today_rate(pair)`, the newest stored `fx_daily` row on or before
  today, resolved **once** per request or job and used by every computation in it.
- **Dated rate**: `fx.rate(db, pair, on)`, the newest row in `[on − 5 days, on]` (`fx-rate.md` A1).

---

## Section A: Contract

### A1. Module layout (`src/services/money/`, every file < 400 lines)

| File | State | Holds |
|---|---|---|
| `fx.py` | exists, **384 lines**: do not grow it | rate store, lookups, live capture, run rates |
| `run_rates.py`, `native.py`, `exposure.py`, `fred.py` | exist | Phase 1 (writers, native SQL, exposure config, FRED) |
| `convert.py` | **new (WS-5a)** | `Conversion`, `convert()`, `cross_rate()` (A4) |
| `reporting.py` | **new (WS-5a)** | `CurrencyChoice`, `resolve_choice`, `ReportingContext`, `build_context`, `cny_context`, `context_for_job`, `with_envelope`, `EnvelopeCollision`, `ReportingCurrencyError` (A2; `reporting-currency.md` A3, A5) |

`src/services/currency.py` keeps its helpers (`calculate_cost_basis_cny`, `is_cash_equivalent_asset`,
`is_balance_only_holding`); its `get_today_usd_cny_rate` (`:29-35`) is deleted by WS-5r (A5).

### A2. `ReportingContext`

```python
@dataclass(frozen=True)
class TodayRate:
    pair: str                     # "USDCNY" | "HKDCNY"
    rate: Optional[float]         # CNY per 1 unit; None only with basis "none"
    date: Optional[date]          # fx_daily.date; None with basis "config_fallback" | "none"
    source: Optional[str]         # fx_daily.source, or "config"
    basis: Literal["stored", "stale", "config_fallback", "none"]

@dataclass
class ReportingContext:
    currency: Literal["CNY", "USD"]          # served R (reporting-currency.md A6)
    choice: CurrencyChoice                   # requested + requested_from
    reason: Optional[str]                    # None | "endpoint_not_converted" | "rate_unavailable"
    today: date
    db: Any                                  # the request's connection; never opened here
    _memo: dict = field(default_factory=dict)   # (pair, date|None) -> FxRate|None

    def today_rate(self, pair: str = "USDCNY") -> TodayRate
    def usd_cny_today(self) -> float          # CNY view only: today_rate().rate, the config fallback when no row
    def rate(self, pair: str, on: date) -> Optional[FxRate]          # dated, memoised fx.rate
    def to_r(self, amount, native: str, on: Optional[date] = None) -> Conversion   # convert(..., to=self.currency)
    def envelope(self) -> dict                # reporting-currency.md A5 keys
```

| Constructor | Use | Behaviour |
|---|---|---|
| `build_context(db, choice, usd_ready, today=None)` | the FastAPI dependency (`reporting-currency.md` A3) | served R = `choice.requested` if `usd_ready` and (R is CNY or a stored USDCNY row exists), else CNY with the reason |
| `cny_context(db, today=None)` | a service called without `ctx`; tests | `CurrencyChoice("CNY", "default")`, served CNY |
| `context_for_job(db, usd_ready=False)` | scheduled AI brief, sync-time text output | profile → CNY, then as `build_context` |

`today_rate(pair)`: `fx.latest(db, pair, today)` → `basis "stored"` when `today − date ≤ 5`, else
`"stale"`; no row → in the **CNY view** `get_default_rate(pair)` with `basis "config_fallback"`, `date None`
(`reporting-currency.md` A6); in the USD view the context was already demoted to CNY at construction, so
the USD view never sees the fallback. `basis "none"` is reported only when no conversion asked for a rate.
The first call resolves and memoises; every later call in the request returns the same `TodayRate`.
`envelope()` reports the USDCNY `TodayRate` and marks it `none` if it was never requested.

**No network, no writes.** The context reads `fx_daily` and `user_profile` on the connection it was given.
It never calls the live chain (`fx.capture_live` / `resolve_run_rates` write and fetch; they belong to writers).

### A3. How services receive it

- Signature: a keyword-only `ctx: Optional[ReportingContext] = None` on every service function a converted
  route calls. `None` → `cny_context(db)` built inside the function, so existing callers and tests are
  unchanged and the CNY numbers are identical (A8).
- A route passes the `ctx` it got from `Depends(reporting_context(...))`; a route function called directly
  by another route receives `ctx=ctx` (`reporting-currency.md` A3, `data.py:463-473`).
- The P&L engine keeps its `Scope.today_fx` override (`src/services/pnl/models.py:41-47`);
  `compute_portfolio_pnl` resolves `scope.today_fx` → `ctx.usd_cny_today()` (WS-5r replaces
  `_resolve_today_fx`, `src/services/pnl/engine.py:88-101`). The engine computes native and CNY as today;
  conversion to R is applied at the formatter boundary (A4 rule "native first").
- Pipeline code (sync phases, writers, `attribution_monthly`, integrity checks) takes **no** context and
  stays CNY (AGENTS.md Rule 2; `reporting-currency.md` A3).
- Never pass a bare float rate to a new function. Existing float parameters (`build_asset_xirr(db, usd_cny)`
  `src/services/asset_xirr.py:82`, `invested_and_xirr(db, today_fx)` `src/services/pnl/return_measures.py:26`,
  `calculate_cost_basis_cny(..., today_fx)` `src/services/currency.py:72-87`) receive `ctx.usd_cny_today()`
  until their own workstream replaces them.

### A4. `convert(amount, native, date, to)`

```python
@dataclass(frozen=True)
class Conversion:
    amount: Optional[float]      # in `to`; None when unknown
    rate: Optional[float]        # `to` per 1 `native` actually applied; 1.0 for identity
    rate_date: Optional[date]    # observation date (the older of the two legs for a cross rate)
    source: Optional[str]        # fx_daily.source, "identity", or "FRED:…×…" for a cross rate
    reason: Optional[Literal["missing_rate", "missing_native", "unsupported_currency"]]

def convert(db, amount, native: str, on: Optional[date], to: str, *, ctx=None) -> Conversion
def cross_rate(db, native: str, to: str, on: Optional[date], *, ctx=None) -> Conversion   # amount=1
```

| Case | Result |
|---|---|
| `amount is None` | `Conversion(None, …, reason="missing_native")` |
| `native == to` | identity: `amount` returned **unchanged** (no multiply by 1.0), `rate 1.0`, `source "identity"` |
| `USD → CNY` | `amount × r`, `r = USDCNY` |
| `CNY → USD` | `amount ÷ r` (a division, not × (1/r)) |
| `HKD → CNY` | `amount × HKDCNY` |
| `HKD → USD` | `amount × HKDCNY ÷ USDCNY`, both legs at `on`; either missing → `missing_rate` |
| `on` given | each leg `fx.rate(db, pair, on)` (5-day lookback; memoised through `ctx` when given) |
| `on is None` | "today": each leg is `ctx.today_rate(pair)` when `ctx` is given, else `fx.latest(db, pair)` |
| any leg unknown | `Conversion(None, None, None, None, "missing_rate")`; never 0, never a fallback |
| `native` or `to` not in CNY/USD/HKD | `reason "unsupported_currency"` |

- `convert` itself **never** uses the configured fallback. Only `ctx.usd_cny_today()` does, in the CNY view
  with no stored row, and only for the existing float P&L paths (A2). A converted field in R is `None`
  with its reason when its rate is unknown.
- No rounding inside `convert`; routes round output fields to 2 dp as today.
- **Native first.** A figure in R is always derived from the native amount: a USD asset in the USD view
  is its native value (identity), never `market_value_cny ÷ r`. A CNY asset in the USD view is its CNY
  value ÷ `r`. Converting a CNY figure of a USD asset back to USD with a second rate is forbidden: it is
  the two-sources failure (memory "Two-sources signature bug").
- Values of current holdings rows use the rate the row carries (`holdings.fx_rate`, `fx_date`,
  `native-values.md` A1) when converting their CNY value; P&L "today" terms use `ctx.today_rate`. After a
  sync both are the same rate (checked on the mirror 2026-11-22: every current USD row carries the newest
  stored USDCNY row). If they differ, the response's `problems` (where the endpoint has one) gets
  `mixed_valuation_rates`, as in `fx-effect.md` A1.

### A5. One rate everywhere (WS-5r; BACKLOG P9(b))

**Rule.** On any request or job path, "today's USD/CNY rate" is `ctx.today_rate("USDCNY")`: the newest
stored row, one value per request, the same value the response's envelope reports. Nothing on a request
path calls the live chain. Writers keep the live capture (`fx.capture_live`, `resolve_run_rates`) and the
market refresh revalues current rows at the same stored row (`src/market_data/service.py:108-120`), so the
stored rate, the holdings rows and every page agree after a sync or refresh.

Today the engine already reads the stored row (`engine.py:88-101`), while the callers below reach the
live chain through `get_today_usd_cny_rate()` (`currency.py:29-35` → `CurrencyConverterService.get_latest_rate`
→ yfinance, Google Finance, config; process-cached per day, `currency_converter.py:136-199`). Between
syncs the two differ by the drift since the last capture.

| # | File:line | Today | Change | Session |
|---|---|---|---|---|
| 1 | `src/services/pnl/engine.py:29, 88-101` | stored row, else live chain | `ctx.usd_cny_today()`; drop the `get_today_usd_cny_rate` import | r1 |
| 2 | `src/api/routes/performance.py:17` | import kept only for test patching (`noqa: F401`) | remove; parity tests seed `fx_daily` instead | r1 |
| 3 | `src/financial_analysis/attribution.py:16, 156` (Brinson) | live chain | `ctx.usd_cny_today()` (function gains `ctx`) | r1 |
| 4 | `src/services/portfolio_semantics.py:135-139, 218` (`fetch_wealthos_active_holdings`) | engine's stored rate, but **value-based** lifetime `(market_value − cost) + realized` | price-based: the engine record's unrealized + realized (`calculate_unrealized_pl_values`, `src/services/pnl/pnl_math.py:20-64`), the `fx-effect.md` A6 rule; cash and balance-only branches unchanged | r1 |
| 5 | `src/services/context_generator.py:24, 200, 281, 949` (AI-context export) | live chain ×3 | one `ctx = context_for_job(db)` per export; the three sites use `ctx.usd_cny_today()` | r1 |
| 6 | `src/services/compass_allocation.py:7, 90` (pending-trade overlay) | live chain | `ctx.usd_cny_today()` | r1 |
| 7 | `src/services/value_trap.py:47, 131-137, 354` | wrapper `today_usd_cny_rate()` over the live chain | delete the wrapper; the scan takes `ctx` (default `cny_context(db)`) | r1 |
| 8 | `src/services/loss_review_loop.py:184` | `_vt.today_usd_cny_rate()` | `ctx.usd_cny_today()`; `None` when no rows (unchanged) | r1 |
| 9 | `src/services/north_star_flows.py:48, 614, 832, 871, 954, 1037, 1167, 1286, 1326` | live chain ×8 (`_amount_to_cny` `:196`) | one context per public function; `ctx.usd_cny_today()` | r2 |
| 10 | `src/services/rsu_contributions.py:67, 152, 398` | live chain ×2 (`_amount_to_cny` `:116`) | `ctx.usd_cny_today()` | r2 |
| 11 | `src/services/rsu_realized_gains.py:72-100, 162` | live chain; `_fx_source` detects the fallback by comparing with `get_default_usd_cny_rate()` | rate and label from `ctx.today_rate()`: `fx_rate_source` = `"stored fx_daily {date} ({source})"`, `fx_rate_is_fallback` = `basis == "config_fallback"`; the explicit `--fx-rate` path unchanged | r2 |
| 12 | `src/financial_analysis/xirr.py:6, 149` (`calculate_portfolio_xirr`, also run by the integrity gate `src/validation/data_integrity_gate.py:1204`) | live chain | `fx.latest(db, "USDCNY")` → config fallback with a WARNING (it is a check path, no request context) | r2 |
| 13 | `src/services/currency.py:29-35` | the compatibility wrapper (`fx-rate.md` A4) | **deleted** once rows 1-12 are done; remove it and `src/services/currency.py` from the verify.sh allowlist | r2 |

Same rule, already compliant (no change): the Returns flow path (`flow_rules.py:341`, dated
`fx_cny_per_native`), `pnl/bridge.py:136-150` (takes `fx_today` from the engine), `fx_effect/` (dated
`fx.rate`), `ai_advisor/fx_context.py:130`, `market.py`, `valuation.py:225`, `sync_audit.py:182-183`,
`run_reader_validation.py:315-316`, `reference_export.py:356-359` (all `fx.latest` or `fx.rate`).

**Out of scope for WS-5r (semantics unchanged; only the rate source moves):** RSU realized gains still
apply one rate to all months (`rsu_realized_gains.py:59`); RSU and North Star contributions and portfolio
XIRR still value historical USD amounts at today's rate. Dated rates for those are WS-5c (returns) and
WS-5d (contributions, North Star) per ADR-030 §4.

**Tests that patch the live wrapper.** 24 test files patch `get_today_usd_cny_rate` or
`today_usd_cny_rate` (51 patch sites; `grep -rln "today_usd_cny_rate" tests/`). Each moves to one of:
seed a `fx_daily` row with `tests/services/money/_fx_helpers.py`, or a new fixture
`pinned_today_rate(monkeypatch, rate, as_of)` in the same helper that patches
`reporting.ReportingContext.today_rate`. Patching `engine.get_today_usd_cny_rate`
(`tests/api/test_performance_summary_engine_parity.py:260-261` and the other parity tests) is replaced by
seeding the row. A parity test whose expected value was built from a patched live rate keeps its number
when the seeded row has the same rate.

**Expected numerical effect.** On the pages of rows 3-12 the CNY figures of USD amounts move by the gap
between the live quote at request time and the newest stored row; right after a sync or market refresh the
gap is zero. Row 4 also changes `lifetime_pl` for USD assets from value-based to price-based (the WS-3b
change for the other P&L endpoints, `fx-effect.md` A9 item 11). The worker reports before/after on a copy
of the mirror in `output/dcy/` as percentages only.

### A6. Tier A endpoints (WS-5a wires the envelope with `usd=False`; WS-5b converts)

| # | Endpoint | File:line | Body | Main service | `*_cny` output names (rename before `usd=True`) |
|---|---|---|---|---|---|
| 1 | `GET /dashboard/kpi` | `src/api/routes/data.py:74` | object | inline SQL net worth | none |
| 2 | `GET /dashboard/allocation` | `data.py:321` | **array** (headers only) | inline SQL | none |
| 3 | `GET /compass/report` | `data.py:389` | object | inline (targets, drift) | none |
| 4 | `GET /wealthos/summary` | `data.py:456` (calls #6 at `:463-473`) | object | `get_performance_summary` | `remaining_cost_basis_cny` |
| 5 | `GET /wealthos/assets` | `data.py:499` | object `{assets, non_rebalanceable_assets}` | `src/services/pnl/wealthos.py:82` | none |
| 6 | `GET /performance/summary` | `src/api/routes/performance.py:174` | object | P&L engine, `bridge.usd_flow_fx_effect` | `fx_effect_cny` (removed in Phase 2, `fx-effect.md` A6) |
| 7 | `GET /performance/gains` | `performance.py:237` | object | P&L engine | `invested_cny` |
| 8 | `GET /performance/by-class` | `performance.py:373` | object | P&L engine | `invested_cny` |
| 9 | `GET /performance/movers` | `performance.py:730` | object | price-ratio movers | `pl_impact_cny` |
| 10 | `GET /performance/lifetime-bridge` | `performance.py:967` | object | `src/services/pnl/bridge.py` | 14 names (`amount_cny`, `net_cny`, `fx_cny`, …) |
| 11 | `GET /compass/summary` | `src/api/routes/compass.py:87` | object | drift, KPIs | none |
| 12 | `GET /compass/allocation` | `compass.py:217` | array, or object with `include_pending` | `compass_allocation.py` | `provisional_delta_cny` |
| 13 | `GET /performance/fx-effect` | `src/api/routes/fx_effect.py:21` | object (has `reporting_currency`) | `src/services/fx_effect/` | `value_cny`, `value_end_cny` (renamed in WS-5b-3a, `fx-effect.md` A10.8) |
| 14 | `GET /performance/fx-effect/series` | `fx_effect.py:40` | object | same | as #13 |

Not Tier A (their workstream wires them): `/performance/history`, `/performance/returns`,
`/performance/risk-metrics`, `/risk/*` (WS-5c); `/attribution/*`, `/north-star/*`, `/analytics/goals*`,
`/analytics/projection*`, `/forecast/*` (WS-5d); `/balance-sheet/*`, `/income-expense/*`, audits, loss and
value-trap reviews, decisions, `/compass/markdown`, AI context and exports (WS-5e). `/market/fx-rate`
and `/valuation/macro` report rates, not money: no envelope.

Which of these rows WS-5b flips, and in which session, is set by §A9 item 1 (two rows move to WS-5c).
The output renames are in `docs/api-specs/field-renames-cny.md` A3.

### A7. Per-kind rules (ADR-030 §4) as conversions

| Kind | In R, with this layer |
|---|---|
| Current value, allocation, net worth | Σ over current rows of: row currency = R → native; else `market_value` (CNY, at the row's own rate) → R at `ctx.today_rate` (the identity when R = CNY). Parity: `NW_USD × r = NW_CNY` for the same sync when every foreign row carries `r` (acceptance 5) |
| Asset cost, realized, unrealized | price effect = native gain × `to_r(1, native, on=None)`; plus the currency-effect line for positions whose native ≠ R (fx-effect engine generalised to R in WS-5b) |
| Net-worth history, TWR / XIRR, risk | each month-end value and each flow at its own date's rate into R (`ctx.rate(pair, on)`); WS-5c |
| Monthly attribution | computed per currency; `attribution_monthly` keyed by `reporting_currency`; WS-5d |
| Contributions, income and expense, balance sheet | workbook CNY ÷ dated rate, or the `_USD` sibling column directly; WS-5d/5e |
| Goals, forecast | `target_currency`; projection in R at `ctx.today_rate`, stated on the page; WS-5d |
| Transactions, trade log, prices | native, never converted |
| Owner-entered CNY amounts | stored as entered; shown converted at the entry date's rate (`convert(..., on=entry_date)`) |
| LLM cost | USD, not portfolio money; never converted |

### A8. What changes for the CNY default

Nothing numerically in WS-5a. `cny_context` serves CNY; `to_r` with `native == "CNY"` is the identity and
returns the amount object unchanged; USD amounts keep going through the existing float paths with
`ctx.usd_cny_today()`, which in WS-5a is not yet wired into them (WS-5r does that). The only visible change
in WS-5a is the envelope (`reporting-currency.md` A5). WS-5r changes CNY figures by the live-vs-stored gap
only (A5 "Expected numerical effect").

### A9. Amendment 2026-11-22 (b): rules for WS-5b

**Status:** Accepted 2026-11-22. Proposed by the Fable planner while writing the WS-5b brief (A6 and A7
left these open); the lead accepted items 1–7 and 9 (item 1: `/wealthos/summary` and
`/performance/lifetime-bridge` move to WS-5c). The owner ruled item 8: `/dashboard/allocation` reads live
holdings at request time in both currencies. The owner also ruled that renamed fields keep no old alias
(`field-renames-cny.md`).

1. **Tier A rows per session.** WS-5b flips 11 `MONEY_ENDPOINTS` rows in sessions 1–2:
   `/dashboard/kpi`, `/dashboard/allocation`, `/compass/report`, `/compass/summary`, `/compass/allocation`
   (both shapes), `/performance/movers` (session 1); `/performance/summary`, `/performance/gains`,
   `/performance/by-class`, `/wealthos/assets` (session 2). Session 3 flips `/performance/fx-effect` and
   `/series` once `fx-effect.md` has its "currency effect in R" amendment (item 5). **Two rows move to
   WS-5c:** `/wealthos/summary` (its body embeds `account_returns`, the account TWR and XIRR, and
   `annualized_return` = `mwr_xirr`, `src/api/routes/data.py:491-499`: Tier B figures) and
   `/performance/lifetime-bridge` (it reconciles the Overview lifetime with Returns month-end values and
   dated flows, `src/services/pnl/bridge.py:180-307`). Until they flip they answer CNY with
   `endpoint_not_converted`. `/wealthos/summary` passes its own context (`usd_ready` false, so CNY) into
   `get_performance_summary` (`data.py:475-481`), so a USD request to it still computes CNY there.
   Line corrections to A6 (as of `9020c327`): `data.py:75, 323, 392, 462, 507`; `performance.py:173, 237,
   374, 733, 971`; `compass.py:88, 219`. `/compass/report` is an **array** body (headers only, as the
   registry says) and has no frontend caller.
2. **Aggregates.** Every total in R is the sum of per-row (or per-asset) figures in R, never a CNY total
   ÷ `r`. A current holdings row in R: `currency` = R → `market_value_native`; else `market_value` (CNY) →
   R with `ctx.to_r(x, "CNY")` (today). A row whose currency is R but whose `market_value_native` is NULL
   (and `market_value` ≠ 0) has an unknown value in R: an aggregate that includes it is `null` with a
   sibling `<field>_reason: "missing_native"` (the `holdings_native_value_consistency` check keeps this from
   happening). In the CNY view the SQL result and every value are unchanged (identity).
3. **A P&L record in R** (A7 row 2 made concrete). Per `AssetPnL` (`src/services/pnl/models.py:82-160`), in
   the USD view; the CNY view is the identity:

   | Field | Asset's currency = R (a USD asset) | Any other asset (CNY, HKD) |
   |---|---|---|
   | market value | Σ `market_value_native` of its current rows | `market_value_cny` ÷ `r` |
   | cost basis | native: `quantity × cost_price_unit` (cash: = market value) | `cost_basis_cny` ÷ `r` |
   | unrealized | native gain (second value of `calculate_unrealized_pl_values`, `src/services/pnl/pnl_math.py:20-64`) | `unrealized_cny` ÷ `r` |
   | realized | `realized_native` when `realized_currency` = R, else `realized_cny` ÷ `r` | `realized_cny` ÷ `r` |
   | lifetime | unrealized + realized in R (same null contract as `lifetime_cny`) | same |
   | invested (`invested`, WealthOS `invested`) | native (`invested_native`, or native cost) | the CNY figure ÷ `r` |
   | manual override (`manual_asset_pnl.cost_basis_cny`, `realized_pnl_cny`) | the entered CNY amount → R at its entry date, `COALESCE(as_of_date, CAST(updated_at AS DATE))` (`ctx.to_r(x, "CNY", on=entry)`); a missing rate → that field `null`, reason `missing_rate` | same |

   `r` is the request's today rate (`ctx.today_rate("USDCNY")`), the rate the engine already used for the
   CNY figures (`ctx.usd_cny_today()`). Identity used as a test: for every asset and every price-based field,
   figure in USD × `r` = the CNY figure to the cent; the exceptions are the market value of a USD asset
   whose row rate differs from `r` (native first, A4) and manual overrides.
4. **Ratios and percentages** are computed from the R figures of the same response, never copied from the
   CNY view. What follows (each a test on synthetic data):
   - **Price-based ratios** (`unrealized_pct`, `return_pct`, `unrealized_pl_pct`, `lifetime_return_pct`,
     WealthOS `ret`) equal the CNY view to rounding: numerator and denominator are at the same today rate.
     Manual overrides are the exception.
   - **Shares of value** (`weight_pct`, `current_pct`, `drift_pct`, `drift_index`, allocation shares and
     the Compass `status` they decide) equal the CNY view when every foreign row carries today's rate (true
     right after a sync, A4) and differ by the row-vs-today gap otherwise. Targets and tolerances are owner
     percentages: unchanged.
   - **Per-asset XIRR** (`xirr_pct`, `xirr_under_one_year`) is computed on native flows
     (`src/services/asset_xirr.py:82`, `src/services/pnl/return_measures.py:26-41`): a price-only figure
     (ADR-007), **identical in both views, not converted**.
   - **Movers `pct_change`** per asset is a price ratio: unchanged. A group's `pct_change` is recomputed from
     its R impacts (`src/api/routes/performance.py:905-930`).
   - Account TWR / XIRR and risk are WS-5c; after item 1 no WS-5b-flipped body carries them.
   - `pct()`'s `|denominator| < 1 → None` guard (`return_measures.py:44-48`) applies to R amounts as is.
5. **Currency-effect fields in the USD view.** ~~Until session 3, `fx_effect` and `total_including_fx` on
   summary, gains, by-class and WealthOS assets (`fx-effect.md` A6) are `null` with
   `fx_effect_reason: "currency_effect_not_converted"` in the USD view (unchanged in CNY).~~ Replaced in
   WS-5b-3a by `fx-effect.md` **A10.9**: the fields are computed in R; the interim reason is gone. Never the CNY
   figure ÷ `r`: a CNY reader's currency effect is not a USD reader's. For a USD reader the USD positions
   have effect 0 and the CNY positions carry it (ADR-030 §3, "Positions in the reporting currency have
   currency effect 0"), so the exposure becomes "every position whose native ≠ R": the CNY holdings and
   CNY workbook balances. That is a design step for `fx-effect.md` (amendment "currency effect in R", to
   write before session 3), not a conversion.
6. **CNY constants.** A constant stated in CNY that decides a status or filter on an endpoint served in R
   is converted at today's rate. None was found on the rows of item 1 (the bridge's
   `UNEXPLAINED_THRESHOLD_CNY` and `ITEM_MIN_CNY`, `bridge.py:55-56`, move with it to WS-5c).
7. **Fields that name a currency** report the served R: Compass allocation rows' `currency`
   (`src/services/compass_allocation.py:199-244, 312, 360`) and the fx-effect body's `reporting_currency`
   (`src/services/fx_effect/engine.py:159, 219`; otherwise `with_envelope` raises `EnvelopeCollision`).
   A per-asset `currency` or `pnl_currency` keeps the asset's own currency.
8. **`/dashboard/allocation` in the USD view.** The CNY view reads `current_allocations`, per-class CNY sums
   written at sync time (`src/sync/allocation_sync.py:40-82`; `data.py:331-337`), which has no per-row
   currency, so native first is impossible from it. The USD view aggregates current holdings at request
   time per item 2, grouped as `allocation_sync` groups (`asset_registry.asset_class` by inner join,
   `'Unclassified'` when NULL), returning the **same `name` values** (raw `asset_class`) and the same
   `map_class` filter (`data.py:381-388`). Consequence: between a market refresh and the next sync the two
   views differ by the refresh's price moves as well as the rate. **Open for the owner:** read holdings at
   request time in both views (recommended; the CNY view then moves by the refresh drift since the last
   sync, and `/dashboard/kpi` and this card agree again) or keep the stored table for CNY.
9. **Pending trades** (the Compass overlay, `compass_allocation.py:72-103`): the native trade amount → R
   at today's rate, `ctx.to_r(native_amount, trade_currency)`, replacing `× ctx.usd_cny_today()`
   (`:89-94`) in the USD view; a hypothetical trade has no date of its own. CNY view unchanged.

---

## Section B: Usage (WS-5b onward)

```python
@router.get("/performance/gains")
async def get_gains(..., db=Depends(get_db), ctx: ReportingContext = Depends(reporting_context(usd=True))):
    data = build_gains(db, ..., ctx=ctx)            # service fields computed through ctx.to_r / native first
    return with_envelope(data, ctx)
```

A service that needs a dated amount: `ctx.to_r(amount, "USD", on=trade_date)`; unknown → the field is
`None` with `*_reason: "missing_rate"`. Never `amount * 7.0`, never `amount * ctx.usd_cny_today()` for a
**dated** amount.

---

## Section C: Tests (acceptance)

Temp DBs (`tests/_db_isolation.py`), `fx_daily` rows from `tests/services/money/_fx_helpers.py`, synthetic
numbers, the live fetchers patched to raise (proves "no network").

1. **convert, worked example (ADR-030 §3):** rows USDCNY 7.30 on 2025-01-02 and 6.60 on 2026-11-20:
   `convert(db, 10000, "USD", 2025-01-02, "CNY").amount == 73000.0`; today → 66000.0;
   `convert(db, 66000, "CNY", None, "USD").amount == 10000.0`.
2. **Identity exactness:** `convert(db, x, "CNY", d, "CNY").amount is x` for a float and a `Decimal`.
3. **Cross rate:** HKDCNY 0.85 and USDCNY 6.80 on D → `convert(db, 100, "HKD", D, "USD").amount == 100 × 0.85 / 6.80`;
   HKD leg missing → `missing_rate`.
4. **Unknown:** no row within 5 days → `amount None`, `reason "missing_rate"`; `amount None` → `missing_native`;
   `"EUR"` → `unsupported_currency`. No result is 0 or 7.0.
5. **Today's rate:** rows on D−1 (official) and D (live) → `ctx.today_rate()` is D's row, `basis "stored"`;
   only a row 9 days old → `basis "stale"`; empty table, CNY view → `config_fallback`, `date None`;
   empty table, `build_context(choice USD, usd_ready=True)` → served CNY, `reason "rate_unavailable"`.
6. **Memo:** 100 `ctx.rate("USDCNY", D)` calls issue one SQL query (count `db.execute`).
7. **Parity:** a synthetic portfolio (USD rows at rate r, CNY rows) → `NW_USD × r == NW_CNY` to the cent.
8. **One rate (WS-5r), per row of A5:** with one stored row 6.60 and the live chain patched to return
   7.77 and record calls: each moved function computes with 6.60 and the live chain records **zero**
   calls; `/performance/summary`, `fetch_wealthos_active_holdings`, the compass pending overlay, Brinson
   and the AI-context export report or use the same rate as the envelope's `fx_rate`.
9. **Price-based semantics (A5 row 4):** a USD asset whose row rate is 6.80 with today's stored rate 6.60:
   `lifetime_pl` = (price − cost) × qty × 6.60 + realized, not `market_value − cost × 6.60 + realized`.
10. **Guard:** after WS-5r `scripts/.allowlist-live-rate.txt` is empty and `get_today_usd_cny_rate` no
    longer exists (`hasattr(src.services.currency, "get_today_usd_cny_rate") is False`).

## Validation Checklist

- [ ] `convert.py`, `reporting.py` under 400 lines; `fx.py` not grown
- [ ] WS-5a: no number changes (`reporting-currency.md` C6)
- [ ] WS-5r: A5 rows 1-13 done, allowlist empty, 24 test files moved off the live wrapper, before/after percentages in `output/dcy/`
- [ ] `--check-integrity` 18/18 before and after (row 12 touches a check path); `./dev.sh verify --full` green
