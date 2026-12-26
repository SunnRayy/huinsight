# API Spec: Monthly-Check Cockpit & Shared Target-Profile Consolidation (Phase 2B · `P15`)

> Feature: Consolidate every mechanical check required on the 1st of the month into one zero-screenshot
> cockpit screen — backed by a pure domain aggregator `get_monthly_check_snapshot()` ready for
> Phase 3 MCP exposure — AND finish the B59 same-class fix by moving every remaining legacy direct
> `risk_profile_allocations` reader onto one shared canonical target-profile helper.
> Status: **Approved v2.1 — Dual Independent Review Completed (Gemini Neon XHigh + Claude Opus)** (roadmap 2B, BACKLOG `P15`).
> Last Updated: 2026-12-24
>
> *Note*: `P7` (unmatched decision verdict + currency edit) and `P2` (headline metric drill-down) —
> originally bundled under 2B in the roadmap — already shipped in `0.7.0`. Phase 2B delivers `P15`
> (Monthly-Check Cockpit) and the legacy `risk_profile_allocations` direct-reader cleanup.
> Phase 2B starts implementation **only after Phase 2A (`P14`) commits cleanly to local `main`**.

**Domain services first (Phase 3 MCP ready).** `get_monthly_check_snapshot(db, *, ctx=None, today=None, settings=None)`
lives in `src/services/monthly_check.py` with zero FastAPI or UI imports (it never imports
`src/services/settings_manager.py`, which imports FastAPI). It composes Phase 1A, 1B, 1C, 2A, and P7
domain services directly without recalculating a single figure. Phase 3's MCP server wraps the exact
same function.

**Zero new schema migration.** Phase 2B is a pure read/aggregation cockpit plus shared-service
refactor — it adds ZERO database tables and ZERO migrations (`V235` remains the latest schema
version after Phase 2A).

**Privacy.** All examples and fixtures use round synthetic figures (`¥100,000`, `¥1,000,000`, `7.00%`,
`50.00%`, `80.00%`) and synthetic identifiers (`DEMO_EQ_A`, `Metal Basket`). Zero `*_cny` wire keys
or string literals anywhere in `src/services/monthly_check.py`, `src/services/allocation_targets.py`,
or `src/api/routes/monthly_check.py`.

---

## Decisions

| # | Decision | Ruling |
|---|---|---|
| R1 | Pure, FastAPI-free domain aggregator | `src/services/monthly_check.py::get_monthly_check_snapshot(db, *, ctx=None, today=None, settings=None)` composes existing Phase 1A/1B/1C/2A/P7 services directly (`intake.commit.get_latest_intake_run`, etc.). Zero FastAPI imports (route passes `settings=settings_manager.load_settings()`; direct domain callers with `settings=None` fall back to `src.config.load_config()` so disabled readers are never treated as enabled). `from __future__ import annotations`; ≤ 400 lines. |
| R2 | Reporting currency & Tier A registry | Because the cockpit embeds `ratio_management` and `earmarks` reconciliation (money amounts in served currency `R`), `GET /monthly-check` uses `Depends(reporting_context(usd=True))`, calls `ctx.today_rate(ENVELOPE_PAIR)` + `with_envelope(payload, ctx)` inside `get_monthly_check_snapshot` (defaulting to `cny_context(db, today=today)` when `ctx is None`), strips the 4 outer envelope keys from nested `ratio_management.status`, and joins `MONEY_ENDPOINTS` (Tier A, `usd_ready=True`; counts bump `+1` after Phase 2A: `52→53`, non-D `38→39`). Anchor prices/target prices inside `valuation.anchors` remain native-currency listing prices (matching `/valuation/anchors`, documented explicitly). |
| R3 | Partial isolation + Rule 12 total failure | Each of the 5 cockpit sections (and the 3 decision sub-queues inside Section 5) runs in an isolated `try/except`, logging `logger.exception` and recording `{section, error_type}` in `failed_sections` (never `str(e)`). When ALL 3 sub-queues inside Section 5 fail, `decisions_queue` is set to `None` and counts as a failed top-level section (`"decisions_queue"`). Any missing-table check catches ONLY DuckDB `CatalogException` (never generic `RuntimeError`). If ALL 5 top-level sections fail (e.g. broken DB), `get_monthly_check_snapshot` raises so the route returns `api_error_response(exc, context="monthly_check")` (HTTP 500 for non-transient errors, 503 for transient lock conflicts — Rule 12). |
| R4 | Single shared active-target loader (B59) | Extract `src/services/allocation_targets.py::load_active_profile_targets(db, *, include_non_rebalanceable=False) -> ActiveProfileTargets` (standalone ≤ 160-line module so `validation` & `financial_analysis` never import 425-line `compass_allocation.py`). Exposes `excluded_target_total` and `included_target_total` (so Compass, `strategy_reviewer`, and filtered `attribution` rescale cleanly via `100.0 / included_target_total` when both `> 0`), preserves `risk_profile_allocations` & `parent_id` query execution without early returns (`test_compass_allocation_exception.py`), handles minimal-schema fixtures gracefully, filters targets to the chosen lowest-id active `profile_id` when multiple active rows exist, and migrates ALL 8 legacy direct readers with each caller's exact scope. |
| R5 | 100% deterministic clock injection | Pass `today` through `coverage_status(db, *, today=None)` → `coverage_review_items`, in-progress check (`flow_coverage.py:125,138`), `month_end_view`, and `flow_rules.py` date checks; pass single `now = datetime.combine(today, time(12, 0))` to BOTH `loss_review_counts` and `loss_review_loop.list_review_rows`; use `cny_context(db, today=today)` when `ctx is None`. Default `today` is `app_today()` from `src/services/light_ledger/clock.py`. |
| R6 | Rule 25 placement (no new top-level menu) | Split `Compass.tsx` into a thin tab shell using two inner components (`CompassRoutedShell` calling `useTabParam(['allocation', 'monthly-check'])` vs `CompassStaticShell` using local `'allocation'` state, selected by `useInRouterContext()` so React Rules of Hooks are never violated and router-less tests never throw) mounting ONLY the active tab (`CompassAllocationTab` vs `MonthlyCheckCockpit`). Default `/compass` never calls `GET /monthly-check`; an allocation error never hides Monthly Check. Add CTA links to `/compass?tab=monthly-check` from Dashboard Action Center and `MonthEndIntakeDesk` (`system.json`). Add `/compass?tab=monthly-check` to `TAB_ROUTES` in `ui-smoke.mjs`. |

