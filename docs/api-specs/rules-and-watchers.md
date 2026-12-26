# API Spec: Rules, Deadlines, Earmarks, Theses & Watchers (Phase 2A · `P14`)

> Feature: Turn Huinsight into an active watch desk for investment rules and discipline — storing
> deadlines/obligations, purpose-isolated cash earmarks, per-asset holding theses, by-design
> allocation deviation exemptions, and symmetric high-valuation required decisions, all backed by
> pure domain services ready for Phase 2B (Monthly-Check Cockpit) and Phase 3A/3B (MCP & Memo Import).
> Status: **Approved v2.1 — Revised after Dual Independent Review (Gemini Neon XHigh + Claude Opus)** (roadmap 2A, BACKLOG `P14`).
> Last Updated: 2026-12-24

**Domain services first.** Every query, valuation join, reconciliation check, and state transition
lives under `src/services/watchers/` with zero FastAPI or UI imports. Routes in
`src/api/routes/watchers.py` stay thin. Phase 2B's monthly-check cockpit and Phase 3's MCP server
call the exact same service functions.

**Single authority & zero double-deduction.**
- **Emergency fund** stays solely owned by Phase 1B (`portfolio_denominator_settings`). `cash_earmarks`
  tracks non-emergency-fund dedicated cash pools and reconciles against 1B's emergency fund over one
  explicit liquid-asset set so nothing is subtracted twice or from the wrong asset class.
- **Numeric valuation anchors** stay solely owned by Phase 1A (`valuation_anchors`). `asset_theses`
  stores qualitative holding theses, invalidation criteria, exit plans, and review cadence, joining
  `valuation_anchors` read-only by normalized ticker.
- **Rule buckets** stay solely owned by `config/verification.yaml` (`classify_asset_bucket`).
  `asset_theses.rule_bucket` is descriptive/display-only and never overrides the valuation/loss-review
  exclusion gate.
- **Allocation drift** is unified on `build_compass_allocation(db)` for both `alert_generator.py`
  Check #1 and `advisor_strategy.allocation_vs_profile(db)` so Dashboard alerts and Strategy Alignment
  always agree on class names, signed drift %, and by-design exemptions.
- **Valuation snapshots** are extracted into a pure JSON-safe domain function
  `src/services/valuation/latest_snapshots.py::get_latest_valuation_snapshots(db)` (`NaN` → `None`),
  shared by `GET /valuation/snapshot/latest` and `watchers/valuation_reviews.py`.

**Privacy.** All examples and test fixtures use round synthetic figures (`¥50,000`, `¥100,000`,
`$10,000`) and synthetic identifiers (`DEMO_EQ_A`, `DEMO_CASH_B`, `ACME`). Migration `V235` seeds
zero default rows. Zero `*_cny` string literals or dict keys anywhere in `src/services/watchers/`
or `src/api/routes/watchers.py` (use internal dataclasses like `Money(cny=..., shown=...)`).

---

## Decisions

| # | Decision | Ruling |
|---|---|---|
| R1 | Service-first & AI-agent neutral | Pure domain modules under `src/services/watchers/` (`_common.py`, `obligations.py`, `earmarks.py`, `theses.py`, `exemptions.py`, `valuation_reviews.py`) plus `src/services/valuation/latest_snapshots.py`. Zero FastAPI imports; `from __future__ import annotations`; every module ≤ 400 lines. |
| R2 | Migration V235 (additive only) | Five bounded owner tables in `235_rules_and_watchers.sql`: `obligations`, `cash_earmarks`, `asset_theses`, `deviation_exemptions`, `valuation_reviews`. Zero seeds, zero FKs referencing indexed tables, strict CHECKs + unique open-review expression index, mirrored verbatim in `schema.sql`, added to `test_no_sync_or_reader_module_writes_an_owner_table`. |
| R3 | Cash earmarks vs 1B emergency fund | `cash_earmarks` never modifies 1B's `effective_denominator`. One explicit `LIQUID_ASSET_SET` (`is_cash_like` OR `liquidity` bucket, rebalanceable scope) governs `liquid_cash_total` and `unencumbered_cash`, subtracting only EF & non-overlapping earmark amounts inside that liquid set plus unlinked `fixed_amount` reserves. All FX conversions use `ctx.to_r()` / `cross_rate()` (no config fallback). |
| R4 | Unified drift & by-design exemptions | `alert_generator.py` Check #1 switches to `build_compass_allocation(db)` (top-level rebalanceable classes) and passes **signed** `drift_pct` to `match_deviation_exemption`. `deviation_exemptions` restricts `asset_class` to top-level rebalanceable classes, requires `max_exempt_drift_pp` OR `expires_on` (no permanent unbounded mute), auto-lapses if a linked earmark is released/spent, and never silences alarms once expired. |
| R5 | Symmetric overvalued required decisions | `valuation_reviews` evaluates held non-cash-like, non-compliance, non-ratio, non-bond-ETF assets across direct snapshots (`holding`/`watchlist`), mapped CN/HK tracked-index rows (`FUND_TO_INDEX_MAP`/`HK_ETF_PROXY_MAP`/`linked_ticker`), and 1A `valuation_anchors`. Uses three-state freshness (`triggered` / `clear` / `unknown`); never closes an open review on `unknown`; precedence is `anchor_invalidated` > `valuation_high`; freezes `ruled_percentile` at ruling time; appends a new row on re-ruling; re-arms on trigger escalation, `next_review_date`, or `+recheck_percentile_step` (same metric). |
| R6 | Obligations discipline & recurrence | Snoozing caps `snoozed_until` at `due_date` for `hard_deadline`/`compliance_window` when `due_date >= today` (so due-today deadlines cannot be snoozed past today; `PUT` re-checks the cap and urgency ignores any snooze past `due_date`) and `today + 365d` otherwise. `snooze_expired` automatically re-surfaces overdue/due_soon alerts. `recurrence_anchor_day` is set on `POST`, updated when `PUT` changes `due_date`, and copied across cycles so Jan 31 → Feb 28 → Mar 31 never drifts; late completion advances past `today`; `parent_obligation_id` prevents duplicate cycles on reopen. Multi-statement writes wrap in explicit `BEGIN`/`COMMIT`. |
| R7 | Clock & timestamps | Business date uses `app_today()` from `src/services/light_ledger/clock.py` (Asia/Shanghai, testable via optional `today` param). Stored write timestamps use explicit UTC naive `datetime.now(timezone.utc).replace(tzinfo=None)` (matching 1A/1B). |
| R8 | Dual-currency (`R`) & money registry | `GET /watchers/earmarks` uses `Depends(reporting_context(usd=True))`, calls `ctx.today_rate(ENVELOPE_PAIR)` + `with_envelope(payload, ctx)`, and joins `MONEY_ENDPOINTS` (Tier A, `usd_ready=True`; counts `51→52`, non-D `37→38`). Earmark write routes (`POST`/`PUT`) return stored fields only (non-money). The other four GET routes are non-money. |
| R9 | Rule 25 placement (no new top-level menu) | Watch Desk lives as 3rd tab `watch-desk` on `AI Advisors → Strategy` (`/advisor/strategy?tab=watch-desk`), with "By design" pills on `Strategy → Alignment`. Overvalued required decisions live as 3rd tab `valuation-reviews` on `AI Advisors → Reviews` (`/advisor/reviews?tab=valuation-reviews`). Dashboard `ActionCenter` surfaces `obligation`, `thesis_review`, `exemption`, and `valuation_review` alerts + muted `by_design_deviations` chip. |
| R10 | Pre-V235 safety in pre-existing callers | Pre-existing modules (`alert_generator.py`, `advisor_strategy.py`) guard V235 table reads with `table_exists(...)`; new `/watchers/*` routes do NOT swallow DB errors (Rule 12: return 5xx via `api_error_response`). |

---

## Section A: API Contract

### A1. Endpoints

New router `src/api/routes/watchers.py`, `APIRouter(prefix="/watchers", tags=["Watchers"])`,
registered in `ALL_ROUTERS` in `src/api/main.py` (mounted bare in local mode and under `/api`).

