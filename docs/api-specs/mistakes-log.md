# API Spec: Mistakes log (Lessons → Mistakes)

> Feature: the owner's mistakes log — every field editable, reversible delete, and proposals that become
> entries only when the owner accepts them (Program RVW WS-6, decision D7)
> Status: Ready
> Last Updated: 2026-12-25 (dismissed suggestions can be restored)

Plan: `docs/archive/2026-11-14-ai-advisor-review-surfaces.md` §2.2 (Strategy Alignment → Unforced Errors),
§3 D7 and D9, WS-6. Purpose (owner): "evaluate what I have done correctly and not, so I can keep improving".

Internally the log is still `unforced_errors` (table, service functions, route paths); only the UI says
**Mistakes** / **失误记录**. Routes are mounted bare and under `/api` (`north_star_router`).

---

## Section A: API Contract

### Shared types

```typescript
type MistakeSourceType = "loss_review" | "ai_review";

interface UnforcedError {               // one log entry
  id: number;
  error_date: string | null;            // YYYY-MM-DD
  description: string;
  est_cost_cny: number | null;          // null = unknown; the UI shows "—", never 0
  root_cause: string | null;
  linked_rule: string | null;           // free text, max 200 chars
  created_at: string | null;
  cost_edit_history: { ts: string; old: number | null; new: number | null }[];
  source_type: MistakeSourceType | null;  // where the entry came from; null = typed by hand
  source_id: number | null;             // value_trap_reviews.id (loss_review) or ai_reports.id (ai_review)
  source_key: string | null;            // stable proposal key (see Proposals)
  deleted_at: string | null;            // always null in the list; set on a deleted entry
}
```

### GET /north-star/unforced-errors

The log, newest `error_date` first, then newest id. **Soft-deleted rows are excluded.** Read-only.
Shape: `UnforcedError[]` (unchanged except the four new fields).

### POST /north-star/unforced-errors

```typescript
interface UnforcedErrorCreate {
  error_date: string;                   // YYYY-MM-DD, required
  description: string;                  // required, non-blank
  est_cost_cny?: number | null;         // >= 0, finite; omitted/null = unknown
  root_cause?: string | null;           // blank → null
  linked_rule?: string | null;          // blank → null; > 200 chars → 422
  source_type?: MistakeSourceType | null;
  source_id?: number | null;            // required when source_type is set
  source_key?: string | null;           // ai_review: required. loss_review: ignored, the server sets String(source_id)
}
```

Returns the created `UnforcedError`.
- 422: blank description, bad date, negative / non-finite cost, rule too long, unknown `source_type`,
  `source_type` without `source_id`, a `loss_review` source whose review does not exist or is not
  `ruled`, an `ai_review` source whose report does not exist or is not a review.
- 409: a non-deleted entry with the same `(source_type, source_key)` already exists (no double logging).

### PATCH /north-star/unforced-errors/{id}

Partial edit: any subset of `error_date`, `description`, `est_cost_cny`, `root_cause`, `linked_rule`.
A field that is absent is left alone; a field sent as `null` (or blank text, for the optional text
fields) is cleared. `error_date` and `description` cannot be cleared. Source fields are not editable.

Cost history: when `est_cost_cny` is in the body **and differs from the stored value**, one entry
`{ts (UTC ISO), old, new}` is appended to `cost_edit_history`. An unchanged cost appends nothing (so the
full edit form can send every field). A cost-only body behaves as before for any real change.

Returns the updated `UnforcedError`. 404: no such entry, or the entry is deleted. 422: as POST.

### DELETE /north-star/unforced-errors/{id}

Soft delete: sets `deleted_at = now` (naive local timestamp, like `created_at`). Nothing is removed.
Returns the entry (with `deleted_at`). Deleting an already-deleted entry is a no-op that returns it.
404: no such id.

### POST /north-star/unforced-errors/{id}/restore

Undo a delete: sets `deleted_at = NULL`. Returns the entry. 404: no such id. 409: restoring would
create a second live entry for the same source. The UI offers this as "Undo" right after a delete.
Restore without the UI: `POST /north-star/unforced-errors/<id>/restore`, or in SQL
`UPDATE unforced_errors SET deleted_at = NULL WHERE id = <id>`.

