/** Shared TypeScript contracts for Phase 2A Rules, Deadlines, Earmarks, Theses & Watchers (docs/api-specs/rules-and-watchers.md Section A). */

export type WatchDeskSection = 'obligations' | 'earmarks' | 'theses' | 'exemptions';

export type ObligationCategory =
  | 'hard_deadline'
  | 'review_calendar'
  | 'standing_order'
  | 'compliance_window'
  | 'system_task';

export type ObligationStatus = 'active' | 'completed' | 'snoozed' | 'cancelled';
export type ObligationUrgency = 'overdue' | 'due_soon' | 'upcoming' | 'snoozed' | 'closed';
export type RuleBucket = 'compliance' | 'value' | 'ratio' | 'liquidity';

export interface ObligationWriteRequest {
  title: string;
  category: ObligationCategory;
  due_date: string;
  remind_days_before?: number;
  recurrence_months?: number | null;
  asset_id?: string | null;
  group_key?: string | null;
  rule_bucket?: RuleBucket | null;
  target_quantity?: number | null;
  notes?: string | null;
}

export interface ObligationItem {
  id: number;
  title: string;
  category: ObligationCategory;
  due_date: string;
  days_until_due: number;
  remind_days_before: number;
  status: ObligationStatus;
  urgency: ObligationUrgency;
  snoozed_until: string | null;
  snooze_expired: boolean;
  recurrence_months: number | null;
  recurrence_anchor_day: number | null;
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

export interface ObligationsListResponse {
  as_of: string;
  summary: {
    active: number;
    overdue: number;
    due_soon: number;
    snoozed: number;
    completed: number;
  };
  obligations: ObligationItem[];
}

export interface ObligationTransitionRequest {
  action: 'complete' | 'snooze' | 'cancel' | 'reopen';
  snoozed_until?: string | null;
  advance_next?: boolean;
  notes?: string | null;
}

export interface ObligationTransitionResponse {
  obligation: ObligationItem;
  next_obligation: ObligationItem | null;
}

// ── Cash Earmarks (Tier A money endpoint) ─────────────────────────────────

export type EarmarkCategory =
  | 'deployment_pool'
  | 'standing_order'
  | 'tax_reserve'
  | 'major_expense'
  | 'staging_pool'
  | 'other';

export type EarmarkAllocationMode = 'fixed_amount' | 'linked_asset_amount' | 'linked_asset_shares';
export type EarmarkStatus = 'active' | 'released' | 'spent';
export type EarmarkCurrency = 'CNY' | 'USD' | 'HKD';

export interface CashEarmarkWriteRequest {
  name: string;
  purpose: string;
  category: EarmarkCategory;
  allocation_mode: EarmarkAllocationMode;
  asset_id?: string | null;
  account_label?: string | null;
  amount?: number | null;
  currency?: EarmarkCurrency | null;
  shares?: number | null;
  status: EarmarkStatus;
  deadline_date?: string | null;
  obligation_id?: number | null;
  notes?: string | null;
}

export interface StoredCashEarmark {
  id: number;
  name: string;
  purpose: string;
  category: EarmarkCategory;
  allocation_mode: EarmarkAllocationMode;
  asset_id: string | null;
  account_label: string | null;
  amount: number | null;
  currency: EarmarkCurrency | null;
  shares: number | null;
  status: EarmarkStatus;
  deadline_date: string | null;
  obligation_id: number | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface CashEarmarkItem extends StoredCashEarmark {
  asset_name: string | null;
  holding_currency: string | null;
  in_liquid_set: boolean;
  resolved_value: number | null;
  resolved_value_reason: string | null;
  holding_value: number | null;
  holding_value_reason: string | null;
  overlaps_emergency_fund: boolean;
  exceeds_holding_value: boolean | null;
}

export interface EarmarkCandidateAsset {
  asset_id: string;
  asset_name: string;
  asset_class: string | null;
  asset_class_cn: string | null;
  currency: string | null;
  is_cash_like: boolean;
  in_liquid_set: boolean;
}

export interface CashEarmarksReconciliation {
  emergency_fund_source: 'ratio_management_1b';
  emergency_fund_mode: 'unset' | 'fixed_amount' | 'linked_assets';
  emergency_fund_status: 'configured' | 'partial' | 'not_set' | 'unknown';
  emergency_fund_amount: number | null;
  emergency_fund_reason: string | null;
  emergency_fund_in_liquid: number | null;
  emergency_fund_in_liquid_reason: string | null;
  emergency_fund_linked_asset_ids: string[];
  emergency_fund_non_liquid_asset_ids: string[];
  active_earmarks_count: number;
  active_earmarks_total: number | null;
  active_earmarks_reason: string | null;
  liquid_earmarks_total: number | null;
  liquid_earmarks_reason: string | null;
  non_liquid_earmarks_total: number | null;
  non_liquid_earmarks_reason: string | null;
  liquid_cash_total: number | null;
  liquid_cash_reason: string | null;
  unencumbered_cash: number | null;
  unencumbered_cash_reason: string | null;
  overlap_warnings: { earmark_id: number; earmark_name: string; asset_id: string }[];
  over_allocated_assets: { asset_id: string; earmarked_total: number | null; holding_value: number | null }[];
}

export interface CashEarmarksResponse {
  reporting_currency: 'CNY' | 'USD';
  fx_rate: number | null;
  fx_as_of: string | null;
  currency_meta: {
    requested: 'CNY' | 'USD';
    requested_from: 'query' | 'profile' | 'default';
    fx_pair: 'USDCNY';
    fx_source: string | null;
    fx_basis: 'stored' | 'stale' | 'config_fallback' | 'none';
    reason: string | null;
  };
  as_of: string;
  reconciliation: CashEarmarksReconciliation;
  earmarks: CashEarmarkItem[];
  candidate_assets: EarmarkCandidateAsset[];
}

// ── Asset Theses ──────────────────────────────────────────────────────────

export interface AssetThesisWriteRequest {
  thesis_summary: string;
  invalidation_criteria: string;
  exit_plan?: string | null;
  rule_bucket?: RuleBucket | null;
  next_review_date?: string | null;
  review_cadence_days?: number | null;
  anchor_ticker?: string | null;
  source_memo_id?: number | null;
  status: 'active' | 'archived';
}

export interface AssetThesisReviewRequest {
  next_review_date?: string | null;
}

export interface LinkedAnchorSummary {
  ticker: string;
  metric: string;
  current_value: number | null;
  invalidation_threshold: number | null;
  recovery_threshold: number | null;
  status: 'below_recovery' | 'neutral' | 'near_invalidation' | 'invalidated' | null;
  status_reason: string | null;
  invalidation_distance_pct: number | null;
  price_is_stale: boolean;
  denominator_is_stale: boolean;
}

export interface AssetThesisItem {
  asset_id: string;
  asset_name: string | null;
  asset_class: string | null;
  asset_class_cn: string | null;
  is_held: boolean;
  thesis_summary: string;
  invalidation_criteria: string;
  exit_plan: string | null;
  rule_bucket: RuleBucket | null;
  effective_bucket: RuleBucket;
  next_review_date: string | null;
  review_cadence_days: number | null;
  review_due: boolean;
  anchor_ticker: string | null;
  linked_anchor: LinkedAnchorSummary | null;
  source_memo_id: number | null;
  recent_decision_count: number;
  status: 'active' | 'archived';
  last_reviewed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ThesisCandidateAsset {
  asset_id: string;
  asset_name: string;
  asset_class: string | null;
  asset_class_cn: string | null;
  has_thesis: boolean;
  effective_bucket: RuleBucket;
}

export interface AssetThesesResponse {
  as_of: string;
  summary: {
    total_active: number;
    held_with_thesis: number;
    held_rebalanceable_non_cash_total: number;
    review_due_count: number;
    anchor_invalidated_count: number;
  };
  theses: AssetThesisItem[];
  candidate_assets: ThesisCandidateAsset[];
}

// ── By-Design Deviation Exemptions ────────────────────────────────────────

export type ExemptionDirection = 'overweight' | 'underweight' | 'any';
export type ExemptionReasonCode =
  | 'dry_powder_deployment'
  | 'emergency_fund_scope'
  | 'compliance_exit_gap'
  | 'earmarked_staging_pool'
  | 'strategic_transition'
  | 'other';

export interface DeviationExemptionWriteRequest {
  asset_class: string;
  direction: ExemptionDirection;
  max_exempt_drift_pp?: number | null;
  reason_code: ExemptionReasonCode;
  reason_note: string;
  expires_on?: string | null;
  earmark_id?: number | null;
  obligation_id?: number | null;
  is_active: boolean;
}

export type ExemptionEffectiveState = 'active' | 'expired' | 'lapsed_earmark' | 'disabled';

export interface DeviationExemptionItem {
  id: number;
  asset_class: string;
  asset_class_cn: string | null;
  direction: ExemptionDirection;
  max_exempt_drift_pp: number | null;
  reason_code: ExemptionReasonCode;
  reason_note: string;
  expires_on: string | null;
  is_expired: boolean;
  earmark_id: number | null;
  earmark_lapsed: boolean;
  obligation_id: number | null;
  is_active: boolean;
  effective_state: ExemptionEffectiveState;
  created_at: string;
  updated_at: string;
}

export interface ExemptionCandidateClass { name: string; name_cn: string | null; }
export interface DeviationExemptionsResponse {
  as_of: string;
  exemptions: DeviationExemptionItem[];
  candidate_classes: ExemptionCandidateClass[];
}

export interface MatchedExemption {
  id: number;
  reason_code: ExemptionReasonCode;
  reason_note: string;
  expires_on: string | null;
  max_exempt_drift_pp: number | null;
}

// ── Symmetric High-Valuation Required Decisions ───────────────────────────

export type ValuationTriggerSource = 'valuation_high' | 'anchor_invalidated';
export type ValuationReviewStatus = 'pending_scan' | 'open' | 'ruled' | 'resolved_sold' | 'resolved_cooled';
export type ValuationLiveState = 'triggered' | 'clear' | 'unknown' | 'not_held';
export type ValuationRuling = 'hold_overvalued' | 'pause_buying' | 'start_trim_review';
export type ValuationRecheckReason = 'date_arrived' | 'percentile_escalated' | 'anchor_escalated';

export interface ValuationReviewItem {
  id: number | null;
  asset_id: string;
  asset_name: string | null;
  asset_class: string | null;
  asset_class_cn: string | null;
  is_held: boolean;
  live_state: ValuationLiveState;
  trigger_source: ValuationTriggerSource;
  trigger_metric: string | null;
  trigger_value: number | null;
  trigger_percentile: number | null;
  ruled_metric: string | null;
  ruled_value: number | null;
  ruled_percentile: number | null;
  current_metric: string | null;
  current_value: number | null;
  current_percentile: number | null;
  status: ValuationReviewStatus;
  is_latest: boolean;
  ruling: ValuationRuling | null;
  rationale: string | null;
  next_review_date: string | null;
  recheck_percentile_step: number;
  recheck_due: boolean;
  recheck_reason: ValuationRecheckReason | null;
  needs_decision: boolean;
  thesis_summary: string | null;
  invalidation_criteria: string | null;
  opened_at: string | null;
  last_reviewed_at: string | null;
  resolved_at: string | null;
}

export interface ValuationReviewsResponse {
  as_of: string;
  counts: {
    needs_decision: number;
    unruled_high: number;
    due_for_recheck: number;
    ruled_active: number;
    resolved: number;
    not_assessed: number;
  };
  reviews: ValuationReviewItem[];
}

export interface ValuationScanResponse {
  as_of: string;
  scanned: number;
  opened: number;
  refreshed: number;
  resolved_cooled: number;
  resolved_sold: number;
  not_assessed: number;
}

export interface ValuationRulingRequest {
  review_id?: number | null;
  asset_id?: string | null;
  ruling: ValuationRuling;
  rationale: string;
  next_review_date?: string | null;
  recheck_percentile_step?: number | null;
}