| Method | Path | Purpose | Writes | Currency |
|---|---|---|---|---|
| GET | `/watchers/obligations` | List obligations + urgency counts (`?status=active\|closed\|all&category=...`) | no | non-money |
| POST | `/watchers/obligations` | Create an obligation (`201`) | yes | non-money |
| PUT | `/watchers/obligations/{obligation_id}` | Full replacement of an obligation's editable fields (`200`) | yes | non-money |
| POST | `/watchers/obligations/{obligation_id}/transition` | Complete (opt. `advance_next`), snooze, cancel, or reopen (`200`) | yes | non-money |
| DELETE | `/watchers/obligations/{obligation_id}` | Permanently delete an obligation (`200`) | yes | non-money |
| GET | `/watchers/earmarks` | List earmarks + 1B liquid-cash reconciliation (`?status=active\|all`) | no | **Tier A `MONEY_ENDPOINTS`** (`?currency=CNY\|USD`) |
| POST | `/watchers/earmarks` | Create a cash earmark (`201`, stored fields only) | yes | non-money |
| PUT | `/watchers/earmarks/{earmark_id}` | Full replacement of a cash earmark (`200`, stored fields only) | yes | non-money |
| DELETE | `/watchers/earmarks/{earmark_id}` | Delete a cash earmark (`200`) | yes | non-money |
| GET | `/watchers/theses` | List theses enriched with holdings, bucket, 1A anchor, decision count (`?status=active\|all`) | no | non-money |
| PUT | `/watchers/theses/{asset_id:path}` | Create or replace thesis for `asset_id` (`200`) | yes | non-money |
| POST | `/watchers/theses/{asset_id:path}/review` | Mark thesis reviewed today and update `next_review_date` (`200`) | yes | non-money |
| DELETE | `/watchers/theses/{asset_id:path}` | Delete thesis for `asset_id` (`200`) | yes | non-money |
| GET | `/watchers/exemptions` | List by-design exemptions + top-level rebalanceable candidates (`?active_only=true\|false`) | no | non-money |
| POST | `/watchers/exemptions` | Create a deviation exemption (`201`) | yes | non-money |
| PUT | `/watchers/exemptions/{exemption_id}` | Full replacement of an exemption (`200`) | yes | non-money |
| DELETE | `/watchers/exemptions/{exemption_id}` | Delete an exemption (`200`) | yes | non-money |
| GET | `/watchers/valuation-reviews` | List overvalued required decisions (persisted + live unruled) + counts | no | non-money |
| POST | `/watchers/valuation-reviews/scan` | Materialize open rows and resolve `clear`/`sold` open rows (`200`) | yes | non-money |
| POST | `/watchers/valuation-reviews/ruling` | Record ruling (`hold_overvalued\|pause_buying\|start_trim_review`) (`200`) | yes | non-money |

**Extended Existing Endpoints (strictly additive):**
- `GET /decisions/alerts`: keeps `alerts`, `failed_checks`, `counts`; adds `by_design_deviations: ByDesignDeviation[]`.
- `GET /advisor/strategy/alignment`: each item in `allocation.classes[]` gains `by_design_exemption: MatchedExemption | null`, and `allocation` gains `exempted_drifting_count: number | null` (`drifting_count` keeps its raw total count for backwards compatibility).

**Write route contract:**
- Every `POST`/`PUT`/`DELETE` uses `write_in_thread(db, work, refused=(WatcherValidationError, WatcherNotFoundError, WatcherConflictError))` from `src/services/db_write.py`.
- All validation runs before any DB write so refused requests (`404`/`409`/`422`) write nothing and never call `mark_dirty()`.
- Multi-statement writes (`transition` with `advance_next=true`, `valuation-reviews/ruling` materialize+rule, `valuation-reviews/scan`) wrap mutations in explicit `BEGIN` / `COMMIT` with `ROLLBACK` on exception.
- Every `PUT` is a **full replacement** of all editable fields (omitted optional nullable fields become `null`; fields with non-null invariants such as `status` on earmarks/theses, `is_active` on exemptions, and `remind_days_before` on obligations MUST be explicitly supplied on `PUT` or carry their validated required value — never silently reset a `released` earmark back to `active`). Request models accept `Any` on user-validated fields so domain validation emits stable A8 error codes.

---

### A2. Obligations (`GET`, `POST`, `PUT`, `POST /transition`, `DELETE`)

```typescript
type ObligationCategory =
  | "hard_deadline"
  | "review_calendar"
  | "standing_order"
  | "compliance_window"
  | "system_task";

type ObligationStatus = "active" | "completed" | "snoozed" | "cancelled";
type ObligationUrgency = "overdue" | "due_soon" | "upcoming" | "snoozed" | "closed";
type RuleBucket = "compliance" | "value" | "ratio" | "liquidity";

interface ObligationWriteRequest {            // POST (status forced "active") & PUT (full replacement of metadata; status unchanged by PUT)
  title: string;                              // 1..120 chars after strip
  category: ObligationCategory;
  due_date: string;                           // YYYY-MM-DD
  remind_days_before?: number;                // int 0..365, default 14
  recurrence_months?: number | null;          // int 1..60
  asset_id?: string | null;                   // max 80 chars
  group_key?: string | null;                  // max 60 chars
  rule_bucket?: RuleBucket | null;            // descriptive tag
  target_quantity?: number | null;            // finite >= 0
  notes?: string | null;                      // max 1000 chars
}

interface ObligationItem {
  id: number;
  title: string;                              // verbatim
  category: ObligationCategory;
  due_date: string;                           // YYYY-MM-DD
  days_until_due: number;                     // (due_date - today).days
  remind_days_before: number;
  status: ObligationStatus;
  urgency: ObligationUrgency;
  snoozed_until: string | null;
  snooze_expired: boolean;                    // status === "snoozed" && snoozed_until <= today
  recurrence_months: number | null;
  recurrence_anchor_day: number | null;       // 1..31, preserved across monthly cycles
  parent_obligation_id: number | null;
  asset_id: string | null;
  asset_name: string | null;
  group_key: string | null;
  rule_bucket: RuleBucket | null;
  target_quantity: number | null;
  notes: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

interface ObligationsListResponse {
  as_of: string;
  summary: { active: number; overdue: number; due_soon: number; snoozed: number; completed: number };
  obligations: ObligationItem[];
}

interface ObligationTransitionRequest {
  action: "complete" | "snooze" | "cancel" | "reopen";
  snoozed_until?: string | null;              // required for "snooze"
  advance_next?: boolean;                     // optional for "complete"; requires recurrence_months != null (else 422)
  notes?: string | null;                      // optional replacement note if provided
}

interface ObligationTransitionResponse {
  obligation: ObligationItem;
  next_obligation: ObligationItem | null;     // non-null when action === "complete" && advance_next === true
}
```

**Obligation state & query rules:**
- `GET /watchers/obligations?status=active` (default) returns all open obligations (`status IN ('active', 'snoozed')`) so snoozed items never vanish from view; `status=closed` returns `completed | cancelled`; `status=all` returns all.
- **Urgency formula** (given `today = app_today()`):
  - `status in ('completed', 'cancelled')` → `urgency = 'closed'`
  - `status == 'snoozed'` and `snoozed_until > today` and NOT (`category in ('hard_deadline', 'compliance_window')` and `snoozed_until > due_date` and `due_date >= today`) → `urgency = 'snoozed'`
  - Otherwise (`status == 'active'`, or `status == 'snoozed'` with `snoozed_until <= today` where `snooze_expired = True`, or a hard/compliance deadline whose snooze exceeds its due date):
    - `due_date < today` → `'overdue'`
    - `0 <= (due_date - today).days <= remind_days_before` → `'due_soon'`
    - else → `'upcoming'`
- **Valid transitions** (all invalid transitions return `409 obligation_invalid_transition`):
  - `complete`: allowed from `active | snoozed`; sets `status = 'completed'`, `completed_at = utc_now()`, clears `snoozed_until`. If `advance_next = True`: requires `recurrence_months is not None` (else `422 obligation_recurrence_required`); computes next `due_date` by advancing `recurrence_months` repeatedly from current `due_date` (clamping day to `min(recurrence_anchor_day or due_date.day, monthrange)`) until `next_due_date > today`, and inserts a fresh `active` row copying `recurrence_anchor_day` with `parent_obligation_id = id` inside the same transaction.
  - `snooze`: allowed from `active | snoozed`; requires `snoozed_until > today` and `snoozed_until <= today + 365d`. Additionally, if `category in ('hard_deadline', 'compliance_window')` AND `due_date >= today`, requires `snoozed_until <= due_date` (`422 obligation_snooze_past_deadline`, so a deadline due today cannot be snoozed into the future).
  - `cancel`: allowed from `active | snoozed`; sets `status = 'cancelled'`, clears `snoozed_until`.
  - `reopen`: allowed from `completed | cancelled | snoozed`; refuses `409 obligation_next_cycle_exists` if a non-cancelled child row already has `parent_obligation_id = id`; sets `status = 'active'`, clears `snoozed_until` and `completed_at`.
- `POST /watchers/obligations` sets `recurrence_anchor_day = due_date.day`. `PUT /watchers/obligations/{id}` edits metadata only (never mutates `status`/`snoozed_until`), updates `recurrence_anchor_day = due_date.day` whenever `due_date` changes, and if the row is currently `snoozed` with `category in ('hard_deadline', 'compliance_window')` and `due_date >= today` and `snoozed_until > due_date`, refuses `422 obligation_snooze_past_deadline` (or requires clearing snooze first). Returns `ObligationItem`.
- `DELETE /watchers/obligations/{id}` returns `{"id": id, "deleted": true}` or `404 obligation_not_found`.

---

### A3. Cash Earmarks (`GET`, `POST`, `PUT`, `DELETE`) — Tier A Money Endpoint

`GET /watchers/earmarks` accepts `Depends(reporting_context(usd=True))`. At the start of
`list_cash_earmarks(db, ctx=ctx)`, it calls `ctx.today_rate(ENVELOPE_PAIR)` and attaches
`with_envelope(payload, ctx)` so Tier A envelope invariants hold even with 0 earmarks.

