/** API client for Phase 3B Strategy Import Confirmation Desk & Model Chain Health Check (docs/api-specs/memo-import-and-ai-runs.md). */
import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { API_BASE, LLM_NOT_CONFIGURED } from './base';
import type { AIRunMeta, AIRunUsage } from './types';

export type { AIRunMeta, AIRunUsage };

export type ProposalEntityType =
  | 'emergency_fund' | 'ratio_group' | 'valuation_anchor' | 'obligation'
  | 'cash_earmark' | 'asset_thesis' | 'deviation_exemption';
export type ProposalSourceType = 'mcp_agent' | 'memo_markdown' | 'json_import';
export type ProposalBatchStatus = 'pending_review' | 'partially_applied' | 'applied' | 'discarded' | 'undone';
export type ProposalDiffAction = 'create' | 'update' | 'duplicate_skip' | 'conflict';
export type ProposalItemStatus = 'pending_review' | 'applied' | 'skipped' | 'discarded' | 'failed' | 'undone';

export interface ProposalFieldDiff { field: string; before: unknown; after: unknown }

export interface AppliedEntityRef {
  entity_type: ProposalEntityType;
  action: 'create' | 'update';
  primary_key: Record<string, string | number>;
  applied_updated_at: string | null;
  post_apply_hash: string;
  post_apply_snapshot: Record<string, unknown>;
}

export interface ProposalItemDetail {
  id: number;
  item_index: number;
  entity_type: ProposalEntityType;
  target_key: string | null;
  diff_action: ProposalDiffAction;
  existing_snapshot: Record<string, unknown> | null;
  field_diffs: ProposalFieldDiff[];
  payload: Record<string, unknown>;
  validation_errors: string[];
  warnings?: string[];
  source_excerpt: string | null;
  source_file: string | null;
  selected: boolean;
  status: ProposalItemStatus;
  applied_entity_ref: AppliedEntityRef | null;
  error_code: string | null;
  applied_at: string | null;
  undone_at: string | null;
}

export interface ProposalBatchCounts {
  total: number;
  create: number;
  update: number;
  duplicate_skip: number;
  conflict: number;
  invalid: number;
  selected: number;
}

export interface ProposalBatchSummary {
  batch_id: number;
  batch_key: string;
  source_type: ProposalSourceType;
  source_label: string;
  source_memo_id: number | null;
  source_memo_ids: number[];
  summary: string | null;
  status: ProposalBatchStatus;
  counts: ProposalBatchCounts;
  run_meta: AIRunMeta | null;
  can_undo: boolean;
  created_at: string;
  updated_at: string;
  reviewed_at: string | null;
  applied_at: string | null;
  undone_at: string | null;
  discard_reason: string | null;
}

export interface ProposalCandidateAsset {
  asset_id: string;
  asset_name: string;
  asset_class: string | null;
  asset_class_cn: string | null;
  is_held: boolean;
}

export interface ProposalBatchDetail extends ProposalBatchSummary {
  review_token: string;
  items: ProposalItemDetail[];
  warnings: string[];
  candidate_assets?: ProposalCandidateAsset[];
}

export interface ProposalBatchListResponse {
  pending_count: number;
  batches: ProposalBatchSummary[];
}

export interface MemoParseFileInput { filename: string; content: string; memo_date?: string | null }

export interface MemoParseRequest {
  files: MemoParseFileInput[];
  source_label?: string | null;
  archive_memos?: boolean;
  language?: 'en' | 'zh-CN' | null;
}

export interface MemoParseResponse extends ProposalBatchDetail {
  archived_memos: { filename: string; memo_id: number; memo_date: string; title: string; reused_existing: boolean }[];
  files_processed: { filename: string; memo_date: string; title: string; chunk_count: number; extracted_count: number }[];
  superseded_count: number;
}

export interface ProposeJsonRequest {
  source_label?: string | null;
  summary?: string | null;
  source_memo_id?: number | null;
  items: {
    entity_type: ProposalEntityType;
    payload: Record<string, unknown>;
    target_id?: number | null;
    source_excerpt?: string | null;
    source_file?: string | null;
  }[];
}

export interface PatchProposalItemRequest {
  selected?: boolean;
  payload?: Record<string, unknown>;
  target_id?: number | null;
  /** Payload fields the user changed. The server keeps the current live value for every other field. */
  edited_fields?: string[];
}

export interface PatchProposalItemResponse {
  batch_id: number;
  counts: ProposalBatchCounts;
  item: ProposalItemDetail;
  batch: ProposalBatchDetail;
}

export interface DeleteProposalItemResponse {
  batch_id: number;
  removed_item_id: number;
  batch: ProposalBatchDetail;
}

export interface ApplyBatchRequest { review_token: string; item_ids?: number[] | null }

