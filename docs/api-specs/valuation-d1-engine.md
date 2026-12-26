# API Spec: Authoritative valuation engine (D1)

> Feature: the Valuation page answers three questions by itself, with no local script: where five CSI
> indexes stand in their own 10-year history, whether two independent Hang Seng sources both allow a
> purchase, and how far a chosen security is from the owner's own valuation lines.
> Status: **Ready — Approved after Opus review** (roadmap 1A, BACKLOG P11 and B69). Backend in build.
> Last Updated: 2026-12-23

"D1" is the name of the method: the official CSI rolling P/E, a strict 10-year window on the CSI 300
trading calendar, and the share of days at or below today's value. Today the method lives in a local
script (v1.3). The page covers three of the five indexes, ranks them another way (mid-rank, whole
years) and rounds to an integer, so a reading near a decision line cannot be trusted.

**One source per number.** Every D1 percentile comes from `src/services/valuation/d1_engine.py`. The
page, the month-end cockpit (Phase 2) and the MCP server (Phase 3) call the same service functions.
None of them calculates.

**What does not change.** `compute_percentile` (mid-rank), `classify_signal`, `POST /valuation/refresh`,
and the tables `valuation_snapshots` and `valuation_history` stay as they are. US and other assets keep
their current signals.

**What is configurable.** The decision lines (25 / 50 / 75), the veto and pause lines (75) and the flat 1.0 DCA
multiplier are neutral placeholders, not a recommendation. Set your own in `d1_config.py`; the page offers no
control for them. The valuation lines of a single security (an anchor) are entered by the user and
live only in the database.

Every example value is invented. `ACME` is not a real listing. The one exception is the public index readings
in F9, which are the acceptance baseline.

---

## Decisions

### Ruled

| # | Decision | Ruling |
|---|---|---|
| R1 | Service first | All logic sits in domain functions with no FastAPI or UI import. Routes only translate HTTP. |
| R2 | CSI indexes | `000300`, `000905`, `000016`, `931139`, `000510`, direct from CSIndex. CSI 300 dates are the calendar. |
| R3 | Percentile | `count(pe ≤ current) / N × 100`, 2 decimals, 10-year window, both ends included. Used only by D1. |
| R4 | Short history | Under 9.9 years: the percentile and the real length are shown, marked `short_history`, veto check only. |
| R5 | Re-check | Under 0.1 pp from 25, 50 or 75: listed in `near_decision_lines`, `needs_recheck: true`. |
| R6 | Refetch | `POST /valuation/d1/refresh` with `force_refresh`. Own lock and limits, apart from the old refresh. |
| R7 | Hang Seng | Two sources side by side, never merged or averaged. Veto passes only when both are valid and `< 75`. DCA pauses only when both are `> 75`. |
| R8 | Manual fallback | An owner-entered value per source, marked `is_manual`, expiring after 14 days, cleared in one click. |
| R9 | Anchors | A generic `valuation_anchors` table for any ticker (`ACME` P/B in the examples); the 1,500× class A/B unit bug of the vendor's book value is fixed. |
| R10 | Schema | Additive only: four new tables in V231. |
| R11 | Placement | A panel at the top of the Valuation page. No new navigation item. Percentages at 2 decimals. |
| R12 | B69 | The two status tiles with no data source (China 10-year yield, market regime) are removed. |

### Ruled after the independent review (2026-12-23)

| # | Question | Ruling |
|---|---|---|
| Q1 | Age limit of the two Hang Seng sources | 14 days for daily Eniu, weekly Danjuan, all CSI indexes, and every manual override. When Hang Seng source 1 falls back to the monthly official file (`latest_point_source == "hsi_month_end"`), its automatic freshness window is 45 days (`HSI_MONTH_END_MAX_AGE_DAYS`, covering a 31-day month plus a 14-day publication grace window, updated under B71). Once Eniu's daily gap exceeds `HSI_MAX_MISSING_DAYS` (65) and continuous official month-ends cover the post-Eniu span (`HSI_MAX_MISSING_MONTHS = 0`), source 1 transitions to Official Month-End Mode (`frequency: "monthly"`, `data_source: "hsi_month_end"`, `gap_missing_days: 0`, `uncertainty_band: null`, updated under B73). Any missing calendar month still triggers `series_gap`, `official_mismatches` still disables source 1 immediately, `auto_manual_split` stays intact, and a newer manual override within 14 days still beats an older month-end automatic reading (`pick_rule = "latest"`). |
| Q2 | Does one failed fetch disable a source? | No: the last good value stays, with its date and the failure. **Exception:** `official_mismatch` means the source's data is in dispute, so the source is disabled at once and its old automatic value is not used (F3). |
| Q3 | Manual against automatic | **Hang Seng:** between an automatic and a manual value that are both current (within their freshness window: 14 days for daily/weekly/manual, 45 days for an official month-end automatic reading), the later `as_of_date` wins, and the automatic one wins a tie. The gate says `uses_manual: true` and the automatic value stays on show. If the two sit on different sides of the veto or the pause line, `needs_recheck` is forced. **CSI:** automatic first; a manual value counts only when the automatic one is missing or expired. |
| Q4 | DCA multiplier of a short-history index (Consumer 50, A500) | Always `null` with `dca_reason: "short_history"`, for an automatic and for a manual value. |
| Q5 | Exactly on the line (75.00) | CSI passes (`≤ 75`), Hang Seng vetoes (`≥ 75`). |
| Q6 | "Near invalidation" distance | 5% or less to the line. A constant. |

---

## Section A: API Contract

### A1. Endpoints

New router `src/api/routes/valuation_d1.py`, `APIRouter(prefix="/valuation", tags=["Valuation"])`, added
to `ALL_ROUTERS` in `src/api/main.py` so that it is mounted both bare and under `/api`.

| Method | Path | Purpose | Writes |
|---|---|---|---|
| GET | `/valuation/d1` | CSI rows, Hang Seng block, freshness, last attempts | no |
| POST | `/valuation/d1/refresh` | Fetch from the sources, recompute, store | yes |
| PUT | `/valuation/d1/manual-override/{source_key}` | Set the manual value of one source | yes |
| DELETE | `/valuation/d1/manual-override/{source_key}` | Clear the latest one, or all (A4) | yes |
| GET | `/valuation/anchors` | Every anchor with its live evaluation | no |
| PUT | `/valuation/anchors/{ticker}/{metric}` | Create or replace an anchor's settings | yes |
| DELETE | `/valuation/anchors/{ticker}/{metric}` | Remove an anchor | yes |

- No endpoint returns portfolio money. Prices are native listings, which `reporting-currency.md` keeps
  outside both lists in `tests/api/money_endpoints.py`. The registry sizes do not change.
- **Writes.** A write route takes `Depends(get_db)` for the path only: it reads `db.db_path`, closes that read
  connection, and works in `asyncio.to_thread` on `connect_writable_with_retry(path)` (F1). It never uses
  `Depends(get_writable_db)`, whose error text carries the database path and `str(e)`, and never resolves the
  default path again.
- `mark_dirty()` follows every write, also on the 503 path: a failed run has stored its failure statuses.
  verify.sh [k] knows `connect_writable_with_retry` and `refresh_d1` as writers.
- `{ticker}` accepts a slash (`{ticker:path}`), so `BRK/B` reaches the same anchor as `BRK-B`.

**Reading keys** (rows the API returns, snapshots and overrides are stored under):
`csi_000300`, `csi_000905`, `csi_000016`, `csi_931139`, `csi_000510`, `hsi_official`, `hsi_danjuan`.

### A2. `GET /valuation/d1`

Query: `end_date` (optional, `YYYY-MM-DD`). Omitted: the latest stored readings. Given: the same method
recomputed from stored history as of that day, for plans that use the previous month-end's reading. It
fetches nothing. "Today" for every expiry check is then `end_date`, and a manual value dated after it is
ignored. It must lie within the last 365 days, else 422 `end_date_out_of_range`: the first load stores 11
years, which covers a 10-year window that far back. The page has no control for it in 1A.

```typescript
type D1SeriesKey =
  | "csi_000300" | "csi_000905" | "csi_000016" | "csi_931139" | "csi_000510"
  | "hsi_official" | "hsi_danjuan";

type D1VetoGate = "pass" | "vetoed" | "incomplete";

interface D1Panel {
  evaluated_for: string;               // YYYY-MM-DD, today in Asia/Shanghai, or end_date
  method: D1Method;
  csi: D1CsiRow[];                     // always 5, in the order of R2
  hsi: D1HsiBlock;
}

// The rules the engine applied, from the same constants it computes with. An agent that reads the panel
// needs no other source for them.
interface D1Method {
  window_years: 10;
  percentile_rule: "le";
  decision_lines: number[];            // [25, 50, 75]
  near_pp: number;                     // 0.1
  short_history_years: number;         // 9.9
  dca_ladder: {                        // in ascending order; a null bound is open
    min: number | null; min_inclusive: boolean;
    max: number | null; max_inclusive: boolean;
    multiplier: number;
  }[];
  veto_rules: {
    csi: { line: number; vetoed_when: "gt"; sources_required: 1 };
    hsi: { line: number; vetoed_when: "gte"; sources_required: 2 };
  };
  dca_pause_rule: { line: number; paused_when: "gt"; sources_required: 2 };   // Hang Seng only
}

interface D1Reading {
  series_key: D1SeriesKey;
  code: string;                        // "000300", "HSI"
  name: string;                        // "CSI 300"
  name_cn: string;                     // "沪深300"
  in_use: "auto" | "manual" | null;    // null: no usable value, so no gate and no multiplier
  is_manual: boolean;                  // in_use === "manual"
  not_in_use_reason: "no_value" | "auto_expired" | "manual_expired"
    | "series_gap" | "official_mismatch" | null;                 // set when in_use is null
  needs_recheck: boolean;              // recheck_reasons is not empty
  recheck_reasons: (
    | "near_line"                      // the value in use is under 0.1 pp from a decision line
    | "gap_band"                       // source 1: the gap could move it across a line (F3)
    | "auto_manual_split"              // Hang Seng: automatic and manual sit on different sides of a line
  )[];
  auto: D1AutoValue | null;            // last good automatic value, returned even when expired or unusable
  manual: D1ManualValue | null;
  max_age_days: number;                // 14
  last_attempt: {
    status: "ok" | "partial" | "failed" | "never";
    error_code: D1ErrorCode | null;
    attempted_at: string | null;       // ISO 8601, +00:00
  };
}

interface D1AutoValue {
  pe_ttm: number;                      // times, 2 decimals
  percentile: number;                  // 0–100, 2 decimals
  as_of_date: string;                  // last data date in the window
  age_days: number;                    // evaluated_for − as_of_date
  max_age_days: number;                // 14; 45 for hsi_official when latest_point_source === "hsi_month_end" (B71)
  is_expired: boolean;                 // age_days > max_age_days
  window_start: string;                // window_end − 10 years
  window_end: string;                  // the day of the fetch, or end_date
  first_date: string;                  // first data date in the window
  sample_count: number;                // N
  count_le: number;                    // days with pe ≤ current
  actual_years: number;                // 1 decimal
  is_short_history: boolean;
  history_status: "full" | "short_history";
  near_decision_lines: number[];       // subset of decision_lines
  data_source: string;                 // "csindex", "eniu+hsi_month_end", "hsi_month_end", "danjuan"
  latest_point_source: string;         // where the as_of_date point came from
  frequency: "daily" | "weekly" | "monthly";
  gap_missing_days: number;            // m of F3; 0 when nothing is missing
  uncertainty_band: [number, number] | null;   // percentile range when m > 0, 2 decimals
  unusable_reason: "series_gap" | "official_mismatch" | null;   // never used, whatever its age
  calendar: D1Calendar | null;         // CSI only; null for Hang Seng and when end_date is given
  fetched_at: string;
}

interface D1Calendar {
  calendar_source: "csi300" | "csi300_stored" | "majority";   // F2 step 5
  dropped_dates: string[];             // in this series, not on the calendar (removed)
  missing_dates: string[];             // on the calendar between first and last date, absent here
}

interface D1ManualValue {
  pe_ttm: number;
  percentile: number;
  as_of_date: string;
  age_days: number;
  is_expired: boolean;
  near_decision_lines: number[];
  source_label: string;                // as typed, never translated
  notes: string | null;
  updated_at: string;
}

interface D1CsiRow extends D1Reading {
  veto_gate: D1VetoGate;               // ≤ 75 pass, > 75 vetoed, no usable value incomplete
  dca_multiplier: number | null;       // of the ladder step that holds the percentile
  dca_reason: "short_history" | "no_usable_value" | null;   // set when dca_multiplier is null
}

interface D1HsiSource extends D1Reading {
  at_or_above_veto_line: boolean | null;   // null: no usable value
}

interface D1HsiBlock {
  sources: [D1HsiSource, D1HsiSource];     // hsi_official, hsi_danjuan
  veto_gate: D1VetoGate;
  uses_manual: boolean;                    // a manual value is in use in at least one source
  dca_pause: boolean | null;               // null: cannot be decided
}

type D1ErrorCode =
  | "rate_limited" | "timeout" | "network_error" | "http_error" | "bad_payload" | "no_pe_rows"
  | "series_gap" | "series_shrunk" | "official_mismatch" | "budget_exhausted" | "internal_error";
```

