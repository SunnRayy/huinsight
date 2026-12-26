/** API client for Phase 2A Rules, Deadlines, Earmarks, Theses & Watchers (docs/api-specs/rules-and-watchers.md). */
import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { readServed } from '../servedCurrency';
import { API_BASE, safeReadError } from './base';
import type {
  AssetThesesResponse,
  AssetThesisItem,
  AssetThesisReviewRequest,
  AssetThesisWriteRequest,
  CashEarmarksResponse,
  CashEarmarkWriteRequest,
  DeviationExemptionItem,
  DeviationExemptionsResponse,
  DeviationExemptionWriteRequest,
  ObligationItem,
  ObligationsListResponse,
  ObligationTransitionRequest,
  ObligationTransitionResponse,
  ObligationWriteRequest,
  StoredCashEarmark,
  ValuationReviewItem,
  ValuationReviewsResponse,
  ValuationRulingRequest,
  ValuationScanResponse,
} from '../../../components/watchers/watcherTypes';

const WATCHER_DETAIL_CODES = new Set([
  'obligation_not_found',
  'earmark_not_found',
  'thesis_not_found',
  'exemption_not_found',
  'valuation_review_not_found',
  'obligation_invalid_transition',
  'obligation_next_cycle_exists',
  'valuation_review_already_resolved',
  'valuation_review_not_triggered',
  'valuation_review_not_due',
  'obligation_title_invalid',
  'obligation_category_invalid',
  'obligation_due_date_invalid',
  'obligation_remind_days_invalid',
  'obligation_snooze_date_invalid',
  'obligation_snooze_past_deadline',
  'obligation_recurrence_invalid',
  'obligation_recurrence_required',
  'obligation_quantity_invalid',
  'rule_bucket_invalid',
  'earmark_name_invalid',
  'earmark_purpose_invalid',
  'earmark_category_invalid',
  'earmark_mode_invalid',
  'earmark_amount_invalid',
  'earmark_currency_invalid',
  'earmark_shares_invalid',
  'earmark_asset_required',
  'earmark_asset_forbidden',
  'earmark_status_invalid',
  'thesis_asset_id_invalid',
  'thesis_summary_invalid',
  'thesis_invalidation_invalid',
  'thesis_cadence_invalid',
  'thesis_status_invalid',
  'exemption_class_invalid',
  'exemption_direction_invalid',
  'exemption_reason_invalid',
  'exemption_cap_invalid',
  'exemption_date_invalid',
  'exemption_guard_required',
  'valuation_ruling_invalid',
  'valuation_rationale_invalid',
  'valuation_review_target_required',
  'valuation_review_date_invalid',
  'valuation_recheck_step_invalid',
  'notes_too_long',
]);

const BARE_CODE = /^[A-Za-z0-9]+(_[A-Za-z0-9]+)+$/;

type WatcherAction =
  | 'loadObligations'
  | 'saveObligation'
  | 'transitionObligation'
  | 'deleteObligation'
  | 'loadEarmarks'
  | 'saveEarmark'
  | 'deleteEarmark'
  | 'loadTheses'
  | 'saveThesis'
  | 'reviewThesis'
  | 'deleteThesis'
  | 'loadExemptions'
  | 'saveExemption'
  | 'deleteExemption'
  | 'loadValuationReviews'
  | 'scanValuationReviews'
  | 'ruleValuationReview';

function encodePathSegments(raw: string): string {
  return raw.split('/').map(encodeURIComponent).join('/');
}

async function watcherErrorText(res: Response, fallback: string): Promise<string> {
  const body = await res.clone().json().catch(() => null) as { detail?: unknown; error?: { message?: unknown } } | null;
  const code = typeof body?.detail === 'string' ? body.detail : '';
  if (WATCHER_DETAIL_CODES.has(code)) return i18n.t(`errors:watchers.${code}`);
  if (typeof body?.error?.message === 'string' && body.error.message.trim()) {
    return BARE_CODE.test(body.error.message.trim()) ? fallback : `${fallback}: ${body.error.message.trim()}`;
  }
  const reason = await safeReadError(res, `HTTP ${res.status}`);
  return BARE_CODE.test(reason) ? fallback : `${fallback}: ${reason}`;
}

