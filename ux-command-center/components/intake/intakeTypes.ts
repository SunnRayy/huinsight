/** Types for Month-End Intake Desk (P13) and per-source freshness settings (A4). */

export interface StagedFile {
  file_id: string;
  original_filename: string;
  stored_name: string;
  size_bytes: number;
  reader_key: string;
  role: string;
  confidence: string;
  detected_by: string;
  report_date: string | null;
  suggested_filename: string | null;
  commit_filename: string | null;
  target_pattern: string | null;
  reason: string | null;
}

export interface IntakeBatch {
  batch_id: string;
  target_month: string | null;
  created_at: string;
  expires_at: string;
  sync_allowed: boolean;
  files: StagedFile[];
}

export type PreflightCheckSeverity = 'pass' | 'info' | 'warn' | 'fail';

export interface PreflightRenameEntry {
  original: string;
  commit: string;
  reader_key: string;
  role?: string;
}

export interface PreflightSummaryData {
  currency: string;
  basis: string;
  target_month: string;
  month_end: string;
  twr_scope_total: number | null;
  twr_scope_share_of_liquid_pct: number | null;
  external_flows: {
    count: number;
    net_sum: number;
    currency: string;
  } | null;
  rsu_cumulative_shares: Record<string, number>;
  filename_renames: PreflightRenameEntry[];
  projected_readers_present: string[];
  ttfund_cli_staged: boolean;
}

export interface PreflightCheck {
  check_id: string;
  category: string;
  title_key: string;
  severity: PreflightCheckSeverity;
  blocking: boolean;
  file: string | null;
  file_origin: 'staged' | 'committed' | null;
  sheet: string | null;
  row: number | null;
  cell: string | null;
  detail: string;
  fix_hint: string | null;
  data?: Record<string, unknown> | null;
}

export interface PreflightReport {
  target_month: string;
  month_end: string;
  pass_count: number;
  info_count: number;
  warn_count: number;
  fail_count: number;
  can_commit: boolean;
  requires_warning_ack: boolean;
  checks: PreflightCheck[];
}

export interface IntakeCommittedFile {
  reader_key: string;
  role: string;
  filename: string;
  path: string;
}

export interface IntakeCommitResult {
  batch_id: string;
  committed: true;
  target_month: string;
  committed_files: IntakeCommittedFile[];
  ttfund_imported: Record<string, unknown> | null;
  sync_started_at: string | null;
  sync_skipped_reason: 'sync_in_progress' | null;
}

export interface IntakeBatchRunFile {
  reader_key: string;
  role: string;
  commit_filename?: string;
  filename?: string;
  original_filename?: string;
}

export interface IntakeBatchRun {
  batch_id: string;
  target_month: string;
  file_count: number;
  files: IntakeBatchRunFile[];
  pass_count: number;
  info_count: number;
  warn_count: number;
  fail_count: number;
  warnings_acknowledged: boolean;
  checks: PreflightCheck[];
  sync_started_at: string | null;
  committed_at: string;
}

export type SourceFreshnessStatus =
  | 'disabled'
  | 'exempt'
  | 'unknown'
  | 'stale'
  | 'aging'
  | 'fresh';

export interface SourceFreshnessResult {
  reader_key: string;
  data_through: string | null;
  age_days: number | null;
  threshold_days: number;
  default_threshold_days: number;
  custom_threshold_days: number | null;
  freshness_exempt: boolean;
  stale_status: SourceFreshnessStatus;
  file_stale: boolean;
}

export interface IntakeErrorPayload {
  code?: string;
  message?: string;
  rollback_incomplete?: boolean;
  unrestored_files?: string[];
  preflight?: PreflightReport;
}

export class IntakeApiError extends Error {
  status: number;
  code?: string;
  rollback_incomplete?: boolean;
  unrestored_files?: string[];
  preflight?: PreflightReport;

  constructor(message: string, status: number, payload?: IntakeErrorPayload) {
    super(message);
    this.name = 'IntakeApiError';
    this.status = status;
    this.code = payload?.code;
    this.rollback_incomplete = payload?.rollback_incomplete;
    this.unrestored_files = payload?.unrestored_files;
    this.preflight = payload?.preflight;
  }
}
