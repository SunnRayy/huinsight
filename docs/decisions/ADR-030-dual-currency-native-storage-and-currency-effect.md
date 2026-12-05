# ADR-030: Dual Currency — Native Storage, Dated Rates, Currency Effect

**Date:** 2026-11-17
**Status:** Accepted (decisions D1–D9 settled by the owner, 2026-11-17)
**Deciders:** Owner, Claude Code (Lead)
**Program:** DCY — `docs/archive/2026-11-17-dual-currency-program.md` (source of truth for the design)
**Specs:** `docs/api-specs/fx-rate.md` (WS-1), `docs/api-specs/native-values.md` (WS-2),
`docs/api-specs/fx-effect.md` (WS-3, WS-4); Phase 2: `docs/api-specs/reporting-currency.md`,
`docs/api-specs/money-conversion-layer.md` (amendment 2026-11-22)

---

## Context

The US dollar fell from about 7.3 to about 6.6 CNY while the owner held USD assets. That loss is
real in net worth and in account TWR, but no screen names it, and asset P&L leaves it out by design
(ADR-007). The owner also wants the whole app switchable between CNY and USD. The 2026-11-17 audit
(plan §1) found that the system cannot do either honestly today:

- **One live rate is all it has.** `get_historical_rate` ignores its date and returns today's rate
  (`src/data_manager/currency_converter.py:79-165`). Dated rates exist only in three partial places:
  `fx_daily` (FRED `DEXCHUS`, 38 rows from 2026-08-31, read only by the Returns flow path,
  `src/financial_analysis/fx_daily.py`), the rates recorded on `investment_external_flows`, and the
  owner's workbook month-end `USD Rate` (from 2023-09). The literal 7.0 fallback appears in about 17
  places (listed in `fx-rate.md` §A5).
- **Neither the native value nor the rate is stored.** `holdings.market_value` is CNY (AGENTS.md Rule 2),
  converted at whatever live rate applied when the row was last written. The price refresh
  (`src/sync/dsa_sync.py:263-297`) rewrites superseded snapshot rows with the latest price and the
  current rate, so old rows are not historical values and one net-worth sum mixes rates from
  different days.
- **Calculations disagree about the rate.** Asset P&L uses today's rate (ADR-007); the summary's
  value-based unrealized subtracts a cost at today's rate from a value at the refresh-day rate
  (`src/services/pnl/engine.py:200-203`, `src/services/pnl/aggregate.py:66`); Monthly Attribution values
  trades at today's rate (`src/services/attribution.py:71-78`) and hides the currency move inside
  "price effect" and "residual". Account TWR / XIRR already use dated rates.
- **The frontend toggle is display-only.** It divides CNY figures by today's rate
  (`ux-command-center/src/context/useCurrency.tsx`), which gives wrong USD history and unchanged
  percentages.

---

## Decision

### 1. Seven principles (plan §2.1)

1. **Native is the truth.** Every valued row keeps its native amount, the rate applied and that rate's
   date. A CNY (or USD) figure is `native × rate(valuation date)`; it can be re-derived, never guessed.
2. **One rate service.** `rate(pair, date)` reads one table (`fx_daily`); "today" is the newest row.
   No literal rates anywhere else (the configured fallback in `config/settings.yaml` is the only
   exception, and it is never presented as a measurement).
3. **One rate per sync.** Every USD or HKD row written in a sync uses the same rate, recorded on the sync.
4. **Old snapshots are not restated.** A superseded holdings row keeps its own price and rate.
5. **Asset P&L stays "price only"; currency is its own line.** Total = price effect + currency effect,
   exactly, in either reporting currency.