export interface ApplyBatchResponse {
  batch: ProposalBatchDetail;
  applied_count: number;
  skipped_count: number;
  applied_refs: AppliedEntityRef[];
}

export interface UndoConflictItem {
  item_id: number;
  entity_type: ProposalEntityType;
  target_key: string | null;
  conflict_kind: 'modified_since_apply' | 'deleted_since_apply' | 'referenced_by_live_rule' | 'restores_missing_reference';
  applied_updated_at: string | null;
  live_updated_at: string | null;
  referencing_entities?: string[];
}

export interface UndoBatchRequest { force?: boolean; reason?: string | null }

export interface UndoBatchResponse {
  batch: ProposalBatchDetail;
  reverted_count: number;
  skipped_deleted_count: number;
  warnings: string[];
}

export interface ChainModelHealthStep {
  index: number;
  role: 'primary' | 'fallback';
  model: string;
  provider: string;
  model_name: string;
  channel_found: boolean;
  channel_name: string | null;
  channel_enabled: boolean;
  model_listed_on_channel: boolean;
  api_key_env: string | null;
  key_configured: boolean;
  config_status: 'ready' | 'missing_key' | 'channel_disabled' | 'unlisted_model';
  probe_status: 'not_run' | 'ok' | 'error' | 'skipped';
  probe_latency_ms: number | null;
  probe_error_type: string | null;
}

export interface RecentLLMUsageRun {
  id: number;
  report_type: string | null;
  model_used: string;
  primary_model: string | null;
  fallback_used: boolean | null;
  total_tokens: number;
  duration_ms: number | null;
  success: boolean;
  created_at: string;
}

export interface LLMChainHealthResponse {
  checked_at: string;
  live_probe: boolean;
  overall_status: 'healthy' | 'degraded' | 'unavailable';
  ready_count: number;
  total_chain_count: number;
  primary_model: string;
  chain: ChainModelHealthStep[];
  recent_runs: RecentLLMUsageRun[];
  warnings: string[];
}

export class MemoImportApiError extends Error {
  status: number;
  code?: string;
  conflicts: UndoConflictItem[];
  failedItems: unknown[];
  runMeta: AIRunMeta | null;
  warnings: string[];

  constructor(
    message: string,
    status: number,
    opts?: {
      code?: string;
      conflicts?: UndoConflictItem[];
      failedItems?: unknown[];
      runMeta?: AIRunMeta | null;
      warnings?: string[];
    },
  ) {
    super(message);
    this.name = 'MemoImportApiError';
    this.status = status;
    this.code = opts?.code;
    this.conflicts = opts?.conflicts ?? [];
    this.failedItems = opts?.failedItems ?? [];
    this.runMeta = opts?.runMeta ?? null;
    this.warnings = opts?.warnings ?? [];
  }
}

function localizeMemoErrorCode(code: string | undefined): string | null {
  if (!code) return null;
  if (code === LLM_NOT_CONFIGURED) return i18n.t('errors:aiAdvisor.llmNotConfigured');
  const key = `errors:memoImport.codes.${code}`;
  return i18n.exists(key) ? i18n.t(key) : null;
}

async function parseMemoImportError(res: Response, fallback: string): Promise<MemoImportApiError> {
  try {
    const raw = (await res.json()) as Record<string, unknown>;
    const errObj = (raw?.error && typeof raw.error === 'object' ? raw.error : null) as Record<string, unknown> | null;
    const detObj = (raw?.detail && typeof raw.detail === 'object' ? raw.detail : null) as Record<string, unknown> | null;
    const src = errObj ?? detObj ?? raw;
    const code = (typeof src?.code === 'string' && src.code) || (typeof raw?.detail === 'string' ? raw.detail : undefined);
    const conflicts = (Array.isArray(src?.conflicts) ? src.conflicts : Array.isArray(raw?.conflicts) ? raw.conflicts : []) as UndoConflictItem[];
    const failedItems = Array.isArray(src?.failed_items) ? src.failed_items : Array.isArray(raw?.failed_items) ? raw.failed_items : [];
    const runMeta = ((src?.run_meta ?? raw?.run_meta) as AIRunMeta | null) ?? null;
    const warnings = (Array.isArray(src?.warnings) ? src.warnings : Array.isArray(raw?.warnings) ? raw.warnings : []) as string[];
    const serverMsg = (typeof src?.message === 'string' && src.message) || (typeof raw?.detail === 'string' && raw.detail !== code ? raw.detail : '');
    return new MemoImportApiError(localizeMemoErrorCode(code) || serverMsg || fallback, res.status, {
      code, conflicts, failedItems, runMeta, warnings,
    });
  } catch {
    return new MemoImportApiError(fallback, res.status);
  }
}

function unwrapBatchDetail(data: ProposalBatchDetail | { batch: ProposalBatchDetail }): ProposalBatchDetail {
  return 'batch' in data && data.batch && typeof data.batch === 'object' && 'items' in data.batch
    ? data.batch
    : (data as ProposalBatchDetail);
}

