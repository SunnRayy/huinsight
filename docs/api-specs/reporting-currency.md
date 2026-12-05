# API Spec: Reporting Currency

> Feature: the owner's reporting currency (CNY or USD) — where it is stored, how every request carries it,
> how the backend resolves it, the envelope every money-bearing response carries, and the `verify.sh` guard
> that keeps request paths off the live rate (Program DCY Phase 2, WS-5a plumbing; WS-5r one rate)
> Status: Ready (written 2026-11-22 by the Fable planner; lead review pending)
> Last Updated: 2026-11-22

Program: `docs/archive/2026-11-17-dual-currency-program.md` §2.1 (principles 2, 6, 7), §2.5, WS-5a.
Decision record: ADR-030 (D7) and its amendment of 2026-11-22. Companion spec:
`docs/api-specs/money-conversion-layer.md` (`ReportingContext`, `convert`, the one-rate rule, Tier A).
Phase 1 contracts this builds on: `fx-rate.md` (rates), `native-values.md` (native amounts), `fx-effect.md`.

Terms:
- **R**: the reporting currency of one response, `CNY` or `USD`. HKD is never an R (plan §2.6).
- **Requested currency**: what the caller asked for, resolved query → profile → `CNY` (A3).
- **Served currency**: the R the response is actually in. It differs from the requested one only when the
  endpoint is not converted yet or no usable rate exists (A6); the envelope says so.
- **Money-bearing endpoint**: a route whose response contains an amount of money. Rates, percentages,
  counts and native-only listings (transactions, trade log, prices) are not money-bearing for this spec.
- **Today's rate**: the newest stored `fx_daily` row on or before today (`fx.latest`, `fx-rate.md` A1).
  Request paths never call the live chain (A8; `money-conversion-layer.md` §A5).

What WS-5a changes numerically: **nothing.** Every number in every response stays as it is in the CNY
view. WS-5a adds storage, plumbing, an envelope (new keys and headers only) and a guard. Conversion to
USD starts in WS-5b.

---

## Section A: Contract

### A1. Storage: migration V216 (additive)

`src/database/migrations/216_user_profile_reporting_currency.sql`, a V216 block in `run_migrations`
(`src/database/connector.py`; V215 is the newest, `connector.py:2060-2066`; take the next free number at
build time if another worker has claimed 216), mirrored in `src/database/schema.sql` after the
`language` column (`schema.sql:753-767`):

```sql
ALTER TABLE user_profile ADD COLUMN IF NOT EXISTS reporting_currency VARCHAR;
```

| Value | Meaning |
|---|---|
| `NULL` | Never chosen. Resolves to `CNY` (A3), reported as `requested_from: "default"`. |
| `'CNY'` / `'USD'` | The owner's choice. Stored upper-case. |
| anything else | Ignored with a WARNING, resolves to `CNY`. |

- **Nullable, no schema default, no data step**: the `language` precedent (V89, `schema.sql:760-767`,
  `src/services/ai_advisor/language_resolver.py:23`). A default would blur "never chosen" with "chose CNY".
  The mirror has one `user_profile` row (`id = 1`); it stays NULL.
- `user_profile` is a single-row table persisted to GCS by the normal DB flush, so the choice is the same
  on cloud and on a pulled local mirror (D7). It is **not** in `settings.yaml`; there is no
  deployment-level default (ADR-030 amendment 2026-11-22, item 1).
- Retention (AGENTS.md Rule 25): one column on one row; nothing to prune.
- **The UI is the existing control (the owner, 2026-11-22).** The sidebar ¥/$ button (`components/Layout.tsx`)
  and Settings → Currency (`components/settings/CurrencyCard.tsx`) already share one value through
  `useCurrency()`, today kept only in the browser's `localStorage` (`uis-reporting-currency`). Phase 2 adds
  no new control: WS-6 makes those two write the profile through `PUT /settings/reporting-currency` and read
  it at start-up. **One-time carry-over:** at start-up, when the profile is NULL and `localStorage` holds a
  valid value, the frontend PUTs that value once, then the profile is the only source and the
  `localStorage` key is removed. Until WS-6 the two controls keep working exactly as today (display only).