A row with nothing stored is still returned, with `auto: null`, `in_use: null` and
`last_attempt.status: "never"`. That is honest absence, not an error.

Example, trimmed to two of the five CSI rows (synthetic values):

```json
{
  "evaluated_for": "2026-12-23",
  "method": {
    "window_years": 10, "percentile_rule": "le", "decision_lines": [25, 50, 75], "near_pp": 0.1,
    "short_history_years": 9.9,
    "dca_ladder": [
      { "min": null, "min_inclusive": false, "max": null, "max_inclusive": false, "multiplier": 1.0 }
    ],
    "veto_rules": {
      "csi": { "line": 75, "vetoed_when": "gt", "sources_required": 1 },
      "hsi": { "line": 75, "vetoed_when": "gte", "sources_required": 2 }
    },
    "dca_pause_rule": { "line": 75, "paused_when": "gt", "sources_required": 2 }
  },
  "csi": [
    {
      "series_key": "csi_000905", "code": "000905", "name": "CSI 500", "name_cn": "中证500",
      "in_use": "auto", "is_manual": false, "not_in_use_reason": null,
      "needs_recheck": true, "recheck_reasons": ["near_line"],
      "auto": {
        "pe_ttm": 24.10, "percentile": 74.95, "as_of_date": "2026-12-22", "age_days": 1, "max_age_days": 14, "is_expired": false,
        "window_start": "2016-12-23", "window_end": "2026-12-23", "first_date": "2016-12-23",
        "sample_count": 2427, "count_le": 1819, "actual_years": 10.0,
        "is_short_history": false, "history_status": "full", "near_decision_lines": [75],
        "data_source": "csindex", "latest_point_source": "csindex", "frequency": "daily",
        "gap_missing_days": 0, "uncertainty_band": null, "unusable_reason": null,
        "calendar": { "calendar_source": "csi300", "dropped_dates": ["2018-06-18"], "missing_dates": [] },
        "fetched_at": "2026-12-23T01:05:12+00:00"
      },
      "manual": null, "max_age_days": 14,
      "last_attempt": { "status": "ok", "error_code": null, "attempted_at": "2026-12-23T01:05:12+00:00" },
      "veto_gate": "pass", "dca_multiplier": 1, "dca_reason": null
    },
    {
      "series_key": "csi_931139", "code": "931139", "name": "CSI Consumer 50", "name_cn": "中证消费50",
      "in_use": "auto", "is_manual": false, "not_in_use_reason": null,
      "needs_recheck": false, "recheck_reasons": [],
      "auto": {
        "pe_ttm": 19.40, "percentile": 36.84, "as_of_date": "2026-12-22", "age_days": 1, "max_age_days": 14, "is_expired": false,
        "window_start": "2016-12-23", "window_end": "2026-12-23", "first_date": "2019-03-07",
        "sample_count": 1900, "count_le": 700, "actual_years": 7.8,
        "is_short_history": true, "history_status": "short_history", "near_decision_lines": [],
        "data_source": "csindex", "latest_point_source": "csindex", "frequency": "daily",
        "gap_missing_days": 0, "uncertainty_band": null, "unusable_reason": null,
        "calendar": { "calendar_source": "csi300", "dropped_dates": [], "missing_dates": [] },
        "fetched_at": "2026-12-23T01:05:19+00:00"
      },
      "manual": null, "max_age_days": 14,
      "last_attempt": { "status": "ok", "error_code": null, "attempted_at": "2026-12-23T01:05:19+00:00" },
      "veto_gate": "pass", "dca_multiplier": null, "dca_reason": "short_history"
    }
  ],
  "hsi": {
    "sources": [
      {
        "series_key": "hsi_official", "code": "HSI", "name": "Hang Seng Index", "name_cn": "恒生指数",
        "in_use": "manual", "is_manual": true, "not_in_use_reason": null,
      "needs_recheck": false, "recheck_reasons": [],
        "auto": {
          "pe_ttm": 12.60, "percentile": 58.00, "as_of_date": "2026-11-30", "age_days": 23, "max_age_days": 45, "is_expired": false,
          "window_start": "2016-12-23", "window_end": "2026-12-23", "first_date": "2016-12-23",
          "sample_count": 2250, "count_le": 1305, "actual_years": 9.9,
          "is_short_history": false, "history_status": "full", "near_decision_lines": [],
          "data_source": "eniu+hsi_month_end", "latest_point_source": "hsi_month_end", "frequency": "daily",
          "gap_missing_days": 20, "uncertainty_band": [57.49, 58.37], "unusable_reason": null,
          "calendar": null, "fetched_at": "2026-12-23T01:06:02+00:00"
        },
        "manual": {
          "pe_ttm": 12.40, "percentile": 55.50, "as_of_date": "2026-12-21", "age_days": 2, "is_expired": false,
          "near_decision_lines": [], "source_label": "Terminal screen, daily P/E", "notes": null,
          "updated_at": "2026-12-22T02:10:00+00:00"
        },
        "max_age_days": 14,
        "last_attempt": { "status": "ok", "error_code": null, "attempted_at": "2026-12-23T01:06:02+00:00" },
        "at_or_above_veto_line": false
      },
      {
        "series_key": "hsi_danjuan", "code": "HSI", "name": "Hang Seng Index", "name_cn": "恒生指数",
        "in_use": "auto", "is_manual": false, "not_in_use_reason": null,
      "needs_recheck": false, "recheck_reasons": [],
        "auto": {
          "pe_ttm": 10.30, "percentile": 40.70, "as_of_date": "2026-12-22", "age_days": 1, "max_age_days": 14, "is_expired": false,
          "window_start": "2016-12-23", "window_end": "2026-12-23", "first_date": "2016-12-26",
          "sample_count": 516, "count_le": 210, "actual_years": 10.0,
          "is_short_history": false, "history_status": "full", "near_decision_lines": [],
          "data_source": "danjuan", "latest_point_source": "danjuan", "frequency": "weekly",
          "gap_missing_days": 0, "uncertainty_band": null, "unusable_reason": null,
          "calendar": null, "fetched_at": "2026-12-23T01:06:04+00:00"
        },
        "manual": null, "max_age_days": 14,
        "last_attempt": { "status": "ok", "error_code": null, "attempted_at": "2026-12-23T01:06:04+00:00" },
        "at_or_above_veto_line": false
      }
    ],
    "veto_gate": "pass",
    "uses_manual": true,
    "dca_pause": false
  }
}
```

### A3. `POST /valuation/d1/refresh`

```typescript
interface D1RefreshRequest {
  force_refresh?: boolean;                        // default false
  targets?: ("csindex" | "hsi" | "anchors")[];    // default: all three
  allow_shrink?: boolean;                         // default false; see "Recovery" in F6. No control on the page
}

interface D1RefreshResponse {
  status: "ok" | "partial" | "skipped";           // skipped: nothing had to be fetched
  forced: boolean;
  started_at: string;
  finished_at: string;
  results: {
    key: string;                                  // a reading key, "ACME/pb_ratio", or "anchors" when none is set
    outcome: "refreshed" | "failed"
      | "skipped_today"                           // fetched successfully earlier today
      | "skipped_recent"                          // forced, but fetched under 60 seconds ago
      | "skipped_not_configured";                 // target "anchors" with no anchor
    as_of_date: string | null;
    error_code: D1ErrorCode | null;
  }[];
}
```

- **Cache**: without `force_refresh`, a target whose last attempt succeeded on the same Asia/Shanghai day
  is skipped. A `partial` or `failed` last attempt is fetched again. The five CSI indexes are one unit: they are all skipped or all fetched, because the
  calendar must come from the same run. The Hang Seng sources and the anchors are judged one by one.
- **Force** bypasses the cache and nothing else. The lock and the limits still apply.
- **Limits**, in process, separate from `_refresh_lock` and `_daily_counts` in `collector.py`: one run at
  a time; 60 seconds between two network runs of the same key; 10 forced runs per Asia/Shanghai day
  (`UIS_D1_FORCED_DAILY_LIMIT`).
  A key that has never been fetched is exempt from the 60 seconds, so a new anchor loads at once. A key still
  inside its 60 seconds is left out of the run; 429 only when no key is left.
- **Synchronous.** The route closes its read connection, runs the work in `asyncio.to_thread`, and
  answers when done. A normal run takes under a minute; the budget is 240 seconds (F5).
- **No anchor configured**: the target `anchors` answers `skipped_not_configured`. It is not an attempt, so it
  never turns a run into "all failed".
- **All attempted keys failed** → 503 with the Rule 12 envelope. Each failure is stored first, so the
  next `GET` shows the reason on every row. Some failed → 200 with `status: "partial"`. A Hang Seng
  source 1 with one of its two components missing (F3) is `refreshed` with an `error_code`, and makes the
  run `partial` too.

### A4. Manual values

`PUT /valuation/d1/manual-override/{source_key}` stores one value per source **and data date**: the same date
is replaced, another date is added beside it. A value entered this month therefore never overwrites the one
last month's gate was read with. The response is the row's `D1Reading`. All seven reading keys are accepted.

```typescript
interface D1ManualOverrideRequest {
  pe_ttm: number;          // 0 < x ≤ 500
  percentile: number;      // 0–100, stored at 2 decimals
  as_of_date: string;      // within the last 14 days, not in the future
  source_label: string;    // 1–80 characters after trimming
  notes?: string | null;   // up to 500 characters
}
```

**Reading.** `GET` uses the latest value with `as_of_date <= evaluated_for`.

**Clearing.** `DELETE` removes the latest value, the one the card shows. `?scope=all` removes every value of
the source. Older values are kept by default because an `end_date` read may need them. If an older value is
still within 14 days it is shown next, labelled with its own date.

```typescript
interface D1ManualClearResponse {
  source_key: string;
  cleared: boolean;        // false when there was nothing to clear; still 200
  removed: number;
  remaining: number;       // older values still stored
}
```

### A5. Anchors

