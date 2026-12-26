# API Spec: Advisor — Strategy page (Memos + Alignment)

> Feature: the data behind the Alignment tab of the Strategy page and the per-memo decision count on its Memos tab (Program RVW WS-6b)
> Status: Ready
> Last Updated: 2026-11-16

Plan: `docs/archive/2026-11-14-ai-advisor-review-surfaces.md` (§3, decisions D2, D3, D6, D9). What a
decision is lives in `src/services/decision_definitions.py` (`decision_scope_for`) and is not restated
or re-implemented here. Allocation drift is not recomputed: it is read from
`src/services/compass_allocation.py::build_compass_allocation` — the function behind the Allocation
Report (`/compass`) — with the report's default view (rebalanceable classes only, no pending overlay).

All endpoints are GET, read-only (no write of any kind, no read-write connection), mounted bare and
under `/api`. The old `GET /strategy/alignment` (which stored a report row) is not called; it was
removed on 2026-11-16 (Program RVW WS-8) together with `POST /strategy/review` and `GET /strategy/targets`.

The response carries percentages, class names and counts only — no amounts, no asset names.

---

## Section A: API Contract

### GET /advisor/strategy/alignment

"Am I following the plan?" — three independent sections.

Query: `days` = length of the memo-share period, integer 1–365, default 90 (the page offers 30 / 90 / 365).

```typescript
interface StrategyAlignmentResponse {
  as_of: string;                              // today, ISO date
  allocation: AllocationVsProfile | null;     // null only when the section failed (see errors)
  memo_share: MemoShare | null;               // null only when the section failed
  trading_frequency: TradingFrequency | null; // null only when the section failed
  errors: Partial<Record<"allocation" | "memo_share" | "trading_frequency", string>>;  // {} when complete
}

interface AllocationVsProfile {
  risk_profile: {                             // the ACTIVE risk profile (D2); null when none is active
    id: number;
    name: string;                             // risk_profiles.name as stored (e.g. 均衡型)
    name_en: string | null;
    is_default: boolean | null;               // true = seeded default never chosen by the owner; null = unknown
  } | null;
  classes: AllocationClass[];                 // top-level classes, Allocation Report order (actual % desc)
  largest_drift: { class_name: string; class_name_cn: string | null; drift_pct: number } | null;
                                              // largest |drift| among classes with a target; null when none has one
  drifting_count: number | null;              // classes with status over/under; null when no class has a target
  report_path: "/compass";                    // the Allocation Report
}

interface AllocationClass {
  class_name: string;                         // taxonomy key (English)
  class_name_cn: string | null;               // taxonomy_classes.name_cn
  actual_pct: number;                         // share of the rebalanceable portfolio, percent
  target_pct: number | null;                  // null when the profile sets no target for this class
  drift_pct: number | null;                   // actual − target, percentage points; null without a target
  tolerance_pct: number;                      // band used for the status (the report's 5 pp)
  status: "within_range" | "over" | "under" | "no_target";
}

interface MemoShare {
  days: number;
  from: string;                               // today − days, inclusive
  to: string;                                 // today, inclusive
  decisions: number;                          // N: decisions with log_date in [from, to]
  memo_linked: number;                        // M: of those, linked_memo_id IS NOT NULL
  pct: number | null;                         // M / N × 100, 0.1 precision; null when N = 0 (never 0%)
}

interface TradingFrequency {
  max_decisions_per_30_days: number | null;   // the configured threshold; null = none configured
  threshold_source: string;                   // "config/verification.yaml: trading_frequency.max_decisions_per_30_days"
  windows: Array<{
    days: 30 | 60 | 90;
    decisions: number;                        // decisions with log_date in [today − days, today]
    limit: number | null;                     // threshold × days / 30; null without a threshold
    status: "within" | "above" | null;        // decisions ≤ limit → within; null without a threshold
  }>;
}
```