```typescript
type EarmarkCategory =
  | "deployment_pool"
  | "standing_order"
  | "tax_reserve"
  | "major_expense"
  | "staging_pool"
  | "other";

type EarmarkAllocationMode = "fixed_amount" | "linked_asset_amount" | "linked_asset_shares";
type EarmarkStatus = "active" | "released" | "spent";

interface CashEarmarkWriteRequest {           // POST (default status "active") & PUT (full replacement)
  name: string;                               // 1..100 chars
  purpose: string;                            // 1..300 chars
  category: EarmarkCategory;
  allocation_mode: EarmarkAllocationMode;
  asset_id?: string | null;                   // NULL for fixed_amount; REQUIRED for linked_asset_*
  account_label?: string | null;              // max 80 chars
  amount?: number | null;                     // > 0 for fixed_amount / linked_asset_amount; NULL for linked_asset_shares
  currency?: "CNY" | "USD" | "HKD" | null;    // REQUIRED for fixed_amount / linked_asset_amount; NULL for linked_asset_shares
  shares?: number | null;                     // > 0 for linked_asset_shares; NULL otherwise
  status?: EarmarkStatus;                     // default "active"
  deadline_date?: string | null;              // YYYY-MM-DD
  obligation_id?: number | null;
  notes?: string | null;                      // max 1000 chars
}

interface StoredCashEarmark {                 // Returned by POST & PUT (stored fields only — non-money)
  id: number;
  name: string;
  purpose: string;
  category: EarmarkCategory;
  allocation_mode: EarmarkAllocationMode;
  asset_id: string | null;
  account_label: string | null;
  amount: number | null;
  currency: "CNY" | "USD" | "HKD" | null;
  shares: number | null;
  status: EarmarkStatus;
  deadline_date: string | null;
  obligation_id: number | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

interface CashEarmarkItem extends StoredCashEarmark {
  asset_name: string | null;
  holding_currency: string | null;            // live currency of linked holding (useful for linked_asset_shares)
  in_liquid_set: boolean;                     // true for unlinked fixed_amount OR linked asset in LIQUID_ASSET_SET
  resolved_value: number | null;              // live value in served currency R
  resolved_value_reason: string | null;       // "missing_rate" | "missing_native" | "asset_not_held" | "missing_price" | null
  holding_value: number | null;               // current market value of linked asset in R
  holding_value_reason: string | null;
  overlaps_emergency_fund: boolean;           // true iff 1B EF mode === "linked_assets" && asset_id in EF linked_asset_ids
  exceeds_holding_value: boolean | null;      // CNY-authoritative; null when holding or earmark CNY value is unknown
}

interface CashEarmarksResponse {
  // Standard with_envelope keys:
  reporting_currency: "CNY" | "USD";
  fx_rate: number | null;
  fx_as_of: string | null;
  currency_meta: {
    requested: "CNY" | "USD";
    requested_from: "query" | "profile" | "default";
    fx_pair: "USDCNY";
    fx_source: string | null;
    fx_basis: "stored" | "stale" | "config_fallback" | "none";
    reason: string | null;
  };
  as_of: string;
  reconciliation: {
    emergency_fund_source: "ratio_management_1b";
    emergency_fund_mode: "unset" | "fixed_amount" | "linked_assets";
    emergency_fund_status: "configured" | "partial" | "not_set" | "unknown";
    emergency_fund_amount: number | null;     // full 1B EF amount in R
    emergency_fund_reason: string | null;
    emergency_fund_in_liquid: number | null;  // portion of 1B EF inside LIQUID_ASSET_SET (or full fixed_amount)
    emergency_fund_in_liquid_reason: string | null;
    emergency_fund_linked_asset_ids: string[];
    emergency_fund_non_liquid_asset_ids: string[]; // linked EF assets outside LIQUID_ASSET_SET (not subtracted from liquid cash)
    active_earmarks_count: number;
    active_earmarks_total: number | null;     // sum of all active earmarks in R
    active_earmarks_reason: string | null;
    liquid_earmarks_total: number | null;     // sum of active non-overlapping earmarks inside LIQUID_ASSET_SET + unlinked fixed_amount
    liquid_earmarks_reason: string | null;
    non_liquid_earmarks_total: number | null; // sum of active earmarks linked to assets outside LIQUID_ASSET_SET
    non_liquid_earmarks_reason: string | null;
    liquid_cash_total: number | null;         // sum of LIQUID_ASSET_SET holdings in R
    liquid_cash_reason: string | null;
    unencumbered_cash: number | null;         // liquid_cash_total - emergency_fund_in_liquid - liquid_earmarks_total (signed!)
    unencumbered_cash_reason: string | null;  // null | "gross_ef_unset" | upstream reason
    overlap_warnings: { earmark_id: number; earmark_name: string; asset_id: string }[];
    over_allocated_assets: { asset_id: string; earmarked_total: number | null; holding_value: number | null }[];
  };
  earmarks: CashEarmarkItem[];
  candidate_assets: { asset_id: string; asset_name: string; asset_class: string | null; asset_class_cn: string | null; currency: string | null; is_cash_like: boolean; in_liquid_set: boolean }[];
}
```