### A2. Endpoints for the choice

Both in `src/api/routes/settings.py` (router already in `ALL_ROUTERS`, `src/api/main.py:258-294`).

| Method | Path | Description |
|---|---|---|
| GET | `/settings/reporting-currency` | The stored choice and what a request without `?currency=` resolves to |
| PUT | `/settings/reporting-currency` | Store a choice (`CNY` or `USD`) |

```typescript
type ReportingCurrency = "CNY" | "USD";

interface ReportingCurrencySetting {
  reporting_currency: ReportingCurrency;          // what a request without ?currency= resolves to
  stored: ReportingCurrency | null;               // the column; null = never chosen
  requested_from: "profile" | "default";
  supported: ReportingCurrency[];                 // ["CNY", "USD"]
  usd_rate_available: boolean;                    // a stored USDCNY row exists (fx.latest is not None)
}

interface ReportingCurrencyUpdate { reporting_currency: ReportingCurrency; }   // PUT body
```

- GET uses `Depends(get_db)` (read-only) and never fails for a missing row: no row or NULL →
  `{"reporting_currency": "CNY", "stored": null, "requested_from": "default", ...}`.
- PUT uses `Depends(get_writable_db)`, upserts `INSERT INTO user_profile (id, reporting_currency,
  updated_at) VALUES (1, ?, CURRENT_TIMESTAMP) ON CONFLICT(id) DO UPDATE SET …` (the `language` upsert,
  `src/services/settings_manager.py:452-462`), then calls `mark_dirty()` (verify.sh check [k]). Input is
  trimmed and upper-cased; anything other than `CNY`/`USD` → 422 (A7). Returns the GET shape.
- PUT accepts `USD` even while no endpoint serves USD yet: the choice is stored, and responses say what
  they actually serve (A6). The sidebar and Settings controls are WS-6, not WS-5a.
- `GET /settings/profile` (`settings.py:2157-2171`) is unchanged; `ProfileResponse` does not gain the field.

### A3. Resolution: the dependencies `reporting_currency()` and `reporting_context()`

In `src/api/dependencies.py` (125 lines; `get_db` at `:91-125`). The resolution logic lives in
`src/services/money/reporting.py` (new, < 400 lines) so scheduled jobs use the same code without FastAPI.

```python
@dataclass(frozen=True)
class CurrencyChoice:
    requested: Literal["CNY", "USD"]
    requested_from: Literal["query", "profile", "default"]

def reporting_currency(
    currency: Optional[str] = Query(None, description="Reporting currency: CNY or USD"),
    db: DatabaseConnector = Depends(get_db),
) -> CurrencyChoice: ...

def reporting_context(usd: bool = False) -> Callable[..., ReportingContext]:
    """Dependency factory. usd=True marks an endpoint whose money fields are computed in R
    (WS-5b onward). With the default usd=False the endpoint serves CNY whatever was requested."""
```

Precedence for `requested`:
1. `?currency=` on the request, trimmed and upper-cased; an empty string is absent. `CNY`/`USD` →
   `requested_from: "query"`. Any other value → 422 (A7), never a silent fallback.
2. `user_profile.reporting_currency`, read on the **request's own connection** (A9) → `"profile"`.
3. `CNY` → `"default"`. A profile read error (column missing on an old test DB, a transient lock) also
   lands here, with one WARNING naming the exception type; the request never fails because of it.

`reporting_context(usd)` depends on `reporting_currency` and `get_db`, builds the `ReportingContext`
(`money-conversion-layer.md` §A2) once per request and sets the A5 headers. FastAPI caches `get_db` per
request, so a route that declares both `db = Depends(get_db)` and `ctx = Depends(reporting_context())`
shares **one** read-only connection (memory "DuckDB read-only connection model": never a second
connection inside a request).

