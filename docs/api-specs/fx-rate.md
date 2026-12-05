# API Spec: FX Rate

> Feature: Dated USD/CNY and HKD/CNY rates — one store (`fx_daily`), one service (`src/services/money/fx.py`), one endpoint
> Status: Ready (Program DCY WS-1). The 2026-06-19 version (display-only latest rate) was Implemented; this file supersedes it where marked **CHANGED**.
> Last Updated: 2026-11-17

Program: `docs/archive/2026-11-17-dual-currency-program.md` §2.1–2.2, WS-1. Decision record: ADR-030.
Terms: a **pair** is `USDCNY` or `HKDCNY`; a **rate** is units of CNY per 1 unit of the base currency;
an **official** row comes from FRED; a **live** row is a same-day quote (yfinance or Google Finance)
that the official row replaces when it arrives; **today's rate** is the newest stored row on or before today.

| Part of the 2026-06-19 spec | Status |
|---|---|
| `GET /market/fx-rate` path, `pair`, `rate`, `as_of` fields | Kept; `rate` may now be `null`, `as_of` now carries the rate's date (**CHANGED**) |
| "Display only — divide CNY by `rate`" (Section B) | Kept for Phase 1 (the toggle stays until Phase 2 WS-6) |
| Fallback 7.0 returned on service failure | **Removed.** No rate → `rate: null` with `reason` |
| `as_of` always `null` | **Removed.** `as_of` is the observation date |

---

## Section A: Contract and behaviour

### A1. The store: `fx_daily`

Table exists (`src/database/schema.sql:1117-1120`, created by migration V197
`src/database/migrations/197_auto_external_flows.sql:12-15`): `date DATE, pair VARCHAR,
rate DECIMAL(20,10) NOT NULL, source VARCHAR NOT NULL, PRIMARY KEY(date, pair)`. **No schema change.**
Today it holds 38 `USDCNY` rows (`FRED:DEXCHUS`, 2026-08-31 → 2026-10-23), written by
`cache_fred_fx` (`src/financial_analysis/fx_daily.py:23-52`).

| Pair | Meaning | Official source tag | Live source tags |
|---|---|---|---|
| `USDCNY` | CNY per 1 USD | `FRED:DEXCHUS` | `live:yfinance`, `live:google` |
| `HKDCNY` | CNY per 1 HKD | `FRED:DEXCHUS/DEXHKUS` (derived: `DEXCHUS ÷ DEXHKUS` on the same date; only dates where both are published) | `live:yfinance`, `live:google` |

Rules:
- **One row per (date, pair).** Official rows exist only for dates FRED published (no weekend or
  holiday rows; a `.` or empty value is skipped, never stored as 0).
- **Live then official.** A live row is inserted only when no row exists for that date
  (`ON CONFLICT DO NOTHING`), so the first capture of a day fixes that day's live rate, whichever live
  source gave it. An official write replaces a live row for the same date, and an official row of the
  same source when FRED revises it; nothing else overwrites an official row. Official write:
  ```sql
  INSERT INTO fx_daily VALUES (?, ?, ?, ?)
  ON CONFLICT (date, pair) DO UPDATE SET rate = EXCLUDED.rate, source = EXCLUDED.source
  WHERE fx_daily.source LIKE 'live:%' OR fx_daily.source = EXCLUDED.source
  ```
  (Verified on DuckDB 1.4.3, the installed version, 2026-11-17.)
- **Lookup.** `rate(pair, D)` = the row with the greatest `date` in `[D − 5 days, D]` and `rate > 0`,
  any source. Nothing in that window → `None` (unknown). This is today's rule in
  `lookup_fx` (`src/financial_analysis/fx_daily.py:13-20`), extended to both pairs.
- **Today's rate** = the newest row on or before today, of any age; callers that need freshness read
  its `date` (the endpoint reports `age_days` and `stale`).
- **Retention (AGENTS.md Rule 25):** about 365 rows a year per pair (~250 official + live rows on
  non-publishing days that are never replaced). No pruning; growth is bounded and small.
- **History start:** `FX_HISTORY_START = 2019-10-25` (five days before the first data month,
  2019-11, so a 2019-11-01 lookup has a row).