```typescript
type AnchorStatus = "below_recovery" | "neutral" | "near_invalidation" | "invalidated";

interface ValuationAnchor {
  ticker: string;                          // "ACME"; BRK/B and BRK.B are normalized to BRK-B
  metric: "pb_ratio";                      // the only metric in 1A
  // settings, owner-entered
  invalidation_threshold: number | null;
  recovery_threshold: number | null;
  historical_median: number | null;
  manual_denominator: number | null;       // book value per share, in the share class's own currency
  denominator_as_of: string | null;        // report date of manual_denominator
  notes: string | null;
  // evaluation
  current_value: number | null;            // P/B, 2 decimals
  price: number | null;
  price_currency: string | null;           // "USD"; null until the first anchors refresh
  price_date: string | null;
  price_source: "market_daily" | "yfinance" | null;
  price_is_stale: boolean;                 // over 7 days old
  denominator: {
    value: number;
    as_of: string | null;                  // report date; null when the vendor gives none (then is_stale)
    source: "manual" | "yfinance";
    share_class_ratio: number;             // 1500 when an A-share figure was converted, else 1
    is_stale: boolean;                     // report date over 160 days ago, or unknown
    sec_check: "verified" | "mismatch" | "unavailable" | "not_applicable";
  } | null;
  invalidation: { distance_pct: number; target_price: number } | null;
  recovery: { distance_pct: number; target_price: number } | null;
  status: AnchorStatus | null;
  status_reason: "thresholds_not_set" | "price_missing" | "denominator_missing"
    | "denominator_mismatch" | "currency_mismatch" | null;      // set when status is null
  last_attempt: { status: "ok" | "failed" | "never"; error_code: D1ErrorCode | null; attempted_at: string | null };
}
```

`distance_pct = (line / current_value − 1) × 100`: the price move that would reach the line, positive
when the line is above. `target_price = line × denominator.value`.

`GET /valuation/anchors` returns `{ "anchors": ValuationAnchor[] }`, sorted by ticker and metric. Example
(synthetic):

```json
{
  "anchors": [
    {
      "ticker": "ACME", "metric": "pb_ratio",
      "invalidation_threshold": 2.10, "recovery_threshold": 1.30, "historical_median": 1.50,
      "manual_denominator": null, "denominator_as_of": null, "notes": "Example anchor",
      "current_value": 1.60, "price": 320.00, "price_currency": "USD", "price_date": "2026-12-22",
      "price_source": "market_daily", "price_is_stale": false,
      "denominator": {
        "value": 200.00, "as_of": "2026-09-30", "source": "yfinance",
        "share_class_ratio": 1, "is_stale": false, "sec_check": "not_applicable"
      },
      "invalidation": { "distance_pct": 31.25, "target_price": 420.00 },
      "recovery": { "distance_pct": -18.75, "target_price": 260.00 },
      "status": "neutral", "status_reason": null,
      "last_attempt": { "status": "ok", "error_code": null, "attempted_at": "2026-12-23T01:06:09+00:00" }
    }
  ]
}
```

`PUT /valuation/anchors/{ticker}/{metric}` takes the six settings and replaces all of them (an omitted
field becomes `null`). It returns the evaluated `ValuationAnchor` and fetches nothing. The page then calls
A3 with `targets: ["anchors"]`. Rules: at least one of the two lines; every number above 0; recovery below
invalidation; `manual_denominator` and `denominator_as_of` given together, the date not in the future.

`DELETE` answers `{"ticker": "...", "metric": "...", "deleted": true}`; 404 `anchor_not_found` when absent.

No anchor is seeded: the lines are the owner's.

### A6. Errors

| Status | Body | When |
|---|---|---|
| 404 | `{"detail": "unknown_source"}`, `{"detail": "anchor_not_found"}` | Unknown reading key; anchor absent on DELETE |
| 409 | `{"detail": "d1_refresh_in_progress"}` + `Retry-After: 5` | Another D1 refresh is running |
| 422 | `{"detail": "<code>"}` | `end_date_out_of_range`, `refresh_target_invalid`, `override_value_invalid`, `override_date_out_of_range`, `override_label_invalid`, `clear_scope_invalid`, `notes_too_long`, `anchor_metric_unsupported`, `anchor_lines_invalid`, `anchor_denominator_incomplete`, `anchor_ticker_invalid` |
| 429 | `{"detail": "d1_refresh_rate_limited"}` + `Retry-After` | The 60-second or the daily limit |
| 503 | `{"error": {"code": "ERR_VALUATION_D1_REFRESH", "message"}}` | Every attempted key failed |
| 500 / 503 | `{"error": {"code": "ERR_VALUATION_D1" / "ERR_VALUATION_ANCHORS", "message"}}` | Any other exception |

- Unhandled exceptions: `return api_error_response(exc, context="valuation_d1")`. Never `str(e)`, never 200
  with empty data (Rule 12).
- The request models leave every value the owner types unchecked, and the service raises
  `D1ValidationError(code)`, so a 422 on such a value carries one of the codes above and never a list the page
  cannot show. A body that is not a JSON object still gets FastAPI's own 422; the page never sends one.
- `D1ErrorCode` values are data inside a 200, one per row. They say why a source failed; the raw exception
  goes to the log.

---

## Section B: Data Binding Map

`pct2(x)` = `formatPercentAlreadyScaled(x, 2)`. `num2(x)` = `formatNumber` with 2 decimals. Dates use
`formatDate`. Prices use `useNativeMoney` with `price_currency`.

| # | UI element | Location | API field | Format |
|---|---|---|---|---|
| 1 | Index name | CSI table, col 1 | `csi[].name` / `name_cn` by language, `code` below | text |
| 2 | PE-TTM | CSI table, col 2 | value in use `.pe_ttm`, else `auto.pe_ttm` muted | `num2` |
| 3 | 10-year %ile | CSI table, col 3 | value in use `.percentile`, else `auto.percentile` muted | `pct2`, `49.20%` |
| 4 | Re-check badge | beside #3 | `needs_recheck`, `recheck_reasons` | warning pill, reason in the tooltip |
| 5 | Sample | CSI table, col 4 | `auto.sample_count`, `auto.actual_years` | `2,427 · 10.0y` |
| 6 | Short-history badge | beside #5 | `auto.history_status` | neutral pill |
| 7 | Veto gate | CSI table, col 5 | `veto_gate` | pill: success / danger / warning |
| 8 | DCA multiplier | CSI table, col 6 | `dca_multiplier`, `dca_reason` | `1×`, or the reason |
| 9 | As of | CSI table, col 7 | value in use `.as_of_date` | date; expired pill with age |
| 10 | Last-attempt failure | under #9 | `last_attempt.status`, `.error_code` | small warning text |
| 11 | Calendar check | disclosure under the CSI table | `auto.calendar.*` per index | date list |
| 12 | Source title | Hang Seng card | fixed text per `series_key`, `auto.frequency` (shows "Monthly" / "月频" on `hsi_official` when `auto.frequency === "monthly"` or `auto.latest_point_source === "hsi_month_end"`) | text |
| 13 | PE-TTM, percentile, as of | Hang Seng card | as #2, #3, #9 | as above |
| 14 | Latest-point source and gap | Hang Seng card 1 | `auto.frequency`, `auto.latest_point_source`, `.sample_count`, `.actual_years`, `.gap_missing_days`, `.uncertainty_band` | monthly series caption when `frequency === "monthly"`; month-end caption when daily + `hsi_month_end`; `20 days missing · 57.49%–58.37%` when `gap_missing_days > 0` |
| 15 | Manual block | Hang Seng card | `manual.*`, `is_manual`, `source_label` | pill "Manual"; label as typed |
| 16 | Not usable | Hang Seng card | `not_in_use_reason`, `auto.age_days` | warning notice |
| 17 | Hang Seng veto gate | strip above the two cards | `hsi.veto_gate`, `hsi.uses_manual` | pill, plus "Uses a manual value" |
| 18 | DCA pause | strip above the two cards | `hsi.dca_pause` | Pause / Continue / Unknown |
| 19 | Anchor title and status | anchor card | `ticker`, `metric`, `status`, `status_reason` | text and pill |
| 20 | PB | anchor card | `current_value` | `num2` |
| 21 | Price | anchor card | `price`, `price_date`, `price_is_stale` | native money, date |
| 22 | Book value per share | anchor card | `denominator.value`, `.source`, `.as_of`, `.sec_check`, `.is_stale` | native money, caption |
| 23 | To invalidation line | anchor card | `invalidation_threshold`, `invalidation.distance_pct`, `.target_price` | `2.10 · +31.25% · $420.00` |
| 24 | To recovery line | anchor card | `recovery_threshold`, `recovery.distance_pct`, `.target_price` | `1.30 · −18.75% · $260.00` |
| 25 | Historical median, notes | anchor card | `historical_median`, `notes` | `num2`, text as typed |
| 26 | Collapsed summary | panel header | `hsi.veto_gate`, count of `needs_recheck` | one line |

Rules for every figure:

- `null` shows `—` with its reason next to it, never 0.
- An expired value stays visible, muted, with the "Expired" pill. It never feeds a gate.
- A percentile in this panel is never rounded to fewer than 2 decimals.

---

## Section C: Demo Data Markers

Mockups use only the synthetic values of the A2 and A5 examples.

| Placeholder | Meaning |
|---|---|
| `24.10`, `74.95%`, `2,427 · 10.0y` | CSI row near a line: must show the re-check badge |
| `36.84%`, `1,900 · 7.8y` | Short-history row: percentile and years shown, no multiplier |
| `58.00%` / `55.50%` | Hang Seng source 1: month-end automatic value (23 d, current under 45-day window) and newer manual value in use |
| `1.60`, `$320.00`, `$200.00` | Anchor example |

Static, not to be replaced: the index names and codes, the two source titles, the column heads, the
decision lines 25 / 50 / 75.

---

## Section D: Component Reference

### D.1 Layout

> **Superseded:** Consolidated into the unified Core Indexes & Market Benchmarks table and top-level sequential refresh in [valuation-consolidation.md](valuation-consolidation.md) (§3.2–§3.6). Sections A, B, C, E, and F of this document remain authoritative for the D1 engine and endpoints.

The panel is the first block after the page's status block, above "Holdings". It is mounted **outside** the
page's `loading` branch: a page refresh, or a snapshot request that hangs, must not unmount it, because that
would close an open form and lose what was typed.

```
┌ Authoritative Valuation (D1) ─────────────────── [Refresh D1] [▾ Hide] ┐
│ ⚠ CSI 500 within 0.1 pp of a decision line. Fetched 09:05. [Fetch again]│
│                                                                        │
│ CSI INDEXES                                                            │
│ Index        PE-TTM  10y %ile        Days · years   Veto    DCA   As of │
│ CSI 300       13.50  49.03%          2,427 · 10.0y  Pass    1×    12-22 │
│ CSI 500       24.10  74.95% Re-check 2,427 · 10.0y  Pass    1×    12-22 │
│ SSE 50        11.90  82.12%          2,427 · 10.0y  Defer   1×          │
│ Consumer 50   19.40  36.84%          1,900 · 7.8y   Pass    Veto only   │
│ A500          14.80  44.00%            550 · 2.3y   Pass    Veto only   │
│ ▸ Calendar check                                                       │
│                                                                        │
│ HANG SENG INDEX · TWO SOURCES       Veto: Pass     DCA pause: Continue  │
│ ┌ Source 1 · official method ──┐  ┌ Source 2 · independent ─────────┐  │
│ │ 12.40   55.50%   Manual      │  │ 10.30   40.70%                  │  │
│ │ Auto 58.00% · 2026-11-30 (23 d)│  │ As of 2026-12-22 · weekly       │  │
│ │ [Edit manual value] [Clear]  │  │                                 │  │
│ └──────────────────────────────┘  └─────────────────────────────────┘  │
│                                                                        │
│ VALUATION ANCHORS                                       [Add anchor]   │
│ ┌ ACME · PB         Between the lines ┐                                │
│ │ 1.60   $320.00 / $200.00            │                                │
│ │ Invalidation 2.10 · +31.25% · $420.00│                               │
│ │ Recovery     1.30 · −18.75% · $260.00│   [Edit]                      │
│ └─────────────────────────────────────┘                                │
└────────────────────────────────────────────────────────────────────────┘
```

- The three segments are stacked, so a decision needs no tab switch. The whole panel collapses to its
  header with the summary line (binding 26). The choice is kept in `localStorage` as
  `valuation.d1.open`, default open.
- Under 900 px the Hang Seng cards stack and the CSI table scrolls inside its own container.

### D.2 Files

