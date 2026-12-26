/** Types of the Phase 1B ratio management API (docs/api-specs/ratio-management.md, Section A). */
import type { TypedNumber } from '../valuation/d1Types';

export type DenominatorMode = 'unset' | 'fixed_amount' | 'linked_assets';
export type DenominatorBasis = 'net_of_emergency_fund' | 'gross_investable_ef_unset' | 'unavailable';
export type EmergencyFundStatus = 'configured' | 'partial' | 'not_set' | 'unknown';
export type RatioBandStatus =
  | 'exception_low'
  | 'buy'
  | 'hold'
  | 'reduce'
  | 'exception_high'
  | 'unknown';

export interface RatioCurrencyMeta {
  requested: 'CNY' | 'USD';
  requested_from: string;
  fx_pair: string | null;
  fx_source: string | null;
  fx_basis: 'stored' | 'stale' | 'config_fallback' | 'none';
  reason: string | null;
}

export interface RatioDenominatorStatus {
  mode: DenominatorMode;
  basis: DenominatorBasis;
  investable_net_worth: number | null;
  investable_net_worth_reason: string | null;
  total_net_worth: number | null;
  total_net_worth_reason: string | null;
  emergency_fund_status: EmergencyFundStatus;
  emergency_fund_amount: number | null;
  emergency_fund_reason: string | null;
  emergency_fund_fixed_amount: number | null;
  emergency_fund_fixed_currency: 'CNY' | 'USD' | null;
  emergency_fund_linked_asset_ids: string[];
  emergency_fund_unmatched_asset_ids: string[];
  emergency_fund_notes: string | null;
  effective_denominator: number | null;
  effective_denominator_reason: string | null;
}

export interface RatioMatchedAsset {
  asset_id: string;
  asset_name: string;
  asset_class: string | null;
  snapshot_date: string | null;
  market_value: number | null;
  market_value_reason: string | null;
  share_pct: number | null;
}

export interface RatioGroupEvaluation {
  group_key: string;
  name: string;
  name_cn: string | null;
  target_pct: number;
  buy_below_pct: number;
  sell_above_pct: number;
  exception_low_pct: number | null;
  exception_high_pct: number | null;
  rounding_step: number;
  funding_source_note: string | null;
  notes: string | null;
  match_asset_ids: string[];
  match_classes: string[];
  matched_assets: RatioMatchedAsset[];
  oldest_snapshot_date: string | null;
  excluded_emergency_fund_asset_ids: string[];
  excluded_non_rebalanceable_asset_ids: string[];
  invalid_match_references: string[];
  group_value: number | null;
  group_value_reason: string | null;
  current_pct: number | null;
  current_pct_reason: string | null;
  drift_from_target_pct: number | null;
  status: RatioBandStatus;
  status_reason: string | null;
  action_direction: 'buy' | 'reduce' | 'none';
  action_reason: 'below_rounding_step' | null;
  action_target_pct: number | null;
  raw_action_amount: number | null;
  action_amount: number | null;
  requires_exception_review: boolean;
}

export interface RatioOverlapWarning {
  asset_id: string;
  group_keys: string[];
}

export interface RatioManagementStatus {
  reporting_currency: 'CNY' | 'USD';
  fx_rate: number | null;
  fx_as_of: string | null;
  currency_meta: RatioCurrencyMeta;
  as_of_date: string | null;
  oldest_snapshot_date: string | null;
  excludes_pending_trades: boolean;
  denominator: RatioDenominatorStatus;
  groups: RatioGroupEvaluation[];
  overlap_warnings: RatioOverlapWarning[];
}

export interface DenominatorConfig {
  mode: DenominatorMode;
  fixed_amount: number | null;
  fixed_currency: 'CNY' | 'USD' | null;
  linked_asset_ids: string[];
  notes: string | null;
  updated_at: string | null;
}

export interface RatioGroupConfig {
  group_key: string;
  name: string;
  name_cn: string | null;
  match_asset_ids: string[];
  match_classes: string[];
  target_pct: number;
  buy_below_pct: number;
  sell_above_pct: number;
  exception_low_pct: number | null;
  exception_high_pct: number | null;
  rounding_step: number;
  funding_source_note: string | null;
  notes: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface CandidateAsset {
  asset_id: string;
  asset_name: string;
  asset_class: string | null;
  asset_class_cn: string | null;
  is_cash_like: boolean;
}

export interface CandidateClass {
  name: string;
  name_cn: string | null;
  parent_name: string | null;
}

export interface RatioSettingsResponse {
  denominator: DenominatorConfig;
  groups: RatioGroupConfig[];
  candidate_assets: CandidateAsset[];
  candidate_classes: CandidateClass[];
  max_groups: number;
}

export interface UpdateDenominatorRequest {
  mode: DenominatorMode;
  fixed_amount?: TypedNumber;
  fixed_currency?: 'CNY' | 'USD' | null;
  linked_asset_ids?: string[];
  notes?: string | null;
}

export interface RatioGroupUpsertRequest {
  group_key?: string;
  name: string;
  name_cn?: string | null;
  match_asset_ids: string[];
  match_classes: string[];
  target_pct: TypedNumber;
  buy_below_pct: TypedNumber;
  sell_above_pct: TypedNumber;
  exception_low_pct?: TypedNumber;
  exception_high_pct?: TypedNumber;
  rounding_step?: TypedNumber;
  funding_source_note?: string | null;
  notes?: string | null;
}

export interface ValuationBandPosition {
  group_key: string | null;
  group_name: string | null;
  group_name_cn?: string | null;
  current_pct: number | null;
  asset_pct: number | null;
  denominator_basis: DenominatorBasis;
  target_band: {
    target_pct: number;
    buy_below_pct: number;
    sell_above_pct: number;
    exception_low_pct: number | null;
    exception_high_pct: number | null;
  } | null;
  status: RatioBandStatus | null;
  status_reason: string | null;
}