const JSON_HEADERS = { 'Content-Type': 'application/json' };

async function memoJsonRequest<T>(path: string, fallbackKey: string, init?: RequestInit): Promise<T> {
  const fallback = i18n.t(fallbackKey);
  const res = await authFetch(`${API_BASE}${path}`, init);
  if (!res || typeof res.ok !== 'boolean') throw new MemoImportApiError(fallback, 0);
  if (!res.ok) throw await parseMemoImportError(res, fallback);
  return res.json() as Promise<T>;
}

export const parseMemos = (body: MemoParseRequest): Promise<MemoParseResponse> =>
  memoJsonRequest('/memo-import/parse', 'errors:memoImport.parseFailed', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ ...body, language: body.language ?? (i18n.language === 'zh-CN' ? 'zh-CN' : 'en') }),
  });

export const proposeJson = (body: ProposeJsonRequest): Promise<ProposalBatchDetail> =>
  memoJsonRequest('/memo-import/propose-json', 'errors:memoImport.proposeJsonFailed', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body),
  });

export const listProposalBatches = (status: ProposalBatchStatus | 'all' = 'pending_review', limit = 20): Promise<ProposalBatchListResponse> =>
  memoJsonRequest(`/memo-import/batches?${new URLSearchParams({ status, limit: String(limit) }).toString()}`, 'errors:memoImport.listFailed');

export const getProposalBatch = (batchId: number): Promise<ProposalBatchDetail> =>
  memoJsonRequest(`/memo-import/batches/${encodeURIComponent(String(batchId))}`, 'errors:memoImport.detailFailed');

export const patchProposalItem = (batchId: number, itemId: number, body: PatchProposalItemRequest): Promise<PatchProposalItemResponse> =>
  memoJsonRequest(`/memo-import/batches/${encodeURIComponent(String(batchId))}/items/${encodeURIComponent(String(itemId))}`, 'errors:memoImport.patchItemFailed', {
    method: 'PATCH', headers: JSON_HEADERS, body: JSON.stringify(body),
  });

export const deleteProposalItem = (batchId: number, itemId: number): Promise<DeleteProposalItemResponse> =>
  memoJsonRequest(`/memo-import/batches/${encodeURIComponent(String(batchId))}/items/${encodeURIComponent(String(itemId))}`, 'errors:memoImport.deleteItemFailed', { method: 'DELETE' });

export const bulkSelectProposalItems = async (batchId: number, selected: boolean, itemIds?: number[] | null): Promise<ProposalBatchDetail> =>
  unwrapBatchDetail(
    await memoJsonRequest<ProposalBatchDetail | { batch: ProposalBatchDetail }>(
      `/memo-import/batches/${encodeURIComponent(String(batchId))}/selection`,
      'errors:memoImport.selectionFailed',
      { method: 'PATCH', headers: JSON_HEADERS, body: JSON.stringify(itemIds ? { selected, item_ids: itemIds } : { selected }) },
    ),
  );

export const applyProposalBatch = (batchId: number, body: ApplyBatchRequest): Promise<ApplyBatchResponse> =>
  memoJsonRequest(`/memo-import/batches/${encodeURIComponent(String(batchId))}/apply`, 'errors:memoImport.applyFailed', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body),
  });

export const undoProposalBatch = (batchId: number, body: UndoBatchRequest = {}): Promise<UndoBatchResponse> =>
  memoJsonRequest(`/memo-import/batches/${encodeURIComponent(String(batchId))}/undo`, 'errors:memoImport.undoFailed', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body),
  });

export const discardProposalBatch = async (batchId: number, reason?: string | null): Promise<ProposalBatchDetail> =>
  unwrapBatchDetail(
    await memoJsonRequest<ProposalBatchDetail | { batch: ProposalBatchDetail }>(
      `/memo-import/batches/${encodeURIComponent(String(batchId))}/discard`,
      'errors:memoImport.discardFailed',
      { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ reason: reason ?? null }) },
    ),
  );

export const getLLMHealthCheck = (): Promise<LLMChainHealthResponse> =>
  memoJsonRequest('/settings/llm/health-check', 'errors:settings.llmHealthCheck');

export const runLLMHealthCheck = (liveProbe = true): Promise<LLMChainHealthResponse> =>
  memoJsonRequest('/settings/llm/health-check', 'errors:settings.llmHealthCheck', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ live_probe: liveProbe }),
  });

export const memoImportApi = {
  parseMemos, proposeJson, listProposalBatches, getProposalBatch, patchProposalItem,
  deleteProposalItem, bulkSelectProposalItems, applyProposalBatch, undoProposalBatch,
  discardProposalBatch, getLLMHealthCheck, runLLMHealthCheck,
};