---

## Section A: API Contract

### A1. Endpoint

New router `src/api/routes/monthly_check.py`, `APIRouter(prefix="/monthly-check", tags=["Monthly Check"])`,
registered in `ALL_ROUTERS` in `src/api/main.py` (mounted bare in local mode and under `/api`).

| Method | Path | Purpose | Writes | Currency |
|---|---|---|---|---|
| GET | `/monthly-check` | Complete 5-section monthly-check cockpit snapshot (`?currency=CNY\|USD`) | no | **Tier A `MONEY_ENDPOINTS`** |

- Read-only endpoint using ONE `Depends(get_db)` connection shared with `Depends(reporting_context(usd=True))` (`test_one_connection_per_request` compliant).
- Passes `settings=settings_manager.load_settings()` into `get_monthly_check_snapshot(db, ctx=ctx, settings=settings)`.
- Never mutates DB state (never calls `mark_dirty()`).
- On unhandled error or total 5-section failure: returns `api_error_response(exc, context="monthly_check")` (Rule 12 envelope, HTTP 500 or 503 on transient conflict, never `str(e)`).

### A2. `GET /monthly-check` Response Schema

```typescript
type MonthlyCheckOverallStatus = "ready" | "attention_needed" | "blocked_data" | "partial_error";

interface MonthlyCheckFailedSection {
  section:
    | "intake_and_freshness"
    | "ratio_management"
    | "valuation"
    | "watchers"
    | "decisions_queue"
    | "decisions_overvalued"
    | "decisions_loss_reviews"
    | "decisions_awaiting_verdict";
  error_type: string;                         // type(exc).__name__ only (Rule 12: never str(e))
}

interface MonthlyCheckChecklistSummary {
  overall_status: MonthlyCheckOverallStatus;
  partial: boolean;                           // true iff failed_sections.length > 0
  has_blockers: boolean;                      // true iff any blocker condition is active (even when overall_status === "partial_error")
  blocker_reasons: (
    | "no_coverage_data"
    | "month_end_overdue"
    | "coverage_far_behind"
    | "sources_stale"
    | "sources_unknown"
    | "denominator_unavailable"
    | "valuation_gate_incomplete"
  )[];
  data_ready: boolean;                        // true iff intake_and_freshness loaded AND no data blockers AND not month_end_waiting_incomplete
  month_end_waiting_incomplete: boolean;      // true when a waiting month has done < total (even within 15d grace window)
  month_end_overdue: boolean;                 // true when a waiting month has overdue === true && done < total
  stale_sources_count: number | null;
  unknown_sources_count: number | null;
  month_end_state: "reviewed" | "included" | "in_progress" | "waiting" | "queued" | null;
  ratio_actions_count: number | null;         // ratio groups with action_direction in ("buy", "reduce") OR requires_exception_review
  ratio_exception_count: number | null;       // ratio groups with requires_exception_review === true
  unexempted_drifting_count: number | null;   // top-level drifting classes without an active by-design exemption
  valuation_recheck_count: number | null;     // CSI + HSI rows with needs_recheck === true
  valuation_vetoed_count: number | null;      // CSI rows + HSI block with veto_gate === "vetoed"
  valuation_incomplete_count: number | null;  // CSI rows + HSI block with veto_gate === "incomplete"
  anchors_alert_count: number | null;         // anchors with status in ("near_invalidation", "invalidated")
  deadlines_overdue_count: number | null;
  deadlines_due_soon_count: number | null;
  theses_due_count: number | null;
  exemptions_expired_count: number | null;
  decisions_required_count: number | null;    // overvalued.needs_decision + loss_reviews.(open + due_for_recheck) + awaiting_verdict.due_for_verdict
  valuation_not_assessed_count: number | null;// overvalued.counts.not_assessed
}

interface MonthlyCheckResponse {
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
  as_of: string;                              // YYYY-MM-DD (app_today)
  checklist_summary: MonthlyCheckChecklistSummary;
  failed_sections: MonthlyCheckFailedSection[];

  // Section 1: Data Freshness & Month-End Intake (Phase 1C A4/P10/P13)
  intake_and_freshness: {
    coverage: {
      frozen_end: string | null;
      coverage_end: string | null;
      next_month: string | null;
      in_progress: boolean;
      blockers_count: number;
      queued_open_count: number;              // months in month_end.months with state === "queued"
      current_month_item: {
        month: string;
        end: string;
        state: string;
        overdue?: boolean;
        overdue_after?: string;
        done?: number;
        total?: number;
        inputs?: { code: string; done: boolean; latest_date: string | null; needed_through: string | null; action?: string; source?: string; source_system?: string; count?: number; evidence?: string; units_check?: { mismatched?: number; checked?: number } }[];
      } | null;
    };
    sources_summary: {
      total_enabled: number;
      fresh: number;
      aging: number;
      stale: number;
      exempt: number;
      unknown: number;
      stale_sources: { reader_key: string; data_through: string | null; age_days: number | null; threshold_days: number; web_managed: boolean }[];
      unknown_sources: { reader_key: string; threshold_days: number; web_managed: boolean }[];
    };
    latest_intake_run: {
      batch_id: string;
      target_month: string;
      file_count: number;
      pass_count: number;
      warn_count: number;
      fail_count: number;
      committed_at: string | null;
    } | null;
    links: { intake: "/import"; data_sources: "/data-sources#month-end" };
  } | null;

  // Section 2: Ratio Lights, Investable Denominator & Allocation Alignment (Phase 1B + 2A by-design)
  // Delegates to get_ratio_management_status(db, ctx=ctx) (outer 4 envelope keys stripped)
  // AND advisor_strategy.allocation_vs_profile(db, today=today) (zero third drift computation!)
  ratio_management: {
    status: Omit<RatioManagementStatusResponse, "reporting_currency" | "fx_rate" | "fx_as_of" | "currency_meta">;
    allocation_summary: {
      risk_profile_name: string | null;
      drifting_count: number | null;
      exempted_drifting_count: number | null;
      unexempted_drifting_classes: {
        class_name: string;
        class_name_cn: string | null;
        actual_pct: number;
        target_pct: number | null;
        drift_pct: number | null;
        status: string;
      }[];
      by_design_deviations: {
        class_name: string;
        class_name_cn: string | null;
        drift_pct: number | null;
        reason_code: string;
        reason_note: string;
        expires_on: string | null;
      }[];
    };
    links: { compass: "/compass"; settings: "/settings"; alignment: "/advisor/strategy?tab=alignment" };
  } | null;

  // Section 3: Authoritative Valuation Gates, Hang Seng Dual-Source & Anchors (Phase 1A + B71)
  // Delegates to d1_service.get_d1_panel(db, today=today) and anchors.get_anchors(db, today=today)
  // Note: anchor price/target_price are native-currency listing prices (same as /valuation/anchors)
  valuation: {
    d1: D1Panel;
    anchors: ValuationAnchor[];
    links: { valuation: "/valuation" };
  } | null;

  // Section 4: Watch Desk — Active Deadlines, Earmarks Isolation, Theses & Exemptions (Phase 2A)
  // Delegates to watchers.{list_obligations, list_cash_earmarks, list_asset_theses, list_deviation_exemptions}
  watchers: {
    obligations_summary: { active: number; overdue: number; due_soon: number; snoozed: number; completed: number };
    urgent_obligations: ObligationItem[];     // all overdue + due_soon active obligations, plus up to 5 upcoming
    earmarks_reconciliation: CashEarmarksResponse["reconciliation"]; // 1B-reconciled summary in served currency R
    active_earmarks: CashEarmarkItem[];       // active earmarks (resolved_value in R)
    theses_summary: AssetThesesResponse["summary"];
    due_theses: AssetThesisItem[];            // active held theses with review_due === true
    expired_exemptions_count: number;         // active exemptions in state "expired" or "lapsed_earmark"
    links: { watch_desk: "/advisor/strategy?tab=watch-desk" };
  } | null;

  // Section 5: Bidirectional Required Decisions & Pending Verdicts (Phase 2A + Loss Reviews + P7)
  // Each of the 3 sub-queues is individually isolated inside Section 5
  decisions_queue: {
    overvalued: {
      counts: ValuationReviewsResponse["counts"];
      items: ValuationReviewItem[];           // from watchers.list_valuation_reviews(db, today=today), filtered to needs_decision === true
    } | null;
    loss_reviews: {
      counts: { open: number; overdue: number; due_for_recheck: number };
      items: {                                // from loss_review_loop.list_review_rows(db, status="all", now=now), filtered to status==="open" || recheck_due
        id: number;
        asset_id: string;
        asset_name: string | null;
        status: string;
        unrealized_return_pct: number | null;
        trigger_threshold_pct: number | null;
        ruling: string | null;
        next_review_date: string | null;
        days_open: number | null;
        recheck_due: boolean;
      }[];
    } | null;
    awaiting_verdict: {
      counts: { awaiting_verdict: number; due_for_verdict: number; due_not_verifiable: number };
      truncated: boolean;
      items: {                                // from advisor_pages.list_decisions(db, today=today, status="awaiting", limit=200),
                                              // sorted verdict.status==="due" first (oldest date ASC), then "awaiting" (oldest date ASC), capped at 20
        id: number;
        log_date: string;                     // mapped from decision["date"]
        asset_id: string;
        asset_name: string | null;
        action: string;
        verification_status: string;
        verdict_status: string;               // mapped from decision["verdict"]["status"] ("due" | "awaiting")
        currency: string | null;
      }[];
    } | null;
    links: {
      valuation_reviews: "/advisor/reviews?tab=valuation-reviews";
      loss_reviews: "/advisor/reviews?tab=loss-reviews";
      awaiting_verdict: "/advisor/decisions?tab=awaiting-verdict";
    };
  } | null;
}
```