**Exact reconciliation & FX math rules (Rule 2 strict):**
1. **`LIQUID_ASSET_SET`**: Active rebalanceable holdings (`load_rebalanceable_scope(db)` + `fetch_active_holdings(db, ctx)`, using 1B's exact filter `ratio_management.py:126`: `value_cny is None or value_cny != 0` so an unknown-value holding makes the liquid total `None` with `"missing_value"` rather than silently dropping out, and negative balances are preserved) where `is_cash_like(asset_id, asset_class)` OR `classify_asset_bucket(asset_id) == "liquidity"`. (Includes Cash Checking, Cash Deposit, Money Market, Bank Wealth, and liquidity-bucket short-term T-bill ETFs; excludes non-rebalanceable assets and equity/long-bond funds.)
2. **All FX conversions use `ctx.to_r(amount, currency)` (for served currency `R`) and `cross_rate(db, currency, "CNY", None, ctx=ctx)` (for CNY-authoritative comparisons)** — NEVER `ctx.today_rate()` fallback. Missing stored rate → `None` with `"missing_rate"`.
3. **Sold linked assets (`linked_asset_amount` AND `linked_asset_shares`)**: Fetch per-asset latest active `SUM(quantity)` alongside `fetch_active_holdings` (from the same per-asset MAX `snapshot_date` CTE in `watchers/_common.py`, since `ActiveHolding` does not carry `quantity`). In **both** linked modes, if `asset_id` is not currently held with `quantity > 1e-6`, return `resolved_value = None`, `resolved_value_reason = "asset_not_held"`, `holding_value = None`, `holding_value_reason = "asset_not_held"`, AND propagate `None` + `"asset_not_held"` into `active_earmarks_total`, `liquid_earmarks_total`, and `unencumbered_cash` so a sold linked earmark never silently disappears and overstates free cash!
4. **`linked_asset_shares` native-first math**: For a held asset (`quantity > 1e-6`), if `holding.value_cny is None or holding.value_cny <= 0` → `None` + `"missing_price"`. Otherwise compute `part = value_in_r(ctx, holding.value_cny, holding.sums)` and scale by `shares / total_quantity` (both `shown` and `cny` scale identically — triggers `"missing_native"` only when `holding.currency == R` and native is absent).
5. **`emergency_fund_in_liquid`**:
   - If 1B `mode == "unset"`: **`None`** with `emergency_fund_in_liquid_reason = "not_set"` (Rule 2 / 1B honest absence — NEVER display `0.0` for an unset emergency fund!).
   - If 1B `mode == "fixed_amount"`: equals `emergency_fund_amount` (or `None` + upstream reason if unknown).
   - If 1B `mode == "linked_assets"`: if `emergency_fund_status == "unknown"`, `None` + upstream reason; else sum in `R` ONLY of `linked_asset_ids` present in `LIQUID_ASSET_SET` (any linked EF asset outside `LIQUID_ASSET_SET` is listed in `emergency_fund_non_liquid_asset_ids` and never subtracted from liquid cash).
6. **`unencumbered_cash`**:
   - When 1B `mode == "unset"` (exempted from null propagation for EF only): `liquid_cash_total - liquid_earmarks_total` with `unencumbered_cash_reason = "gross_ef_unset"` (if `liquid_cash_total` or `liquid_earmarks_total` is `None`, then `None` with that upstream reason).
   - Otherwise: `liquid_cash_total - emergency_fund_in_liquid - liquid_earmarks_total` (signed; negative means cash is over-committed). If ANY of the three operands is `None`, `unencumbered_cash = None` with the first non-null upstream reason.
7. **`overlaps_emergency_fund`**: `True` iff 1B `mode == "linked_assets"` and `earmark.asset_id in emergency_fund_linked_asset_ids`. Overlapping rows are excluded from `liquid_earmarks_total` (no double-deduction) and listed in `overlap_warnings`.
8. **`exceeds_holding_value`**: Evaluated in CNY across all active earmarks sharing an `asset_id`. If holding CNY value or any active earmark's CNY value on that asset is unknown → `None` (`null`); else `sum_earmarks_cny > holding_cny + 0.01`. `over_allocated_assets` reports `earmarked_total` & `holding_value` in `R`.
9. **Error propagation**: `GET /watchers/earmarks` MUST NOT swallow DB failures from 1B or holdings queries (Rule 12: returns 5xx via `api_error_response`). `DELETE /watchers/earmarks/{id}` returns `{"id": id, "deleted": true}` or `404 earmark_not_found`.

---

### A4. Asset Theses (`GET`, `PUT /{asset_id:path}`, `POST /{asset_id:path}/review`, `DELETE /{asset_id:path}`)

```typescript
interface AssetThesisWriteRequest {           // PUT (full replacement / upsert)
  thesis_summary: string;                     // 1..1000 chars
  invalidation_criteria: string;              // 1..1000 chars
  exit_plan?: string | null;                  // max 1000 chars
  rule_bucket?: RuleBucket | null;            // descriptive display tag ONLY; does not alter exclusion authority
  next_review_date?: string | null;           // YYYY-MM-DD (if omitted while review_cadence_days is set, derived as today + review_cadence_days)
  review_cadence_days?: number | null;        // int 7..730
  anchor_ticker?: string | null;              // max 32 chars (normalized via normalize_ticker)
  source_memo_id?: number | null;
  status?: "active" | "archived";             // default "active"
}

interface AssetThesisReviewRequest {          // POST /review
  next_review_date?: string | null;           // if omitted, uses today + review_cadence_days (or null if no cadence)
}

interface LinkedAnchorSummary {
  ticker: string;
  metric: string;
  current_value: number | null;
  invalidation_threshold: number | null;
  recovery_threshold: number | null;
  status: "below_recovery" | "neutral" | "near_invalidation" | "invalidated" | null;
  status_reason: string | null;
  invalidation_distance_pct: number | null;   // extracted from anchor.invalidation?.distance_pct
  price_is_stale: boolean;
  denominator_is_stale: boolean;
}

interface AssetThesisItem {
  asset_id: string;
  asset_name: string | null;
  asset_class: string | null;
  asset_class_cn: string | null;
  is_held: boolean;
  thesis_summary: string;
  invalidation_criteria: string;
  exit_plan: string | null;
  rule_bucket: RuleBucket | null;             // stored descriptive tag
  effective_bucket: RuleBucket;               // canonical classify_asset_bucket(asset_id) from config/verification.yaml
  next_review_date: string | null;
  review_cadence_days: number | null;
  review_due: boolean;                        // is_held && status === "active" && next_review_date <= today
  anchor_ticker: string | null;
  linked_anchor: LinkedAnchorSummary | null;  // read-only join from 1A anchors.get_anchors() (guarded by table_exists)
  source_memo_id: number | null;
  recent_decision_count: number;              // trade_logs for asset_id in last 365 days matching decision_scope_for(db, 't')
  status: "active" | "archived";
  last_reviewed_at: string | null;
  created_at: string;
  updated_at: string;
}

interface AssetThesesResponse {
  as_of: string;
  summary: {
    total_active: number;
    held_with_thesis: number;
    held_rebalanceable_non_cash_total: number; // active rebalanceable holdings excluding is_cash_like (excludes property/insurance!)
    review_due_count: number;
    anchor_invalidated_count: number;
  };
  theses: AssetThesisItem[];
  candidate_assets: { asset_id: string; asset_name: string; asset_class: string | null; asset_class_cn: string | null; has_thesis: boolean; effective_bucket: RuleBucket }[];
}
```

`PUT` and `POST /review` return `AssetThesisItem`. `DELETE` returns `{"asset_id": asset_id, "deleted": true}` or `404 thesis_not_found`.

---

### A5. By-Design Deviation Exemptions (`GET`, `POST`, `PUT`, `DELETE`)

```typescript
type ExemptionDirection = "overweight" | "underweight" | "any";
type ExemptionReasonCode =
  | "dry_powder_deployment"
  | "emergency_fund_scope"
  | "compliance_exit_gap"
  | "earmarked_staging_pool"
  | "strategic_transition"
  | "other";

interface DeviationExemptionWriteRequest {    // POST & PUT (full replacement)
  asset_class: string;                        // MUST match a top-level rebalanceable taxonomy class (level 0 / parent_id IS NULL AND is_rebalanceable = TRUE)
  direction: ExemptionDirection;
  max_exempt_drift_pp?: number | null;        // 0 < x <= 100
  reason_code: ExemptionReasonCode;
  reason_note: string;                        // 1..300 chars
  expires_on?: string | null;                 // YYYY-MM-DD (at least one of max_exempt_drift_pp OR expires_on REQUIRED!)
  earmark_id?: number | null;
  obligation_id?: number | null;
  is_active?: boolean;                        // default true
}

interface DeviationExemptionItem {
  id: number;
  asset_class: string;                        // canonical top-level class name
  asset_class_cn: string | null;
  direction: ExemptionDirection;
  max_exempt_drift_pp: number | null;
  reason_code: ExemptionReasonCode;
  reason_note: string;
  expires_on: string | null;
  is_expired: boolean;                        // expires_on !== null && expires_on < today
  earmark_id: number | null;
  earmark_lapsed: boolean;                    // true if earmark_id is set and that earmark is missing or status != "active"
  obligation_id: number | null;
  is_active: boolean;
  effective_state: "active" | "expired" | "lapsed_earmark" | "disabled";
  created_at: string;
  updated_at: string;
}

interface DeviationExemptionsResponse {
  as_of: string;
  exemptions: DeviationExemptionItem[];
  candidate_classes: { name: string; name_cn: string | null }[]; // top-level rebalanceable classes ONLY
}
```

**Matching rule (`match_deviation_exemption(exemptions, asset_class, signed_drift_pct, today)`):**
An exemption matches a drifting class if and only if:
1. `ex.effective_state == "active"` (`is_active == True`, not expired `expires_on is None or expires_on >= today`, and not `earmark_lapsed`)
2. `ex.asset_class.lower() == asset_class.lower()`
3. Direction matches **signed** `signed_drift_pct`: `"any"`, or (`"overweight"` and `signed_drift_pct > 0`), or (`"underweight"` and `signed_drift_pct < 0`)
4. Cap check: `ex.max_exempt_drift_pp is None or abs(signed_drift_pct) <= float(ex.max_exempt_drift_pp)`

Smallest matching `id` wins deterministically. `POST` (`201`) and `PUT` (`200`) return `DeviationExemptionItem`. `DELETE` returns `{"id": id, "deleted": true}` or `404 exemption_not_found`.

---

### A6. Symmetric High-Valuation Required Decisions (`GET`, `POST /scan`, `POST /ruling`)

```typescript
type ValuationTriggerSource = "valuation_high" | "anchor_invalidated";
type ValuationReviewStatus = "pending_scan" | "open" | "ruled" | "resolved_sold" | "resolved_cooled";
type ValuationLiveState = "triggered" | "clear" | "unknown" | "not_held";
type ValuationRuling = "hold_overvalued" | "pause_buying" | "start_trim_review";

interface ValuationReviewItem {
  id: number | null;                          // null for live unruled candidate ("pending_scan")
  asset_id: string;
  asset_name: string | null;
  asset_class: string | null;
  asset_class_cn: string | null;
  is_held: boolean;
  live_state: ValuationLiveState;
  trigger_source: ValuationTriggerSource;
  trigger_metric: string | null;              // e.g. "pe_ttm", "pe_forward", "pb_ratio"
  trigger_value: number | null;
  trigger_percentile: number | null;
  ruled_metric: string | null;                // frozen at ruling time
  ruled_value: number | null;                 // frozen at ruling time
  ruled_percentile: number | null;            // frozen at ruling time (baseline for +recheck_percentile_step!)
  current_metric: string | null;              // live latest metric paired with current_value / current_percentile
  current_value: number | null;               // live latest reading
  current_percentile: number | null;          // live latest percentile
  status: ValuationReviewStatus;
  is_latest: boolean;                         // true for pending_scan, open, or the newest row per asset_id; false for superseded ruled history
  ruling: ValuationRuling | null;
  rationale: string | null;
  next_review_date: string | null;
  recheck_percentile_step: number;            // default 5.0 pp
  recheck_due: boolean;
  recheck_reason: "date_arrived" | "percentile_escalated" | "anchor_escalated" | null;
  needs_decision: boolean;                    // pending_scan || (open && (live_state === "triggered" || live_state === "unknown")) || recheck_due
  thesis_summary: string | null;
  invalidation_criteria: string | null;
  opened_at: string | null;
  last_reviewed_at: string | null;
  resolved_at: string | null;
}

interface ValuationReviewsResponse {
  as_of: string;
  counts: {
    needs_decision: number;                   // unruled_high + due_for_recheck
    unruled_high: number;                     // live pending_scan + open (where live_state === "triggered" || live_state === "unknown")
    due_for_recheck: number;                  // held latest ruled rows with recheck_due === true
    ruled_active: number;                     // held latest ruled rows with recheck_due === false
    resolved: number;                         // resolved_sold + resolved_cooled (+ unheld ruled history)
    not_assessed: number;                     // eligible held assets whose live_state === "unknown"
  };
  reviews: ValuationReviewItem[];
}

interface ValuationScanResponse {
  as_of: string;
  scanned: number;
  opened: number;
  refreshed: number;
  resolved_cooled: number;
  resolved_sold: number;
  not_assessed: number;
}

interface ValuationRulingRequest {
  review_id?: number | null;                  // required unless asset_id supplied
  asset_id?: string | null;                   // 1-click ruling on live candidate or recheck_due asset
  ruling: ValuationRuling;
  rationale: string;                          // 5..1000 chars
  next_review_date?: string | null;           // default today + 60d; must be > today
  recheck_percentile_step?: number | null;    // default 5.0 (1.0..30.0)
}
```

**Universe, Mapping, Freshness & Lifecycle Rules (Strictly Symmetric with `value_trap.py`):**
1. **Eligible universe**: Active holdings (per-asset MAX `snapshot_date`, `is_shadow = FALSE`, `SUM(quantity) > 1e-6` defines `held` so a temporary missing-price snapshot never resolves an open review as `resolved_sold`; a separate `valued = SUM(COALESCE(market_value, 0)) > 0` flag gates `scanned` and `not_assessed` so unvalued holdings such as insurance policies without cash value are never counted in `not_assessed`), excluding:
   - Gate 1: `is_cash_like(asset_id, asset_class)`
   - Gate 2: `classify_asset_bucket(asset_id) in ('compliance', 'ratio')` (canonical `config/verification.yaml` only!)
   - Gate 3: Bond ETFs (`asset_class == 'US_BOND_ETF'` OR normalized ticker in `BOND_ETF_TICKERS` from `collector.py` — their `HIGH` signal measures `sec_yield`, not expensive valuation!)
2. **Clean JSON snapshot extraction (`src/services/valuation/latest_snapshots.py`)**:
   - Extracts the SQL + `apply_d1_snapshot_overlay` + `apply_canonical_signal_dedup` + `apply_bucket_signal_suppression` pipeline from `src/api/routes/valuation.py`.
   - Scrubs all `float('nan')` / `pd.NA` / numpy scalars to clean Python `None` / `float` / `int` / `str`.
   - In `apply_canonical_signal_dedup`, preserves the canonical source row's `snapshot_date` and `is_stale` on a deduped holding row (e.g., `canonical_snapshot_date`, `canonical_is_stale`) so stale index data is never disguised as fresh on `VOO`!
3. **Trigger A (`valuation_high`) resolution**:
   - Match holding directly against `row_kind in ('holding', 'watchlist')` by `asset_id` OR normalized ticker (stripping `US_STK_`, `US_ETF_`, `RSU_`, `CN_FUND_`, `HK_FUND_` + `normalize_ticker`) to resolve watchlist overwrite collisions.
   - If the direct row is missing or has `valuation_signal == 'N/A'` (e.g. CN/HK index funds), map the fund's numeric code via `FUND_TO_INDEX_MAP` & `HK_ETF_PROXY_MAP` (from `collector.py`) OR `tracked_index` rows' `linked_ticker` to the matching `tracked_index` row (carrying D1-overlaid signals!).
   - Freshness (`VALUATION_MAX_AGE_DAYS = 14`): row is **fresh** iff `not effective_is_stale` AND `effective_snapshot_date is not None` AND `(today - effective_snapshot_date).days <= 14` AND `valuation_signal in ('LOW', 'FAIR', 'HIGH')`.
   - Fresh & `valuation_signal == 'HIGH'` → `triggered`; fresh & `valuation_signal in ('LOW', 'FAIR')` → `clear`; else → `unknown`.
4. **Trigger B (`anchor_invalidated`) resolution**:
   - Guarded by `table_exists(db, "valuation_anchors")`; loads `anchors.get_anchors(db, today=today)`.
   - Matches eligible holding via `asset_theses.anchor_ticker` (normalized) OR normalized ticker from `asset_id` / `asset_source_mappings.source_id` / `valuation_snapshots.ticker`.
   - Anchor is **fresh** iff `not price_is_stale` AND `denominator is not None and not denominator.is_stale` AND `status is not None`.
   - Fresh & `status == 'invalidated'` → `triggered`; fresh & `status in ('below_recovery', 'neutral', 'near_invalidation')` → `clear`; if anchor exists for asset but is stale/null → `unknown`; if no anchor exists for asset → `not_applicable`.
5. **Deterministic precedence & three-state combination**:
   - Fixed precedence: **`anchor_invalidated` > `valuation_high`**.
   - If either A or B is `triggered` → `live_state = "triggered"`.
   - Else if either A is `unknown` (when B is `not_applicable`) OR B is `unknown` → `live_state = "unknown"` (counted in `counts.not_assessed`).
   - Else if at least one of A or B is `clear` and neither is `unknown` → `live_state = "clear"`.
   - Else → `live_state = "unknown"`.
6. **Re-arming, Scan & Ruling lifecycle**:
   - **Re-arm** (for held asset whose latest row by `latest_review_ids` is `ruled` and `live_state == "triggered"`):
     1. Trigger escalation: ruled row's `trigger_source == "valuation_high"` AND live trigger is `"anchor_invalidated"` → `recheck_due = True`, `recheck_reason = "anchor_escalated"`.
     2. Date arrived: `today >= effective_next_review_date(next_review_date, last_reviewed_at, 60)` → `recheck_due = True`, `recheck_reason = "date_arrived"`.
     3. Percentile escalation: `ruled_percentile is not None` AND `current_percentile is not None` AND `ruled_metric == current_metric` AND `current_percentile >= ruled_percentile + recheck_percentile_step` → `recheck_due = True`, `recheck_reason = "percentile_escalated"`.
   - **Open review cooled or sold before Scan**: If an `open` row's `live_state` is `"clear"` or `"not_held"` (sold or now in an excluded bucket), `needs_decision = False` (does not nag alerts; resolves on next `scan`). If `live_state` is `"triggered"` or `"unknown"`, it stays `needs_decision = True` and is NEVER auto-closed on `"unknown"`.
   - **`POST /scan`** (inside `BEGIN ... COMMIT`):
     - Empty-holdings guard (matching `loss_review_rules.py:143`): if `not held_ids`, close nothing!
     - Close unheld `open` rows and unheld `ruled` rows as `status = 'resolved_sold', resolved_at = utc_now()` (preserving existing `ruling`/`rationale` on historical ruled rows so audit history survives while a later re-buy never inherits an obsolete ruling).
     - If an `open` row belongs to a held asset that was later moved into an excluded bucket (`cash_like`, `compliance`, `ratio`, or `US_BOND_ETF`), resolve it as `resolved_cooled` (no longer eligible for valuation triggers).
     - For each eligible held asset:
       - `live_state == "unknown"` → leave existing `open` row untouched!
       - `live_state == "clear"` → resolve existing `open` row as `resolved_cooled`.
       - `live_state == "triggered"` → if existing `open` row, refresh `trigger_source`, `trigger_metric`, `trigger_value`, `trigger_percentile`, and `refreshed_at` together; else if latest is `ruled` and NOT `recheck_due`, do nothing; else insert new `open` row (guarded by `idx_valuation_reviews_one_open`).
   - **`POST /ruling`** (inside `BEGIN ... COMMIT` in `write_in_thread`):
     - Returns `ValuationReviewItem`.
     - If `review_id` given: load row (`404` if absent); if `status in ('resolved_sold', 'resolved_cooled')` → `409 valuation_review_already_resolved`; if `status == 'open'` → update in place to `status = 'ruled'`, refreshing `trigger_source`/`trigger_metric`/`trigger_value`/`trigger_percentile` from the live reading (when `live_state == "triggered"`) AND freezing `ruled_metric`/`ruled_value`/`ruled_percentile` from the same live reading (falling back to stored trigger values if live is unknown) so an anchor breach occurring between open and ruling never re-arms immediately; if `status == 'ruled'` → must be latest & `recheck_due` (else `409 valuation_review_not_due`), then insert a **new** `ruled` row (append-only history!).
     - If `asset_id` given (without `review_id`): if an `open` row exists for `asset_id`, rule that `open` row (idempotent under concurrent scan+ruling!); else verify asset is currently held & `live_state == "triggered"` (else `409 valuation_review_not_triggered`), verify latest row is not a non-due `ruled` row (else `409 valuation_review_not_due`), and insert a **new** `ruled` row!

---

### A7. `alert_generator.py`, `advisor_strategy.py` & `GET /decisions/alerts` Upgrade

`generate_alerts(db, failed=None, *, by_design=None, today=None)` preserves full backwards compatibility (existing `(db)` and `(db, failed)` callers unchanged) and uses `today = today or app_today()`:

1. **Check #1 (`drift`) — Unified on `build_compass_allocation(db)`**:
   - Calls `build_compass_allocation(db)` (top-level rows where `row.get("is_top_level")` and `row.get("has_target")`), using `abs(signed_drift) > 5` (`high` if `> 10`, else `medium`).
   - Loads `deviation_exemptions` inside its own nested `try/except` (guarded by `table_exists`): if loading exemptions fails, append `"exemption"` to `failed` and **still emit drift alarms** (fail-open safety!).
   - Passes **signed** `signed_drift = float(row["drift_pct"])` to `match_deviation_exemption`.
   - If matched → **suppresses drift alarm** and appends to `by_design`:
     ```json
     {
       "asset_class": "Cash",
       "asset_class_cn": "现金",
       "drift_pct": 8.2,
       "actual_pct": 10.2,
       "target_pct": 2.0,
       "exemption_id": 1,
       "reason_code": "earmarked_staging_pool",
       "reason_note": "Temporary cash pool for staged deployment",
       "expires_on": "2027-03-31"
     }
     ```
2. **Isolated Watcher Checks (#7a, #7b, #7c)** (each in its own `try/except`, guarded by `table_exists`, appending `"obligation"` / `"thesis_review"` / `"exemption"` to `failed` on error):
   - **#7a (`obligation`)**: overdue (`priority = "high"`, `kind = "obligation_overdue"`), due_soon (`priority = "high"` if any `hard_deadline`/`compliance_window` `<= 3d` else `"medium"`, `kind = "obligation_due_soon"`), link `/advisor/strategy?tab=watch-desk&section=obligations`.
   - **#7b (`thesis_review`)**: active held theses with `review_due == True` (`priority = "medium"`, `kind = "thesis_review_due"`), link `/advisor/strategy?tab=watch-desk&section=theses`.
   - **#7c (`exemption`)**: `is_active == True` exemptions in state `expired` or `lapsed_earmark` (`priority = "medium"`, `kind = "exemption_expired"`), link `/advisor/strategy?tab=watch-desk&section=exemptions`.
3. **Check #8 (`valuation_review`)** (isolated `try/except`, guarded by `table_exists`, read-only `valuation_review_counts(db, today=today)`):
   - `unruled_high > 0` → `priority = "high"`, `data = {"kind": "unruled_high", "count": n, "link": "/advisor/reviews?tab=valuation-reviews"}`.
   - `due_for_recheck > 0` → `priority = "medium"`, `data = {"kind": "recheck", "count": n, "link": "/advisor/reviews?tab=valuation-reviews"}`.
4. **`advisor_strategy.allocation_vs_profile(db, *, today=None)`**:
   - Accepts optional `today` (wired from `strategy_alignment(db, *, today=today)`).
   - Annotates each top-level class row with `by_design_exemption` (`None` or `{id, reason_code, reason_note, expires_on, max_exempt_drift_pp}`) and adds `exempted_drifting_count` (preserving `drifting_count` as raw total).
5. **`GET /decisions/alerts`** returns `{"alerts", "by_design_deviations", "failed_checks", "counts"}`.

---

### A8. Error Codes

| Status | Body | When |
|---|---|---|
| 404 | `{"detail": "<code>"}` | `obligation_not_found`, `earmark_not_found`, `thesis_not_found`, `exemption_not_found`, `valuation_review_not_found` |
| 409 | `{"detail": "<code>"}` | `obligation_invalid_transition`, `obligation_next_cycle_exists`, `valuation_review_already_resolved`, `valuation_review_not_triggered`, `valuation_review_not_due` |
| 422 | `{"detail": "<code>"}` | `obligation_title_invalid`, `obligation_category_invalid`, `obligation_due_date_invalid`, `obligation_remind_days_invalid`, `obligation_snooze_date_invalid`, `obligation_snooze_past_deadline`, `obligation_recurrence_invalid`, `obligation_recurrence_required`, `obligation_quantity_invalid`, `rule_bucket_invalid`, `earmark_name_invalid`, `earmark_purpose_invalid`, `earmark_category_invalid`, `earmark_mode_invalid`, `earmark_amount_invalid`, `earmark_currency_invalid`, `earmark_shares_invalid`, `earmark_asset_required`, `earmark_asset_forbidden`, `earmark_status_invalid`, `thesis_asset_id_invalid`, `thesis_summary_invalid`, `thesis_invalidation_invalid`, `thesis_cadence_invalid`, `thesis_status_invalid`, `exemption_class_invalid`, `exemption_direction_invalid`, `exemption_reason_invalid`, `exemption_cap_invalid`, `exemption_date_invalid`, `exemption_guard_required`, `valuation_ruling_invalid`, `valuation_rationale_invalid`, `valuation_review_target_required`, `valuation_review_date_invalid`, `valuation_recheck_step_invalid`, `notes_too_long` |
| 500 / 503 | `{"error": {"code": "ERR_WATCHERS", "message"}}` | Any unhandled DB/service exception via `api_error_response(..., context="watchers")`, never `str(e)`, never HTTP 200 with empty data (Rule 12) |

---

## Section B: Data Binding Map

| # | UI Element | Location | API Field | Format |
|---|---|---|---|---|
| 1 | Obligation urgency badge & due countdown | Strategy → Watch Desk (Obligations) | `obligations[].urgency`, `days_until_due`, `due_date`, `snooze_expired` | pill + `formatDate` + signed days |
| 2 | Obligation summary pills | Strategy → Watch Desk header | `summary.overdue`, `summary.due_soon`, `summary.active`, `summary.snoozed` | count pills |
| 3 | Earmark reconciliation strip | Strategy → Watch Desk (Cash Earmarks) | `reconciliation.liquid_cash_total`, `emergency_fund_in_liquid`, `liquid_earmarks_total`, `unencumbered_cash`, `*_reason` | `useMoney(served)` or `—` with reason |
| 4 | Overlap, non-liquid & over-allocation notices | Strategy → Watch Desk (Cash Earmarks) | `overlap_warnings[]`, `over_allocated_assets[]`, `emergency_fund_non_liquid_asset_ids[]`, `non_liquid_earmarks_total` | warning/info `Notice` |
| 5 | Earmark row value | Strategy → Watch Desk (Cash Earmarks) | `earmarks[].resolved_value`, `amount`, `currency`, `shares`, `allocation_mode`, `exceeds_holding_value` | `useMoney` + `useNativeMoney` / shares |
| 6 | Thesis coverage KPI & review-due badge | Strategy → Watch Desk (Asset Theses) | `summary.held_with_thesis`, `held_rebalanceable_non_cash_total`, `theses[].review_due`, `next_review_date` | `X / Y` + warning pill |
| 7 | Linked 1A anchor pill on thesis card | Strategy → Watch Desk (Asset Theses) | `theses[].linked_anchor.{metric,current_value,status,status_reason,invalidation_distance_pct,price_is_stale,denominator_is_stale}` | `num2` + status/stale pill |
| 8 | By-design exemption state pill | Strategy → Watch Desk (Exemptions) | `exemptions[].effective_state`, `asset_class`/`asset_class_cn`, `direction`, `max_exempt_drift_pp`, `expires_on`, `earmark_lapsed` | `localizedClassName` + state pill |
| 9 | By-design badge on Alignment class row | Strategy → Alignment (`StrategyAlignmentCards`) | `allocation.classes[].by_design_exemption` | info pill + verbatim `reason_note` |
| 10 | Overvalued review queue row & not-assessed count | Reviews → Valuation Reviews | `counts.not_assessed`, `reviews[].{asset_id,trigger_source,trigger_metric,current_value,current_percentile,live_state,status,ruling,recheck_reason,thesis_summary}` | `pct2` / `num2` + status pill + muted not-assessed pill |
| 11 | Dashboard Action Center watcher alerts | Dashboard `ActionCenter` (`DashboardCards.tsx`) | `alerts[]` (`obligation`, `thesis_review`, `exemption`, `valuation_review`) + `by_design_deviations[]` | localized title/message + deep link + muted by-design chip |

---

## Section C: Demo Data Markers

All examples and automated tests use synthetic identifiers and round multiples of 1,000 only (`DEMO_EQ_A`, `DEMO_CASH_B`, `ACME`, `¥50,000`, `¥100,000`, `¥200,000`, `$10,000`). User-typed text (`title`, `name`, `purpose`, `thesis_summary`, `invalidation_criteria`, `exit_plan`, `reason_note`, `rationale`, `notes`) renders verbatim without translation and is never logged at WARNING/ERROR.

---

## Section D: Component Reference

### D.1 Placement (`Rule 25` — Zero New Top-Level Menu Items)

1. **`AI Advisors → Strategy` (`/advisor/strategy`)**: tabs become `Memos` | `Alignment` | `Watch Desk` (`?tab=watch-desk`, optional `&section=obligations|earmarks|theses|exemptions`).
2. **`AI Advisors → Reviews` (`/advisor/reviews`)**: tabs become `Review` | `Loss Reviews` | `Valuation Reviews` (`?tab=valuation-reviews`).
3. **`Dashboard` Action Center (`DashboardCards.tsx`)**:
   - `alertHref`, `alertTagTone`, `alertTagColor`, and `DriftAlertText.tsx` handle ALL four new alert categories:
     - `obligation` → `alert.data.link || '/advisor/strategy?tab=watch-desk&section=obligations'`
     - `thesis_review` → `alert.data.link || '/advisor/strategy?tab=watch-desk&section=theses'`
     - `exemption` → `alert.data.link || '/advisor/strategy?tab=watch-desk&section=exemptions'`
     - `valuation_review` → `alert.data.link || '/advisor/reviews?tab=valuation-reviews'`
   - `selectDashboardAlerts` protects `data` alerts AND high-priority `obligation`/`valuation_review` alerts so critical items are not crowded out by low-priority memos.
   - Muted non-alarming chip at footer when `by_design_deviations.length > 0`, linking to `/advisor/strategy?tab=alignment`.

### D.2 Files (All New Files ≤ 400 Lines)

| File | Change | Role |
|---|---|---|
| `ux-command-center/src/services/api/watchers.ts` | new | Typed `authFetch` client for all `/watchers/*` endpoints + error-code mapping |
| `ux-command-center/src/services/api/types.ts` | edit | Widen `DecisionAlert['category']` with `'obligation' \| 'thesis_review' \| 'exemption' \| 'valuation_review'` + `ByDesignDeviation` |
| `ux-command-center/src/services/api/decisions.ts` | edit | Add optional `by_design_deviations` on `getDecisionAlerts()` response type |
| `ux-command-center/src/services/api/advisor.ts` | edit | Add `by_design_exemption` & `exempted_drifting_count` to `AllocationClass` / `AllocationVsProfile` |
| `ux-command-center/components/watchers/watcherTypes.ts` | new | Section A TypeScript interfaces |
| `ux-command-center/components/watchers/WatchDeskTab.tsx` | new | Container tab for Strategy Watch Desk + section switcher + summary strip |
| `ux-command-center/components/watchers/ObligationsSection.tsx` | new | Obligations list + Add/Edit/Complete/Snooze modal |
| `ux-command-center/components/watchers/CashEarmarksSection.tsx` | new | 1B reconciliation strip + overlap/non-liquid warnings + Earmarks CRUD modal |
| `ux-command-center/components/watchers/AssetThesesSection.tsx` | new | Theses list + linked 1A anchor badge + Mark Reviewed + CRUD modal |
| `ux-command-center/components/watchers/DeviationExemptionsSection.tsx` | new | By-design exemptions list + expiry/lapsed warnings + CRUD modal |
| `ux-command-center/components/watchers/ValuationReviewsTab.tsx` | new | Symmetric overvalued required-decisions queue + `not_assessed` indicator + Scan + 1-click Ruling modal |
| `ux-command-center/pages/advisor/AdvisorStrategy.tsx` | edit | Add `watch-desk` tab |
| `ux-command-center/components/advisor/StrategyAlignmentCards.tsx` | edit | Render "By design" pill + quick link/action on exempted drifting classes |
| `ux-command-center/pages/advisor/AdvisorReviews.tsx` | edit | Add `valuation-reviews` tab |
| `ux-command-center/pages/dashboard/DashboardCards.tsx` | edit | Support all 4 watcher categories (`obligation`, `thesis_review`, `exemption`, `valuation_review`) tones/routes + muted `by_design_deviations` chip |
| `ux-command-center/components/DriftAlertText.tsx` | edit | Localized rendering for all 4 watcher alert categories |
| `ux-command-center/pages/Dashboard.tsx` | edit | Pass `byDesignDeviations` from `getDecisionAlerts()` into `ActionCenter` |
| `ux-command-center/scripts/ui-smoke.mjs` | edit | Add `/advisor/strategy?tab=watch-desk` and `/advisor/reviews?tab=valuation-reviews` to `TAB_ROUTES` |

All new components use `components/operations/` primitives + `ActionErrorBanner`, support Day/Night theme tokens, hoist bracketed Tailwind classes out of JSX, and register in `ux-command-center/i18n-converted-files.json`.

### D.3 Interactive Controls (Rule 19)

Every button has an explicit wired handler or `disabled` state; disabled while submitting; failed saves keep form values and display inline error banner.

---

## Section E: Data Quality & i18n Requirements

### E1. Locale Namespaces (Strict `verify.sh [n]` Compliance)

Use ONLY existing registered namespaces (NO new `dashboard.json`!):
- `ux-command-center/src/i18n/locales/{en,zh-CN}/aiAdvisor.json` (`watchDesk.*`, `valuationReviews.*`, `strategyPage.tabs.watchDesk`, `page.tabs.valuationReviews`, `alignment.byDesign.*`)
- `ux-command-center/src/i18n/locales/{en,zh-CN}/portfolio.json` (`dashboard.tags.obligation`, `dashboard.tags.thesis_review`, `dashboard.tags.exemption`, `dashboard.tags.valuation_review` — exact snake_case matching `w.category`!, plus `dashboard.actionCenter.byDesignCount`)
- `ux-command-center/src/i18n/locales/{en,zh-CN}/common.json` (`watcherAlert.*` for `DriftAlertText.tsx`)
- `ux-command-center/src/i18n/locales/{en,zh-CN}/errors.json` (`watchers.*` for all A8 error codes)

### E2. New Terms (`docs/i18n-glossary.md` — mark `⚠ needs owner ruling`)

| English | 简体中文 | Notes |
|---|---|---|
| Watch Desk | 规则看守 | **⚠ needs owner ruling** · Strategy 3rd tab (`?tab=watch-desk`). |
| Obligation / Deadline | 待办死线 | **⚠ needs owner ruling** · Deadlines, review calendars, standing-order renewals (`obligations`). |
| Hard deadline | 硬死线 | **⚠ needs owner ruling** · Non-negotiable execution deadline (`hard_deadline`). |
| Review calendar | 复核日程 | **⚠ needs owner ruling** · Scheduled periodic review (`review_calendar`). |
| Standing order renewal | 条件单续挂 | **⚠ needs owner ruling** · Recurring standing-order renewal reminder (`standing_order`). |
| Compliance window | 合规处置窗口 | **⚠ needs owner ruling** · Mandatory compliance disposal deadline (`compliance_window`). |
| Cash earmark | 专款预留 | **⚠ needs owner ruling** · Purpose-isolated reserved cash pool (`cash_earmarks`, separate from 1B emergency fund). |
| Unencumbered cash | 可自由支配现金 | **⚠ needs owner ruling** · Liquid cash minus liquid emergency fund minus non-overlapping liquid earmarks. |
| Asset thesis | 持有逻辑 | **⚠ needs owner ruling** · Per-asset holding rationale & exit discipline (`asset_theses`). |
| By-design deviation | 设计内偏离 | **⚠ needs owner ruling** · Planned allocation drift labelled calmly instead of firing a drift alarm. |
| Valuation reviews | 高估裁决 | **⚠ needs owner ruling** · Symmetric upside required-decision tab beside Loss Reviews (`valuation_reviews`). |
| Hold despite high valuation / Pause buying / Start trim review | 高估续持 / 暂停买入 / 启动减仓评估 | **⚠ needs owner ruling** · Three rulings for an overvalued required decision. |

---

## Section F: Data Model Reference (`V235`)

### F1. Backend Modules (Each ≤ 400 Lines, `from __future__ import annotations`, Zero `*_cny` Literals)

| File | Role |
|---|---|
| `src/services/valuation/latest_snapshots.py` | Pure read-only canonical snapshot pipeline (`get_latest_valuation_snapshots(db)`, `NaN` → `None`) shared by `routes/valuation.py` and `watchers/valuation_reviews.py` |
| `src/services/watchers/__init__.py` | Public domain exports for Phase 2B & Phase 3 MCP |
| `src/services/watchers/_common.py` | Exception hierarchy, `table_exists`, `utc_now`, `app_today` re-export, active-holdings helper, validators |
| `src/services/watchers/obligations.py` | Obligations CRUD, urgency, snooze bounds, anchor-day recurrence, transactional complete+advance |
| `src/services/watchers/earmarks.py` | Cash earmarks CRUD, `LIQUID_ASSET_SET`, `ctx.to_r()` / `cross_rate()`, 1B EF reconciliation |
| `src/services/watchers/theses.py` | Asset theses CRUD, rebalanceable non-cash coverage, read-only 1A anchor join, mark-reviewed |
| `src/services/watchers/exemptions.py` | Top-level rebalanceable deviation exemptions CRUD, earmark-lapse check, signed-drift matching |
| `src/services/watchers/valuation_reviews.py` | Overvalued universe + proxy/anchor mapping, 3-state freshness, scan, append-only ruling & re-arm |
| `src/api/routes/watchers.py` | Thin FastAPI router (`prefix="/watchers"`, mounted in `ALL_ROUTERS`) |

### F2. Migration V235 (`src/database/migrations/235_rules_and_watchers.sql`)

```sql
-- V235: Rules, obligations, cash earmarks, asset theses, deviation exemptions, and valuation reviews
-- Retention (AGENTS.md Rule 25): human-entered bounded records only. No per-sync growth.
-- Reversal: drop the five tables, one index, and four sequences, remove V235 from connector.py, schema.sql and schema_version 235.

CREATE SEQUENCE IF NOT EXISTS seq_obligations_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_cash_earmarks_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_deviation_exemptions_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_valuation_reviews_id START 1;

CREATE TABLE IF NOT EXISTS obligations (
    id                    INTEGER PRIMARY KEY DEFAULT nextval('seq_obligations_id'),
    title                 VARCHAR NOT NULL,
    category              VARCHAR NOT NULL CHECK (category IN ('hard_deadline', 'review_calendar', 'standing_order', 'compliance_window', 'system_task')),
    due_date              DATE NOT NULL,
    remind_days_before    INTEGER NOT NULL DEFAULT 14 CHECK (remind_days_before >= 0 AND remind_days_before <= 365),
    status                VARCHAR NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'snoozed', 'cancelled')),
    snoozed_until         DATE,
    recurrence_months     INTEGER CHECK (recurrence_months IS NULL OR (recurrence_months >= 1 AND recurrence_months <= 60)),
    recurrence_anchor_day INTEGER CHECK (recurrence_anchor_day IS NULL OR (recurrence_anchor_day >= 1 AND recurrence_anchor_day <= 31)),
    parent_obligation_id  INTEGER,
    asset_id              VARCHAR,
    group_key             VARCHAR,
    rule_bucket           VARCHAR CHECK (rule_bucket IS NULL OR rule_bucket IN ('compliance', 'value', 'ratio', 'liquidity')),
    target_quantity       DECIMAL(20, 8) CHECK (target_quantity IS NULL OR target_quantity >= 0),
    notes                 VARCHAR,
    completed_at          TIMESTAMP,
    created_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (status != 'snoozed' OR snoozed_until IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS cash_earmarks (
    id                 INTEGER PRIMARY KEY DEFAULT nextval('seq_cash_earmarks_id'),
    name               VARCHAR NOT NULL,
    purpose            VARCHAR NOT NULL,
    category           VARCHAR NOT NULL DEFAULT 'deployment_pool' CHECK (category IN ('deployment_pool', 'standing_order', 'tax_reserve', 'major_expense', 'staging_pool', 'other')),
    allocation_mode    VARCHAR NOT NULL CHECK (allocation_mode IN ('fixed_amount', 'linked_asset_amount', 'linked_asset_shares')),
    asset_id           VARCHAR,
    account_label      VARCHAR,
    amount             DECIMAL(20, 2) CHECK (amount IS NULL OR amount > 0),
    currency           VARCHAR CHECK (currency IS NULL OR currency IN ('CNY', 'USD', 'HKD')),
    shares             DECIMAL(20, 8) CHECK (shares IS NULL OR shares > 0),
    status             VARCHAR NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'released', 'spent')),
    deadline_date      DATE,
    obligation_id      INTEGER,
    notes              VARCHAR,
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (allocation_mode = 'fixed_amount' AND asset_id IS NULL AND amount IS NOT NULL AND currency IS NOT NULL AND shares IS NULL)
        OR (allocation_mode = 'linked_asset_amount' AND asset_id IS NOT NULL AND amount IS NOT NULL AND currency IS NOT NULL AND shares IS NULL)
        OR (allocation_mode = 'linked_asset_shares' AND asset_id IS NOT NULL AND shares IS NOT NULL AND amount IS NULL AND currency IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS asset_theses (
    asset_id              VARCHAR PRIMARY KEY,
    thesis_summary        VARCHAR NOT NULL,
    invalidation_criteria VARCHAR NOT NULL,
    exit_plan             VARCHAR,
    rule_bucket           VARCHAR CHECK (rule_bucket IS NULL OR rule_bucket IN ('compliance', 'value', 'ratio', 'liquidity')),
    next_review_date      DATE,
    review_cadence_days   INTEGER CHECK (review_cadence_days IS NULL OR (review_cadence_days >= 7 AND review_cadence_days <= 730)),
    anchor_ticker         VARCHAR,
    source_memo_id        INTEGER,
    status                VARCHAR NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    last_reviewed_at      TIMESTAMP,
    created_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS deviation_exemptions (
    id                  INTEGER PRIMARY KEY DEFAULT nextval('seq_deviation_exemptions_id'),
    asset_class         VARCHAR NOT NULL,
    direction           VARCHAR NOT NULL DEFAULT 'any' CHECK (direction IN ('overweight', 'underweight', 'any')),
    max_exempt_drift_pp DECIMAL(6, 2) CHECK (max_exempt_drift_pp IS NULL OR (max_exempt_drift_pp > 0 AND max_exempt_drift_pp <= 100)),
    reason_code         VARCHAR NOT NULL CHECK (reason_code IN ('dry_powder_deployment', 'emergency_fund_scope', 'compliance_exit_gap', 'earmarked_staging_pool', 'strategic_transition', 'other')),
    reason_note         VARCHAR NOT NULL,
    expires_on          DATE,
    earmark_id          INTEGER,
    obligation_id       INTEGER,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (max_exempt_drift_pp IS NOT NULL OR expires_on IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS valuation_reviews (
    id                      INTEGER PRIMARY KEY DEFAULT nextval('seq_valuation_reviews_id'),
    asset_id                VARCHAR NOT NULL,
    asset_name              VARCHAR,
    trigger_source          VARCHAR NOT NULL CHECK (trigger_source IN ('valuation_high', 'anchor_invalidated')),
    trigger_metric          VARCHAR,
    trigger_value           DECIMAL(12, 4),
    trigger_percentile      DECIMAL(6, 2),
    ruled_metric            VARCHAR,
    ruled_value             DECIMAL(12, 4),
    ruled_percentile        DECIMAL(6, 2),
    status                  VARCHAR NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'ruled', 'resolved_sold', 'resolved_cooled')),
    ruling                  VARCHAR CHECK (ruling IS NULL OR ruling IN ('hold_overvalued', 'pause_buying', 'start_trim_review')),
    rationale               VARCHAR,
    next_review_date        DATE,
    recheck_percentile_step DECIMAL(5, 2) NOT NULL DEFAULT 5.00 CHECK (recheck_percentile_step >= 1.00 AND recheck_percentile_step <= 30.00),
    opened_at               TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    refreshed_at            TIMESTAMP,
    last_reviewed_at        TIMESTAMP,
    resolved_at             TIMESTAMP,
    CHECK (status != 'ruled' OR (ruling IS NOT NULL AND rationale IS NOT NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_valuation_reviews_one_open
    ON valuation_reviews ((CASE WHEN status = 'open' THEN asset_id END));
```

*(Zero semicolons inside comments; mirrored verbatim in `src/database/schema.sql`; registered in `connector.py` as V235; documented in `docs/architecture/data-pipeline-v6.md`.)*

---

## Section G: Tests & Verification Gates

### G1. Backend Tests
- `tests/database/test_v235_rules_and_watchers.py`: fresh vs upgraded parity, idempotency, all CHECK constraints (incl. `snoozed`, 3-way `cash_earmarks`, `exemption` guard, `ruled`, `idx_valuation_reviews_one_open`), verbatim `schema.sql` mirror, zero `;` in comments.
- Update `tests/database/test_v86_manual_asset_pnl_migration.py`: add all 5 V235 tables to `test_no_sync_or_reader_module_writes_an_owner_table`.
- `tests/services/test_watchers_obligations.py`: CRUD, urgency boundaries, snooze past-deadline refusal (`hard_deadline`/`compliance_window`), snooze-expired re-surfacing, anchor-day recurrence (Jan 31 → Feb 28 → Mar 31, late multi-cycle jump), reopen refusal when next cycle exists, transactional atomicity.
- `tests/services/test_watchers_earmarks.py`: 3-way mode validation, `LIQUID_ASSET_SET`, non-liquid EF & non-liquid earmarks excluded from liquid cash subtraction, `ctx.to_r()` / `cross_rate()` (missing rate → `None` + `missing_rate`, never fallback), `linked_asset_shares` native-first parity, overlap warning & no-double-deduction, `exceeds_holding_value` (`true`/`false`/`null`), `gross_ef_unset` honest labeling.
- `tests/services/test_watchers_theses.py`: upsert, `held_rebalanceable_non_cash_total` (excludes property/insurance/cash), descriptive-only `rule_bucket`, read-only 1A anchor join (`invalidation.distance_pct`, staleness flags), review-due & mark-reviewed cadence, 365-day `recent_decision_count`.
- `tests/services/test_watchers_exemptions_and_alerts.py`: top-level rebalanceable class restriction, guard requirement (cap or expiry), signed drift direction matching, unified `build_compass_allocation` drift parity between `alert_generator` and `advisor_strategy`, expired & `lapsed_earmark` exemptions resume drift alarms + fire `exemption_expired`, fail-open when exemption table errors, isolated checks #7a/#7b/#7c/#8, pre-V235 table-absent fallback. Update `tests/services/test_advisor_strategy.py` & `tests/api/test_advisor_strategy.py`.
- `tests/services/test_watchers_valuation_reviews.py`: `latest_snapshots.py` `NaN`→`None` + parity with `/valuation/snapshot/latest`; CN fund → `tracked_index` D1 overlay mapping; watchlist collision resolution; `US_BOND_ETF` exclusion; `cash_like`/`compliance`/`ratio` exclusion; Trigger B normalized ticker & `asset_theses.anchor_ticker` matching; 3-state freshness (`unknown` never closes open review!); `anchor_invalidated` > `valuation_high` precedence; frozen `ruled_percentile` baseline; re-arm on date, `+step` (same metric only), and anchor escalation; append-only re-ruling; concurrent `scan` + `ruling` idempotency; empty-holdings guard; sold `ruled` cleanup.
- `tests/api/test_watchers_routes.py`: all routes, every 404/409/422/503 code, `mark_dirty()` only on committed writes, stored-only response on earmark POST/PUT, USD envelope on `GET /watchers/earmarks`.
- Money registry updates: add `("/watchers/earmarks", {}, "A", True)` to `tests/api/money_endpoints.py`, bump counts in `tests/api/test_money_registry_complete.py` (`51→52`, `37→38`) and `tests/api/test_tier_a_usd_values.py`, capture ONLY the single new golden file `watchers_earmarks.json` (and restore any other rewritten goldens).
- Rule 12 error contract: extend `tests/api/test_no_200_on_failure.py` & `tests/api/test_rule12_error_contract.py` for `/watchers/*` GET routes.

### G2. Frontend Tests
- `ux-command-center/tests/watchers-watch-desk.test.tsx`: Strategy Watch Desk (all 4 sections, CRUD, transitions, 1B reconciliation & overlap warnings, linked 1A anchor, exemptions), Strategy Alignment "By design" pill, Reviews Valuation Reviews tab (live trigger + Scan + 1-click Ruling modal), Dashboard ActionCenter (`obligation`, `valuation_review`, muted `by_design_deviations`), EN & zh-CN copy.

### G3. Verification Gates (Before Commit to Private `main`)
1. Dual cross-family review on Spec v2 (Gemini Neon XHigh + Claude Opus) and on final implementation diff.
2. `bash scripts/verify.sh` → exit `0`.
3. Full `pytest tests/ -q` → 100% pass (zero skipped additions).
4. `python main.py --check-integrity --json` → 24/24 pass.
5. Frontend `npm test` (Vitest) + `npm run build` (Vite) → 100% pass.
6. `python tools/release/leak_gate.py --strict --paths <all_new_and_changed_files>` → 0 hits.
7. `./dev.sh smoke` (EN + zh-CN across all routes including new Watch Desk & Valuation Reviews tabs) + visual screenshot inspection.
8. Update `docs/architecture/data-pipeline-v6.md` (V235), add new terms to `docs/i18n-glossary.md`, delete `P14` from `BACKLOG.md`, commit to local private `main` (do NOT push `deploy`).
