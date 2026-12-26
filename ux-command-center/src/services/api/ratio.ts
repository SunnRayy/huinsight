/** API client for Phase 1B ratio management (docs/api-specs/ratio-management.md, Section A). */
import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { readServed } from '../servedCurrency';
import { API_BASE, safeReadError } from './base';
import type {
  DenominatorConfig,
  RatioGroupConfig,
  RatioGroupUpsertRequest,
  RatioManagementStatus,
  RatioSettingsResponse,
  UpdateDenominatorRequest,
} from '../../../components/ratio/ratioTypes';

const RATIO_DETAIL_CODES = new Set([
  'ratio_group_not_found',
  'ratio_group_exists',
  'denominator_mode_invalid',
  'denominator_amount_invalid',
  'denominator_currency_invalid',
  'denominator_assets_empty',
  'ratio_group_key_invalid',
  'ratio_group_name_invalid',
  'ratio_group_match_empty',
  'ratio_group_bands_invalid',
  'ratio_group_rounding_invalid',
  'ratio_group_limit_reached',
  'notes_too_long',
]);

const BARE_CODE = /^[A-Za-z0-9]+(_[A-Za-z0-9]+)+$/;

type RatioAction = 'loadStatus' | 'loadSettings' | 'saveDenominator' | 'createGroup' | 'updateGroup' | 'deleteGroup';

async function ratioErrorText(res: Response, fallback: string): Promise<string> {
  const body = await res.clone().json().catch(() => null) as { detail?: unknown } | null;
  const code = typeof body?.detail === 'string' ? body.detail : '';
  if (RATIO_DETAIL_CODES.has(code)) return i18n.t(`errors:ratio.${code}`);
  const reason = await safeReadError(res, `HTTP ${res.status}`);
  return BARE_CODE.test(reason) ? fallback : `${fallback}: ${reason}`;
}

async function ratioRequest<T>(
  path: string,
  action: RatioAction,
  method = 'GET',
  body?: object,
  served = false,
): Promise<T> {
  const fallback = i18n.t(`errors:ratio.${action}`);
  const init: RequestInit = body
    ? { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
    : { method };
  let res: Response;
  try {
    res = await authFetch(`${API_BASE}/ratio-management${path}`, init);
  } catch (err) {
    console.error(`Ratio request ${method} ${path} failed:`, err);
    throw new Error(`${fallback}: ${i18n.t('errors:ratio.noAnswer')}`);
  }
  if (!res.ok) throw new Error(await ratioErrorText(res, fallback));
  return served ? readServed<T>(res) : res.json();
}

export const ratioApi = {
  getRatioManagementStatus: (): Promise<RatioManagementStatus> =>
    ratioRequest<RatioManagementStatus>('/status', 'loadStatus', 'GET', undefined, true),

  getRatioSettings: (): Promise<RatioSettingsResponse> =>
    ratioRequest<RatioSettingsResponse>('/settings', 'loadSettings'),

  updateRatioDenominator: (body: UpdateDenominatorRequest): Promise<DenominatorConfig> =>
    ratioRequest<DenominatorConfig>('/denominator', 'saveDenominator', 'PUT', body),

  createRatioGroup: (body: RatioGroupUpsertRequest & { group_key: string }): Promise<RatioGroupConfig> =>
    ratioRequest<RatioGroupConfig>('/groups', 'createGroup', 'POST', body),

  updateRatioGroup: (groupKey: string, body: RatioGroupUpsertRequest): Promise<RatioGroupConfig> =>
    ratioRequest<RatioGroupConfig>(`/groups/${encodeURIComponent(groupKey)}`, 'updateGroup', 'PUT', body),

  deleteRatioGroup: (groupKey: string): Promise<{ group_key: string; deleted: boolean }> =>
    ratioRequest<{ group_key: string; deleted: boolean }>(`/groups/${encodeURIComponent(groupKey)}`, 'deleteGroup', 'DELETE'),
};