> **Superseded:** `D1Panel.tsx`, `D1IndexTable.tsx`, and `D1HangSeng.tsx` are retired and replaced by `CoreBenchmarksSection.tsx` and modular valuation sections in [valuation-consolidation.md](valuation-consolidation.md) (§3.1).

| File | Holds |
|---|---|
| `ux-command-center/components/valuation/D1Panel.tsx` | Loading, refetch, error state, collapse |
| `ux-command-center/components/valuation/D1IndexTable.tsx` | CSI table and calendar check |
| `ux-command-center/components/valuation/D1HangSeng.tsx` | Gate strip and the two source cards |
| `ux-command-center/components/valuation/D1ManualModal.tsx` | Manual value form |
| `ux-command-center/components/valuation/AnchorCards.tsx` | Anchor cards |
| `ux-command-center/components/valuation/AnchorModal.tsx` | Anchor form and its delete |
| `ux-command-center/components/valuation/d1Types.ts` | The Section A types |
| `ux-command-center/src/services/api/valuation.ts` | Seven new methods (D.4) |

- Built from the shared set in `components/operations/`: `OpsTable`, `Card`, `Pill`, `Notice`, `Disclosure`,
  `ModalShell`, `ActionBtn`; failures use `components/ActionErrorBanner.tsx`. No new visual language.
- Every new file is added to `ux-command-center/i18n-converted-files.json`.
- `Valuation.tsx` gains one line (`<D1Panel />`) and loses the B69 tiles. The line sits outside the
  `loading ? … : …` branch, so the panel stays mounted while the page reloads. The panel loads on its own: its
  failure never blanks the rest of the page, nor the reverse.

### D.3 Every control and its handler (Rule 19)

| Control | Component | Handler | Effect |
|---|---|---|---|
| Collapse / expand | D1Panel | `handleToggle` | Local state and `localStorage` |
| Refresh D1 | D1Panel | `handleRefetch(false)` | A3, then reload |
| Fetch again (in the "already fetched today" notice) | D1Panel | `handleRefetch(true)` | A3 forced |
| Fetch again (in the near-line notice) | D1Panel | `handleRefetch(true, targets)` | A3 forced, only `csindex` or `hsi` |
| Retry (panel failed to load) | D1Panel | `loadPanel` | A2 and `GET /valuation/anchors` |
| Dismiss error | ActionErrorBanner | `setActionError(null)` | Local |
| Calendar check | D1IndexTable | `handleToggleCalendar` | Local |
| Enter a value / Edit manual value | D1HangSeng, D1IndexTable | `openManual(seriesKey)` | Opens the modal |
| Clear manual value | D1HangSeng, D1IndexTable | `handleClearManual(seriesKey)` | DELETE override, reload |
| Save / Cancel (manual) | D1ManualModal | `handleSaveManual` / `onClose` | PUT override, reload |
| Add anchor / Edit | AnchorCards | `openAnchor(anchor or null)` | Opens the modal |
| Save / Cancel (anchor) | AnchorModal | `handleSaveAnchor` / `onClose` | PUT anchor, A3 `["anchors"]`, reload |
| Delete, then confirm in the same modal | AnchorModal | `handleDeleteAnchor` | DELETE anchor, reload |

- "Clear manual value" sends the plain DELETE (the latest value). If `remaining` is above 0 and an older value
  is now in use, the reload shows it with its own date.
- "Enter a value" always shows on the two Hang Seng cards. On a CSI row it shows only when `in_use` is not
  `auto`.
- All action buttons are disabled while a request runs. A refetch shows its label with the time limit,
  because a run can take minutes.
- The near-line notice covers `near_line` only. `gap_band` and `auto_manual_split` have their own text on the
  Hang Seng card, because fetching again does not settle them.
- The near-line notice shows the time of the last fetch (`auto.fetched_at`). After a re-check that confirms the
  reading, the notice stays and the new time is the proof that the re-check was done.
- A form keeps what was typed when saving fails, and shows the banner inside the modal.
- After an anchor is saved, a failed or rate-limited fetch is reported as a failed fetch, never as a failed
  save.
- The page's own "Refresh Data" button is unchanged and does not touch D1.

### D.4 API client

New methods in `valuationApi`: `getValuationD1`, `refreshValuationD1`, `putD1ManualOverride`,
`deleteD1ManualOverride`, `getValuationAnchors`, `putValuationAnchor`, `deleteValuationAnchor`. All use
`authFetch`. A known `detail` code maps to its `errors:valuation.d1.*` text; anything else goes through
`safeReadError`. A raw code is never shown.

### D.5 Other changes on the page

1. **Percentages.** `PctText` shows `pct2` for every row: `49.20% · 10y`. The ordinal suffix goes, and the
   `percentileYears` key and both table footnotes that describe "Nth percentile" are reworded.
2. **No second answer.** *(Superseded by [valuation-consolidation.md](valuation-consolidation.md) §1.1 & §3.3: duplicate CSI benchmark rows and the "See D1 above" placeholder are removed in favor of the unified Core Indexes & Market Benchmarks table, and D1-aware `PctText` renders exact 2-decimal percentiles or honest absence on watched CN indexes.)* The benchmark rows `沪深300`, `中证500` and `上证50` still hold a mid-rank percentile
   from the old collector. Their percentile cell shows "See D1 above" instead. PE-TTM, PB, signal and
   source stay. Fund rows carry no percentile today, so nothing else on the page conflicts.
3. **B69.** The "CN 10Y" and "Regime" tiles are removed and the grid becomes two columns. The USD/CNY line
   that sat under "CN 10Y" moves to the footer strip, before the time zone. Keys `statusBlock.cn10y`,
   `statusBlock.regime` and `statusBlock.noSource` are deleted in both languages.

---

## Section E: Data Quality Requirements

### E1. Language

New keys in `ux-command-center/src/i18n/locales/{en,zh-CN}/valuation.json`, under `d1` unless noted.
PE-TTM, PB and tickers stay in English in both languages.

**Panel**

| Key | English | zh-CN |
|---|---|---|
| `title` | Authoritative Valuation (D1) | D1权威估值 |
| `subtitle` | Share of days in the past 10 years with a PE-TTM at or below the current one | 近10年中PE-TTM不高于当前值的交易日占比 |
| `show` / `hide` | Show / Hide | 展开 / 收起 |
| `summaryGate` | Hang Seng veto gate: {{gate}} | 恒生指数否决闸：{{gate}} |
| `summaryRecheck` | {{count}} near a decision line | {{count}} 项接近决策线 |
| `refresh` | Refresh D1 | 刷新D1 |
| `refreshing` | Fetching… this can take up to 5 minutes | 正在取数…最长约需5分钟 |
| `fetchAgain` | Fetch again | 重新取数 |
| `alreadyToday` | Already fetched today. | 今日已取数。 |
| `refreshDone` | {{count}} updated | 已更新 {{count}} 项 |
| `refreshPartial` | {{ok}} updated, {{failed}} failed: {{names}} | 已更新 {{ok}} 项，{{failed}} 项失败：{{names}} |
| `loading` | Loading D1 readings… | 正在加载D1读数… |
| `loadFailed` | The D1 panel could not be loaded | D1面板加载失败 |
| `retry` | Retry | 重试 |
| `empty` | No D1 reading yet. Click "Refresh D1" to fetch. | 暂无D1读数，请点击「刷新D1」取数。 |
| `nearLine` | {{names}} within 0.1 pp of a decision line. Fetched {{time}}. Fetch again before deciding. | {{names}}距决策线不足0.1个百分点，取数时间{{time}}，决策前请重新取数复核。 |

**CSI table and shared labels**

| Key | English | zh-CN |
|---|---|---|
| `csi.title` | CSI Indexes | 中证指数 |
| `cols.index` | Index | 指数 |
| `cols.pe` | PE-TTM | PE-TTM |
| `cols.percentile` | 10-Year %ile | 10年%位 |
| `cols.sample` | Days · Years | 样本 · 年数 |
| `cols.gate` | Veto Gate | 否决闸 |
| `cols.dca` | DCA Multiplier | 定投倍数 |
| `cols.asOf` | As of | 截至 |
| `sampleYears` | {{days}} · {{years}}y | {{days}} 天 · {{years}} 年 |
| `gate.pass` | Pass | 放行 |
| `gate.vetoed` | Defer | 推迟 |
| `gate.incomplete` | Incomplete | 数据不全 |
| `dca.value` | {{value}}× | {{value}}× |
| `dca.pause` | 0× · pause | 0× · 暂停 |
| `dca.vetoOnly` | Veto check only | 仅作否决闸 |
| `badge.recheck` | Re-check | 需复核 |
| `badge.shortHistory` | Short history | 历史不足10年 |
| `badge.manual` | Manual | 手动录入 |
| `badge.expired` | Expired · {{days}} days old | 已过期 · 距今 {{days}} 天 |
| `lastAttemptFailed` | Last fetch failed: {{reason}} | 最近一次取数失败：{{reason}} |
| `calendar.title` | Calendar check | 交易日历诊断 |
| `calendar.dropped` | Removed, CSI 300 did not trade: {{dates}} | 剔除（沪深300当日未交易）：{{dates}} |
| `calendar.missing` | Missing, CSI 300 traded: {{dates}} | 缺失（沪深300当日有交易）：{{dates}} |
| `calendar.none` | No differences from the CSI 300 calendar | 与沪深300交易日历一致 |
| `calendar.stored` | CSI 300 could not be fetched. Its stored dates are used, with a majority vote for newer days | 沪深300取数失败，沿用已存的沪深300日期，更新的日期用多数决 |
| `calendar.majority` | CSI 300 could not be fetched and has no stored dates, so the calendar is a majority vote | 沪深300取数失败且无已存日期，交易日历改用多数决 |

**Hang Seng and manual value**

| Key | English | zh-CN |
|---|---|---|
| `hsi.title` | Hang Seng Index · Two Sources | 恒生指数 · 双数据源 |
| `hsi.note` | Two independent sources, never merged or averaged | 两个独立数据源，不合并、不取平均 |
| `hsi.official` | Source 1 · official method | 数据源1 · 官方口径 |
| `hsi.danjuan` | Source 2 · independent | 数据源2 · 独立口径 |
| `hsi.daily` / `hsi.weekly` / `hsi.monthly` | Daily / Weekly / Monthly | 日频 / 周频 / 月频 |
| `hsi.monthEnd` | Latest point: month-end figure from Hang Seng Indexes | 最新点：恒生指数公司月末数据 |
| `hsi.monthlySeries` | Official month-end series: {{months}} months · {{years}}y (Hang Seng Indexes) | 官方月末序列：{{months}} 个月 · {{years}} 年（恒生指数公司） |
| `hsi.sampleMonths` (Sample column in monthly mode) | {{months}} mo · {{years}}y | {{months}} 个月 · {{years}} 年 |
| `hsi.gap` | {{days}} trading days missing before it, so the percentile lies between {{low}} and {{high}} | 此前约缺 {{days}} 个交易日，百分位在 {{low}} 至 {{high}} 之间 |
| `hsi.gapRecheck` | The missing days could move this reading across a decision line. Check it by hand. | 缺失的交易日可能使读数越过决策线，请人工核对。 |
| `hsi.splitRecheck` | The automatic and the manual value fall on different sides of a decision line. Check which one is right. | 自动值与手动值分处决策线两侧，请核对以哪个为准。 |
| `hsi.usesManual` | Uses a manual value | 使用了手动值 |
| `hsi.dcaPause` | DCA pause | 定投暂停 |
| `hsi.pauseYes` / `pauseNo` / `pauseUnknown` | Pause / Continue / Unknown | 暂停 / 继续 / 未知 |
| `hsi.noUsable` | No value from the last {{days}} days: {{reason}} | 近 {{days}} 天内无可用数值：{{reason}} |
| `manual.enter` / `manual.edit` / `manual.clear` | Enter a value / Edit manual value / Clear manual value | 手动录入 / 修改手动值 / 清除手动值 |
| `manual.title` | Manual value · {{source}} | 手动录入 · {{source}} |
| `manual.helpHsi` | Of the automatic and the manual value, the one with the later data date is used, and the automatic one on the same date. Daily/weekly and manual values expire after {{days}} days; official month-end values expire after {{monthEndDays}} days. | 自动值与手动值均未过期时，取数据日期较新的一个，日期相同取自动值。日频/周频自动值与手动值在 {{days}} 天后过期，官方月末值在 {{monthEndDays}} 天后过期。 |
| `manual.helpCsi` | Used only while the automatic value is missing or more than {{days}} days old. | 仅在自动值缺失或超过 {{days}} 天时使用。 |
| `manual.percentile` | 10-year percentile (%) | 10年历史百分位（%） |
| `manual.asOf` | Data date | 数据日期 |
| `manual.sourceLabel` | Where it came from | 数据出处 |
| `manual.notes` | Notes (optional) | 备注（可选） |
| `manual.standby` | On standby: the automatic value is used | 备用：当前使用自动值 |
| `save` / `saving` / `cancel` | Save / Saving… / Cancel | 保存 / 保存中… / 取消 |