### A3. Unambiguous `overall_status` & Blocker Truth Table

Nothing unknown, empty, or unassessed may ever report `"ready"`:

1. **`blocker_reasons`** (evaluated over all loaded sections; never hidden by `partial`):
   - `"no_coverage_data"`: `intake_and_freshness` loaded AND `coverage.current_month_item is None` AND `coverage.coverage_end is None` (empty/uninitialized DB).
   - `"month_end_overdue"`: `month_end_overdue is True` (a `waiting` month has `overdue === True` and `done < total`).
   - `"coverage_far_behind"`: `queued_open_count > 0` AND no `waiting` month in the 6-month window (coverage is >6 months behind).
   - `"sources_stale"`: `sources_summary.stale > 0`.
   - `"sources_unknown"`: `sources_summary.unknown > 0`.
   - `"denominator_unavailable"`: `ratio_management` loaded AND `status.denominator.basis == "unavailable"`.
   - `"valuation_gate_incomplete"`: `valuation` loaded AND (`valuation_incomplete_count > 0`, i.e. any CSI row or the HSI block has `veto_gate == "incomplete"` — covers missing/expired D1 readings!).
2. **`has_blockers = len(blocker_reasons) > 0`**, **`partial = len(failed_sections) > 0`**.
3. **`data_ready`**: `intake_and_freshness is not None` AND NOT (`"no_coverage_data"`, `"month_end_overdue"`, `"coverage_far_behind"`, `"sources_stale"`, `"sources_unknown"` in `blocker_reasons`) AND `not month_end_waiting_incomplete`.
4. **`overall_status`** (strict top-to-bottom precedence):
   1. If `partial` is `True` → **`"partial_error"`** (UI renders BOTH the partial-error banner AND any `blocker_reasons` notices so known blockers are never hidden!).
   2. Else if `has_blockers` is `True` → **`"blocked_data"`**.
   3. Else if ANY attention or unassessed condition holds (no null/unknown result in a loaded section may pass as `"ready"`):
      - `month_end_waiting_incomplete is True` OR `month_end_state in ("waiting", "queued")` (even when every waiting input is done, until included in coverage!)
      - `(ratio_actions_count or 0) > 0` OR `ratio_management.status.overlap_warnings` non-empty OR any ratio group has `status == "unknown"`
      - `unexempted_drifting_count is None` (active profile has no targets set) OR `unexempted_drifting_count > 0`
      - `(valuation_recheck_count or 0) > 0` OR `(valuation_vetoed_count or 0) > 0` OR `(anchors_alert_count or 0) > 0` OR any anchor has `status is None and status_reason != "thresholds_not_set"`
      - `(deadlines_overdue_count or 0) > 0` OR `(deadlines_due_soon_count or 0) > 0` OR `(theses_due_count or 0) > 0` OR `(exemptions_expired_count or 0) > 0`
      - `watchers.earmarks_reconciliation.overlap_warnings` non-empty OR `over_allocated_assets` non-empty OR `unencumbered_cash is None` OR `unencumbered_cash < 0`
      - `(decisions_required_count or 0) > 0` OR `(valuation_not_assessed_count or 0) > 0`
      → **`"attention_needed"`**.
   4. Else → **`"ready"`**.