### A2. Providers, and how a worker verifies them before relying on them

Official: FRED H.10 series `DEXCHUS` (Chinese Yuan Renminbi to One U.S. Dollar) and `DEXHKUS`
(Hong Kong Dollars to One U.S. Dollar). WS-0 checked on 2026-11-17 that both answer from
2019-10-25 to 2026-11-13 through the keyless CSV endpoint, with a largest gap between published
observations of 5 calendar days. **The worker re-verifies at build time, before writing code that
depends on them:**

1. Keyless (no secret involved):
   `curl -s "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DEXHKUS&cosd=2019-10-25&coed=2019-11-08"`
   must print the header `observation_date,DEXHKUS` and numeric rows; repeat for `DEXCHUS`.
2. Units: open `https://fred.stlouisfed.org/series/DEXHKUS` (and `DEXCHUS`) and confirm the units
   line ("Hong Kong Dollars to One U.S. Dollar", "Chinese Yuan Renminbi to One U.S. Dollar"). Record
   the unit at the call site (AGENTS.md Rule 22) and add a row to the `## Change Log` of
   `docs/architecture/data-sources.md` with the `# see docs/architecture/data-sources.md Change Log`
   comment at the fetch site (Rule 17).
3. With a key: the existing API call (`api.stlouisfed.org/fred/series/observations`, as in
   `fx_daily.py:32-36`) run from Python reading `FRED_API_KEY` from the environment. Never print,
   log or paste the key. The key is a Cloud Run secret (`.github/workflows/deploy.yml:185`,
   `deploy/cloud-run-service.yaml:37-40`).

Endpoint order: the API with `FRED_API_KEY` when set; otherwise, or when the API call fails, the
keyless CSV endpoint (same provider, same series — not a second source in the ADR-029 sense). Both go
through `http_get` (`src/utils/http_client.py:64`), timeout 15 s.

**If a series is unavailable** (both endpoints fail, or FRED discontinued it): the fetch returns an
error result, writes nothing, logs a WARNING, and the sync step records `failed` (A3). Nothing is
derived from a constant or a peg. If `DEXHKUS` is gone for good, `HKDCNY` rows simply stop and the
HKD deposit's currency effect shows `missing_rate`. **STOP and report to the lead** before adding any
other provider: a replacement (for example yfinance daily history `USDCNY=X`) is a provider change
that needs a decision under ADR-029, not a silent fallback.

Live (today only): the existing chain, yfinance `fast_info` → Google Finance
(`src/market_data/fetchers/yfinance_fetcher.py:64-92`). WS-1 adds
`fetch_live_fx_quotes() -> dict[str, tuple[float, str]]` beside `fetch_fx_rates()` that returns only
quotes actually fetched (`{"USD": (6.6704, "yfinance")}`), never the configured defaults that
`fetch_fx_rates()` merges in at `yfinance_fetcher.py:95`.

### A3. Backfill and the sync step `P3.b_fx_rates`

There is no separate backfill script and no migration. The sync step backfills on its first run.

- **Position:** inside `_run_phase3_price_refresh` (`src/sync/orchestrator.py:980-1011`), after the
  live price refresh's try/except. Nothing is reordered (the P9.f precedent,
  `orchestrator.py:1831-1852`). `PIPELINE_MANIFEST` text for P3 (`src/sync/phases/manifest.py:66-73`)
  changes its "fallback 7.0" wording; run `scripts/generate_pipeline_diagram.py --check`.
- **Behaviour:** `fx.update_rates(connector)`:
  1. `capture_live(db)` — writes today's live rows (A1 rule) when the live chain answers.
  2. `fetch_official(db, start, today)` where `start` = `FX_HISTORY_START` when `coverage_gaps`
     finds any gap for either pair in `[FX_HISTORY_START, today − 5]`, else the newest official date
     − 10 days. First run = full backfill (about 1,800 observations per series, one request each).
- **Non-critical:** `_record_step(result, "P3.b_fx_rates", critical=False, status="ok"|"failed",
  error=type(exc).__name__, duration_ms=…)` (`src/sync/phases/_common.py:382`). A failure never fails the sync.