Rules:
- **Allocation**: rows are the top-level rows of `build_compass_allocation(db)` (defaults:
  rebalanceable classes only, no pending overlay), so every number equals the Allocation Report's.
  A row with `has_target = false` becomes `target_pct: null, drift_pct: null, status: "no_target"`
  (the report's placeholder zeros are never sent as numbers). `current_value` is not sent.
  Status thresholds, tolerance and class scope are the report's; this endpoint adds none.
- **Risk profile**: `risk_profiles WHERE is_active = TRUE` (lowest id if several);
  `is_default = activated_by_user_at IS NULL` (as the drift alerts' yardstick); null when the column is absent.
- **Memo share**: "decision" is exactly `decision_scope_for(db)`. A memo link is `linked_memo_id IS NOT NULL`
  (D3 leg 1; `suggestion_source = 'memo'` is not a link). This replaces the old "Strategy Compliance"
  keyword match, which is not used.
- **Trading frequency**: same decision scope; windows are fixed (30, 60, 90) and independent of `days`.
  The threshold was the hard-coded `philosophy_threshold: 4` in `strategy_reviewer.review_trading_frequency`;
  it now lives in `config/verification.yaml` (`trading_frequency.max_decisions_per_30_days`, default 4 in
  `verification_config.py`). As before, a count equal to the threshold is within ("at most 4 a month").
- Each section is computed independently: a failing section is `null`, its name appears in `errors`
  with the exception type (`type(e).__name__`, never the message), and the other sections are served
  (AGENTS.md Rule 12, partial results). The response is 200 unless all three fail, then 500 `{"error": {...}}`.
- Unknown is `null`, never `0`. Counts of zero are real zeros (the query ran and found nothing).
- Invalid `days` (outside 1–365, not an integer) answers 422.

### GET /advisor/strategy/memo-decision-counts

Per strategy memo, how many decisions were made under it (for "N decisions made under this memo").

```typescript
type MemoDecisionCounts = Record<string, number>;   // memo id (as a JSON key) → count ≥ 1
```

Rules:
- One query: `trade_logs` in `decision_scope_for(db)` with `linked_memo_id` joined to `strategy_memos.id`,
  grouped by memo. Memos with no decision are absent (the page shows them as zero). Links to a deleted
  memo are not counted.
- Every memo-linked trade is a decision (D3 leg 1), so the total equals the number of memo-linked
  decisions pointing at existing memos.
- Failure answers 500 `{"error": {...}}`; the page then shows no count line (unknown is not zero).

---

## Section B: Page

### Strategy (`/advisor/strategy`) — "What is my plan, and am I following it?"

`/advisor/memos` redirects here. Menu label and title: **Strategy** / **策略**. Tabs:

**Memos** (`?tab=memos`, default): the existing memo manager, unchanged, plus under each memo one line
"N decisions made under this memo" linking to `/advisor/decisions?memo_id=<id>`; "No decisions under
this memo yet" (no link) when the count is zero; nothing when the counts could not be loaded.

**Alignment** (`?tab=alignment`): exactly three cards.
1. **Allocation vs risk profile** — the profile name (with "default" when never chosen), a compact table
   (class · actual · target · drift · status pill), the largest drift, a link "Open Allocation Report" → `/compass`.
   No target → "—"; no active profile → an empty state that says so.
2. **Trades made under a memo** — a period selector (30 / 90 / 365 days, default 90) that refetches;
   "M of N decisions" and the percent ("—" with "no decisions in this period" when N = 0); link → `/advisor/decisions`.
3. **Trading frequency** — decisions in the last 30 / 60 / 90 days, each with its limit and a status pill;
   the threshold line ("at most 4 decisions per 30 days, from settings"); counts without status when no
   threshold is configured.

Each card has its own loading, error (message + retry) and empty states; one failing card does not blank the others.

Not carried over from Strategy Alignment (D9, D6): the strategic-targets card and its excluded-class chips,
the contrarian score and split, the behavioural profile cards and the Unforced Errors table (both on Lessons),
"Run Review" (a write).

---

## Section C: Tests (acceptance)

Backend:
1. Allocation section equals the top-level rows of `build_compass_allocation` on the same seeded DB
   (actual, target, drift, status), with `no_target` rows as nulls; largest drift is the max |drift|.
2. Memo share counts only decision-scope trades inside the window (imported fills and out-of-window
   trades excluded); `pct` is null when there are no decisions.
3. Frequency counts per window; status within/above against threshold × days/30; no threshold → status null.
4. Memo-decision counts: per memo, decision scope, orphan links excluded.
5. Neither endpoint writes: table row counts unchanged; no read-write connection opened.
6. Both reachable with and without `/api`.
7. Empty database: 200, `risk_profile` null, `classes` [], `largest_drift` null, `pct` null, counts 0, `{}` counts.
8. One failing section → that section null + `errors` entry, others served, 200.

Frontend:
9. The page renders both tabs; `/advisor/memos` redirects to `/advisor/strategy`.
10. The three cards render from mocked data, show "—" for null, and survive one card's failure.
11. The period selector refetches with the new `days`.
12. The per-memo count link points at `/advisor/decisions?memo_id=<id>`.