---

## Section B: Shared Target-Profile Consolidation (B59 Same-Class Fix)

### B1. Canonical Standalone Helper: `src/services/allocation_targets.py`

Keeping this helper in its own lightweight module (`≤ 160` lines) avoids `src/validation/` and
`src/financial_analysis/` importing the 425-line `compass_allocation.py`.

```python
@dataclass(frozen=True)
class ActiveProfileTargets:
    profile_id: Optional[int]
    profile_name: Optional[str]
    has_targets: bool                           # True iff at least one in-scope target > 0
    sub_targets: dict[str, float]               # UNSCALED in-scope targets (preserves deliberate 0% alongside positive targets); {} when not has_targets
    top_targets: dict[str, float]               # UNSCALED top-level roll-up (if children sum > 0, uses sum of children; else keeps parent's own target — standardizing across callers); {} when not has_targets
    included_target_total: float                # sum of in-scope target % (used for exact rescale: 100.0 / included_target_total when excluded_target_total > 0 and included_target_total > 0)
    excluded_target_total: float                # sum of excluded non-rebalanceable target %
    sub_to_parent: dict[str, str]
    non_rebalanceable_classes: frozenset[str]
    name_cn: dict[str, str]                     # missing column non-fatal -> {}
    name_en: dict[str, str]                     # missing column non-fatal -> {}


def load_active_profile_targets(
    db: Any,
    *,
    include_non_rebalanceable: bool = False,
) -> ActiveProfileTargets:
    ...
```

