# API Spec: Loss reviews — closing the loop

> Feature: the loss-review (value-trap) mechanism runs itself, closes itself, and shows what happened after a ruling (Program RVW WS-5)
> Status: Ready
> Last Updated: 2026-11-15

Extends `docs/api-specs/value-trap-reviews.md` (V7.4.0), which stays valid except where this file says
otherwise. Plan: `docs/archive/2026-11-14-ai-advisor-review-surfaces.md` §2.2 "Value-Trap Reviews", D5.
In the app this feature is now called **Loss reviews** and lives on Reviews → Loss reviews.

---

## Section A: Behaviour changes

### A1. The scan runs after every sync

`scan_value_traps` runs as a step of sync P9 (insights continuity), **non-critical**: a failure is
recorded as a failed non-critical step and never fails the sync. It runs after prices are refreshed.
The manual "Run scan now" button stays.

Pipeline change (AGENTS.md Rule 13): no existing step is reordered; the step is appended inside P9.
`python main.py --check-integrity` before and after must match.

### A2. Scan runs are persisted

New table `value_trap_scans` (migration; retention: keep the newest 200 rows, pruned by the scan itself
— AGENTS.md Rule 25):

| Column | Meaning |
|--------|---------|
| `id`, `started_at`, `finished_at` | |
| `trigger` | `sync` or `manual` |
| `evaluated`, `opened`, `refreshed`, `resolved`, `deferred_stale` | counts for this run |
| `error` | NULL on success; the message when the scan failed part-way |

`POST /reviews/value-trap/scan` returns the same summary it returns today plus `scan_id`.
`GET /reviews/value-trap/scans/latest` returns the newest row or `null`.

### A3. Reviews close themselves

On each scan, for every `open` review whose asset was evaluated with a fresh price:
- position no longer held (quantity 0 or absent from the latest snapshot) → status `resolved_sold`;
- unrealized return back above the review's `trigger_threshold_pct` → status `resolved_recovered`.

Both record `resolved_at` and the return at resolution. A review whose price is stale is left alone
(deferred, as today). New columns on `value_trap_reviews`: `resolved_at TIMESTAMP`,
`resolved_return_pct DECIMAL(10,4)`. Status vocabulary becomes
`open | ruled | resolved_sold | resolved_recovered`.

### A4. Re-arming after a ruling (D5)

After any ruling, a new review for that asset opens only when one of these holds:
- **hold with thesis:** the loss reaches the next rung (`next_trigger_threshold_pct`, as today), or
  `next_review_date` has passed and the position is still below the original threshold;
- **trim / liquidate:** `next_review_date` has passed and the position is still held and still below
  the original threshold, or the loss reaches a rung deeper than the one ruled at. Until then the
  scan does not re-open it (today it would re-open at once because the next threshold is NULL).

A ruling without a `next_review_date` uses the default re-check interval from
`config/verification.yaml` (add `value_trap.recheck_days`, default 60).

### A5. Rulings are readable and show what happened since

`GET /reviews/value-trap` rows gain:

```typescript
interface LossReviewRow {
  // ... existing fields
  ruling: "hold_with_thesis" | "trim" | "liquidate" | null;
  ruled_at: string | null;
  next_review_date: string | null;
  recheck_due: boolean;                 // ruled, next_review_date passed, position still held
  since_ruling: {
    return_at_ruling_pct: number | null;
    return_now_pct: number | null;      // null when the price is stale or the position is gone
    position_change: "unchanged" | "reduced" | "increased" | "closed" | null;
    trades_since: number | null;        // buys and sells of this asset after ruled_at
  } | null;                             // null for reviews without a ruling
  resolved_at: string | null;
  resolved_return_pct: number | null;
}
```

`GET /reviews/value-trap/{id}` (new) returns one review with its three answers
(`thesis_restated`, `falsification_check`, `would_buy_today`), read-only. Opening a ruled review in
the UI shows these, not a blank form; "Re-rule" is a separate explicit action that starts a new review
(the old answers are never overwritten).

Query `status` accepts `open | ruled | resolved | due | all`; `due` = open and overdue, plus ruled
with `recheck_due`.

### A6. A stale price no longer blocks silently

When a ruling is refused because the price is stale, the 422 body names the asset's last price date
and the page offers "Refresh price" (the existing price-refresh endpoint for that asset) and re-checks.

### A7. Visible outside the page

- `GET /decisions/alerts` gains a category `loss_review`: one alert for overdue open reviews, one for
  rulings due for re-check, each linking to `/advisor/reviews?tab=loss-reviews`.
  The response's `failed_checks` lists each category whose check could not run (`[]` when all ran), so an empty
  `alerts` is "none" only when it is empty too.
- The AI Brief context gains one line when either count is above zero (counts only).
- `GET /advisor/reviews/scoreboard` fills `loss_reviews` (`open`, `overdue`, `due_for_recheck`).
- `GET /reviews/value-trap/pending-count` keeps its shape.

---

## Section B: Page (Reviews → Loss reviews)