6. **The backend computes in the reporting currency.** The frontend formats; it never converts (Phase 2).
7. **Unknown is unknown.** A missing rate or native amount yields `null` with a reason, never a
   fallback number presented as a measurement (failure class #7, AGENTS.md Rule 12).

### 2. Storage (additive only)

| Store | Change | Spec |
|---|---|---|
| `fx_daily (date, pair, rate, source)` | Single rate store. Pairs `USDCNY`, `HKDCNY`. Official rows from FRED (`DEXCHUS`; HKD/CNY = `DEXCHUS ÷ DEXHKUS`) from 2019-10-25; a `live:*` row for today, replaced when the official row for that day arrives. Lookup = newest row on or before the date, at most 5 days back. ~730 rows a year, no pruning. | `fx-rate.md` |
| `holdings` | `market_value_native DECIMAL(20,2)`, `fx_rate DECIMAL(20,10)`, `fx_date DATE`. `market_value` stays CNY (Rule 2 unchanged). Invariant: `|market_value − market_value_native × fx_rate|` within rounding. | `native-values.md` |
| `config/fx_exposure.yaml` | Which CNY-stored workbook rows are USD or HKD exposure, with the payload column that carries the native amount; which CNY funds are "not included" (QDII). Config, not schema. | `native-values.md` §A4 |
| `sync_metrics_log.metrics` | `fx_used` (the rate of the sync) and `fx_snapshot` (native exposure at the sync). JSON keys, no migration. | `native-values.md` §A3, `fx-effect.md` §A2 |
| `attribution_monthly` | `fx_effect` column; the pre-DCY table archived once before the first recompute (D5). | `fx-effect.md` §A6 |
| `user_profile.reporting_currency` | Phase 2 only (D7); nullable, NULL = CNY (amendment 2026-11-22, item 1). | `reporting-currency.md` A1 |

### 3. The currency-effect identity (plan §2.3)

For one position or account in native currency N, reporting currency R, between dates t0 and t1,
with `r(t)` = units of R per unit of N, native values `V0`, `V1`, and native flows `F_i` into the
position on dates `t_i` (buys and money in positive, sells and money out negative):

```
Total change in R  =  V1·r(t1) − V0·r(t0) − Σ F_i·r(t_i)
Price effect       =  (V1 − V0 − Σ F_i) · r(t1)
Currency effect    =  V0·(r(t1) − r(t0))  +  Σ F_i·(r(t1) − r(t_i))
Total              =  Price effect + Currency effect          (exact, no residual)
```

- **Sign convention:** a positive currency effect is a gain in the reporting currency. For a CNY
  reader a falling dollar gives a negative number.
- **Relation to the existing FX line.** With t0 before the first USD flow (V0 = 0), the account-level
  currency effect equals **minus** `usd_flow_fx_effect` (`src/services/pnl/bridge.py:136-150`, shown as
  `fx_effect_cny` on `/performance/summary`), which is defined as "flows at their dated rate minus the
  same flows at today's rate". The two use different rate sources for `r(t_i)` (D1 rate vs the rate
  recorded on each flow); the difference is reported, not hidden (`fx-effect.md` §A5).
- **Price effect is the ADR-007 figure**: native gain converted at the end rate. No existing asset
  P&L number changes in Phase 1.
- **Positions in the reporting currency** have currency effect 0. CNY funds that hold foreign assets
  (QDII) are **not split**; their CNY value is shown as "not included".
- **Account level** uses dated external flows (`investment_external_flows`). **Asset level** uses that
  asset's trades at trade-date rates. **USD cash in a broker account** is the remainder: account
  effect − Σ asset effects.
- **Workbook balances** (USD deposits, USD bonds, the HKD deposit) are monthly balances without flows.
  Their effect per month is `V_start·Δr + (V_end − V_start)·Δr/2`, labelled an estimate.
- **Worked example (tests):** $10,000 bought at 7.30, price unchanged, rate now 6.60 →
  price effect ¥0, currency effect −¥7,000, total −¥7,000. In the USD view all three are 0.

### 4. Reporting-currency rules (plan §2.5, Phase 2)

| Kind of number | In reporting currency R |
|---|---|
| Current value, allocation, net worth | native × `rate(native→R, valuation date)` |
| Asset cost, realized, unrealized | native × today's rate (price effect), plus the currency-effect line for positions whose native ≠ R |
| Net-worth history, account TWR / XIRR, risk | month-end native values and dated flows, each at its own date's rate into R (USD view is a true USD-investor return) |
| Monthly attribution | computed per currency; `attribution_monthly` keyed by `reporting_currency` |
| Contributions, income and expense, balance sheet | workbook CNY columns ÷ dated rate for the USD view; `_USD` sibling columns used directly where they exist |
| Goals, forecast | target keeps its own currency (`target_currency`, D6); projection runs in R with the rate held at today's level, stated on the page |
| Transactions, trade log, prices | always native, with the currency shown |
| Owner-entered CNY amounts | stored as entered with their currency; displayed converted at the entry date's rate |
| LLM cost | USD, not portfolio money |

---

## Consequences

