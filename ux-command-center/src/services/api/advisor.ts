import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { API_BASE, safeReadError } from './base';
import type { MatchedExemption } from '../../../components/watchers/watcherTypes';

// Program RVW WS-3/WS-4: the Decisions log and the Reviews scoreboard.
// Contract: docs/api-specs/advisor-decisions-reviews.md Section A. Types are copied from the
// spec and kept here (not in the shared types.ts) so the contract lives next to its client.

export type VerdictLabel = 'good_call' | 'regret' | 'missed_opportunity' | 'bullet_dodged' | 'neutral';

export const VERDICT_LABELS: readonly VerdictLabel[] = [
  'good_call', 'regret', 'missed_opportunity', 'bullet_dodged', 'neutral',
];

export interface HitRate {
  rate: number | null;
  good_calls: number;
  decisive: number;
  neutral: number;
}

export interface DecisionSummary {
  decision_count: number;
  /** Decisions with no verdict label yet. */
  awaiting_verdict: number;
  /** Of those, past their verification date (ready to judge now). */
  due_for_verdict: number;
  hit_rate: HitRate;
}

export interface Decision {
  id: number;
  date: string;
  asset_id: string;
  asset_name: string | null;
  action: string;
  amount: number | null;
  currency: string | null;
  verification_status?: string | null;
  why: {
    reason: string | null;
    memo: { id: number; title: string; date: string } | null;
    source: string | null;
  };
  verdict: {
    label: VerdictLabel | null;
    by: 'owner' | 'auto' | null;
    narrative: string | null;
    outcome_pct: number | null;
    verified_on: string | null;
    status: 'awaiting' | 'due' | 'judged';
  };
  links: {
    verify: boolean;
    can_match?: boolean;
    transaction_id: number | null;
    review_ids: number[];
  };
}

export interface DecisionsResponse {
  /** Over ALL decisions, ignoring filters and paging. */
  summary: DecisionSummary;
  /** Rows matching the filters. */
  total: number;
  decisions: Decision[];
}

export type DecisionStatusFilter = 'all' | 'awaiting' | 'judged';

export interface DecisionsQuery {
  status?: DecisionStatusFilter;
  memo_id?: number | null;
  asset_id?: string | null;
  limit?: number;
  offset?: number;
}

export interface ScoreboardMonth extends Record<VerdictLabel, number> {
  month: string;
}

export interface ScoreboardResponse {
  window: { from: string; to: string; months: number };
  hit_rate: HitRate;
  by_verdict: Record<VerdictLabel, number>;
  by_who: { owner: number; auto: number };
  /** Only months with at least one verdict, newest first. */
  months: ScoreboardMonth[];
  awaiting_verdict: number;
  due_for_verdict: number;
  loss_reviews: { open: number; overdue: number; due_for_recheck: number } | null;
}

export async function getAdvisorDecisions(query: DecisionsQuery = {}): Promise<DecisionsResponse> {
  const params = new URLSearchParams();
  if (query.status && query.status !== 'all') params.set('status', query.status);
  if (query.memo_id != null) params.set('memo_id', String(query.memo_id));
  if (query.asset_id) params.set('asset_id', query.asset_id);
  if (query.limit != null) params.set('limit', String(query.limit));
  if (query.offset != null) params.set('offset', String(query.offset));
  const qs = params.toString();
  const res = await authFetch(`${API_BASE}/advisor/decisions${qs ? `?${qs}` : ''}`);
  if (!res.ok) {
    throw new Error(await safeReadError(res, i18n.t('aiAdvisor:decisionsLog.loadFailed', { status: res.status })));
  }
  return res.json();
}

// Program RVW WS-6b: the Strategy page (Memos + Alignment).
// Contract: docs/api-specs/advisor-strategy.md Section A.

export type AllocationClassStatus = 'within_range' | 'over' | 'under' | 'no_target';

export interface AllocationClass {
  class_name: string;
  class_name_cn: string | null;
  actual_pct: number;
  /** null when the risk profile sets no target for this class. */
  target_pct: number | null;
  drift_pct: number | null;
  tolerance_pct: number;
  status: AllocationClassStatus;
  /** Non-null when an active by-design exemption covers this class's drift (Phase 2A). */
  by_design_exemption?: MatchedExemption | null;
}

export interface AllocationVsProfile {
  risk_profile: { id: number; name: string; name_en: string | null; is_default: boolean | null } | null;
  classes: AllocationClass[];
  largest_drift: { class_name: string; class_name_cn: string | null; drift_pct: number } | null;
  drifting_count: number | null;
  /** Subset of drifting classes covered by active by-design exemptions (Phase 2A). */
  exempted_drifting_count?: number | null;
  report_path: string;
}

export interface MemoShare {
  days: number;
  from: string;
  to: string;
  decisions: number;
  memo_linked: number;
  /** null when there are no decisions in the period (never 0%). */
  pct: number | null;
}

export interface TradingFrequencyWindow {
  days: number;
  decisions: number;
  limit: number | null;
  status: 'within' | 'above' | null;
}

export interface TradingFrequency {
  max_decisions_per_30_days: number | null;
  threshold_source: string;
  windows: TradingFrequencyWindow[];
}

export type StrategySection = 'allocation' | 'memo_share' | 'trading_frequency';

export interface StrategyAlignmentResponse {
  as_of: string;
  allocation: AllocationVsProfile | null;
  memo_share: MemoShare | null;
  trading_frequency: TradingFrequency | null;
  /** Sections that failed, with the error type; {} when complete. */
  errors: Partial<Record<StrategySection, string>>;
}

/** memo id → decisions made under it; memos with none are absent. */
export type MemoDecisionCounts = Record<string, number>;

export async function getStrategyAlignment(days?: number): Promise<StrategyAlignmentResponse> {
  const qs = days != null ? `?days=${days}` : '';
  const res = await authFetch(`${API_BASE}/advisor/strategy/alignment${qs}`);
  if (!res.ok) {
    throw new Error(await safeReadError(res, i18n.t('aiAdvisor:strategyPage.loadFailed', { status: res.status })));
  }
  return res.json();
}

export async function getMemoDecisionCounts(): Promise<MemoDecisionCounts> {
  const res = await authFetch(`${API_BASE}/advisor/strategy/memo-decision-counts`);
  if (!res.ok) {
    throw new Error(await safeReadError(res, i18n.t('aiAdvisor:strategyPage.loadFailed', { status: res.status })));
  }
  return res.json();
}

export async function getReviewsScoreboard(months?: number): Promise<ScoreboardResponse> {
  const qs = months != null ? `?months=${months}` : '';
  const res = await authFetch(`${API_BASE}/advisor/reviews/scoreboard${qs}`);
  if (!res.ok) {
    throw new Error(await safeReadError(res, i18n.t('aiAdvisor:scoreboard.loadFailed', { status: res.status })));
  }
  return res.json();
}