- Header line: "Last scanned <when> · N evaluated, M skipped for stale prices" from the newest scan
  row; "Not scanned yet" only when there is no scan row. The empty-list text depends on that.
- Filter tabs: Open · Due · Ruled · Resolved · All, each with a count.
- Rows: asset · loss % · rung ladder · days open · **Ruling** (chip + date) · **Since ruling**
  (return then → now, position change, trades since) · status.
- Opening a ruled review: read-only answers, the since-ruling panel, "Log as a mistake" (prefills the
  mistakes log on the Lessons page; nothing is saved until the owner confirms), and "Re-rule".
- Wording: plain language; remove "(F2)", the "frozen contract" stamp and other build references.
  The escalation step comes from the API (config), not a frontend constant.

---

## Section C: Tests (acceptance)

1. Sync P9 runs the scan as a non-critical step; a scan exception is recorded and the sync still succeeds.
2. A scan writes one `value_trap_scans` row; the table never exceeds 200 rows.
3. Open review + position sold → `resolved_sold`; + loss recovered above threshold → `resolved_recovered`;
   stale price → untouched.
4. After a trim or liquidate ruling the next scan does not re-open the review; it re-opens after
   `next_review_date` (position still held and below threshold) or at a deeper rung.
5. After a hold ruling: unchanged behaviour at the next rung; re-opens when `next_review_date` passes.
6. `since_ruling` values for unchanged, reduced, increased and closed positions; `null` return when stale.
7. Ruled review detail returns the three answers; saving a new ruling creates a new review row and
   leaves the old one byte-identical.
8. Alerts: none when nothing is due; one per category when due; links correct.
9. Migration is additive and idempotent; existing rows keep their values; integrity checks unchanged.
10. No GET in this spec writes.

---

## As built (WS-5, 2026-11-16)

**Pipeline.** `P9.f_loss_review_scan` in `_run_phase9_insights_continuity`, after the price-continuity
sub-steps (a)–(e); nothing reordered. It calls `loss_review_loop.run_scan(connector, "sync")` inside
try/except and records itself `critical=False`; an exception becomes a `failed` step (sync `degraded`,
never `success=False`). PIPELINE_MANIFEST and the diagram are unchanged (`generate_pipeline_diagram.py
--check` in sync).

**Migration 209** (`src/database/migrations/209_loss_review_loop.sql`, V209 block in `connector.py`,
mirrored in `schema.sql`): `CREATE SEQUENCE IF NOT EXISTS seq_value_trap_scans_id`, `CREATE TABLE IF NOT
EXISTS value_trap_scans`, and `ADD COLUMN IF NOT EXISTS` for `resolved_at` and `resolved_return_pct` on
`value_trap_reviews`. Retention (newest 200 rows) is enforced in `loss_review_loop._record_scan`.
`value_trap_scans.error` stores only the exception type name.

**Modules.** `src/services/loss_review_rules.py` — statuses, re-arm (`rearm_threshold`), scan decision
(`review_action`), sold-resolution, `loss_review_counts` (one source for alerts, Brief line, scoreboard and
`/pending-count`). `src/services/loss_review_loop.py` — scan recording, `latest_scan`, rows with
`since_ruling` (`trades_since` uses the `position_lots` type sets and excludes ACAT pairs), `current_returns`.
`src/services/value_trap.py` — scan loop now resolves recovered reviews and re-arms ruled ones.

**Endpoints added.** `GET /reviews/value-trap/scans/latest` (row or `null`), `GET /reviews/value-trap/{id}`,
`POST /reviews/value-trap/{id}/rerule` (new ruled row; 409 when the review is not ruled, a newer review
exists for the asset, or the position is no longer held; same gates as PUT). `GET /reviews/value-trap`
accepts `status=open|ruled|resolved|due|all`. `PUT /{id}` answers 409 for a review that is not open
(the UPDATE also carries `AND status='open'`). Rows gain `ruled_at`, `recheck_due`, `since_ruling`,
`resolved_at`, `resolved_return_pct`, `escalation_step_pp`; for a ruled review `next_review_date` is the
effective date (stored date, else ruled day + `value_trap.recheck_days`).

**Interpretations.**
- `ruled_at` = `last_reviewed_at`. "Has passed" = `today >= next_review_date`. Trades dated on the
  ruling day count as "since".
- Date re-arm re-opens at the ruled review's `trigger_threshold_pct`; the deeper rung is the stored
  `next_trigger_threshold_pct`, else rung − `escalation_step_pp` (trim / liquidate store none).
- `resolved_sold` records the last recorded return; sold-resolution is skipped when the holdings read
  returns no held asset at all (guard against an empty read closing every review).
- `recheck_due` is set only on the newest review of an asset.
- "Refresh price" calls the existing `POST /market-data/refresh` (there is no per-asset refresh); the
  stale 422 detail already names the date and is unchanged.
- "Log as a mistake" is not built: `UnforcedErrors.tsx` has no prefilled-create entry point.
- `/decisions/alerts` now carries `loss_review` alerts, so `/decisions/stats` `pending_actions_count`
  includes them. (`/decisions/stats` was removed on 2026-11-16, Program RVW WS-8.)