**Exact invariants (preserving all existing tests & live Compass figures):**
1. **No early return before core queries**: ALWAYS execute:
   - Core `risk_profile_allocations JOIN taxonomy_classes JOIN risk_profiles WHERE rp.is_active = TRUE` (never swallowed — satisfies `test_compass_allocation_exception.py` & `test_no_200_on_failure.py:72-74`!).
   - Core `SELECT tc.name, parent.name FROM taxonomy_classes tc JOIN taxonomy_classes parent ON tc.parent_id = parent.id` (never swallowed — Compass needs `sub_to_parent` even when no profile has targets!).
   - `RebalanceableScope` via `load_rebalanceable_scope(db)` (unless `include_non_rebalanceable=True`; handles minimal-schema fixtures without `is_rebalanceable` gracefully without hiding real DB errors).
2. **Optional columns guarded cleanly**: Query `rp.name`, `tc.name_cn`, `tc.name_en` via column-existence check or non-fatal fallback (`CatalogException`/`BinderException`) so minimal-schema test fixtures (`test_compass_summary.py`, `test_attribution_calculation.py`, `test_context_builder.py`, `test_context_generator_engine_delta.py`) keep working cleanly.
3. **Deterministic single-active-profile selection**: Because `RiskProfileManager.create_profile(is_active=True)` does not automatically clear other active rows, pick the lowest `id` active profile (`ORDER BY rp.id ASC`) from the fetched `risk_profile_allocations JOIN risk_profiles` rows and keep ONLY that chosen `profile_id`'s targets so `profile_name` and targets always match.
4. **Exact B59 + rescaling math**:
   - Partition the chosen profile's raw targets into `in_scope` vs `excluded` (excluded when `not include_non_rebalanceable` and `sub_key in excluded_classes or sub_to_parent.get(sub_key) in excluded_classes`).
   - `included_target_total = sum(in_scope.values())`, `excluded_target_total = sum(excluded.values())` (0.0 when `include_non_rebalanceable=True`).
   - If `not any(pct > 0 for pct in in_scope.values())`: `has_targets = False`, `sub_targets = {}`, `top_targets = {}`, `included_target_total = 0.0`, `excluded_target_total = 0.0`.
   - Otherwise `has_targets = True`, `sub_targets = dict(in_scope)` (UNSCALED!), and `top_targets` uses Compass's exact roll-up rule (deliberately standardized across callers): for every top-level class, if its in-scope children sum `> 0`, `top_targets[parent] = sum(children)`; otherwise keep the parent's own target in `sub_targets` (if present).
   - Helper method `targets.rescale_factor() -> float`: returns `100.0 / included_target_total` iff `excluded_target_total > 0 and included_target_total > 0`, else `1.0` (matches `compass_allocation.py:234` exactly, even for profiles summing to 99–101%!).

### B2. All 8 Callers Migrated to `load_active_profile_targets`

