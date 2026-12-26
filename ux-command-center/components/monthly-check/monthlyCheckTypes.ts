/** TypeScript contracts for Phase 2B Monthly-Check Cockpit (docs/api-specs/monthly-check-cockpit.md Section A2). */
import type { RatioManagementStatus } from '../ratio/ratioTypes';
import type { D1PanelData, ValuationAnchor } from '../valuation/d1Types';
import type {
  AssetThesesResponse,
  AssetThesisItem,
  CashEarmarkItem,
  CashEarmarksResponse,
  ObligationItem,
  ValuationReviewItem,
  ValuationReviewsResponse,
} from '../watchers/watcherTypes';

export type MonthlyCheckOverallStatus =
  | 'ready'
  | 'attention_needed'
  | 'blocked_data'
  | 'partial_error';

export type MonthlyCheckFailedSectionName =
  | 'intake_and_freshness'
  | 'ratio_management'
  | 'valuation'
  | 'watchers'
  | 'decisions_queue'
  | 'decisions_overvalued'
  | 'decisions_loss_reviews'
  | 'decisions_awaiting_verdict';

export interface MonthlyCheckFailedSection {
  section: MonthlyCheckFailedSectionName;
  error_type: string;
}

export type MonthlyCheckBlockerReason =
  | 'no_coverage_data'
  | 'month_end_overdue'
  | 'coverage_far_behind'
  | 'sources_stale'
  | 'sources_unknown'
  | 'denominator_unavailable'
  | 'valuation_gate_incomplete';

export type MonthlyCheckMonthEndState =
  | 'reviewed'
  | 'included'
  | 'in_progress'
  | 'waiting'
  | 'queued'
  | null;

export interface MonthlyCheckChecklistSummary {
  overall_status: MonthlyCheckOverallStatus;
  partial: boolean;
  has_blockers: boolean;
  blocker_reasons: MonthlyCheckBlockerReason[];
  data_ready: boolean;
  month_end_waiting_incomplete: boolean;
  month_end_overdue: boolean;
  stale_sources_count: number | null;
  unknown_sources_count: number | null;
  month_end_state: MonthlyCheckMonthEndState;
  ratio_actions_count: number | null;
  ratio_exception_count: number | null;
  unexempted_drifting_count: number | null;
  valuation_recheck_count: number | null;
  valuation_vetoed_count: number | null;
  valuation_incomplete_count: number | null;
  anchors_alert_count: number | null;
  deadlines_overdue_count: number | null;
  deadlines_due_soon_count: number | null;
  theses_due_count: number | null;
  exemptions_expired_count: number | null;
  decisions_required_count: number | null;
  valuation_not_assessed_count: number | null;
}

export interface MonthlyCheckCurrencyMeta {
  requested: 'CNY' | 'USD';
  requested_from: 'query' | 'profile' | 'default';
  fx_pair: 'USDCNY';
  fx_source: string | null;
  fx_basis: 'stored' | 'stale' | 'config_fallback' | 'none';
  reason: string | null;
}

export interface MonthlyCheckMonthEndInput {
  code: string;
  done: boolean;
  source?: string;
  source_system?: string;
  count?: number;
  latest_date: string | null;
  needed_through: string | null;
  action?: string;
  evidence?: 'holdings_check' | 'web_list' | 'cli_pull' | 'owner_attestation' | null;
  units_check?: { mismatches?: unknown[] } | null;
}

export interface MonthlyCheckCurrentMonthItem {
  month: string;
  end: string;
  state: string;
  overdue?: boolean;
  overdue_after?: string;
  done?: number;
  total?: number;
  inputs?: MonthlyCheckMonthEndInput[];
}

export interface MonthlyCheckStaleSource {
  reader_key: string;
  data_through: string | null;
  age_days: number | null;
  threshold_days: number;
  web_managed: boolean;
}

export interface MonthlyCheckUnknownSource {
  reader_key: string;
  threshold_days: number;
  web_managed: boolean;
}

export interface MonthlyCheckLatestIntakeRun {
  batch_id: string;
  target_month: string;
  file_count: number;
  pass_count: number;
  warn_count: number;
  fail_count: number;
  committed_at: string | null;
}