**Anchors**

| Key | English | zh-CN |
|---|---|---|
| `anchors.title` | Valuation Anchors | 估值锚点 |
| `anchors.add` / `edit` / `delete` | Add anchor / Edit / Delete | 添加锚点 / 编辑 / 删除 |
| `anchors.empty` | No anchor yet. Add a security and its lines. | 暂无锚点，请添加标的及其估值线。 |
| `anchors.bvps` | Book value per share | 每股账面价值 |
| `anchors.price` | Price | 股价 |
| `anchors.invalidation` / `recovery` | Invalidation line / Recovery line | 证伪线 / 恢复线 |
| `anchors.median` | Historical median | 历史中位数 |
| `anchors.sourceAuto` / `sourceManual` | Automatic · report of {{date}} / Manual · report of {{date}} | 自动 · {{date}}财报 / 手动 · {{date}}财报 |
| `anchors.sec.verified` / `mismatch` / `unavailable` | SEC check passed / SEC check differs / SEC check unavailable | SEC核对一致 / SEC核对不一致 / SEC核对不可用 |
| `anchors.reportOld` | Report more than 160 days old | 财报已超过 160 天 |
| `anchors.priceOld` | Price of {{date}}, more than 7 days old | {{date}}股价，已超过 7 天 |
| `anchors.status.below_recovery` | At or below recovery line | 已到恢复线 |
| `anchors.status.neutral` | Between the lines | 区间内 |
| `anchors.status.near_invalidation` | Near invalidation line | 接近证伪线 |
| `anchors.status.invalidated` | Invalidated | 已证伪 |
| `anchors.status.unknown` | Unknown | 未知 |
| `anchors.modalAdd` / `modalEdit` | Add anchor / Edit anchor · {{ticker}} | 添加锚点 / 编辑锚点 · {{ticker}} |
| `anchors.ticker` / `metric` | Ticker / Metric | 代码 / 指标 |
| `anchors.manualBvps` | Book value per share, manual (optional) | 每股账面价值，手动（可选） |
| `anchors.reportDate` | Report date | 财报日期 |
| `anchors.confirmDelete` | Delete this anchor with its lines and notes? | 删除此锚点及其估值线和备注？ |

**Reasons** (`d1.reason.*`)

| Key | English | zh-CN |
|---|---|---|
| `rate_limited` | the source is limiting requests | 数据源限流 |
| `timeout` | the source did not answer in time | 数据源响应超时 |
| `network_error` | the source could not be reached | 无法连接数据源 |
| `http_error` | the source returned an error | 数据源返回错误 |
| `bad_payload` | the source's data format was not recognized | 数据格式无法识别 |
| `no_pe_rows` | the source returned no PE | 数据源未返回PE |
| `series_gap` | the series has a gap | 序列中断 |
| `series_shrunk` | the series lost past days | 序列缺少历史日期 |
| `official_mismatch` | differs from the official month-end figures, so the source is disabled | 与官方月末数据不符，已停用该数据源 |
| `budget_exhausted` | the run reached its time limit | 本次取数超过时限 |
| `internal_error` | internal error | 内部错误 |
| `no_value` | no value yet | 暂无数值 |
| `auto_expired` | the automatic value has expired | 自动值已过期 |
| `manual_expired` | the manual value has expired | 手动值已过期 |
| `thresholds_not_set` | no line is set | 未设置估值线 |
| `price_missing` | no price | 缺少股价 |
| `denominator_missing` | no book value per share | 缺少每股账面价值 |
| `denominator_mismatch` | book value fails the SEC check | 每股账面价值未通过SEC核对 |
| `currency_mismatch` | price and report use different currencies | 股价与财报币种不同 |

**Existing keys changed** (`valuation.json`)

| Key | English | zh-CN |
|---|---|---|
| `percentileYears` | {{pct}} · {{years}}y | {{pct}} · {{years}} 年 |
| `trackedIndex.seeD1` (new) | See D1 above | 见上方D1面板 |
| `trackedIndex.footnote` | …replace "Historical %ile format: Nth percentile · Xy (years of data)." with "Historical %ile: value · years of data. The three CSI indexes are in the D1 panel." | …将「历史%位格式：第N分位 · Xy（数据年限）。」改为「历史%位：数值 · 数据年数。三只中证指数见D1面板。」 |

**`errors.json`, under `valuation.d1`**

| Key | English | zh-CN |
|---|---|---|
| `d1_refresh_in_progress` | A D1 refresh is already running. Try again shortly. | D1正在刷新，请稍后再试。 |
| `d1_refresh_rate_limited` | Too many D1 refreshes. Try again in {{seconds}} seconds. | D1刷新过于频繁，请在 {{seconds}} 秒后重试。 |
| `allFailed` | No source answered. The previous values are kept. | 所有数据源均取数失败，已保留原有数值。 |
| `load` / `loadAnchors` | Could not load the D1 readings / the anchors | D1读数加载失败 / 估值锚点加载失败 |
| `saveManual` / `clearManual` | Could not save / clear the manual value | 手动值保存失败 / 手动值清除失败 |
| `saveAnchor` / `deleteAnchor` | Could not save / delete the anchor | 锚点保存失败 / 锚点删除失败 |
| `anchor_not_found` | This anchor no longer exists. Reload the page. | 该锚点已不存在，请刷新页面。 |
| `override_label_invalid` | Say where the value came from, in 80 characters or fewer. | 请填写数据出处，最多 80 个字符。 |
| `notes_too_long` | Notes can hold 500 characters at most. | 备注最多 500 个字符。 |
| `override_value_invalid` | PE-TTM must be above 0 and the percentile between 0 and 100. | PE-TTM须大于0，历史百分位须在0到100之间。 |
| `override_date_out_of_range` | The data date must be within the last 14 days. | 数据日期须在最近 14 天内。 |
| `anchor_lines_invalid` | Set at least one line; the recovery line must be below the invalidation line. | 至少设置一条线，且恢复线须低于证伪线。 |
| `anchor_denominator_incomplete` | Enter the book value per share and its report date together. | 每股账面价值与财报日期须同时填写。 |
| `anchor_ticker_invalid` | Enter a valid ticker. | 请输入有效代码。 |
| `anchor_metric_unsupported` | This metric is not supported yet. | 暂不支持该指标。 |

New glossary rows in `docs/i18n-glossary.md`, in the same commit, marked "⚠ needs owner ruling": Veto gate
否决闸, DCA multiplier 定投倍数, DCA pause 定投暂停, Invalidation line 证伪线, Recovery line 恢复线, Valuation
anchor 估值锚点, Manual value 手动值, Re-check 需复核, 10-Year %ile 10年%位. The existing row "A specific bucket reads `第N分位`"
is updated for the 2-decimal format.

Text typed by the owner (`source_label`, `notes`) is shown as written.

### E2. Currency

| Field | Currency |
|---|---|
| `price`, `denominator.value`, `target_price`, `manual_denominator` | Native to the listing (`price_currency`), not converted, not portfolio money |
| Everything else | No currency: multiples, percentages, days |

The reporting-currency switch does not change this panel. No live FX call, no hardcoded rate, no `¥`.

### E3. Number formats

| Type | Decimals | Sign | Example |
|---|---|---|---|
| Percentile | 2 | none | `49.20%` |
| PE-TTM, PB, lines, median | 2 | none | `13.50`, `1.60` |
| Distance to a line | 2 | always | `+6.25%`, `−9.38%` (`formatPercent`, `digits: 2`) |
| Years | 1 | none | `7.8` |
| Days | 0, grouped | none | `2,427` |
| Multiplier | as is | none | `1×` |
| Native price | 2 | none | `$320.00` |

---

## Section F: Data Model Reference

### F1. Modules

Python 3.9 compatible, each file under 400 lines, no FastAPI import outside the route file.

| File | Role |
|---|---|
| `src/services/valuation/d1_config.py` | Series list, lines, limits, timeouts. The only place these numbers live |
| `src/services/valuation/d1_engine.py` | Pure functions: cleaning, calendar, window, percentile, gates. No I/O |
| `src/services/valuation/d1_store.py` | All SQL for the four tables. Takes a `DatabaseConnector` |
| `src/services/valuation/d1_errors.py` | The four exceptions the service raises |
| `src/services/valuation/d1_values.py` | Input checks and JSON values: dates, numbers, notes, "today" in Asia/Shanghai |
| `src/services/valuation/d1_panel.py` | Stored rows → the Section A panel. Reads only |
| `src/services/valuation/d1_refresh.py` | The three steps of a refresh: plan, fetch, store |
| `src/services/valuation/d1_service.py` | Public functions for the API, the cockpit and MCP |
| `src/services/valuation/d1_guard.py` | Lock and limits, on the pattern of `src/market_data/refresh_guard.py` |
| `src/services/valuation/anchors.py` | Anchor evaluation (pure) and settings |
| `src/services/valuation/fetchers/d1_http.py` | The run's time budget, and one GET that turns failures into a `D1ErrorCode` |
| `src/services/valuation/fetchers/csindex_d1.py` | CSIndex |
| `src/services/valuation/fetchers/hsi_pe.py` | Eniu, Hang Seng Indexes month-ends, Danjuan |
| `src/services/valuation/fetchers/book_value.py` | Share-class conversion, the anchor quote and the SEC check |
| `src/api/routes/valuation_d1.py` | HTTP only: parse, call, map errors, `mark_dirty()` |

**Service signatures** (the contract Phase 2 and Phase 3 build on):