- **Records:** one `result.info_messages` line, e.g. `FX rates: USDCNY 6.6704 (2026-11-13,
  FRED:DEXCHUS); official written 5 (3 replaced live); live written 1; coverage gaps 0`. When the
  official fetch failed: a `result.warnings` line naming the series and the error type.
- `cache_fred_fx` and `lookup_fx` (`fx_daily.py`) become thin wrappers over `fx.fetch_official` and
  `fx.rate` so the Returns flow path (`flow_coverage.py:6,163-168`, `flow_rules.py:8,246,340`) keeps
  its imports. `cache_fred_fx`'s `ON CONFLICT DO NOTHING` (`fx_daily.py:50-51`) is replaced by the A1
  rule, otherwise it could never replace a live row. Frozen flows keep their stored
  `fx_cny_per_native`; provisional months are re-derived each sync, so a live rate on a recent flow
  self-corrects once the official row arrives.
- **Visible side effect (tell the owner):** today USD flows after 2026-10-23 have no dated rate and block
  the Returns coverage (`flow_rules.py:246-248` "Dated FX unavailable"). After the backfill they
  resolve, so `coverage_end` may advance on the first sync after deploy. That is the correct
  behaviour, but it changes the Returns page.

### A4. The rate service: `src/services/money/fx.py` (new, < 400 lines)

All functions take `db` (a `DatabaseConnector` or DuckDB connection) and never open their own.

```python
Pair = Literal["USDCNY", "HKDCNY"]; CURRENCY_PAIR = {"USD": "USDCNY", "HKD": "HKDCNY"}
LOOKBACK_DAYS = 5; FX_HISTORY_START = date(2019, 10, 25)
@dataclass(frozen=True)
class FxRate:    pair: str; date: date; rate: float; source: str   # is_live = source.startswith("live:")
@dataclass(frozen=True)
class FxChange:  basis: Literal["1m", "ytd", "1y"]; from_rate: FxRate; change: float; change_pct: float
@dataclass(frozen=True)
class RunRate:   pair: str; rate: float; date: Optional[date]; source: str
                 basis: Literal["today", "stale", "config_fallback"]   # date is None only for config_fallback
@dataclass(frozen=True)
class RunRates:  rates: dict[str, RunRate]   # by pair; for_currency("CNY") -> None
```
`FxRate.source` is one of the A1 tags, or `identity` for CNY (`rate = 1.0`).

| Function | Returns | `None` / empty means |
|---|---|---|
| `rate(db, pair, on)` | `FxRate` per the A1 lookup | no row within 5 days before `on`: unknown |
| `rate_for_currency(db, currency, on)` | `CNY` → identity `FxRate(rate=1.0)`; `USD`/`HKD` → `rate()` | unknown currency, or no row |
| `latest(db, pair, as_of=None)` | newest row on or before `as_of` (default today), any age | the table has no row for the pair |
| `change(db, pair, basis, as_of=None)` | `FxChange` from `latest` back to: 1m = same day one month earlier (clamped to month length), ytd = 31 Dec of the previous year, 1y = same day one year earlier; each looked up with `rate()` | either end unknown |
| `convert(db, amount, currency, on)` | `amount × rate_for_currency(...).rate` | rate unknown (never a fallback) |
| `fetch_official(db, start, end, pairs=PAIRS)` | `{pair: {"fetched", "written", "replaced_live", "endpoint": "api"|"csv"|None, "error": str|None}}` | — |
| `capture_live(db, today=None)` | `{pair: FxRate | None}` — the row for today after the call | live chain gave nothing and no row exists |
| `resolve_run_rates(db, today=None)` | `RunRates`: today's row (after `capture_live`) → basis `today`; else `latest` → basis `stale`; else `get_default_rate(pair)` from config → basis `config_fallback`, `date=None` | never `None` (WS-2 uses it; see `native-values.md` A3) |
| `coverage_gaps(db, pair, start, end)` | list of `(first_uncovered_day, last_uncovered_day)` | no gap |
| `update_rates(db)` | the A3 step; returns a summary dict | — |