Routes with a writable connection (`get_writable_db`) must not add `reporting_context()`: it would open a
read-only connection beside the writer, which DuckDB refuses within one process. They call
`reporting.build_context(db, choice)` with a `CurrencyChoice` from `reporting.resolve_choice(db, raw_query)`
on the writable connection. No Tier A endpoint is writable.

**A route called from another route.** `get_wealthos_summary` calls `get_performance_summary` directly
(`src/api/routes/data.py:463-473`) and passes every parameter explicitly, because `Query()` defaults are
`FieldInfo` objects outside FastAPI injection. The same holds for `ctx`: a direct caller passes
`ctx=ctx`. Services take `ctx: ReportingContext | None = None` and build the CNY default when `None`
(`money-conversion-layer.md` §A3), so service-level callers and existing tests keep working unchanged.

**Scheduled and background work** (the AI brief schedule, sync-time text outputs):
`reporting.context_for_job(db)` = profile → `CNY`. **The pipeline never takes a context:** sync phases,
writers, the `attribution_monthly` recompute, `sync_metrics_log`, integrity checks and every stored table
stay CNY whatever the profile says (AGENTS.md Rule 2 unchanged). Attribution per currency is WS-5d.

### A4. Frontend: one injection point

`ux-command-center/src/services/authFetch.ts` (35 lines) is the only HTTP path: every API module imports
it (21 files under `src/services/api/` and `src/context/`), `createAuthSSE` (`:24-35`, used by
`src/services/api/settings.ts:344`) goes through it for the ticket, and verify.sh check [h]
(`docs/known-issues.md` §raw-fetch) forbids raw `fetch()`.

New `ux-command-center/src/services/reportingCurrency.ts` (plain module, no React):

```typescript
export type ReportingCurrency = "CNY" | "USD";
export function getRequestCurrency(): ReportingCurrency | null;   // null = send nothing (backend uses the profile)
export function setRequestCurrency(c: ReportingCurrency | null): void;
export function withCurrencyParam(url: string): string;           // pure; exported for tests
```

`withCurrencyParam` rules:
- Applies only to a string or `URL` input whose path starts with `/api/` (relative, or absolute with
  `window.location.origin`). A `Request` object, another origin, or a non-`/api/` path → unchanged.
- `getRequestCurrency()` null → unchanged. Otherwise appends `currency=<code>` (`?` or `&`), keeping any `#hash`.
- A URL that already has a `currency` parameter → unchanged (an explicit caller wins).
- Relative input stays relative (`/api/x?y=1` → `/api/x?y=1&currency=USD`).

`authFetch` applies `withCurrencyParam` to `input` before `window.fetch`; method, body (including
`FormData`) and headers are untouched. `createAuthSSE` applies it to the final `EventSource` URL
(`${path}?ticket=…&currency=…`); the ticket check reads only `ticket` (`src/api/middleware/auth.py:76-87`).

**In WS-5a nothing calls `setRequestCurrency`**, so no request carries the parameter and the backend
resolves the profile (NULL → CNY): the app behaves exactly as today. WS-6's provider sets it from
`GET /settings/reporting-currency` at start-up and after each successful PUT, so a switch never waits for
the backend to re-read the profile. The existing `useCurrency.tsx` toggle **is mounted** (`App.tsx:53` wraps the app in
`CurrencyProvider`; lead correction 2026-11-22): it is the display-only switch that divides CNY figures by
the newest stored rate and is disabled while no rate exists (0.4.0). Its consumer is `src/utils/format.tsx:84`.
It is independent of `?currency=`: WS-5a leaves it as it is, and WS-6 replaces it (plan §2.5), so between
WS-5a and WS-6 the only USD view remains that display toggle.

### A5. The response envelope