| # | File & Function | Scope Passed | Key Fix / Compatibility Note |
|---|---|---|---|
| 1 | `src/services/compass_allocation.py::build_compass_allocation` | `include_non_rebalanceable=include_non_rebalanceable` | Preserves exact `target_scale = targets.rescale_factor()` (`100.0 / included_target_total` when both `> 0`) and parent roll-up on `sub_targets`; byte-identical output even when raw profile sums to 99–101% |
| 2 | `src/api/routes/compass.py::get_compass_summary` | `include_non_rebalanceable=include_non_rebalanceable` | Passes its existing parameter through (`has_targets = targets.has_targets`) and aligns target rescaling with `/compass/allocation` |
| 3 | `src/services/context_facts.py::build_context_allocation` | `include_non_rebalanceable=False` | Uses UNSCALED `top_targets`/`sub_targets`; all-zero profile → `target_pct = None, drift_pct = None` |
| 4 | `src/services/ai_advisor/context_builder.py::_build_investor_profile_section` | `include_non_rebalanceable=True` | Full profile line sums to 100%; formats `top_targets` (`summary`) or `sub_targets` (`detailed`/`full`) filtered to `> 0` using `name_cn`/`name_en`; replaces silent `except Exception: pass` with `logger.warning(..., exc_info=True)` |
| 5 | `src/services/strategy_reviewer.py::_fetch_uis_target_map` & `_compute_status` | `include_non_rebalanceable=False` | Rescales in-scope `top_targets` via `targets.rescale_factor()` so excluded classes never cause false drift (tested with 80/10/10); sums when `_normalize_scope_label` maps two classes to one key; empty target map returns `"no_targets"` (for both `uis_scope_alignment_status` and `target_scope_alignment_status`, NOT `"aligned"`) |
| 6 | `src/financial_analysis/attribution.py::calculate_portfolio_attribution` | `include_non_rebalanceable=(include_asset_ids is None)` | Matches portfolio asset scope; when filtered (`include_asset_ids is not None`), rescales benchmark weights via `targets.rescale_factor()` so weights still sum to `1.0` (tested with 80/10/10); when `not targets.has_targets`, takes equal-weight fallback cleanly |
| 7 | `src/validation/allocation_validator.py::validate_allocations` | `include_non_rebalanceable=False` | Keeps global `MAX(snapshot_date)` on `current_allocations` (single full snapshot per sync); returns `[]` when `not targets.has_targets`; matches `ca.asset_class` against `targets.sub_targets` ONLY, casting `float(current_pct)` before subtraction (prevents `Decimal - float` `TypeError`!), keeping `ca.is_rebalanceable = TRUE` |
| 8 | `src/services/ai_advisor/behavioral_metrics.py::_rebalance_discipline` | `include_non_rebalanceable=False` | Replaces direct `SELECT COUNT(*) FROM risk_profile_allocations` with `load_active_profile_targets(_conn).has_targets` |

---

## Section C: Data Binding Map & Component Reference

### C1. Layout (`Rule 25` — Zero New Top-Level Menu Items)

`Reports → Compass` (`/compass`) becomes a thin tab shell (`useTabParam(['allocation', 'monthly-check'])`,
guarded by `useInRouterContext()` so router-less tests stay safe) mounting ONLY the active tab:
- `Allocation Report` (`?tab=allocation`, default — extracted into `CompassAllocationTab.tsx`; never calls `GET /monthly-check`)
- `Monthly Check` (`?tab=monthly-check`, `MonthlyCheckCockpit.tsx`; never hidden by allocation loading/errors)

```
┌ Allocation Report · Monthly Check ──────────────────────────────────────┐
│ [Allocation Report]  [Monthly Check]                     [↻ Refresh]    │
├─────────────────────────────────────────────────────────────────────────┤
│ ┌ Monthly Check Readiness Strip ──────────────────────────────────────┐ │
│ │ Status: Attention Needed · As of 2026-12-24                         │ │
│ │ Data: Ready (0 stale) · Ratio: 1 action · D1: 1 re-check            │ │
│ │ Deadlines: 1 due soon · Decisions: 2 required                       │ │
│ └─────────────────────────────────────────────────────────────────────┘ │
│                                                                         │
│ 1. DATA FRESHNESS & MONTH-END INTAKE    [Open Intake] [Data Sources →]  │
│    2026-12 · Waiting (5/7 inputs) · 0 stale sources · Last batch ...    │
│                                                                         │
│ 2. RATIO LIGHTS & DENOMINATOR (1B)          [Allocation →] [Settings →] │
│    Investable ¥1,100K − EF ¥100K = Denominator ¥1,000K                  │
│    [Metal Basket · 7.00% · Hold]  [Alt Sleeve · 2.00% · Buy ¥3,000]     │
│    By-design deviations (1): Cash +8.0% (Staging pool · exp 2027-03-31) │
│                                                                         │
│ 3. AUTHORITATIVE VALUATION GATES (D1)                   [Valuation →]   │
│    CSI 300 50.00% Pass 1× · CSI 500 60.00% Re-check 1× · ...            │
│    Hang Seng Dual-Source: Pass · DCA Pause: Continue · Anchors (1)      │
│                                                                         │
│ 4. WATCH DESK: DEADLINES & EARMARKS (2A)                [Watch Desk →]  │
│    Due soon: Renew standing buy order (6d)                              │
│    Cash Isolation: Liquid ¥200K − EF ¥100K − Earmarks ¥50K = Free ¥50K  │
│    Theses: 3/8 covered · 0 review due                                   │
│                                                                         │
│ 5. REQUIRED DECISIONS & PENDING VERDICTS   [Val →] [Loss →] [Verdict →] │
│    Overvalued (1): DEMO_EQ_A · HIGH PE 80.00%                           │
│    Deep Loss (0): Clear                                                 │
│    Awaiting Verdict (1 due): DEMO_EQ_B · Unmatched                      │
└─────────────────────────────────────────────────────────────────────────┘
```

### C2. Data Binding Map

