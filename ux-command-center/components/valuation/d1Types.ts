/** Shapes of docs/api-specs/valuation-d1-engine.md, Section A. The page calculates none of these figures. */

export type D1SeriesKey =
  | 'csi_000300' | 'csi_000905' | 'csi_000016' | 'csi_931139' | 'csi_000510'
  | 'hsi_official' | 'hsi_danjuan';

export type D1VetoGate = 'pass' | 'vetoed' | 'incomplete';
export type D1UnusableReason = 'series_gap' | 'official_mismatch';
export type D1NotInUseReason = 'no_value' | 'auto_expired' | 'manual_expired' | D1UnusableReason;
export type D1RecheckReason = 'near_line' | 'gap_band' | 'auto_manual_split';

export type D1ErrorCode =
  | 'rate_limited' | 'timeout' | 'network_error' | 'http_error' | 'bad_payload' | 'no_pe_rows'
  | 'series_gap' | 'series_shrunk' | 'official_mismatch' | 'budget_exhausted' | 'internal_error';

export interface D1VetoRule {
  line: number;
  vetoed_when?: string;
  sources_required?: number;
}

/** Only the parts of `method` the page shows. The API sends the ladder and the veto rules too. */
export interface D1Method {
  decision_lines: number[];
  near_pp: number;
  veto_rules?: {
    csi: D1VetoRule;
    hsi: D1VetoRule;
  };
}

export interface D1Calendar {
  calendar_source: 'csi300' | 'csi300_stored' | 'majority';
  dropped_dates: string[];
  missing_dates: string[];
}

export interface D1AutoValue {
  pe_ttm: number;
  percentile: number;
  as_of_date: string;
  age_days: number;
  max_age_days: number;
  is_expired: boolean;
  window_start: string;
  window_end: string;
  first_date: string;
  sample_count: number;
  count_le: number;
  actual_years: number;
  is_short_history: boolean;
  history_status: 'full' | 'short_history';
  near_decision_lines: number[];
  data_source: string;
  latest_point_source: string;
  frequency: 'daily' | 'weekly' | 'monthly';
  gap_missing_days: number;
  uncertainty_band: [number, number] | null;
  unusable_reason: D1UnusableReason | null;
  calendar: D1Calendar | null;
  fetched_at: string | null;
}

export interface D1ManualValue {
  pe_ttm: number;
  percentile: number;
  as_of_date: string;
  age_days: number;
  is_expired: boolean;
  near_decision_lines: number[];
  source_label: string;
  notes: string | null;
  updated_at: string | null;
}

export interface D1LastAttempt {
  status: 'ok' | 'partial' | 'failed' | 'never';
  error_code: D1ErrorCode | null;
  attempted_at: string | null;
}

export interface D1Reading {
  series_key: D1SeriesKey;
  code: string;
  name: string;
  name_cn: string;
  in_use: 'auto' | 'manual' | null;
  is_manual: boolean;
  not_in_use_reason: D1NotInUseReason | null;
  needs_recheck: boolean;
  recheck_reasons: D1RecheckReason[];
  auto: D1AutoValue | null;
  manual: D1ManualValue | null;
  max_age_days: number;
  last_attempt: D1LastAttempt;
}

export interface D1CsiRow extends D1Reading {
  veto_gate: D1VetoGate;
  dca_multiplier: number | null;
  dca_reason: 'short_history' | 'no_usable_value' | null;
}

export interface D1HsiSource extends D1Reading {
  at_or_above_veto_line: boolean | null;
}

export interface D1HsiBlock {
  sources: D1HsiSource[];
  veto_gate: D1VetoGate;
  uses_manual: boolean;
  dca_pause: boolean | null;
}

export interface D1PanelData {
  evaluated_for: string;
  method: D1Method;
  csi: D1CsiRow[];
  hsi: D1HsiBlock;
}

export type D1RefreshTarget = 'csindex' | 'hsi' | 'anchors';

export interface D1RefreshRequest {
  force_refresh?: boolean;
  targets?: D1RefreshTarget[];
}

export interface D1RefreshRow {
  key: string;
  outcome: 'refreshed' | 'failed' | 'skipped_today' | 'skipped_recent' | 'skipped_not_configured';
  as_of_date: string | null;
  error_code: D1ErrorCode | null;
}

export interface D1RefreshResponse {
  status: 'ok' | 'partial' | 'skipped';
  forced: boolean;
  started_at: string;
  finished_at: string;
  results: D1RefreshRow[];
}

/** Numbers go out as numbers. Text that is not a number goes out as typed, so the server refuses it with a
 *  code the page can show instead of the page dropping it. */
export type TypedNumber = number | string | null;

export interface D1ManualOverrideRequest {
  pe_ttm: TypedNumber;
  percentile: TypedNumber;
  as_of_date: string | null;
  source_label: string;
  notes: string | null;
}

export interface D1ManualClearResponse {
  source_key: string;
  cleared: boolean;
  removed: number;
  remaining: number;
}

export type AnchorMetric = 'pb_ratio';
export type AnchorStatus = 'below_recovery' | 'neutral' | 'near_invalidation' | 'invalidated';

export interface AnchorDistance {
  distance_pct: number;
  target_price: number;
}

export interface AnchorDenominator {
  value: number;
  as_of: string | null;
  source: 'manual' | 'yfinance';
  share_class_ratio: number;
  is_stale: boolean;
  sec_check: 'verified' | 'mismatch' | 'unavailable' | 'not_applicable';
}

export interface ValuationAnchor {
  ticker: string;
  metric: AnchorMetric;
  invalidation_threshold: number | null;
  recovery_threshold: number | null;
  historical_median: number | null;
  manual_denominator: number | null;
  denominator_as_of: string | null;
  notes: string | null;
  current_value: number | null;
  price: number | null;
  /** null until the first anchors refresh. */
  price_currency: string | null;
  price_date: string | null;
  price_source: 'market_daily' | 'yfinance' | null;
  price_is_stale: boolean;
  denominator: AnchorDenominator | null;
  invalidation: AnchorDistance | null;
  recovery: AnchorDistance | null;
  status: AnchorStatus | null;
  status_reason:
    | 'thresholds_not_set' | 'price_missing' | 'denominator_missing' | 'denominator_mismatch' | 'currency_mismatch'
    | null;
  last_attempt: { status: 'ok' | 'failed' | 'never'; error_code: D1ErrorCode | null; attempted_at: string | null };
}

/** All six settings: PUT replaces them together, so one left out would be erased. */
export interface AnchorSettingsRequest {
  invalidation_threshold: TypedNumber;
  recovery_threshold: TypedNumber;
  historical_median: TypedNumber;
  manual_denominator: TypedNumber;
  denominator_as_of: string | null;
  notes: string | null;
}