```python
# d1_service.py: every function returns the plain dict of Section A
def get_d1_panel(db: DatabaseConnector, *, end_date: Union[date, str, None] = None,
                 today: Optional[date] = None) -> Dict[str, Any]: ...

def refresh_d1(db_path: str, *, force_refresh: bool = False,
               targets: Optional[Sequence[str]] = None, allow_shrink: bool = False,
               today: Optional[date] = None,
               fetchers: Optional[D1Fetchers] = None) -> Dict[str, Any]: ...

def set_manual_override(db: DatabaseConnector, source_key: str, *, pe_ttm: float,
                        percentile: float, as_of_date: date, source_label: str,
                        notes: Optional[str] = None, today: Optional[date] = None) -> Dict[str, Any]: ...

def clear_manual_override(db: DatabaseConnector, source_key: str, *, scope: str = "latest") -> Dict[str, Any]: ...

# the three steps inside refresh_d1; steps 1 and 3 take a connection, step 2 never sees one
def plan_refresh(db: DatabaseConnector, *, force_refresh: bool, targets: Sequence[str],
                 today: date, allow_shrink: bool = False) -> RefreshPlan: ...
def fetch_d1(plan: RefreshPlan, fetchers: D1Fetchers, budget: Optional[RunBudget] = None) -> FetchOutcome: ...
def store_d1(db: DatabaseConnector, plan: RefreshPlan, outcome: FetchOutcome,
             now: Optional[datetime] = None) -> List[Dict[str, Any]]: ...   # the "results" rows

# anchors.py
def get_anchors(db: DatabaseConnector, *, today: Optional[date] = None) -> Dict[str, Any]: ...  # {"anchors": [...]}
def upsert_anchor(db: DatabaseConnector, ticker: str, metric: str, settings: Mapping[str, Any], *,
                  today: Optional[date] = None) -> Dict[str, Any]: ...   # checks the six settings, then stores them
def delete_anchor(db: DatabaseConnector, ticker: str, metric: str) -> bool: ...
def evaluate_anchor(settings: AnchorSettings, observation: AnchorObservation, *, today: date) -> Dict[str, Any]: ...

# d1_engine.py: pure
def window_start(window_end: date) -> date: ...
def drop_invented_first_row(raw: Sequence[RawPoint], requested_start: date) -> List[RawPoint]: ...
def clean_points(raw: Sequence[RawPoint], start: date, end: date, *, drop_weekends: bool = True) -> List[SeriesPoint]: ...
def build_calendar(series: Mapping[str, Sequence[SeriesPoint]], stored_csi300: Sequence[date] = ()) -> TradingCalendar: ...
def compute_reading(points: Sequence[SeriesPoint], window_end: date) -> Optional[ReadingStats]: ...
def near_decision_lines(count_le: int, sample_count: int) -> List[int]: ...
def dca_multiplier(percentile: float) -> float: ...
def csi_veto_gate(percentile: Optional[float]) -> str: ...
def hsi_gates(first: Optional[float], second: Optional[float]) -> HsiGates: ...
def gap_band(count_le: int, sample_count: int, missing: int) -> Optional[GapBand]: ...
def pick_value(rule: str, auto_as_of: Optional[date], manual_as_of: Optional[date]) -> Optional[str]: ...
```

- `D1Fetchers` is a small dataclass of callables. Tests pass fakes, so no test touches the network.
- **`status: "failed"`** is a fourth status of `refresh_d1`, for "every attempted key failed". The route turns it
  into the 503 of A6, so the page never sees it. A direct caller (MCP, a script) must check for it. The refusals
  (lock, limits, bad targets) are exceptions, raised before anything is written.
- `refresh_d1` takes a path, not a connection. A writable DuckDB connection blocks every reader, so none
  may be open during minutes of network I/O. The order is: read connection (plan) → closed → fetch → one
  short writable transaction (store) → closed.
- **One writer path.** `connector.py` gains `connect_writable_with_retry(db_path, wait_seconds=20.0)`, the
  counterpart of `connect_readonly_with_retry`. In one process DuckDB refuses a writable connection while any
  read-only one is open ("different configuration"), so a page load at the wrong moment would lose a whole
  run. The helper waits 20 seconds for the readers to finish, then raises. `refresh_d1`, manual values and
  anchors all write through it. The path is a required argument, taken from the injected `db.db_path`: a
  helper with a default could open the production file from a test.
- **Ready for MCP.** Every service function returns a dict (`get_anchors` → `{"anchors": [...]}`, never a bare
  list) that `json.dumps` accepts as it is: dates are strings, decimals are floats. `method` carries the
  multiplier ladder and both veto rules. A function that takes a `db` borrows it for the call and keeps
  nothing.
- The MCP server will expose the read functions only. A refresh from anywhere else must go through the API,
  because the lock and the limits are per process.

### F2. The percentile, step by step

Order matters. This is the reference script's order plus step 3.

1. **Request** from `window_start(run_date) − 1 year` to `run_date`. The extra year puts step 3 outside
   the window.
2. **Clip** to the requested range first, then **drop** rows whose `peg` is null, `""` or `"-"`; then weekends. Round `peg` to 2 decimals. `peg` is the
   rolling P/E in times, not the PEG ratio (Rule 22: say so at the call site). A value `≤ 0`, above 500 or
   not a number fails the whole series with `bad_payload`; it is never dropped quietly. Clipping comes first
   because Eniu's file starts in 1973: one bad value from before the 11 years kept must not fail the series.
3. **Drop an invented first row.** When the requested start is not a trading day, CSIndex answers with a
   row for that date carrying the **next** trading day's values. If the first row's date equals the
   requested start and its `(close, tradingVol)` equals the second row's, drop the first row. Apply this to
   each response, also to every yearly segment (1 January is always a holiday).
4. **Drop holiday filler**: a row whose `(close, tradingVol)` equals the previous kept row's.
5. **Calendar.** The calendar is the cleaned dates of `000300` from the same run (`calendar_source: "csi300"`).
   `000300` is checked before it is used: with a gap (F5) or a shrunk series (F6) it counts as failed.
   - If `000300` failed, its dates already in `valuation_d1_history` are the calendar for the days they cover
     (`"csi300_stored"`). Only days outside that range, in practice the days since the last good run, are
     decided by majority: a date present in more than half of the fetched series whose range covers it.
   - With no stored `000300` at all, every date is decided by majority (`"majority"`).

   Rows of the other series on other dates are removed and listed in `dropped_dates`. Calendar dates between a
   series' first and last date that it lacks go to `missing_dates`; nothing is filled in. Both lists cover the
   window only. **`valuation_d1_history` holds data after this cleaning**, never the raw response: that is why
   the stored `000300` dates can serve as a calendar, and why `calendar` is `null` for an `end_date` read.
6. **Window** `[window_start, window_end]`, both ends included. `window_start` is the same month and day 10
   years earlier; 29 February becomes 28 February.
7. **Reading.** `current` = the last row; `as_of_date` = its date; `count_le` = rows with `pe ≤ current`;
   `percentile = round(count_le / N × 100, 2)`; `actual_years = round((last − first).days / 365.25, 1)`;
   `is_short_history = actual_years < 9.9`.

**The window is anchored on the run date, not on `as_of_date`.** `window_end` is the day of the fetch (or
`end_date`). The reference method does this, and it matters: on a saved series fetched two days after its
last data date, anchoring on the last date gives 49.14 instead of 49.16, outside the 0.01 pp target.

Filler rule 4 alone is not enough: on 2018-06-18 two indexes carry a filler whose close differs by 0.01.
Only the calendar removes it.

**Derived fields**, all pure functions:

| Field | Rule |
|---|---|
| `near_decision_lines` | Each line `L` in 25, 50, 75 with `abs(100 × count_le − L × N) × 10 < N`. Integer arithmetic on the **unrounded** share, so 0.1 exactly is not near. A manual value uses `Decimal` on the typed percentile |
| `dca_multiplier` | The multiplier of the one `dca_ladder` step that holds `p`; 1.0 everywhere with the placeholder ladder. `null` when short history or no usable value |
| CSI `veto_gate` | `p ≤ 75` → `pass`; `p > 75` → `vetoed`; no usable value → `incomplete` |

Gates and multipliers compare the **published 2-decimal** percentile, so the page can never show `75.00%`
beside "Defer". Any reading this close to a line also carries the re-check badge.

`is_short_history` for the multiplier comes from the automatic value. When there is none (a manual value on an
index never fetched), it comes from `pe_history_start` in `d1_config.py`, the first date with a P/E: 2019-03-07
for `931139` and 2024-09-03 for `000510`. A date is stored, not a flag, so the rule ends by itself when the
history reaches 9.9 years.

### F3. Hang Seng

| Reading | Series stored | Source |
|---|---|---|
| `hsi_official` | `hsi_eniu` | `https://eniu.com/chart/peindex/hkhsi/t/all`, daily, parallel arrays `date`, `pe`, `close` |
| | `hsi_official_month_end` | `https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/monthly/pe/hsi.xls`, the latest 12 month-ends. The content is xlsx: read it with openpyxl, sheet `HSI` |
| `hsi_danjuan` | `hsi_danjuan` | `https://danjuanfunds.com/djapi/index_eva/pe_history/HKHSI?day=all`, weekly, `data.index_eva_pe_growths[{pe, ts}]`, `ts` in milliseconds at midnight UTC+8. `day=10y` is refused |

- `hsi_official` = Eniu's points plus the official month-ends **later than Eniu's last date**. The two are
  stored apart and joined on read, so nothing is overwritten and the added points stay identifiable
  (`latest_point_source`).
- **Gap.** When month-ends extend Eniu's series, the days between are missing and the percentile is an
  estimate. `m` = weekdays after Eniu's last date up to the last month-end, minus the month-ends added.
  Public holidays count as missing days, which only widens the band.
  - The true percentile lies in `[count_le / (N + m) × 100, (count_le + m) / (N + m) × 100]`: none, or all, of
    the missing days at or below today's value. The API returns `gap_missing_days: m` and `uncertainty_band`.
  - If that range crosses a line, `needs_recheck` is forced (`gap_band`) while this value is in use. The
    test uses the gates' own comparisons (`≥ 75`, `> 75`) on the exact fractions, not the rounded ones.
  - If `m > 65` (about three months), check whether continuous official month-ends exist (B73):
    build a pure monthly official-method series with one point per calendar month across the 10-year
    window (`hsi_official_month_end` for every month it covers, and the last trading day of each
    earlier month from `hsi_eniu`).
    - When at least one official month-end lies strictly after Eniu's last month and **zero** calendar
      months are missing across the series (`HSI_MAX_MISSING_MONTHS = 0`), source 1 transitions to
      **Official Month-End Mode**: `frequency: "monthly"`, `data_source: "hsi_month_end"`,
      `latest_point_source: "hsi_month_end"`, `max_age_days: 45`, `gap_missing_days: 0`,
      `uncertainty_band: null`, `unusable_reason: null` (~120 monthly points, equal weight per month,
      zero daily-vs-monthly bias). If Eniu ever resumes cleanly (`m <= 65`), source 1 returns to daily
      mode automatically.
    - Otherwise (any intermediate calendar month is missing, or no newer official month-end exists),
      source 1 stays on the daily reading and is marked unusable: `unusable_reason: "series_gap"`. It
      stays on show and never feeds the gate. Source 2 (`hsi_danjuan`) stays strictly independent and
      is never merged or averaged with source 1.
- **Cross-check**: for each month-end both cover, compare the official P/E with Eniu's last value on or
  before that date (at most 5 days earlier). A difference above 0.05 on any → `official_mismatch`: the new
  data is not stored, and the source is **disabled at once** (`unusable_reason: "official_mismatch"`), so its
  old automatic value is not used either.
  - The flag is stored, not derived from the last attempt. A later timeout must not bring a disputed value back.
  - **Recovery**: a run that fetches both components and passes the cross-check clears it. `force_refresh`
    tries at once. Until then a manual value can be entered. If the difference persists, compare both files
    by hand: the tolerance is `HSI_OFFICIAL_TOLERANCE` in `d1_config.py`, and changing it is a code review.
- One component failing does not stop the other: the reading is recomputed from what is stored, and
  `last_attempt.status` is `partial` with the failing component's code. Without any Eniu point there is no
  reading: twelve month-ends are not a 10-year history.
- Step 2's rules and steps 6 and 7 apply. There is no calendar anchor. Danjuan has a few Saturday points
  (make-up working days), so the weekend rule is not applied to it.
- Danjuan ends with a floating daily point that later disappears. F6's replace rule removes it.

**Which value is in use.** "Current" means no `unusable_reason` (for an automatic value) and age at most
14 days for daily/weekly automatic readings and all manual overrides, or at most 45 days
(`HSI_MONTH_END_MAX_AGE_DAYS`) for `hsi_official` when `latest_point_source == "hsi_month_end"` (B71).
If Eniu stops publishing mid-month, its last Eniu daily point still expires after 14 days until the next
official month-end file lands.

| Automatic value | Manual value | CSI | Hang Seng |
|---|---|---|---|
| current | current | `auto` | the later `as_of_date`; `auto` on a tie |
| current | none, or expired | `auto` | `auto` |
| none, expired or unusable | current | `manual` | `manual` |
| none, expired or unusable | none, or expired | `null` | `null` |

- Hang Seng only: when both are current and sit on different sides of the veto (`≥ 75`) or the pause line (`> 75`),
  `needs_recheck` is forced (`auto_manual_split`), whichever is in use.