export interface MonthlyCheckIntakeSection {
  coverage: {
    frozen_end: string | null;
    coverage_end: string | null;
    next_month: string | null;
    in_progress: boolean;
    blockers_count: number;
    queued_open_count: number;
    current_month_item: MonthlyCheckCurrentMonthItem | null;
  };
  sources_summary: {
    total_enabled: number;
    fresh: number;
    aging: number;
    stale: number;
    exempt: number;
    unknown: number;
    stale_sources: MonthlyCheckStaleSource[];
    unknown_sources: MonthlyCheckUnknownSource[];
  };
  latest_intake_run: MonthlyCheckLatestIntakeRun | null;
  links: {
    intake: string;
    data_sources: string;
  };
}

export interface MonthlyCheckDriftingClass {
  class_name: string;
  class_name_cn: string | null;
  actual_pct: number;
  target_pct: number | null;
  drift_pct: number | null;
  status: string;
}

export interface MonthlyCheckByDesignDeviation {
  class_name: string;
  class_name_cn: string | null;
  drift_pct: number | null;
  reason_code: string;
  reason_note: string;
  expires_on: string | null;
}

export interface MonthlyCheckRatioSection {
  status: Omit<RatioManagementStatus, 'reporting_currency' | 'fx_rate' | 'fx_as_of' | 'currency_meta'>;
  allocation_summary: {
    risk_profile_name: string | null;
    drifting_count: number | null;
    exempted_drifting_count: number | null;
    unexempted_drifting_classes: MonthlyCheckDriftingClass[];
    by_design_deviations: MonthlyCheckByDesignDeviation[];
  };
  links: {
    compass: string;
    settings: string;
    alignment: string;
  };
}

export interface MonthlyCheckValuationSection {
  d1: D1PanelData;
  anchors: ValuationAnchor[];
  links: {
    valuation: string;
  };
}

export interface MonthlyCheckWatchersSection {
  obligations_summary: {
    active: number;
    overdue: number;
    due_soon: number;
    snoozed: number;
    completed: number;
  };
  urgent_obligations: ObligationItem[];
  earmarks_reconciliation: CashEarmarksResponse['reconciliation'];
  active_earmarks: CashEarmarkItem[];
  theses_summary: AssetThesesResponse['summary'];
  due_theses: AssetThesisItem[];
  expired_exemptions_count: number;
  links: {
    watch_desk: string;
  };
}

export interface MonthlyCheckLossReviewItem {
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
}

export interface MonthlyCheckAwaitingVerdictItem {
  id: number;
  log_date: string;
  asset_id: string;
  asset_name: string | null;
  action: string;
  verification_status: string;
  verdict_status: string;
  currency: string | null;
}

export interface MonthlyCheckDecisionsSection {
  overvalued: {
    counts: ValuationReviewsResponse['counts'];
    items: ValuationReviewItem[];
  } | null;
  loss_reviews: {
    counts: {
      open: number;
      overdue: number;
      due_for_recheck: number;
    };
    items: MonthlyCheckLossReviewItem[];
  } | null;
  awaiting_verdict: {
    counts: {
      awaiting_verdict: number;
      due_for_verdict: number;
      due_not_verifiable: number;
    };
    truncated: boolean;
    items: MonthlyCheckAwaitingVerdictItem[];
  } | null;
  links: {
    valuation_reviews: string;
    loss_reviews: string;
    awaiting_verdict: string;
  };
}

export interface MonthlyCheckResponse {
  reporting_currency: 'CNY' | 'USD';
  fx_rate: number | null;
  fx_as_of: string | null;
  currency_meta: MonthlyCheckCurrencyMeta;
  as_of: string;
  checklist_summary: MonthlyCheckChecklistSummary;
  failed_sections: MonthlyCheckFailedSection[];
  intake_and_freshness: MonthlyCheckIntakeSection | null;
  ratio_management: MonthlyCheckRatioSection | null;
  valuation: MonthlyCheckValuationSection | null;
  watchers: MonthlyCheckWatchersSection | null;
  decisions_queue: MonthlyCheckDecisionsSection | null;
}