Every money-bearing endpoint that declares `reporting_context(...)` carries the envelope. WS-5a wires the
Tier A list (`money-conversion-layer.md` §A6); later workstreams wire their own endpoints.

**Headers**: on every non-error response of such an endpoint, set by the dependency through FastAPI's
`Response` parameter. They are the only carrier for array bodies (`/dashboard/allocation`, `data.py:321`;
`/compass/allocation` without `include_pending`, `compass.py:217-225`).

| Header | Value |
|---|---|
| `X-Reporting-Currency` | served R |
| `X-FX-Rate` | `fx_rate` below, or empty |
| `X-FX-As-Of` | `fx_as_of` below, or empty |

Add the three names to `expose_headers` of the `CORSMiddleware` (`src/api/main.py:243-249`); the app is
same-origin in practice, and listing them costs nothing. Error responses (`api_error_response`) carry no envelope.

**Body**: for object bodies, `reporting.with_envelope(payload, ctx)` adds the keys below at the top level.
It never overwrites: a key already present with a different value raises `EnvelopeCollision` (a
programming error, caught by test C9). `/performance/fx-effect` already returns
`reporting_currency: "CNY"` (`src/services/fx_effect/engine.py:159, 219`); equal values pass.

```typescript
interface MoneyEnvelope {
  reporting_currency: "CNY" | "USD";   // served R: the currency of every money field in this response
  fx_rate: number | null;              // CNY per 1 USD used for "today" conversions (the context's today rate); null only with fx_basis "none"
  fx_as_of: string | null;             // YYYY-MM-DD of that fx_daily row; null with fx_basis "config_fallback" or "none"
  currency_meta: {
    requested: "CNY" | "USD";
    requested_from: "query" | "profile" | "default";
    fx_pair: "USDCNY";
    fx_source: string | null;          // fx_daily.source of the row ('FRED:DEXCHUS', 'live:yfinance', ...)
    fx_basis: "stored" | "stale" | "config_fallback" | "none";
    reason: null | "endpoint_not_converted" | "rate_unavailable" | "cny_by_design";   // set exactly when served differs from requested (amended 2026-11-29, see below)
  };
}
```

`fx_basis`: `stored` = a row at most 5 days old (`fx.LOOKBACK_DAYS`); `stale` = an older row, still used,
its age visible through `fx_as_of`; `config_fallback` = no row at all, the configured fallback used for
native→CNY "today" conversions in the CNY view only (A6); `none` = no row and no conversion needed.

Synthetic example (persona; CNY default, nothing chosen):

```json
{"total_value": 1250000.0, "...": "existing fields unchanged",
 "reporting_currency": "CNY", "fx_rate": 6.6, "fx_as_of": "2026-11-21",
 "currency_meta": {"requested": "CNY", "requested_from": "default", "fx_pair": "USDCNY",
   "fx_source": "FRED:DEXCHUS", "fx_basis": "stored", "reason": null}}
```

Rules:
- `fx_rate` is the number the response's computations used: one today rate per request
  (`money-conversion-layer.md` §A5). Two endpoints on one page can be compared by `fx_as_of`.
- The `*_cny` output names stay until the WS-5e rename (`field-renames-cny.md`, a later slice). A field
  named `*_cny` in a USD-served response would be a lie, so **an endpoint may declare `usd=True` only once
  its `*_cny` output names are renamed or are CNY by definition** (WS-5b checks this per endpoint).
- Text responses (`/compass/markdown`, the AI-context export) carry the headers only; stating R inside
  the text is WS-5e (`text-outputs-currency.md`).

### A6. Unknown-rate and not-converted behaviour