`get_default_rate(pair)` lives in `src/data_manager/currency_converter.py` beside
`get_default_usd_cny_rate()` (`:21-46`) and reads `currency.fallback_rates.{USD_CNY,HKD_CNY}` from
`config/settings.yaml` (`config/settings.example.yaml:63-67`). That config block, plus the one
last-resort constant inside these two functions, is **the only place a rate literal may remain**
(plan acceptance 6). Only `resolve_run_rates` and the compatibility wrapper below may use it.

**Compatibility:** `get_today_usd_cny_rate()` (`src/services/currency.py:29-30`) keeps its signature
and float return for its 26 calls in 13 files (Phase 2 WS-5a removes direct calls). Its `or 7.0` becomes
`or get_default_usd_cny_rate()`. `compute_portfolio_pnl` (`src/services/pnl/engine.py:89`) changes
to: `scope.today_fx` → `fx.latest(db, "USDCNY").rate` → `get_today_usd_cny_rate()`. Keep the module-level
import of `get_today_usd_cny_rate` in `engine.py`: the parity tests patch it
(`tests/api/test_performance_summary_engine_parity.py:238-239`), and their temp DBs have no `fx_daily` rows.

### A5. Call sites that must move (verified by grep, 2026-11-17)

| # | File:line | Today | Change | WS |
|---|---|---|---|---|
| 1 | `src/services/currency.py:30` | `… or 7.0` | `or get_default_usd_cny_rate()` | 1 |
| 2 | `src/services/pnl/engine.py:89` | live chain | prefer `fx.latest(db)` (A4) | 1 |
| 3 | `src/data_manager/currency_converter.py:53-56` | literal dict 7.0 / 0.90 | build from `get_default_rate()` | 1 |
| 4 | `src/data_manager/currency_converter.py:79-165` `get_historical_rate` | past dates return today's Google rate | past dates return `None` with a WARNING naming `fx.rate`; today unchanged. Update `tests/data_manager/test_currency_converter.py`, `tests/core/test_usd_conversion.py` | 1 |
| 5 | `src/market_data/fetchers/yfinance_fetcher.py:60` | HKD default `0.9` | `get_default_rate("HKDCNY")`; add `fetch_live_fx_quotes()` (A2) | 1 |
| 6 | `src/financial_analysis/xirr.py:149` | `… or 7.0` | `get_today_usd_cny_rate()` | 1 |
| 7 | `src/sync/reference_export.py:353-364` | returns `7.0` twice | `fx.latest(connector)`; when `None`, the sheet's rate cell is left empty with a note, not 7.0 | 1 |
| 8 | `src/services/compass_allocation.py:88-93` | `except: 7.0` | `get_today_usd_cny_rate()` (it no longer raises for a missing rate) | 1 |
| 9 | `src/services/north_star_flows.py:384` | `fx_rate: float = 7.0` default | required argument | 1 |
| 10 | `src/validation/data_integrity_gate.py:568-572` | `except: 7.0` | `fx.latest(connector)`; `None` → check skipped (`skipped=True`) | 1 |
| 11 | `src/services/rsu_realized_gains.py:84-100` | `_FX_FALLBACK_RATE = 7.0` to detect a fallback | compare with `get_default_usd_cny_rate()` | 1 |
| 12 | `src/services/value_trap.py:131-137` | `except: 7.0` | `get_today_usd_cny_rate()` | 1 |
| 13 | `src/services/loss_review_loop.py:184` | `… if rows else 7.0` | `None` when no rows (the value is unused then) | 1 |
| 14 | `src/validation/sync_audit.py:306` | `reader_val / 7.0` | `÷ fx.latest(connector).rate`; `None` → `original_value=None` | 1 |
| 15 | `src/api/routes/market.py:28-45` | no date, fallback 7.0 | A6 | 1 |
| 16 | `src/api/routes/valuation.py:219-230` (`/valuation/macro`) | `get_latest_rate`, fallback flag | `fx.latest(db)`; add `usd_cny_date`, `usd_cny_source`; `usd_cny_fallback=false` whenever a stored row is used; `usd_cny=null` when none | 1 |
| 17 | `src/services/attribution.py:71-78` | `except: 7.0`, today's rate | dated rates (`fx-effect.md` A6) | 3 |
| 18 | `src/sync/dsa_sync.py:227-228, 258-259` | `{"USD": 7.0, "HKD": 0.9}` defaults | run rates (`native-values.md` A3) | 2 |
| 19 | `src/sync/phases/_post_reader.py:362-363` | `.get("USD", 7.0)` | run rates | 2 |
| 20 | `src/sources/hooks/schwab.py:278-280`, `ibkr.py:44-53`, `rsu.py:67-69` | live chain, config default | hooks emit native only | 2 |
| 21 | `src/market_data/service.py:112-113` | `fetch_fx_rates()` | `fx.resolve_run_rates(connector)` | 2 |
| 22 | `ux-command-center/src/context/useCurrency.tsx:17` | `FALLBACK_RATE = 7.0` | rate `null` → USD display disabled | 4 |