| # | UI Element | API Field | Format |
|---|---|---|---|
| 1 | Readiness strip status, blockers & KPIs | `checklist_summary.*`, `as_of` | status pill + blocker pills + integer counts + `formatDate` |
| 2 | Partial failure banner | `failed_sections[]`, `checklist_summary.partial` | warning `Notice` listing affected section names (never raw error) |
| 3 | Data freshness & month-end card | `intake_and_freshness.{coverage,sources_summary,latest_intake_run}` | progress `done/total` + stale/unknown source chips + links |
| 4 | Denominator & ratio group cards | `ratio_management.status.{denominator,groups,overlap_warnings}`, `allocation_summary` | `useMoney(served)` + `pct2` + status pills + by-design chips |
| 5 | D1 CSI table + Hang Seng dual-source + Anchors | `valuation.{d1,anchors}` | `pct2` + veto gate pills + DCA multiplier (`1×`) + native anchor price (`useNativeMoney`) |
| 6 | Deadlines + Earmarks cash-isolation strip + Theses | `watchers.{obligations_summary,urgent_obligations,earmarks_reconciliation,theses_summary,due_theses}` | urgency pills + `useMoney(served)` + `—` with reason when null |
| 7 | Bidirectional decisions & pending verdicts | `decisions_queue.{overvalued,loss_reviews,awaiting_verdict}` | count pills + actionable rows + deep links to ruling/verdict tabs |

### C3. Frontend Files (All New Files ≤ 400 Lines)

| File | Change | Role |
|---|---|---|
| `ux-command-center/src/services/api/monthlyCheck.ts` | new | Typed `authFetch` client (`getMonthlyCheckSnapshot`) + error translation |
| `ux-command-center/components/monthly-check/monthlyCheckTypes.ts` | new | Section A2 TypeScript interfaces |
| `ux-command-center/components/monthly-check/MonthlyCheckCockpit.tsx` | new | Main cockpit orchestrator: loading, refresh, readiness strip, blocker & partial-error banners, 5 sections |
| `ux-command-center/components/monthly-check/CockpitIntakeCard.tsx` | new | Section 1: Data freshness, month-end progress & latest intake run |
| `ux-command-center/components/monthly-check/CockpitRatioValuationCards.tsx` | new | Sections 2 & 3: Ratio lights + by-design summary, D1 CSI/HSI gates + anchors |
| `ux-command-center/components/monthly-check/CockpitWatchersDecisionsCards.tsx` | new | Sections 4 & 5: Urgent obligations + earmarks cash strip + theses + bidirectional decisions & P7 verdicts |
| `ux-command-center/pages/CompassAllocationTab.tsx` | new | Extracted existing Compass allocation view (mounted only when `tab === 'allocation'`; lives in `pages/` like `Compass.tsx` — split sub-sections if needed or keep clean) |
| `ux-command-center/pages/Compass.tsx` | edit | Thin tab shell (`useInRouterContext()` selects `CompassRoutedShell` with `useTabParam` vs `CompassStaticShell` — zero conditional hook calls) |
| `ux-command-center/pages/dashboard/DashboardCards.tsx` | edit | Add "Monthly Check" quick-entry link in ActionCenter header (`/compass?tab=monthly-check`) |
| `ux-command-center/components/intake/MonthEndIntakeDesk.tsx` | edit | Compact post-commit CTA link to `/compass?tab=monthly-check` (keep file ≤ 400 lines) |
| `ux-command-center/scripts/ui-smoke.mjs` | edit | Add `/compass?tab=monthly-check` to `TAB_ROUTES` |

All new components use `components/operations/` primitives + `ActionErrorBanner`, support Day/Night theme tokens, hoist bracketed Tailwind classes out of JSX, and register in `ux-command-center/i18n-converted-files.json`.

---

## Section D: i18n & Glossary (`verify.sh [n]` Compliant)

Use existing registered namespaces ONLY:
- `ux-command-center/src/i18n/locales/{en,zh-CN}/reports.json` (`monthlyCheck.*`, `compass.tabs.*`)
- `ux-command-center/src/i18n/locales/{en,zh-CN}/portfolio.json` (`dashboard.actionCenter.openMonthlyCheck`)
- `ux-command-center/src/i18n/locales/{en,zh-CN}/system.json` (`intake.openMonthlyCheck` — `MonthEndIntakeDesk.tsx` uses `useTranslation('system')`!)
- `ux-command-center/src/i18n/locales/{en,zh-CN}/errors.json` (`monthlyCheck.*`)

New terms to add to `docs/i18n-glossary.md` marked `**⚠ needs owner ruling**`:

| English | 简体中文 | Notes |
|---|---|---|
| Monthly Check | 月检驾驶舱 | **⚠ needs owner ruling** · Second tab on `/compass?tab=monthly-check` bringing all monthly checks into one view. |
| Ready / Attention needed / Data blocked | 一切就绪 / 有项待处理 / 数据未齐 | **⚠ needs owner ruling** · Monthly-check readiness banner states. |
| Required decisions | 必做裁决 | **⚠ needs owner ruling** · Bidirectional required-decision section combining overvalued, deep-loss, and awaiting-verdict queues. |

