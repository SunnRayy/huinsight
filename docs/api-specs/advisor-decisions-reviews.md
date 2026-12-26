# API Spec: Advisor — Decisions log and Reviews scoreboard

> Feature: the data behind the Decisions page and the scoreboard on the Reviews page (Program RVW WS-3, WS-4)
> Status: Ready
> Last Updated: 2026-11-15

Plan: `docs/archive/2026-11-14-ai-advisor-review-surfaces.md`. Definitions (what a decision is, the one
hit rate) live in `src/services/decision_definitions.py` and are not restated or re-implemented here.

All Section A endpoints are GET, read-only (no write of any kind on load), mounted bare and under
`/api`. Write/matching endpoints added in P7 are documented under "As built (P7)" below.

---

## Section A: API Contract

### GET /advisor/decisions

The decision log: every trade that is a decision, newest first.

Query: `status` = `all` (default) | `awaiting` | `judged`; `memo_id` (optional, only decisions linked
to that strategy memo); `asset_id` (optional); `limit` (default 50, max 200); `offset` (default 0).

```typescript
interface DecisionsResponse {
  summary: DecisionSummary;       // over ALL decisions, ignoring filters and paging
  total: number;                  // rows matching the filters
  decisions: Decision[];
}

interface DecisionSummary {
  decision_count: number;
  awaiting_verdict: number;       // decisions with no verdict label yet
  due_for_verdict: number;        // of those, past their verification date (ready to judge now)
  hit_rate: HitRate;              // decision_definitions.hit_rate over all decisions
}

interface HitRate { rate: number | null; good_calls: number; decisive: number; neutral: number; }

interface Decision {
  id: number;                     // trade_logs.id
  date: string;                   // log_date, ISO
  asset_id: string;
  asset_name: string | null;
  action: string;                 // as stored (Buy / Sell / ...)
  amount: number | null;          // trade amount in its own currency; null when not recorded
  currency: string | null;
  why: {
    reason: string | null;        // the owner's typed reason; null when the scope leg is a memo or verdict only
    memo: { id: number; title: string; date: string } | null;   // strategy memo it was made under
    source: string | null;        // suggestion_source as stored (manual, memo, a model name, ...)
  };
  verdict: {
    label: "good_call" | "regret" | "missed_opportunity" | "bullet_dodged" | "neutral" | null;
    by: "owner" | "auto" | null;  // who set it (decision_definitions: owner narrative vs "auto:" marker)
    narrative: string | null;     // the owner's verification text; null for auto verdicts
    outcome_pct: number | null;   // price move since the trade at verdict time, percent; null if not scored
    verified_on: string | null;   // verification_date
    status: "awaiting" | "due" | "judged";   // awaiting = window still open; due = window passed, no label
  };
  links: {
    verify: boolean;              // true when the verify form applies (status awaiting or due)
    transaction_id: number | null;
    review_ids: number[];         // AI reviews (ai_reports) that discussed this trade, newest first; [] if none or unknown
  };
}
```

Rules:
- Rows are exactly `decision_scope_for(db)`. An imported fill that is not a decision never appears.
- `verdict.status`: `judged` when a verdict label exists; otherwise `due` when the verification
  window has passed (same maturity rule as `GET /ai-advisor/trades/pending-verification`), else `awaiting`.
- Unknown is `null`, never `0` or `""`. `amount` 0 only if the stored amount is 0.
- `review_ids`: use whatever link already exists between reviews and trades (the review's stored
  context / verdict audit / `validated_case_links`); if no reliable link exists, return `[]` for
  every row and say so in the implementation notes — do not guess by date.
- `memo` join is by `linked_memo_id` only.
- Errors surface as errors (no empty 200 on failure).

### GET /advisor/reviews/scoreboard

Query: `months` (default 12, min 1, max 36).

```typescript
interface ScoreboardResponse {
  window: { from: string; to: string; months: number };
  hit_rate: HitRate;                      // decisions with a verdict inside the window
  by_verdict: Record<"good_call" | "regret" | "missed_opportunity" | "bullet_dodged" | "neutral", number>;
  by_who: { owner: number; auto: number };  // how many of those verdicts are the owner's own
  months: Array<{                         // only months with at least one verdict, newest first
    month: string;                        // YYYY-MM
    good_call: number; regret: number; missed_opportunity: number; bullet_dodged: number; neutral: number;
  }>;
  awaiting_verdict: number;               // same number as DecisionSummary.awaiting_verdict
  due_for_verdict: number;
  loss_reviews: { open: number; overdue: number; due_for_recheck: number } | null;  // null until WS-5 ships
}
```