WS-1 adds `tests/services/money/test_no_literal_rates.py`: scans `src/` and `ux-command-center/src/`
for `7.0`/`0.9` used as a rate (patterns `or 7.0`, `, 7.0)`, `= 7.0`, `"HKD", 0.9`, `FALLBACK_RATE`)
with a whitelist of `currency_converter.py` and the files of rows 17–22 until their workstream
lands (each workstream removes its own whitelist entries). Phase 2 WS-5a turns this into a `verify.sh` check.

### A6. `GET /market/fx-rate` (**CHANGED**)

| Method | Path | Description |
|---|---|---|
| GET | `/market/fx-rate?pair=USDCNY` | Today's rate for a pair, with its date, source and changes. `pair` ∈ `USDCNY` (default), `HKDCNY`; anything else → 422 |

Read-only (`Depends(get_db)`); it never fetches or writes. Router `market.router` is already in
`ALL_ROUTERS` (`src/api/main.py:258`), so `/api/market/fx-rate` keeps working on Cloud Run.

```typescript
type FxPair = "USDCNY" | "HKDCNY";
type FxChangeBasis = "1m" | "ytd" | "1y";

interface FxRateChange {
  from_date: string;      // YYYY-MM-DD, observation date of the earlier row actually used
  from_rate: number;      // CNY per unit, 4 dp
  change: number;         // rate − from_rate, 4 dp
  change_pct: number;     // (rate / from_rate − 1) × 100, 2 dp; negative = the foreign currency fell
}

interface FxRateResponse {
  pair: "USD/CNY" | "HKD/CNY";   // KEPT (display form)
  pair_code: FxPair;              // NEW
  rate: number | null;            // CHANGED: null when no row exists; never a fallback
  as_of: string | null;           // CHANGED: YYYY-MM-DD of the row used (was always null)
  source: string | null;          // NEW: 'FRED:DEXCHUS' | 'FRED:DEXCHUS/DEXHKUS' | 'live:yfinance' | 'live:google'
  is_live: boolean | null;        // NEW: true until the official row for that date replaces it
  age_days: number | null;        // NEW: today − as_of
  stale: boolean;                 // NEW: rate is null or age_days > 5
  reason: "no_rate_stored" | null;// NEW: why rate is null
  changes: Record<FxChangeBasis, FxRateChange | null>;  // NEW: null = an end is unknown
}
```

```json
{
  "pair": "USD/CNY", "pair_code": "USDCNY", "rate": 6.6710, "as_of": "2026-11-13",
  "source": "FRED:DEXCHUS", "is_live": false, "age_days": 4, "stale": false, "reason": null,
  "changes": {
    "1m":  {"from_date": "2026-10-13", "from_rate": 6.7200, "change": -0.0490, "change_pct": -0.73},
    "ytd": {"from_date": "2025-12-31", "from_rate": 7.1800, "change": -0.5090, "change_pct": -7.09},
    "1y":  {"from_date": "2025-11-13", "from_rate": 7.1200, "change": -0.4490, "change_pct": -6.31}
  }
}
```
(Illustrative rates, not a record.) No row: `{"pair": "USD/CNY", "pair_code": "USDCNY", "rate": null,
"as_of": null, "source": null, "is_live": null, "age_days": null, "stale": true, "reason":
"no_rate_stored", "changes": {"1m": null, "ytd": null, "1y": null}}` with HTTP 200 — an absent rate
is a state, not an error. Unexpected exception → `api_error_response(e, context="fx-rate")` (HTTP 500,
Rule 12), as today.