async function watcherRequest<T>(
  path: string,
  action: WatcherAction,
  method = 'GET',
  body?: object,
  served = false,
): Promise<T> {
  const fallback = i18n.t(`errors:watchers.${action}`);
  const init: RequestInit = body
    ? { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
    : { method };
  let res: Response;
  try {
    res = await authFetch(`${API_BASE}/watchers${path}`, init);
  } catch (err) {
    console.error(`Watchers request ${method} ${path} failed:`, err);
    throw new Error(`${fallback}: ${i18n.t('errors:watchers.noAnswer')}`);
  }
  if (!res.ok) throw new Error(await watcherErrorText(res, fallback));
  return served ? readServed<T>(res) : res.json();
}

export const watchersApi = {
  // ── Obligations ─────────────────────────────────────────────────────────
  getObligations: (status: 'active' | 'closed' | 'all' = 'active', category?: string): Promise<ObligationsListResponse> => {
    const qs = new URLSearchParams({ status });
    if (category) qs.set('category', category);
    return watcherRequest<ObligationsListResponse>(`/obligations?${qs.toString()}`, 'loadObligations');
  },

  createObligation: (body: ObligationWriteRequest): Promise<ObligationItem> =>
    watcherRequest<ObligationItem>('/obligations', 'saveObligation', 'POST', body),

  updateObligation: (id: number, body: ObligationWriteRequest): Promise<ObligationItem> =>
    watcherRequest<ObligationItem>(`/obligations/${id}`, 'saveObligation', 'PUT', body),

  transitionObligation: (id: number, body: ObligationTransitionRequest): Promise<ObligationTransitionResponse> =>
    watcherRequest<ObligationTransitionResponse>(`/obligations/${id}/transition`, 'transitionObligation', 'POST', body),

  deleteObligation: (id: number): Promise<{ id: number; deleted: boolean }> =>
    watcherRequest<{ id: number; deleted: boolean }>(`/obligations/${id}`, 'deleteObligation', 'DELETE'),

  // ── Cash Earmarks (Tier A money endpoint on GET) ────────────────────────
  getCashEarmarks: (status: 'active' | 'all' = 'active'): Promise<CashEarmarksResponse> =>
    watcherRequest<CashEarmarksResponse>(`/earmarks?status=${encodeURIComponent(status)}`, 'loadEarmarks', 'GET', undefined, true),

  createCashEarmark: (body: CashEarmarkWriteRequest): Promise<StoredCashEarmark> =>
    watcherRequest<StoredCashEarmark>('/earmarks', 'saveEarmark', 'POST', body),

  updateCashEarmark: (id: number, body: CashEarmarkWriteRequest): Promise<StoredCashEarmark> =>
    watcherRequest<StoredCashEarmark>(`/earmarks/${id}`, 'saveEarmark', 'PUT', body),

  deleteCashEarmark: (id: number): Promise<{ id: number; deleted: boolean }> =>
    watcherRequest<{ id: number; deleted: boolean }>(`/earmarks/${id}`, 'deleteEarmark', 'DELETE'),

  // ── Asset Theses ────────────────────────────────────────────────────────
  getAssetTheses: (status: 'active' | 'all' = 'active'): Promise<AssetThesesResponse> =>
    watcherRequest<AssetThesesResponse>(`/theses?status=${encodeURIComponent(status)}`, 'loadTheses'),

  upsertAssetThesis: (assetId: string, body: AssetThesisWriteRequest): Promise<AssetThesisItem> =>
    watcherRequest<AssetThesisItem>(`/theses/${encodePathSegments(assetId)}`, 'saveThesis', 'PUT', body),

  reviewAssetThesis: (assetId: string, body: AssetThesisReviewRequest = {}): Promise<AssetThesisItem> =>
    watcherRequest<AssetThesisItem>(`/theses/${encodePathSegments(assetId)}/review`, 'reviewThesis', 'POST', body),

  deleteAssetThesis: (assetId: string): Promise<{ asset_id: string; deleted: boolean }> =>
    watcherRequest<{ asset_id: string; deleted: boolean }>(`/theses/${encodePathSegments(assetId)}`, 'deleteThesis', 'DELETE'),

  // ── By-Design Deviation Exemptions ──────────────────────────────────────
  getDeviationExemptions: (activeOnly = false): Promise<DeviationExemptionsResponse> =>
    watcherRequest<DeviationExemptionsResponse>(`/exemptions?active_only=${activeOnly ? 'true' : 'false'}`, 'loadExemptions'),

  createDeviationExemption: (body: DeviationExemptionWriteRequest): Promise<DeviationExemptionItem> =>
    watcherRequest<DeviationExemptionItem>('/exemptions', 'saveExemption', 'POST', body),

  updateDeviationExemption: (id: number, body: DeviationExemptionWriteRequest): Promise<DeviationExemptionItem> =>
    watcherRequest<DeviationExemptionItem>(`/exemptions/${id}`, 'saveExemption', 'PUT', body),

  deleteDeviationExemption: (id: number): Promise<{ id: number; deleted: boolean }> =>
    watcherRequest<{ id: number; deleted: boolean }>(`/exemptions/${id}`, 'deleteExemption', 'DELETE'),

  // ── Symmetric High-Valuation Required Decisions ─────────────────────────
  getValuationReviews: (): Promise<ValuationReviewsResponse> =>
    watcherRequest<ValuationReviewsResponse>('/valuation-reviews', 'loadValuationReviews'),

  scanValuationReviews: (): Promise<ValuationScanResponse> =>
    watcherRequest<ValuationScanResponse>('/valuation-reviews/scan', 'scanValuationReviews', 'POST'),

  submitValuationRuling: (body: ValuationRulingRequest): Promise<ValuationReviewItem> =>
    watcherRequest<ValuationReviewItem>('/valuation-reviews/ruling', 'ruleValuationReview', 'POST', body),
};