Rules:
- Verdict month = the month of the trade's `log_date` (as today's breakdown does).
- Column totals equal `by_verdict`; `hit_rate` is `hit_rate(by_verdict)`.
- A window with no verdicts returns `months: []` and `hit_rate.rate: null`.

---

## Section B: Pages

### Decisions (`/advisor/decisions`)

Tabs: **Log** (default, new), **Awaiting verdict** (existing list), **Record trade** (existing form).

Log tab:
- A summary line: N decisions · hit rate X% (G good of D decisive, N neutral beside it) · A awaiting,
  of which B are ready to judge → link to the Awaiting verdict tab. When the rate is null show "—"
  with "no decisive verdicts yet".
- Filters: status (all / awaiting / judged); a memo filter appears when arriving with `?memo_id=`.
- One row per decision: date · asset · action · amount · **Why** (reason text; memo title as a link to
  Strategy Memos) · **Verdict** (label chip, "you" or "auto", outcome %) · **What next** (a "Give
  verdict" link to the verify form when due; a link to the review that discussed it when there is one).
- Clicking a row expands the narrative and the full reason. Asset name links to the asset case file.
- Empty state says what makes a decision ("a trade you recorded with a reason, linked to a memo, or
  judged yourself") and links to Record trade.

### Reviews (`/advisor/reviews`), Review tab

Above the existing cross-check audit and review flow, a **scoreboard** card:
- hit rate with its counts; five verdict counts; "X of Y verdicts are your own";
- a compact month table (months with verdicts only);
- "A trades await your verdict, B ready now" → Decisions, Awaiting verdict tab;
- when `loss_reviews` is not null: "N loss reviews open, M overdue" → Loss reviews tab.

Both pages: existing components and CSS variables only (cards from `components/operations`); EN and
zh-CN strings; no new visual style.

---

## Section C: Tests (acceptance)

Backend:
1. Decisions list equals the decision scope: seeded imported fills are absent; memo-linked, reasoned
   and owner-judged trades are present once each.
2. `summary` ignores filters and paging; `total` respects filters.
3. `verdict.by` is `owner` for a narrative, `auto` for the auto marker, `null` without a verdict.
4. `status` transitions: awaiting → due (window passed, injected clock) → judged.
5. Scoreboard totals: month columns sum to `by_verdict`; `hit_rate` equals `hit_rate(by_verdict)`;
   the same dataset gives the same rate from `/advisor/decisions` when the window covers everything.
6. Empty database: `decision_count` 0, `rate` null, `months` [] — and 200, not an error.
7. Neither endpoint writes: table row counts unchanged; no read-write connection opened.
8. Both reachable with and without `/api`.

Frontend:
9. Log renders rows, the summary line, "—" for a null rate, and the links (memo, verify, review).
10. Scoreboard renders counts and the two links; hides the loss-review line when `loss_reviews` is null.

---

## As built (backend, 2026-11-15)

Code: `src/api/routes/advisor_pages.py` (routes), `src/services/advisor_pages.py` (queries); helpers
added to `src/services/decision_definitions.py`. Where the build differs from or settles the contract above:

- **`links.review_ids`**: superseded by "As built (2026-11-16)" below. (Until 2026-11-16 it was
  always `[]`: no review recorded which trades it discussed; the trades appeared in the stored prompt
  only as text lines without ids.)
- **`links.verify`**: superseded by "As built (P7)" below. (Until P7, `unmatched` decisions got
  `verify: false`; P7 added `"unmatched"` to `VERIFIABLE_STATUSES` so unmatched decisions can be
  judged directly or matched manually, leaving only `verification_blocked` non-verifiable.)
- **`status=awaiting`** returns every decision with no verdict label (`awaiting` and `due` rows), the
  same population as `summary.awaiting_verdict`. There is no `due` filter value.
- **Verdict window**: `decision_definitions.VERDICT_WINDOW_DAYS = 30`; `due` from day 30 after `log_date`
  (`verdict_window_passed`). `GET /ai-advisor/trades/pending-verification` now calls the same function.
- **`verdict.by`**: `owner` whenever the owner wrote a narrative, including a trade judged in words whose
  label is still pending (`label` null, `status` awaiting/due); `auto` for the scorer's marker and for a
  label with no text; `null` with neither (`verdict_by_sql`). `label` is `trade_logs.verdict` as stored.
- **Scoreboard window**: `from` = first day of the month `months - 1` before the current month, `to` =
  today, both inclusive on `log_date` (the Review Center breakdown's window). `by_verdict` and `hit_rate`
  come from `decision_verdict_counts` over that window.
- Invalid query values (`status`, `limit` > 200, `months` outside 1–36) answer 422. Failures answer 500
  with `{"error": {...}}` (`api_error_response`).

---

## As built (2026-11-16): decision ↔ review link (Program RVW WS-7, BACKLOG P7 item 1)

- **Recorded at the source.** `ReviewGenerator.generate_review`
  (`src/services/ai_advisor/review_generator.py`) reads the trade_logs ids of the review's trade set
  (`context_builder.review_trade_ids`: every `trade_logs` row with `log_date` in
  `[period_start, period_end]`, the same predicate `format_review_trades` uses to render the trade
  lines) before the model is called, and `_save_to_db` writes them to **`ai_report_trades
  (report_id, trade_id)`** in the same transaction as the `ai_reports` row (migration V211,
  `src/database/migrations/211_ai_report_trades.sql`). If either insert fails, neither is kept.
- **Edited prompt.** When the owner edited the context text before generating
  (`reviewed_context_text`), the ids recorded are still the trade set selected for the period. The
  edit may have removed some of those trades from what the model saw; the link does not know that.
- **Old reviews stay unlinked.** Reviews saved before V211 have no `ai_report_trades` rows, so their
  trades show `review_ids: []`. There is no backfill: matching an old review to trades by its dates
  would be a guess (its prompt may have been edited, and the trade list it was built from was not
  stored as ids).
- **Retention.** `DELETE /ai-advisor/review/{id}` removes the review's `ai_report_trades` rows in the
  same transaction as the `ai_reports` row (and the insight reversal). No other writer or deleter.
- **Read.** `GET /advisor/decisions` fills `links.review_ids` with one query for the page of rows
  (`advisor_pages._review_ids_by_trade`): reviews only (`ai_reports.report_type = 'review'`), newest
  first (`created_at DESC, id DESC`). A review's trades that are not decisions (an imported fill)
  are recorded but never appear in the log, which lists decisions only. A database without the
  tables (before V211) answers `[]` for every row.

---

## As built (P7): unmatched verdict/matching path & provenance currency resolution

- **Judge without a match.** `decision_definitions.VERIFIABLE_STATUSES` is
  `("pending", "pending_window", "unmatched")`. Due `unmatched` decisions are counted in
  `due_for_verdict` (only `verification_blocked` stays in `due_not_verifiable`).
  - `POST /ai-advisor/trades/{trade_id}/verify` accepts `pending`, `pending_window`, and
    `unmatched`, and requires `verdict IS NULL` (409 `already_verified` otherwise). With an
    explicit `verdict`, the row transitions directly to `verified` (satisfying Integrity Check #19
    Rules A & B). With a narrative-only save on an `unmatched` row (no `verdict`),
    `verification_status` stays `unmatched` so older unmatched trades never enter Compass
    provisional overlay (`compass_allocation._compute_pending_overlay` queries unlinked
    `pending` / `pending_window` rows only: `linked_transaction_id IS NULL`). Once market prices
    arrive, `decision_scorer.score_all_trades` promotes narrative-submitted `unmatched` rows to
    `verified` alongside their derived `verdict`.
  - `POST /ai-advisor/trades/{trade_id}/reopen-verification` restores `pending_window` when
    `linked_transaction_id IS NOT NULL` and restores `unmatched` when `linked_transaction_id IS
    NULL` (keeping unlinked trades out of Compass provisional overlay and eligible for matching).
  - `GET /ai-advisor/trades/pending-verification` returns unjudged (`verdict IS NULL`) `pending`,
    `pending_window`, and `unmatched` rows under `status=pending`, exempts `unmatched` from the
    `since` date cutoff alongside `pending_window`, computes `outcome_to_date_pct`, and includes
    `linked_transaction_id`. `trade_linker.link_trade_logs_to_transactions` also promotes any
    row with `verification_status IN ('pending', 'unmatched') AND verdict IS NOT NULL` to
    `verified`.
- **Manual transaction matching & currency edit** (`src/services/trade_matching.py`,
  `src/api/routes/trade_matching.py`, mounted bare and under `/api`):
  - `GET /ai-advisor/trades/{trade_id}/match-candidates?window_days=30` (`1 <= window_days <= 90`,
    else 422): lists non-provisional `transactions` for the same `asset_id` within
    `log_date ± window_days`, annotated with `direction_matches`, `day_diff`,
    `already_linked_trade_id`, and `can_takeover_linked_trade` (boolean), sorted by direction
    match, `abs(day_diff)`, and amount proximity.
  - `POST /ai-advisor/trades/{trade_id}/match` (`{transaction_id, expected_updated_at?}`): validates
    non-provisional, same `asset_id` (422 `asset_mismatch`), trade not already linked to a
    different transaction (409 `trade_already_linked`), optimistic concurrency (412
    `stale_updated_at`), and existing link on `transaction_id`:
    - **Guarded placeholder takeover (P20-1, Option B):** when `transaction_id` is claimed by
      exactly one other `trade_logs` row and that row is a clean sync-backfilled placeholder —
      `LOWER(TRIM(suggestion_source)) = 'imported'`, unjudged (`verdict`, `verdict_archived`,
      `verification_result`, `verification_date`, `verification_block_reason`, `decision_grade`,
      `outcome_pct`, `pnl_pct`, `pnl_amount` all NULL/blank, `verification_status <> 'verification_blocked'`),
      no owner notes/edits/memo/process checks (`user_notes`, `ai_suggestion`, `vote_breakdown`,
      `linked_memo_id`, `memo_id`, `process_*` all NULL/blank; `decision_reason` blank or equal
      to `transactions.memo`; `currency` blank or equal to `transactions.currency`), and zero
      child references in `insight_trade_links`, `verdict_audit`, or `ai_report_trades` — the
      endpoint atomically deletes the redundant placeholder and links `trade_id` in one
      `BEGIN TRANSACTION ... COMMIT` (returning `replaced_trade_id` alongside the updated trade
      fields; `replaced_trade_id` is `null` on a normal match).
    - Any other already-linked transaction (non-`imported`, judged, annotated/edited,
      child-referenced, or multi-linked) returns `409 transaction_already_linked` with zero
      writes and no `mark_dirty()`.
    - Links `linked_transaction_id`, backfills blank `currency` from the transaction, preserves
      all user rationale and metadata on `trade_id`, promotes `pending` / `unmatched` / `NULL` to
      `pending_window` (or `verified` if `verdict` is already set), and calls `mark_dirty()`.
  - **Sync link preservation (`src/sync/phases/_ingest.py`):** `_replace_transactions` snapshots
    linked `trade_logs` rows (with exact normalized transaction signatures) before deleting
    replaced transactions, resets affected rows to `pending`, and immediately restores
    `linked_transaction_id` + `verification_status` (`verified` if `has_verdict` else previous
    status) whenever exactly one newly inserted unclaimed transaction in the same `source_system`
    matches the saved signature. Any unrestored row (memo edited, shared fill, or removed fill)
    is retried by `link_trade_logs_to_transactions`, which also promotes any judged leftover
    (`verdict IS NOT NULL`) back to `verified`.
  - `PATCH /ai-advisor/trades/{trade_id}` (`{currency}`): validates against curated ISO codes
    (`CNY`, `USD`, `HKD`, `EUR`, `GBP`, `JPY`, `SGD`, `AUD`, `CAD`, `CHF`; 422 `invalid_currency`
    otherwise), updates `trade_logs.currency` and `updated_at`, and calls `mark_dirty()`.
- **Additive `Decision` fields on `GET /advisor/decisions`:**
  - `verification_status`: stored status string or `null`.
  - `links.can_match`: `true` when `linked_transaction_id` is `null`, `verdict` is `null`, and
    `verification_status` is `null`, `"pending"`, or `"unmatched"`.
- **Provenance currency resolution (zero DB migration):** shared SQL helper
  `decision_definitions.trade_currency_sql` resolves missing `trade_logs.currency` without ever
  defaulting to `"CNY"` when truly unknown (`text-outputs-currency.md` T8):
  1. `trade_logs.currency` (non-blank trimmed)
  2. linked `transactions.currency` (`transactions.id = trade_logs.linked_transaction_id`)
  3. latest non-blank `holdings.currency` (`ORDER BY is_shadow ASC, snapshot_date DESC LIMIT 1`)
  4. `asset_registry.base_currency` (`canonical_id = trade_logs.asset_id`) **only when no holdings
     exist** for `asset_id` (because `asset_registry.base_currency` defaults to `'CNY'` even for
     US equities)
  5. `null` when none of the above exists.
  Applied to `GET /advisor/decisions`, `GET /ai-advisor/trades`, and `GET /decisions/timeline`;
  `GET /ai-advisor/trades/pending-verification` applies steps 1–2 (trade + linked transaction) so
  unlinked rows with no recorded currency stay `null`; `compass_allocation._compute_pending_overlay`
  and `POST /ai-advisor/trades` follow the same holdings-before-registry order. Writers
  (`trade_linker.py` backfill & link pass, and `POST /ai-advisor/trades`) now populate and
  normalize `currency` so new rows do not land with blank/null currency.