### A7. Integrity check `fx_rate_coverage` (new, advisory)

In a new module `src/validation/fx_checks.py`, registered in `INTEGRITY_CHECKS`
(`src/validation/data_integrity_gate.py:1565-1582`), **not** in `BLOCKING_CHECKS` (a network outage
must not fail a sync). For each pair, over `[2019-11-01, today]`: pass when every day has a row within
the 5-day lookup window (equivalently: consecutive row dates differ by ≤ 6 days, the first row is
≤ 2019-11-01 and the newest row is ≥ today − 5). Exception (2026-11-20): a gap that starts after
`today − REFETCH_DAYS` (10) and ends before today is FRED's publication lag between its newest row and
today's live row; the next sync's refetch fills it, so it is not counted. `actual_value` = uncovered days per pair;
`details` = the first five gaps. `skipped=True` when the DB has no USD/HKD holdings row and no USD
flow (fresh or test DB). `INTEGRITY_CHECK_COUNT` goes 16 → 17: update the count claims that
`scripts/verify.sh` checks (its `TARGET_FILES`, `verify.sh:487-496`).

---

## Section B: Usage contract

- Stored values stay CNY (Rule 2). Phase 1 toggle still divides CNY by `rate`; `rate: null` → USD unavailable (WS-4).
- Dashboard rate strip (WS-4): `USD/CNY 6.6710 · 13 Nov · official` (zh-CN `美元/人民币 6.6710 · 11月13日 · 官方`);
  a live row shows `live` / `实时`; `stale` shows `as of {date}` / `截至{date}`; no rate shows
  `USD/CNY —` / `美元/人民币 —` (the existing `valuation.usdCnyUnknown` style).
- Change chips: `1M −0.73%`, `YTD −7.09%`, `1Y −6.31%` (zh-CN `近1月`, `今年以来`, `近1年`); a `null`
  change renders `—`. Percent format per `docs/i18n-glossary.md` §Numbers.

---

## Section C: Tests (acceptance)

1. Lookup: rows up to Fri 2026-11-13 only → `rate(.., 2026-11-16)` returns Friday's row; `rate(.., 2026-11-19)` → `None`.
2. Replacement: a `live:yfinance` row then an official row for the same date → official kept; a later
   live insert for that date leaves it unchanged; a second live source on the same day does not overwrite the first.
3. `fetch_official` with a mocked FRED payload containing `"."` and empty values stores neither; HKDCNY
   is written only on dates where both series have values and equals `DEXCHUS / DEXHKUS` to 10 dp.
4. Key absent → CSV endpoint used (mocked); both endpoints fail → nothing written, error reported,
   sync step `failed` and `critical=False`, sync still `success=True`.
5. `resolve_run_rates`: today's row → `today`; only an old row → `stale` with that row's date; empty
   table → `config_fallback` with `date=None` (and a WARNING logged).
6. `change()` bases: 1m on 31 Mar uses 28/29 Feb; ytd uses 31 Dec (or the row ≤ 5 days before it).
7. Endpoint: shape and nulls above; `pair=EURCNY` → 422; no write happens (assert row count unchanged).
8. `fx_rate_coverage`: a 7-day hole fails with that gap in `details`; FRED-like weekend/holiday spacing
   passes; empty DB → skipped.
9. Engine: with `fx_daily` rows `today_fx` = the newest row; without, the patched `get_today_usd_cny_rate` (parity tests unchanged).
10. `test_no_literal_rates.py` green. All tests on temp DBs (`tests/_db_isolation.py`); no network (mock `http_get`, yfinance).

## Validation Checklist

- [ ] Provider series re-verified (A2 steps 1–2) and the data-sources Change Log row added
- [ ] `fx_daily` backfilled on a temp copy of the mirror: both pairs from 2019-10-25, `fx_rate_coverage` passes
- [ ] `GET /market/fx-rate` and `?pair=HKDCNY` return date, source, changes; captured response attached
- [ ] Call sites 1–16 changed; `test_no_literal_rates.py` green
- [ ] `./dev.sh verify --full` green; `--check-integrity` before/after recorded (17 checks after)