### Proposals (D7)

A proposal is a *candidate* entry derived read-only from data that already exists. Nothing is written
until the owner accepts it (= a normal POST with the source fields) or dismisses it.

```typescript
interface MistakeProposalsResponse {
  proposals: MistakeProposal[];
  dismissed: DismissedMistakeProposal[];  // since 2026-12-25; newest dismissal first, [] when none
  sources: {
    loss_review: { rule: "hold_then_deeper_loss"; min_further_drop_pp: number };
    ai_review: { rule: "review_mistake_item"; reviews_read: number };
  };
}

interface MistakeProposal {
  source_type: MistakeSourceType;
  source_id: number;
  source_key: string;                   // stable: loss_review → String(review id)
  suggested_date: string;               // YYYY-MM-DD (loss_review: the ruling date)
  rule: "hold_then_deeper_loss" | "review_mistake_item";
  text: string | null;                  // verbatim source text (ai_review); null for loss_review —
                                        // the UI composes the localized text from `loss_review`
  loss_review: {
    review_id: number;
    asset_id: string;
    asset_name: string | null;
    ruling: "hold_with_thesis";
    ruled_at: string;
    return_at_ruling_pct: number;
    return_now_pct: number;
  } | null;
  ai_review: {                          // set for review_mistake_item, else null
    report_id: number;
    period_start: string | null;
    period_end: string | null;
    assets: string[];
  } | null;
}

interface DismissedMistakeProposal {    // one row of unforced_error_dismissals
  source_type: MistakeSourceType;
  source_id: number | null;             // the review id inside source_key; null when it holds none
  source_key: string;
  dismissed_at: string;
  still_eligible: boolean;              // true = a restore puts it back in `proposals`
  proposal: MistakeProposal | null;     // the suggestion it hides; null when the rules no longer
                                        // produce it
}
```

#### GET /north-star/unforced-errors/proposals

Read-only. Newest ruling first.

`dismissed` lists every dismissal, resolved against the same candidates as `proposals`:
- `proposal` is null when the rules no longer produce the suggestion (the loss recovered, the position
  was sold, a newer ruling exists, or the AI review left the 12-review window). The UI then shows the
  source and the dismissal date only.
- `still_eligible` is false in that case, and also when the same source was logged in the meantime (for
  example with "Log as a mistake" on the ruling). A restore then clears the dismissal, and nothing
  returns to `proposals`.

**Loss-review rule `hold_then_deeper_loss`** (conservative, purely computed). A ruled loss review is a
candidate only when all hold:
1. its ruling is `hold_with_thesis` (a trim or sell ruling acted on the loss);
2. it is the newest *ruled* review of its asset (one candidate per asset; a later trim or sell
   ruling means the owner already acted on the loss);