| Situation | Served R | Money fields | Envelope |
|---|---|---|---|
| Requested CNY, a stored USDCNY row exists | CNY | as today | `fx_basis` `stored` or `stale` |
| Requested CNY, **no** stored row (fresh install, offline first sync) | CNY | stored CNY values as stored; native→CNY "today" conversions use the configured fallback (`get_default_rate`), the same last tier as the sync's run rates (`fx-rate.md` A4, `RunRate.basis = 'config_fallback'`) | `fx_rate` = the fallback, `fx_as_of: null`, `fx_basis: "config_fallback"`; WS-6 labels it "configured rate, not a market rate" |
| Requested USD, endpoint declared `usd=False` | CNY | as today | `reason: "endpoint_not_converted"` |
| Requested USD, endpoint `usd=True`, a stored row exists | USD | converted (`money-conversion-layer.md`) | `fx_basis` `stored` or `stale` |
| Requested USD, endpoint `usd=True`, no stored row | CNY | as the CNY view | `reason: "rate_unavailable"`, `fx_basis: "config_fallback"` |
| One amount cannot be converted (its dated rate is missing) | R | that field `null` with a sibling `*_reason: "missing_rate"`, per the endpoint's spec | unchanged |

- A response is never half in one currency and half in the other: the served R covers every money field.
- The configured fallback is **never** used to serve USD: a fallback-converted USD figure would be a
  fabricated number shown as a measurement (failure class #7). Never 0, never a literal 7.0.
- The frontend (WS-6) formats with the **served** currency, so an unconverted endpoint shows correct CNY
  with a "shown in CNY" note, not a wrong USD figure.

> **Amendment 2026-11-29 (`text-outputs-currency.md` T2, accepted with the owner's ruling O1; added by 5e-2a).**
> `currency_meta.reason` gains `"cny_by_design"`: a surface whose money is CNY in every view because it is a
> stored audit record (sync reports, source health) or an integrity-check value serves CNY and, when USD was
> requested, says `cny_by_design` (not `endpoint_not_converted`: it is not "not converted yet"). CNY requested:
> `reason null`. `reporting_context(usd=False, cny_by_design=False)` and
> `build_context(db, choice, usd_ready=False, today=None, *, cny_by_design=False)` take the flag; a route that
> opens its own connection (`audit_v2.py`, source health) takes `currency: Optional[str] = Query(None)` and
> resolves on that connection (`dependencies.cny_by_design_context`; the A3 writable-route precedent).
> **Per-field reason on a converted route (amends the A6 line "a response is never half in one currency"):** a
> route served in R that also returns stored CNY figures lists them in a top-level
> `cny_by_design_fields: string[]` (`"last_run.net_worth_after"`, `"source_reconciliation[].db_value"`),
> identical in both views; each listed field is CNY in every view for the reason `cny_by_design`, and every
> money field not listed is in the served R. A list, not `<field>_reason` keys: in this program a `_reason` key
> means the value is null. WS-6 shows the note "Audit pages show the stored CNY values" / "审计页面显示存储的人民币数值".

### A7. Errors

| Case | Status | Body |
|---|---|---|
| `?currency=` not `CNY`/`USD` after trim and upper-case | 422 | `{"error": {"code": "ERR_REPORTING_CURRENCY", "message": "Unsupported reporting currency; use CNY or USD"}}` |
| PUT body value not `CNY`/`USD`, or missing | 422 | same |
| PUT write fails | 500 | `api_error_response(e, context="reporting_currency")` (Rule 12) |
| Profile read fails during resolution | none | not an error: `requested_from: "default"`, WARNING logged (A3) |

The dependency raises `ReportingCurrencyError`; one exception handler registered in `src/api/main.py`
maps it to the Rule 12 body (a dependency cannot return a response, and FastAPI's default would give
`{"detail": ...}`). The rejected value is not echoed.

### A8. The `verify.sh` guard: no live rate on a request path (check [l])

Today 19 calls of `get_today_usd_cny_rate()` in 9 files, plus 2 calls of the `value_trap` wrapper, reach
the **live** chain (yfinance → Google Finance → config; `src/services/currency.py:29-35`,
`src/data_manager/currency_converter.py:102-199`) from request and job code, while the P&L engine reads
the stored rate (`src/services/pnl/engine.py:88-101`). That is BACKLOG P9(b): two pages can differ by the
drift since the last sync. The callers and their replacement are in `money-conversion-layer.md` §A5
(WS-5r). This check stops new ones.

New check `[l] Live-rate calls outside the money layer` in `scripts/verify.sh`, after `[k]`
(`verify.sh:657-692`), logic failure (exit 2), implemented as `scripts/check_live_rate_calls.py`
(< 150 lines; a Python helper called from the script, as `[k]` does with `check_mark_dirty.py`):

- **Scanned:** `src/**/*.py`, parsed with `ast` (not grep): a violation is a `Call` whose function is a
  `Name` or `Attribute` with a forbidden name, or an `ImportFrom` alias of one. Comments, docstrings and
  plain variables are ignored: `src/services/pnl/models.py:43` and `src/services/rsu_contributions.py:54`
  only mention the name in text, and `src/financial_analysis/xirr.py:149` has a local variable called
  `today_usd_cny_rate`, none of which must trip the check.
- **Forbidden names:** `get_today_usd_cny_rate`, `today_usd_cny_rate`, `get_latest_rate`,
  `get_currency_service`, `CurrencyConverterService`, `fetch_fx_rates`, `fetch_live_fx_quotes`.
- **Permanently allowed files:** `src/services/money/**` (the writers' live capture, `fx.py:260-290`),
  `src/data_manager/currency_converter.py` (the chain and the config fallback),
  `src/market_data/fetchers/yfinance_fetcher.py` (the fetchers). `src/services/currency.py` is allowed
  until WS-5r deletes `get_today_usd_cny_rate`.
- **Temporary allowlist by file, not by line:** `scripts/.allowlist-live-rate.txt`, one path per line with
  a `# WS-5r` comment. File-level, so an edit above a call cannot create a phantom "new violation"
  (memory "verify.sh baseline line-shift"). The check also **fails on a stale entry** (an allowlisted
  file with no match left), so the list only shrinks. WS-5a seeds it with exactly the 11 files of rows 1–12 except row 4 of
  `money-conversion-layer.md` §A5 (the AST scan of the tree on 2026-11-22 flags those 11 plus
  `src/services/currency.py`); WS-5r empties it.
- Fix text printed on failure: "Use today's rate from the request's ReportingContext (ctx.today_rate())
  or src.services.money.convert; request paths never call the live chain. See
  docs/api-specs/reporting-currency.md A8."

Same session: move the scanner of `tests/services/money/test_no_literal_rates.py` into
`scripts/check_fx_literals.py` and run it from `[l]` too (that test's docstring, `:7`: "Phase 2 WS-5a turns
this into a verify.sh check"); the pytest file keeps its three tests by importing the scanner. Add
`§live-rate-calls` under "Automated Checks" in `docs/known-issues.md` (CLAUDE.md: a check is documented
there when it is added). Check `[c]` (`verify.sh:222-238`) is unchanged.

### A9. Connections and performance

- No new DB connection per request: the profile read and every rate lookup use the request's `db`.
- `ReportingContext` memoises rate lookups per request (`money-conversion-layer.md` §A2), so a loop over
  holdings costs one `fx_daily` query per (pair, date).
- No network call on any request path (A8). The live chain runs only in writers: sync P2/P3
  (`resolve_run_rates`, `capture_live`) and the market refresh (`src/market_data/service.py:108-120`).

---

## Section B: Usage contract (WS-5b to WS-6)

- An endpoint is converted by changing `Depends(reporting_context())` to
  `Depends(reporting_context(usd=True))` **and** computing its money fields through `ctx`
  (`money-conversion-layer.md` §A3-A4), in the same change, with a test per endpoint.
- `tests/api/money_endpoints.py` (new in WS-5a) is the registry: `MONEY_ENDPOINTS = [(path, params, tier,
  usd_ready)]`. WS-5a lists Tier A with `usd_ready=False`; each later workstream flips its rows and adds
  its own. WS-7 asserts every row is `usd_ready=True` before release 0.5.0.
- The frontend never converts. It formats with `reporting_currency` from the body or
  `X-Reporting-Currency` (WS-6 `useMoney()`) and shows `currency_meta.reason` as a short note.

---

## Section C: Tests (acceptance)

All on temp DBs (`tests/_db_isolation.py`; `tests/services/money/_fx_helpers.py` for `fx_daily` rows);
synthetic numbers; no network (the live fetchers patched to raise, which also proves no request path calls them).

1. **V216:** on a fixture with a `user_profile` row the column exists and stays NULL; running the
   migrations twice changes nothing; on a DB with no `user_profile` row nothing is inserted.
2. **Resolution:** query `usd` → `USD`/`query`; query empty → profile; profile NULL → `CNY`/`default`;
   profile `'EUR'` → `CNY`/`default` with a WARNING; column missing → `CNY`/`default`, no error.
3. **422:** `?currency=EUR` and PUT `{"reporting_currency": "eur "}` → 422 `ERR_REPORTING_CURRENCY`, Rule 12
   body, value not echoed.
4. **GET/PUT:** PUT `USD` then GET → `stored: "USD"`, `requested_from: "profile"`; the PUT calls
   `mark_dirty` (patched); verify.sh `[k]` passes.
5. **One connection:** a Tier A route with `db` and `ctx` opens exactly one connection per request (patch
   `connect_readonly_with_retry` to count).
6. **CNY default, nothing numerically changes:** for every `MONEY_ENDPOINTS` row, the JSON body on a
   synthetic DB after WS-5a equals the body captured before WS-5a **once the four envelope keys are
   removed** (golden files in `tests/api/golden/money_envelope/`, captured by the worker before any change);
   the headers are present; `reporting_currency == "CNY"`.
7. **Not converted:** `?currency=USD` on each Tier A endpoint → the same body as CNY plus
   `reporting_currency: "CNY"` and `currency_meta.reason: "endpoint_not_converted"`.
8. **Fallback labelling:** empty `fx_daily`, CNY request → `fx_basis: "config_fallback"`, `fx_as_of: null`;
   USD request on a `usd=True` test route → served CNY, `reason: "rate_unavailable"`; a 9-day-old row →
   `fx_basis: "stale"`.
9. **Collision:** `with_envelope({"reporting_currency": "USD"}, cny_ctx)` raises `EnvelopeCollision`; equal values pass.
10. **Frontend** (vitest, `ux-command-center/tests/reporting-currency-param.test.ts`): `withCurrencyParam`
    with a null store → unchanged; `/api/x` → `/api/x?currency=USD`; `/api/x?a=1#h` →
    `/api/x?a=1&currency=USD#h`; an existing `currency=` → unchanged; `https://other.example/api/x` and
    `/assets/x` → unchanged. `authFetch` passes the rewritten URL and the original `init` (a `FormData`
    body intact); `createAuthSSE` opens `…?ticket=T&currency=USD`.
11. **Guard:** `scripts/check_live_rate_calls.py` flags a synthetic file that calls
    `get_today_usd_cny_rate()`, ignores the name in a comment, fails on a stale allowlist entry, and
    passes on the tree after WS-5a with the seeded allowlist. `bash scripts/verify.sh` exits 0.

## Validation Checklist

- [ ] V216 and the `schema.sql` mirror; `--check-integrity` unchanged (18 checks) before and after
- [ ] `GET/PUT /settings/reporting-currency` responses captured in the report
- [ ] Tier A golden bodies identical once the envelope is removed (C6); `?currency=USD` says `endpoint_not_converted`
- [ ] verify.sh `[l]` added, allowlist seeded from `money-conversion-layer.md` §A5, `§live-rate-calls` in known-issues
- [ ] `./dev.sh verify --full` green; `./dev.sh smoke` screenshots unchanged (no UI change in WS-5a)
