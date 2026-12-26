/** API client for Phase 2B Monthly-Check Cockpit (docs/api-specs/monthly-check-cockpit.md Section A). */
import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { readServed } from '../servedCurrency';
import { API_BASE, safeReadError } from './base';
import type { MonthlyCheckResponse } from '../../../components/monthly-check/monthlyCheckTypes';

const BARE_CODE = /^[A-Za-z0-9]+(_[A-Za-z0-9]+)+$/;
const TRANSIENT_ERROR_CODES = new Set(['ERR_DB_LOCKED', 'ERR_TRANSIENT_DB', 'ERR_SERVICE_UNAVAILABLE']);

async function monthlyCheckErrorText(res: Response, fallback: string): Promise<string> {
  const body = await res.clone().json().catch(() => null) as {
    detail?: unknown;
    error?: { code?: unknown; message?: unknown };
  } | null;
  const errCode = typeof body?.error?.code === 'string' ? body.error.code : '';
  if (res.status === 503 || TRANSIENT_ERROR_CODES.has(errCode)) {
    return i18n.t('errors:monthlyCheck.transientLock');
  }
  const msg = typeof body?.error?.message === 'string' ? body.error.message.trim() : '';
  if (msg && !BARE_CODE.test(msg)) {
    return `${fallback}: ${msg}`;
  }
  const reason = await safeReadError(res, `HTTP ${res.status}`);
  return BARE_CODE.test(reason) ? fallback : `${fallback}: ${reason}`;
}

export const monthlyCheckApi = {
  /** Tier A money endpoint: returns the 5-section monthly-check cockpit snapshot tagged with served currency. */
  getMonthlyCheckSnapshot: async (): Promise<MonthlyCheckResponse> => {
    const fallback = i18n.t('errors:monthlyCheck.load');
    let res: Response;
    try {
      res = await authFetch(`${API_BASE}/monthly-check`, { method: 'GET' });
    } catch (err) {
      console.error('Monthly check request GET /monthly-check failed:', err);
      throw new Error(`${fallback}: ${i18n.t('errors:monthlyCheck.noAnswer')}`);
    }
    if (!res.ok) {
      throw new Error(await monthlyCheckErrorText(res, fallback));
    }
    return readServed<MonthlyCheckResponse>(res);
  },
};