- `not_in_use_reason`, first match: a manual value exists but has expired → `manual_expired`; the automatic
  value is unusable → its `unusable_reason`; it has expired → `auto_expired`; else `no_value`.

Age is `evaluated_for − as_of_date` in calendar days, computed on every read and never stored. A value
expires with no refresh at all. Mainland holidays close the market for at most 11 days in the saved
series, so 14 days does not trip on a holiday.

**Gate truth table**, on the percentiles in use:

| Source A | Source B | `veto_gate` |
|---|---|---|
| `< 75` | `< 75` | `pass` |
| `≥ 75` | anything, or no usable value | `vetoed` |
| `< 75` | no usable value | `incomplete` |
| no usable value | no usable value | `incomplete` |

| Source A | Source B | `dca_pause` |
|---|---|---|
| `> 75` | `> 75` | `true` |
| `≤ 75` | anything, or no usable value | `false` |
| `> 75` | no usable value | `null` |
| no usable value | no usable value | `null` |

Both tables are symmetric. `pass` needs two usable values; no other path leads to it.

### F4. Anchors and the P/B fix

**The bug.** For `BRK-B`, yfinance returns `bookValue` per **A** share and divides the B-share price by it.
The resulting P/B near 0.001 falls outside `SANITY_BOUNDS["pb_ratio"]` (0.1–50) and is dropped, so the page
shows nothing.

**The fix**, in `fetchers/book_value.py`:

```python
SHARE_CLASS_RATIO = {"BRK-B": 1500}   # 1 class A share = 1,500 class B shares
def per_share_book_value(ticker: str, info: Mapping[str, Any]) -> Optional[BookValue]: ...
def vendor_pb_ratio(ticker: str, info: Mapping[str, Any]) -> Optional[float]: ...
```

- **Scope.** `fetch_yfinance_us_stock` gets its P/B from `vendor_pb_ratio`. Only a ticker in
  `SHARE_CLASS_RATIO` is converted. Every other ticker, ADRs and funds such as SPY and QQQ included, still
  gets the vendor's `priceToBook` exactly as before, with the same bounds check. A regression test records
  that behaviour before the change.

- Ticker normalization first: `BRK/B` and `BRK.B` → `BRK-B`.
- For a ticker in the table, convert only when needed: of the raw P/B and the P/B after dividing book value by 1,500, exactly one must
  lie within the bounds. That one is used. If the vendor corrects its figure, no code change is needed. If
  both or neither fit, the result is `None` with a warning.
- **Anchors only**: a listing whose `currency` differs from `financialCurrency` gives `currency_mismatch`, not a
  ratio. Both are stored, so the reason survives a later failed fetch.
- The report date is `mostRecentQuarter` (epoch seconds, UTC).

**SEC check** (tickers with a configured CIK; others `not_applicable`):
`https://data.sec.gov/api/xbrl/companyconcept/CIK0001067983/us-gaap/StockholdersEquity.json`, the entry for
the same quarter end from the latest 10-Q or 10-K, divided by `impliedSharesOutstanding` (already in B-share
equivalents). Within 2% → `verified`; outside → `mismatch`; no answer or no entry for that quarter →
`unavailable`. The share count is current and the equity is from quarter end, which the 2% covers. The
User-Agent is generic, set by `UIS_SEC_USER_AGENT`, and never contains an owner's name or address. A verdict
holds for the figure it was given on: when a later check of the same value and quarter is `unavailable`, the
earlier `verified` or `mismatch` stays, so an SEC outage cannot let a rejected book value back in.

**Inputs:**

| Input | Rule |
|---|---|
| Price | The latest `close` for the ticker in `market_daily`, or the price saved by the last anchors refresh, whichever has the **later date**; `market_daily` on a tie. Always with its date |
| Denominator | The manual value, unless a usable automatic one belongs to a later quarter. An automatic value with `sec_check: "mismatch"` is never used; with no manual value the status is `null`, `denominator_mismatch`. A manual value has `share_class_ratio: 1` and `sec_check: "not_applicable"` |

**Status**, first match wins, on unrounded values:

1. `current ≥ invalidation` → `invalidated`
2. `distance to invalidation ≤ 5%` → `near_invalidation`
3. `current ≤ recovery` → `below_recovery`
4. otherwise `neutral`

With only one line set, the rules of the other are skipped. With none, or an input missing, `status` is
`null` with its reason.

### F5. Fetching

| Source | Timeout (s) | Largest accepted gap (days) | Extra headers |
|---|---|---|---|
| CSIndex | 30 | 15 | `Accept: application/json`, `Referer: https://www.csindex.com.cn/` |
| Eniu | 40 (first call took 29 s) | 45 | |
| Danjuan | 20 | 21 | `Referer: https://danjuanfunds.com/` |
| Hang Seng Indexes | 20 | n/a | |
| SEC | 15 | n/a | generic User-Agent |

- Every HTTP call goes through `http_get`. By default that client retries twice on 429, 5xx and connection
  errors and obeys `Retry-After`, so one 429 with a long `Retry-After` could hold a run for hours. It gains
  optional controls: `retry_statuses`, `respect_retry_after`, `max_retry_after` and `retry_connection`. **The
  defaults keep every existing caller as it is.** The D1 fetchers switch the retries off: one call is one
  request, and the waits below are the only ones.
- A connection error, timeout or 5xx is tried once more after 3 seconds. yfinance keeps its own client.
- **CSIndex pace**: 3 seconds between requests (`UIS_D1_THROTTLE_SECONDS`). On 403 or 429: wait 20, then 60
  seconds, then `rate_limited`, and the remaining CSI indexes fail with the same code without a request.
- **Truncated answers**: when the first returned row (with or without `peg`) is later than the requested
  start + 30 days, fetch the missing earlier part in calendar-year segments and join it to the answer. For an
  index younger than the window the segments add nothing; that is its real start, not an error.
- **Budget**: 240 seconds for the run. The three targets run in parallel threads and share it. Before every
  request the read timeout is cut to what is left, and with under 5 seconds left nothing starts. Before every
  wait (pace, 20 s, 60 s, retry) the wait must fit in what is left. Otherwise the series fails with
  `budget_exhausted`. The writable connection waits 20 seconds at most (F1), so a run ends well inside Cloud
  Run's 900.
- **Broken series**: a gap above the table's limit inside the window → `series_gap`.
- A failed series writes only its attempt status. Its stored history and value stay.

### F6. Tables: migration V231

The latest migration is V230. `src/database/migrations/231_valuation_d1.sql`, called at the end of
`run_migrations()` with `self._apply_sql_file(231, "231_valuation_d1.sql", "V231 valuation D1 tables")`; the
same DDL goes into `src/database/schema.sql`. No data step, no seed rows, no change to an existing table.
`_apply_sql_file` splits on every `;`, so no comment beside a column may contain one.

```sql
-- V231: Authoritative valuation engine (docs/api-specs/valuation-d1-engine.md). Four new tables.
-- Retention (AGENTS.md Rule 25): history grows by about 1,500 rows a year and is the method's input.
-- Snapshots and anchors hold one row each per series or anchor, overrides one per value typed in.
-- Reversal: remove the four tables, the V231 line in connector.py, their DDL in schema.sql and the
-- schema_version row 231. No other table refers to them.
CREATE TABLE IF NOT EXISTS valuation_d1_history (
    series_key    VARCHAR NOT NULL,          -- csi_000300 … csi_000510, hsi_eniu, hsi_official_month_end, hsi_danjuan
    observed_date DATE NOT NULL,             -- after cleaning and the calendar, never the raw response
    pe_ttm        DECIMAL(10,2) NOT NULL,    -- times
    fetched_at    TIMESTAMP NOT NULL,        -- UTC
    PRIMARY KEY (series_key, observed_date)
);
CREATE TABLE IF NOT EXISTS valuation_d1_snapshots (
    series_key                VARCHAR PRIMARY KEY,   -- a reading key, latest reading only
    as_of_date                DATE,
    window_start              DATE,
    window_end                DATE,
    pe_ttm                    DECIMAL(10,2),
    percentile                DECIMAL(5,2),
    count_le                  INTEGER,
    sample_count              INTEGER,
    actual_years              DECIMAL(4,1),
    first_date                DATE,
    near_decision_lines_json  VARCHAR,
    calendar_diagnostics_json VARCHAR,
    data_source               VARCHAR,
    latest_point_source       VARCHAR,
    gap_missing_days          INTEGER,               -- m of F3, 0 when nothing is missing
    unusable_reason           VARCHAR,               -- series_gap | official_mismatch, kept until a run clears it
    fetched_at                TIMESTAMP,             -- last success, UTC
    status                    VARCHAR NOT NULL,      -- last attempt: ok | partial | failed
    error_code                VARCHAR,
    attempted_at              TIMESTAMP NOT NULL
);
CREATE TABLE IF NOT EXISTS valuation_d1_manual_overrides (
    source_key   VARCHAR NOT NULL,
    as_of_date   DATE NOT NULL,              -- in the key: a new month's value never replaces last month's
    pe_ttm       DECIMAL(10,2) NOT NULL,
    percentile   DECIMAL(5,2) NOT NULL,
    source_label VARCHAR NOT NULL,
    notes        VARCHAR,
    created_at   TIMESTAMP NOT NULL,
    updated_at   TIMESTAMP NOT NULL,
    PRIMARY KEY (source_key, as_of_date)
);
CREATE TABLE IF NOT EXISTS valuation_anchors (
    ticker                 VARCHAR NOT NULL,
    metric                 VARCHAR NOT NULL,
    -- settings: written only by PUT /valuation/anchors
    invalidation_threshold DECIMAL(12,4),
    recovery_threshold     DECIMAL(12,4),
    historical_median      DECIMAL(12,4),
    manual_denominator     DECIMAL(18,4),
    denominator_as_of      DATE,
    notes                  VARCHAR,
    created_at             TIMESTAMP NOT NULL,
    updated_at             TIMESTAMP NOT NULL,
    -- observations: written only by the refresh
    auto_price             DECIMAL(18,4),
    auto_price_date        DATE,
    auto_currency          VARCHAR,
    auto_financial_currency VARCHAR,         -- differs from auto_currency: currency_mismatch
    auto_denominator       DECIMAL(18,4),
    auto_denominator_as_of DATE,
    auto_share_class_ratio INTEGER,
    auto_sec_check         VARCHAR,
    auto_fetched_at        TIMESTAMP,
    auto_status            VARCHAR,
    auto_error_code        VARCHAR,
    auto_attempted_at      TIMESTAMP,
    PRIMARY KEY (ticker, metric)
);
```

**Replacing history.** In one transaction per refresh, for each series: compare the cleaned response with
what is stored, write only new or changed dates (upsert), and remove stored dates that lie inside the
response's date range but are absent from it. More than 5 removals at once → `series_shrunk`, nothing
written for that series: a bad answer must not erase history. Points older than 11 years are not stored. The
reading is computed from the merged series, so it always equals a recompute from the stored rows.

The first load is about 14,000 rows. Each write is one statement (`INSERT … SELECT unnest(…)`), never row by
row, and takes under 1 second. Unit tests prove both: the time, and that an upsert and a removal on the same
series work in one DuckDB transaction.

**Recovery from `series_shrunk`.** First `force_refresh`: a truncated answer is usually complete the next
time. If it repeats, the source has really withdrawn those days. Compare the response with the stored series
(the server log names the removed dates), then send
`POST /valuation/d1/refresh {"force_refresh": true, "allow_shrink": true, "targets": [...]}` once. That run
accepts the shorter series and logs what it removed. The page has no control for this on purpose.

**Effects elsewhere**, checked in the code:

| Area | Effect |
|---|---|
| `valuation_snapshots`, `valuation_history` | None. Their DDL and rows are untouched. `valuation_history` has no source in its key, which is why D1 has its own table |
| `src/validation/data_integrity_gate.py` | None. It names its tables and none is new. The check count stays 24 |
| Public export | The database is never exported. `owner_value_scan.py` already skips tables matching `valuation`. New source files fall under exported folders and must hold no owner data |
| `scripts/check_mark_dirty.py` (verify.sh [k]) | `connect_writable_with_retry(` and `refresh_d1(` join its writer patterns |
| Existing tests | The migration tests check for named tables, not a full list. `ux-command-center/tests/valuation-export.test.tsx` mocks `api` and needs the new read methods. `tests/api/money_endpoints.py` is unchanged |
| Local mirror | `./dev.sh pull-cloud` replaces the database, so manual values and anchors belong on the cloud app |

**Rule 25 cost.** Four tables, seven endpoints, three unofficial or semi-official sources that can change
format. No scheduled job, no credential, no file to maintain. What fails is shown on the row. It retires
one local script.

### F7. When a source cannot be reached

| Situation | Result |
|---|---|
| Local proxy or fake-IP DNS breaks TLS to `csindex.com.cn` (seen on a development machine) | `network_error` on the five rows. Stored values stay, dated. The page works. Fix the proxy rule, or read the cloud app |
| Source blocks the Cloud Run address | `http_error` or `rate_limited` on that row. Values expire after 14 days (45 days for an official Hang Seng month-end reading), the gate turns `incomplete`, "Enter a value" is offered |
| Source changes its format | `bad_payload`; nothing stored |
| First run, everything down | 503 on refresh. `GET` returns 200 with rows marked `failed` and `auto: null` |
| Database busy | 503 as on every other read |

The rest of the Valuation page never depends on D1.

**Before the build: test from Cloud Run.** CSIndex already answers there (the current collector uses the same
host). Eniu, Danjuan and `hsi.com.hk` are untested. One read-only request to each from a one-off Cloud Run
job in the same region settles it, with no deploy; it needs the owner's go-ahead. The design holds either
way: a blocked source becomes manual entry.

### F8. Gotchas

- Do not import `compute_percentile` or `MIN_PCT_YEARS_FOR_SIGNAL` into D1, and do not change them.
- `today` is Asia/Shanghai, passed in by the caller. Cloud Run runs in UTC.
- Timestamps are stored in UTC and returned with `+00:00`.
- `near_decision_lines_json` repeats what `count_le` and `sample_count` imply. One test recomputes every
  stored snapshot from history at its `window_end` and compares all fields, so the two cannot drift.
- In the store step nothing may wait on the network: it holds the only writable connection, and page reads give
  up after about 2 seconds.
- `ACME`-style invented listings only in tests and examples. Never copy an anchor's real lines into a file.
- Danjuan reads about 20% below the official method and the gap varies by year. Showing two different
  numbers is correct.
- Under P19 (`src/services/valuation/d1_overlay.py`), `GET /valuation/snapshot/latest`,
  `ContextBuilder.build_valuation_context`, and `MarkdownContextGenerator._section_5_valuation_dashboard`
  overlay the 3 legacy CSI indexes (`沪深300`/`000300`, `中证500`/`000905`, `上证50`/`000016`) on the
  serving path with 2-decimal D1 percentiles (or strict honest absence when D1 is expired/unfetched),
  while keeping `valuation_snapshots`, `valuation_history`, and `compute_percentile` untouched.

### F9. Verification before and after the build

Read-only query on the current database, to confirm the conflict this spec avoids and the version it
starts from:

```sql
SELECT MAX(version) FROM schema_version;                          -- 230
SELECT ticker, COUNT(*), MIN(observed_date), MAX(observed_date)
FROM valuation_history WHERE metric = 'pe_ttm' GROUP BY ticker;   -- three CSI names, no 931139 / 000510
```

**Acceptance baseline.** Public index data, `window_end` 2026-11-05. The engine must reproduce every cell;
the percentile to 0.01.

| Code | PE-TTM | Percentile | N | First date | Years | Calendar |
|---|---|---|---|---|---|---|
| 000300 | 13.24 | 50.91 | 2,428 | 2016-11-07 | 10.0 | |
| 000905 | 22.61 | 60.42 | 2,428 | 2016-11-07 | 10.0 | dropped 2018-06-18 |
| 000016 | 11.73 | 81.05 | 2,428 | 2016-11-07 | 10.0 | dropped 2018-06-18 |
| 931139 | 18.11 | 22.90 | 1,860 | 2019-03-07 | 7.7 | |
| 000510 | 14.60 | 47.23 | 523 | 2024-09-03 | 2.2 | missing 2024-09-09 |

The method above was recomputed against saved raw series for three dates (15 readings) while writing this
spec, and all matched the reference script. Mid-rank on the same data gives 50.84, 60.36, 80.79, 22.85 and
47.13.

---

## Section G: Tests

### G1. Backend

| File | Proves |
|---|---|
| `test_d1_baseline.py`, in the owner regression folder | The F9 table from saved raw responses. The fixture is third-party data, so it sits in the folder the public export already excludes |
| `tests/services/valuation/test_d1_engine.py` | Null, `""` and `"-"` rows; weekends; filler rows; an invented first row, also at a yearly segment; a filler with a 0.01 difference removed only by the calendar; stored `000300` dates as the calendar when it fails, majority for newer days only, and majority alone with nothing stored; a bad value before the window ignored and one inside it fatal; `missing_dates`; 29 February; both window ends included; window anchored on the run date (a case where the two anchors differ); `≤` against ties; `actual_years` 9.8 and 9.9; short history still computed at 2.3 years |
| same file | Near lines at 0.09, 0.10 and 0.11 pp on both sides of each line; the flat multiplier at 0, 24.99, 25, 50, 75, 75.01 and 100; CSI gate at 75.00 and 75.01; the published `method` ladder agrees with `dca_multiplier` at every boundary |
| `tests/services/valuation/test_d1_hsi_gate.py` | All 9 state pairs of each truth table, at 74.99, 75.00 and 75.01; expiry at 14 and 15 days; the later of automatic and manual, automatic on a tie; the split and the gap band across the line, and `m` at 65 and 66; an unusable automatic value; no combination passes with fewer than two usable values |
| `tests/services/valuation/test_d1_fetchers.py` | Each parser on a small synthetic payload; truncation → yearly segments; 403 and 429 waits, then the stop for the remaining indexes; a `Retry-After` of hours ignored; the budget checked before each request and wait; timeout |
| `tests/services/valuation/test_d1_store.py` | Upsert plus removal in one transaction; the first load (14,000 rows) under 1 second; overrides by date |
| `tests/services/valuation/test_d1_service.py` | Fetch runs with no open connection; `series_shrunk` writes nothing and `allow_shrink` accepts; a failure keeps the old value; stored snapshot equals a recompute; `end_date`, also with a newer manual value; same-day skip and force; the lock and both limits; calendar fallback; every result passes `json.dumps`; a reader held open during the store step only delays it |
| `tests/services/valuation/test_d1_service_values.py` | Hang Seng source 1: month-end tail only after Eniu's last date, band and gap at 65 and 66 days; mismatch disables, survives a later timeout and recovers. Expiry at 14 and 15 days, manual against automatic, short history, manual value checks |
| `tests/utils/test_http_client.py` | Default retries unchanged; each new option; no wait on `Retry-After` when switched off |
| `tests/services/valuation/test_book_value.py` | 1,500 conversion for `BRK-B`, `BRK/B`, `BRK.B`; no conversion when the vendor figure is already per B share; both or neither in bounds → none; currency mismatch; SEC within, outside and unavailable; every other ticker keeps the vendor's `priceToBook` (written before the change); no other module reads `priceToBook` or `bookValue` |
| `tests/services/valuation/test_anchors.py` | The four statuses and their exact boundaries; one line only; each `status_reason`; the later of the two prices; no anchor → `skipped_not_configured`; manual against a later automatic quarter; distances and target prices |
| `tests/api/test_valuation_d1_routes.py` | Shapes; every code in A6; 503 when all fail, with reasons on the next `GET`; 409; 429 with `Retry-After`; old and new refresh limits independent; `mark_dirty` after every write, also on 503; no database path in any error body; both mounts |
| `tests/database/test_v231_valuation_d1.py` | Fresh and upgraded databases match; runs twice; existing valuation rows unchanged |
| `tests/database/test_connection_mode_policy.py` | `connect_writable_with_retry` waits for a reader, gives up after its limit, and has no default path |

- All tests use a temporary path or `:memory:` and fake fetchers. Synthetic fixtures use invented values.
- Existing `test_no_200_on_failure.py` and `test_rule12_error_contract.py` must pass with the new routes.

### G2. Frontend

`ux-command-center/tests/valuation-d1-panel.test.tsx`: percentages at 2 decimals; re-check badge and its
forced refetch with the right target; short-history row with percentile and without multiplier; three gate
states; expired value muted and labelled; manual value in use, on standby and cleared; the panel and an open form survive a page refresh; the four anchor
statuses and unknown; each error code as text in both languages; load failure of the panel with the rest of
the page intact; form keeps its input after a failed save; every button in D.3 calls its handler.

`ux-command-center/tests/valuation-export.test.tsx`: new mocks; "See D1 above" on three rows; no "CN 10Y" or
"Regime" tile; USD/CNY in the footer.

### G3. Gates

1. `./dev.sh verify --full`, `python main.py --check-integrity` (24 checks), frontend tests.
2. `./dev.sh smoke`; look at the Valuation screenshots in both languages.
3. On the local app: force a refresh, then compare all five indexes with the reference script for the same
   day, to 0.01.
4. Rule 17, same commit as the fetchers: a new row in the Change Log of
   [`docs/architecture/data-sources.md`](../architecture/data-sources.md) for CSIndex direct, Eniu, Hang Seng
   Indexes, Danjuan, SEC and the 1,500× fix; the comment
   `# see docs/architecture/data-sources.md Change Log` at each fetch site; a `Docs:` line in the commit
   message.
5. Rule 24: the unit bug belongs to "convention contracts". Its guard is `per_share_book_value` as the only
   path to a book value and `vendor_pb_ratio` as the only reader of the vendor's P/B, with a test that no other
   module reads `priceToBook` or `bookValue`.
6. The three environment settings (`UIS_D1_THROTTLE_SECONDS`, `UIS_D1_FORCED_DAILY_LIMIT`,
   `UIS_SEC_USER_AGENT`) are documented in `docs/operations.md` and its Chinese version. All have defaults.

### G4. Build order

Each step ends green and can be reviewed alone.

1. `d1_config`, `d1_engine` and the baseline test. No database, no network.
2. V231, `d1_store`.
3. Fetchers and `book_value`, the yfinance fix, Change Log.
4. `d1_service`, `d1_guard`, `anchors`.
5. Routes.
6. Panel, i18n, glossary, 2-decimal percentages, B69.
7. Full gate, comparison with the script, local review. No deploy in between.

---

## Validation Checklist

### Backend

- [ ] All seven endpoints match Section A
- [ ] F9 baseline reproduced: 5 of 5
- [ ] Same-day comparison with the reference script within 0.01 pp: 5 of 5
- [ ] `compute_percentile`, `valuation_snapshots` and `valuation_history` unchanged in the diff
- [ ] Failure of each source shown on its row, no 200 with empty data
- [ ] Actual response pasted here:

```json
```

### Annotation

- [ ] Section B bindings present: 26
- [ ] Every control in D.3 has its handler: 13 rows
- [ ] Every key in E1 exists in both languages; glossary rows added

### Frontend

- [ ] Every percentile on the page shows 2 decimals
- [ ] No index shows two different percentiles
- [ ] The page works with the D1 endpoints failing

### Screenshot evidence

- [ ] English, light: path
- [ ] zh-CN, dark: path
- [ ] A source failed and a manual value in use: path

## Sign-off

| Role | Date | Status |
|---|---|---|
| Independent review | 2026-12-23 | Approved with 7 required changes, all adopted |
| Owner (Q1–Q6) | 2026-12-23 | Ruled |
| Backend | | |
| Frontend | | |