3. the position is still held and its price is fresh (`since_ruling.return_now_pct` is not null —
   the loss-review read model's own freshness gate, `loss_review_loop.list_review_rows`);
4. the return at the ruling is known, and the return now is at least `value_trap.escalation_step_pp`
   percentage points (config, 10 by default — one loss rung) **below** it;
5. no entry (live or deleted) and no dismissal exists for `("loss_review", String(review id))`.

Whether holding was a mistake is the owner's call; the proposal only says "the loss has deepened by
a full rung since you decided to hold".

**AI-review rule `review_mistake_item`** (the owner, 2026-11-16; from 0.3.0). The review prompt asks for
`lessons_learned.mistakes`: the owner's own actions in the review period that the context shows went
against a written rule, a strategy memo or a skipped check (a trade that only lost money is not one;
at most 3; `[]` when there is no clear case). Stored shape per item, cleaned at save
(`ai_advisor/review_mistakes.py`): `{ text, date: "YYYY-MM-DD" | null, assets: string[] }`, at most 5
kept, text at most 500 characters.

- Candidates are the items of the newest 12 reviews (`ai_reports.report_type = 'review'`), newest
  review first, listed after the loss-review candidates.
- `source_id` = the review id; `source_key` = `"<review id>:<first 12 hex of sha1(text)>"`;
  `text` = the item verbatim; `suggested_date` = the item's date, else the review's period end, else
  its creation date.
- An item is not proposed when an entry (live or deleted) or a dismissal exists for its key.
- Reviews saved before 0.3.0 have no `mistakes` list and propose nothing; there is no backfill.
- Mistakes never enter the insights library (only lessons, improvements and rule suggestions do).
- Nothing is logged by the review itself: the owner accepts (prefilled form, then Save) or dismisses.

#### POST /north-star/unforced-errors/proposals/dismiss

```typescript
interface MistakeProposalDismiss { source_type: MistakeSourceType; source_key: string }  // key ≤ 100 chars
```

Records `(source_type, source_key, dismissed_at)` in `unforced_error_dismissals`; idempotent. Returns
`{ source_type, source_key, dismissed_at }`. 422 on an unknown type or a blank / too-long key.

#### POST /north-star/unforced-errors/proposals/restore

Undo a dismissal. Body: `MistakeProposalDismiss`, as for dismiss. Removes that row from
`unforced_error_dismissals` and nothing else; the rules above decide whether the suggestion is listed
again. Returns `{ source_type, source_key, restored: boolean }`; idempotent: `restored` is false (still
200) when the key was not dismissed. 422 as for dismiss.

### Errors

Every route body is wrapped (AGENTS.md Rule 12): failures return the `api_error_response` envelope
(5xx), never an empty 200. Writers open the DB with `_open_writable` and call `mark_dirty()`.

---

## Section B: Schema — migration 210 (additive, idempotent)

`src/database/migrations/210_mistakes_log.sql`, V210 block in `connector.py`, mirrored in `schema.sql`:

```sql
ALTER TABLE unforced_errors ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP;
ALTER TABLE unforced_errors ADD COLUMN IF NOT EXISTS source_type VARCHAR(20);
ALTER TABLE unforced_errors ADD COLUMN IF NOT EXISTS source_id INTEGER;
ALTER TABLE unforced_errors ADD COLUMN IF NOT EXISTS source_key VARCHAR(100);
CREATE TABLE IF NOT EXISTS unforced_error_dismissals (
    source_type VARCHAR(20) NOT NULL,
    source_key VARCHAR(100) NOT NULL,
    dismissed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (source_type, source_key)
);
```

No existing row is rewritten; existing entries get NULL in the new columns (live, hand-typed).

Everything that counts mistakes excludes deleted rows: `list_unforced_errors` (the log, the North Star
panel, the quarterly report) and the AI review's "mistakes logged" line
(`review_generator._render_north_star_markdown`).

---

## Section C: Page (Lessons → Mistakes, `/advisor/lessons?tab=mistakes`)

Component `components/UnforcedErrors.tsx` (also still rendered on `/strategy` until WS-8; no props).

- **Suggested** block above the log, only when `proposals.length > 0`: one line per proposal (asset,
  ruling date, return then → now) with **Accept** (opens the create form prefilled, source attached) and
  **Dismiss**. A failed first load hides the block (the log still works); a failed refresh keeps it. After
  a dismiss, the notice "Suggestion dismissed." offers **Undo** (restore), like the notice after a delete.
- **Dismissed suggestions (N)** below it, only when `dismissed.length > 0` and collapsed by default: one
  line per dismissal (the suggestion's text, or its source when `proposal` is null; the dismissal date;
  a hint when `still_eligible` is false) with **Restore**. The notice then says "Suggestion restored.", or
  that the dismissal is cleared but the suggestion is not listed. While a dismiss or restore runs, the
  Accept, Dismiss and Restore buttons are disabled.
- **Log**: columns Date · Description · Est. cost · Linked rule · From · actions. Unknown cost "—".
  Clicking a row expands it to show the root cause and linked rule in full. Row actions: Edit (the same
  form, all fields), Delete (in-page confirm: "Delete this entry? You can undo right after." → Delete /
  Cancel). After a delete a notice offers **Undo** (restore).
- **Form** (create and edit): date*, description*, estimated cost (optional), root cause (optional),
  linked rule (optional), and — when it came from a proposal or a ruling — a read-only "From" line.
- **States**: loading; error with message and Retry; empty ("Log decisions you would make differently:
  a broken rule, a skipped check, an impulsive trade.") with **Log a mistake**.
- **From a ruling**: `?from=loss-review&review_id=<id>` opens the create form prefilled from
  `GET /reviews/value-trap/{id}`: date = ruling date, description from the asset name, the ruling and
  the return at the ruling and now, root cause empty. Nothing is saved until Save. A review that is
  not ruled or cannot be loaded shows an error instead of a form.
- **Reviews → Loss reviews**, opened ruled review (`RuledReviewPanel`): "Log as a mistake" navigates to
  the URL above; when a live entry with `source_type='loss_review'` and `source_id=<id>` exists it shows
  "Logged as a mistake" linking to `/advisor/lessons?tab=mistakes&entry=<entry id>` instead (the log
  expands that entry).
- Names: "Mistakes" / "失误记录"; the "Unforced Errors" wording is gone from the UI.

---

## Section D: Tests (acceptance)

Backend:
1. Create and edit every field; blank optional text → null; validation 422s.
2. Cost history: appended on a real cost change (cost-only and full edits), not on an unchanged cost.
3. Soft delete hides the row from the list, the North Star panel and the review's mistake count; restore
   brings it back; delete is idempotent; edit of a deleted row is 404.
4. Migration 210 is additive and idempotent on a DB with existing rows (values unchanged, new columns
   NULL, second run a no-op); a fresh bootstrap records version 210.
5. Proposals: derived read-only; the rule (hold only, newest hold per asset, fresh price, ≥ one rung
   deeper); accepted ones disappear; dismissed ones stay gone; deleted accepted ones stay gone.
6. Origin recorded on accept; duplicate live entry for a source → 409; a loss-review source that is not a
   ruled review → 422.
7. GETs do not write (list and proposals served from a read-only connection).
8. Restore: the proposal returns, other dismissals stay, a second restore answers `restored: false`; 422 on
   a bad type or key; the route flushes (`mark_dirty`) and is not taken by `/{id}/restore`. `dismissed`
   carries the hidden proposal, `null` when its rule no longer holds, and `still_eligible: false` when the
   source was logged meanwhile.

Frontend (vitest): the form shows and submits all fields; "—" for unknown cost; delete with in-page
confirmation and undo; the prefilled form from `?from=loss-review&review_id=`; the Suggested block only
with proposals, Accept/Dismiss call the right client functions; Undo after a dismiss; the dismissed list
collapsed by default, its Restore, a failed restore; RuledReviewPanel shows the button or the "Logged" link.

---

## As built (WS-6, 2026-11-16)

**Modules.** `src/services/mistakes_log.py` (the F3.3 functions moved out of `north_star_glide.py`, plus
edit / soft delete / restore; `src.services.north_star` re-exports them) and
`src/services/mistakes_proposals.py` (rule `hold_then_deeper_loss`, dismissals). Routes in
`src/api/routes/north_star.py`. Migration 210 as in Section B.

**Frontend.** `components/UnforcedErrors.tsx` (state, URL prefill, notices), `MistakesTable.tsx`,
`MistakeForm.tsx`, `MistakeSuggestions.tsx`, `DismissedSuggestions.tsx`, `mistakeDrafts.ts` (prefill text and URLs);
`components/value-trap/RuledReviewPanel.tsx` gains the "Log as a mistake" / "Logged as a mistake" line.

**Interpretations.**
- The "From" link goes to the Loss reviews tab (`/advisor/reviews?tab=loss-reviews`); that tab has no
  deep link to one review yet.
- Proposal text for loss reviews is composed in the UI (localized); `text` stays null.
- An accepted proposal that is later deleted is not proposed again (deleting it reads as "not a mistake").
- A dismissal can be undone in the UI since 2026-12-25 (BACKLOG P8 (7)); before that, in SQL only.