---

## Section E: Tests & Verification Gates

### E1. Backend Tests
- `tests/services/test_b59_shared_allocation_targets.py`: tests `load_active_profile_targets` and ALL 8 migrated callers (`build_compass_allocation`, `get_compass_summary`, `build_context_allocation`, `_build_investor_profile_section`, `strategy_reviewer`, `calculate_portfolio_attribution`, `validate_allocations`, `_rebalance_discipline`) covering: (a) all-zero active profile → unset/fallback/`no_targets`, (b) non-rebalanceable-only profile → unset/fallback, (c) mixed deliberate 0% + positive targets → preserved, (d) excluded-target rescaling parity (`Equity 80 / Property 10 / Insurance 10` on Compass, `strategy_reviewer`, AND filtered `attribution`, PLUS a 99%-sum profile test verifying `100.0 / included_target_total`), (e) `Decimal` `current_pct` in `validate_allocations`, (f) minimal-schema fixtures without `risk_profiles.name`/`name_cn`/`is_rebalanceable`, (g) multiple `is_active=TRUE` rows deterministic selection.
- Update existing mock-order tests affected by `load_active_profile_targets` (`tests/services/test_context_builder.py`, `tests/services/test_context_builder_language_parity.py`, `tests/services/test_context_generator.py`) cleanly.
- `tests/services/test_monthly_check.py`: full 5-section aggregation with synthetic data; CNY + USD reporting currency parity (native-first, outer envelope stripped from nested ratio status); 1-section & sub-queue isolation (`failed_sections` populated, `partial=True`, `has_blockers` preserved, other sections intact); total 5-section failure raises (Rule 12); `overall_status` truth table (empty DB, unknown source, incomplete D1 gate, unavailable denominator, unexempted drift, grace-window waiting vs overdue → never false `"ready"`); deterministic `today` injection across all 5 sections; `awaiting_verdict` due-first ordering; `loss_reviews.items` includes non-overdue open rows.
- `tests/api/test_monthly_check_routes.py`: `GET /monthly-check` CNY & USD envelope, single-connection check, 500/503 Rule 12 error envelope on broken DB.
- Money registry updates: add `("/monthly-check", {}, "A", True)` to `tests/api/money_endpoints.py`, bump counts in `tests/api/test_money_registry_complete.py` (`52→53`, `38→39`) and `tests/api/test_tier_a_usd_values.py`, capture ONLY `tests/api/golden/money_envelope/monthly_check.json` (restore any other touched goldens).
- Rule 12 error contract: add dedicated partial-failure test for `/monthly-check` in `tests/api/test_no_200_on_failure.py` (like `test_alerts_name_the_check_that_could_not_run`) and total-failure test in `tests/api/test_rule12_error_contract.py`.

### E2. Frontend Tests
- `ux-command-center/tests/monthly-check-cockpit.test.tsx`: renders all 5 sections on `/compass?tab=monthly-check`, default `/compass` still renders Allocation Report without calling `/monthly-check`, readiness banner states (`ready`/`attention_needed`/`blocked_data`/`partial_error`), partial failure + blocker notices, null/unset honest display, EN & zh-CN copy, deep links, Refresh button handler, Dashboard & Intake CTA links.
- Update router-less Compass test files (`compass-class-names.test.tsx`, `compass-pending-overlay.test.tsx`, `compass-no-targets.test.tsx`) to use `../test-utils` (plus verify `useInRouterContext()` guard).

### E3. Verification Gates (Before Commit to Private `main`)
1. Dual cross-family review on Spec v2 (Gemini Neon XHigh + Claude Opus) and on final implementation diff.
2. **Rule 13 & 17 pipeline gates** (because Phase 2B touches `src/financial_analysis/attribution.py`, `src/financial_analysis/flow_coverage.py`, `src/financial_analysis/flow_rules.py`, and `src/validation/allocation_validator.py`):
   - Record pre-change integrity baseline (`24/24`) and net worth / active holdings before & after.
   - Run `pytest tests/e2e/test_financial_integrity.py -v` → 100% pass.
   - Include required `Docs:` trailer in the Phase 2B commit message (`Docs: no update needed (change is within documented behavior)`).
3. `bash scripts/verify.sh` → exit `0`.
4. Full `pytest tests/ -q` → 100% pass.
5. `python main.py --check-integrity --json` → 24/24 pass.
6. Frontend `npm test` (Vitest) + `npm run build` (Vite) → 100% pass.
7. `python tools/release/leak_gate.py --strict --paths <all_new_and_changed_files>` → 0 hits.
8. `./dev.sh smoke` (EN + zh-CN across all routes including `/compass?tab=monthly-check`) + real-browser screenshot inspection.
9. Delete `P15` from `BACKLOG.md`, update `docs/i18n-glossary.md`, commit to local private `main` (do NOT push `deploy`).