**Positive:**
- The currency loss becomes a named, reconciled number; asset P&L keeps its meaning.
- Every stored CNY figure can be re-derived from native × rate; a missing rate shows as unknown.
- Superseded snapshot rows stop being rewritten, so history in holdings stops degrading.
- Phase 2 can switch currency in the backend because the native amounts and dated rates exist.

**Negative / Trade-offs:**
- Net worth moves slightly once all USD rows share one rate per sync (D4); reported at WS-2.
- Summary unrealized P&L changes from value-based to price-based (documented before/after at WS-3).
- Past Monthly Attribution figures change: trades move to transaction-date rates and the currency
  move leaves "price" and "residual" (D5).
- A live rate is replaced by the official fix a few days later, so a figure can shift by a few yuan.
- Workbook balances give an estimate only; QDII funds stay unsplit.
- Rates before 2023-09 have no owner record to check against; the official series is the only source.

**Neutral / Future work:**
- Phase 2 (release 0.5.0) builds the reporting-currency switch on these foundations (plan §2.5, WS-5–7).
- `config/fx_exposure.yaml` names owner accounts: the public export must replace it with a synthetic example.

---

## Alternatives Considered

| Alternative | Reason Not Chosen |
|---|---|
| Fold the currency effect into asset P&L (value at today's rate − cost at dated rates) | Re-creates the ADR-007 SGOV −86% failure: an FX move reads as an investment gain or loss, and the price effect becomes uninterpretable. D3 chose a separate line. |
| Keep and extend the display-only toggle | It divides CNY figures by today's rate, so USD history and USD returns are wrong; percentages cannot change. It must be replaced, not extended. |
| Store per-currency market values (`market_value_cny`, `market_value_usd`) | Two stored numbers for one fact (the two-sources failure class); every writer must keep both in step. Native + rate + date stores one fact and derives the rest. |
| Use the workbook month-end rate as authoritative | Monthly only, from 2023-09 only, and owner-entered. D1 chose the daily market rate; the workbook rate is a reference with a difference shown above 0.5%. |
| Fallback to a constant (7.0) when no rate is known | A fabricated default shown as a measurement (failure class #7). Unknown stays unknown. |

---

## Supersedes / amends

- **ADR-007** (native-currency P&L): its decision stands (price-only asset P&L at today's rate). Its
  deferred "separate FX-P&L attribution" is what this ADR builds. Its "no historical FX is used" is
  amended: dated rates are used for the currency effect and for attribution, never inside asset P&L.
- **ADR-024** (Monthly Attribution): the known limitation "historical FX uses the current USD/CNY
  rate" is removed; trade, income and transfer terms use dated rates and `fx_effect` is split out.
- **Owner ruling 2026-10-23** ("historical FX for USD P&L: today's rate", formerly in BACKLOG
  "Decided, not doing"): replaced by D3 below. Asset P&L still uses today's rate; the dated-rate
  effect is a separate line.
- **ADR-029** (one provider per series): applied to rates. `fx_daily` holds one row per day and pair;
  official FRED rows supersede live quotes for the same day and are never mixed within a day.

---

## Settled decisions (the owner, 2026-11-17)

| # | Decision | Settled |
|---|---|---|
| D1 | Authoritative rate | The system's daily market rate. The workbook's month-end rate is reference only; workbook CNY totals stay as entered, and a difference over 0.5% is shown. |
| D2 | USD exposure | Broker accounts, vested RSU, USD deposits, USD bonds; the HKD deposit as HKD. CNY funds holding US assets (QDII) are shown as "not included". |
| D3 | How currency is shown | A separate line for currency gain or loss, with a combined total. Each asset's own P&L stays "price only"; no existing P&L number changes. |
| D4 | Net worth moves slightly once all USD holdings share one rate per sync | Accepted; before/after reported at WS-2, stop if over 1% unexplained. |
| D5 | Past Monthly Attribution figures change | Accepted; the old table is archived first. |
| D6 | Goal in the USD view | A goal carries its own currency (`target_currency`, default CNY). |
| D7 | Where the currency choice is saved | Profile (same on cloud and local, used by scheduled briefs). Lead's recommendation; the owner did not object. Reversible. |
| D8 | Periods for the currency effect | This month, year to date, 1 year, all time, since last sync. Lead's recommendation. |
| D9 | AI Advisor and currency | Facts in the context (rate, change, exposure, effect); no hedging advice in the prompt. Lead's recommendation. |

---

## Amendment 2026-11-22: Phase 2 plumbing (D7 as specified) and Phase 1 contract changes

**Status:** Accepted 2026-11-22. Proposed by the Fable planner; the lead accepted items 2–4 and 6–9; the owner ruled
item 5 (configured fallback in the CNY view, labelled), stale rates (a row older than 5 days is still used,
labelled `stale`) and item 1's UI (the existing sidebar and Settings currency controls, saved to the
profile; the browser value carries over once). Items 1–3 build
D7; items 4–9 change the Phase 1 contract. Specs: `docs/api-specs/reporting-currency.md` (WS-5a),
`docs/api-specs/money-conversion-layer.md` (WS-5a, WS-5r, WS-5b).

1. **D7 storage.** `user_profile.reporting_currency VARCHAR`, nullable, no default, no data step
   (migration V216, the `language` precedent of V89). NULL means never chosen and resolves to CNY. Read
   and written through `GET/PUT /settings/reporting-currency`. Not in `settings.yaml`: no
   deployment-level default.
2. **Resolution order** for a request: `?currency=` → `user_profile.reporting_currency` → CNY. An invalid
   query value is a 422 (`ERR_REPORTING_CURRENCY`), never a silent fallback. Scheduled jobs use profile → CNY.
   The frontend adds `currency=` in `authFetch`/`createAuthSSE` once WS-6 sets it; until then requests send
   nothing and the profile decides.
3. **Pipeline stays CNY.** Sync phases, writers, stored tables, `sync_metrics_log` and integrity checks
   never take a reporting context; AGENTS.md Rule 2 is unchanged. Only read paths and generated text use R
   (attribution per currency is WS-5d's own change).
4. **"Today's rate" on read paths is the newest stored `fx_daily` row, one value per request.** No request
   or job path calls the live chain; only writers capture live quotes (sync, market refresh). This
   supersedes the `fx-rate.md` A4 "Compatibility" note: `get_today_usd_cny_rate()` and the `value_trap`
   wrapper are removed in WS-5r (21 calls in 10 files plus one import kept for test patching, listed in `money-conversion-layer.md` §A5),
   and verify.sh check `[l]` forbids new ones.
5. **Configured fallback on a read path** (an extension of principle 2's single exception): when no
   USDCNY row is stored at all, the **CNY view** may convert native "today" terms at the configured
   fallback, labelled `fx_basis: "config_fallback"` with `fx_as_of: null`, the same last tier and label
   as the sync's run rates. The **USD view** never uses it: the response is served in CNY with
   `reason: "rate_unavailable"`.
6. **Response envelope.** Every money-bearing response carries `reporting_currency`, `fx_rate`, `fx_as_of`
   (plan §2.5) plus `currency_meta` (requested currency and its source, rate source and basis, and why the
   served currency differs); array bodies carry the same in `X-Reporting-Currency`, `X-FX-Rate`,
   `X-FX-As-Of` headers.
7. **Half-converted is visible, never wrong.** An endpoint not yet converted to R answers in CNY and says
   `reason: "endpoint_not_converted"`; the frontend formats with the served currency. A `*_cny` output name
   is renamed (WS-5e list) before its endpoint may serve USD.
8. **Native first.** A figure in R derives from the native amount; a CNY figure of a USD asset is never
   converted back to USD with a second rate.
9. **Price-based lifetime extends to `portfolio_semantics.fetch_wealthos_active_holdings`**
   (`src/services/portfolio_semantics.py:218`, the AI advisor's per-asset view), the last value-based
   lifetime formula; same rule as `fx-effect.md` A6 and A9 item 11.

Unchanged: D1–D6, D8, D9; the currency-effect identity (§3); the reporting-currency rules (§4). The V214
archive drop still waits for the owner's OK (BACKLOG P9).

---

## References

- Plan: `docs/archive/2026-11-17-dual-currency-program.md` (audit §1, design §2, workstreams §3)
- `src/financial_analysis/fx_daily.py`, `src/data_manager/currency_converter.py`,
  `src/market_data/fetchers/yfinance_fetcher.py`, `src/services/currency.py`
- `src/sync/dsa_sync.py` (`_update_from_dsa`), `src/sync/phases/_ingest.py`, `src/sources/hooks/`
- `src/services/pnl/bridge.py` (`usd_flow_fx_effect`), `src/services/pnl/engine.py`, `src/services/attribution.py`
- ADR-007, ADR-024, ADR-027, ADR-029; AGENTS.md Rules 2, 12, 13, 18, 25
