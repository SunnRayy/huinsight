import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import type {
    AnchorMetric, AnchorSettingsRequest, D1ManualClearResponse, D1ManualOverrideRequest, D1PanelData, D1Reading,
    D1RefreshRequest, D1RefreshResponse, D1SeriesKey, ValuationAnchor,
} from '../../../components/valuation/d1Types';
import { API_BASE, ensureOk, safeReadError } from './base';

// ── D1 errors (docs/api-specs/valuation-d1-engine.md A6) ─────────────────────

/** Every `detail` code a D1 route sends. Each has its text under `errors:valuation.d1`. */
const D1_DETAIL_CODES = new Set([
    'unknown_source', 'anchor_not_found', 'end_date_out_of_range', 'refresh_target_invalid', 'clear_scope_invalid',
    'override_value_invalid', 'override_date_out_of_range', 'override_label_invalid', 'notes_too_long',
    'anchor_metric_unsupported', 'anchor_lines_invalid', 'anchor_denominator_incomplete', 'anchor_ticker_invalid',
]);
const BARE_CODE = /^[A-Za-z0-9]+(_[A-Za-z0-9]+)+$/;
/** The wait between two runs of one source. A longer `Retry-After` can only be the daily limit. */
const D1_COOLDOWN_SECONDS = 60;

function d1WaitText(code: string, res: Response): string {
    const seconds = Number(res.headers.get('Retry-After'));
    if (!(seconds > 0)) return i18n.t('errors:valuation.d1.retryLater');
    if (code === 'd1_refresh_in_progress') return i18n.t('errors:valuation.d1.d1_refresh_in_progress', { seconds });
    if (seconds <= D1_COOLDOWN_SECONDS) return i18n.t('errors:valuation.d1.d1_refresh_rate_limited', { seconds });
    return i18n.t('errors:valuation.d1.d1_refresh_daily_limit', { seconds, hours: Math.ceil(seconds / 3600) });
}

/** Why a D1 request failed, in the user's language. A code without a text gives `fallback`, never the code. */
async function d1ErrorText(res: Response, fallback: string): Promise<string> {
    const body = await res.clone().json().catch(() => null) as { detail?: unknown; error?: { code?: string } } | null;
    const code = typeof body?.detail === 'string' ? body.detail : '';
    if (code === 'd1_refresh_in_progress' || code === 'd1_refresh_rate_limited') return d1WaitText(code, res);
    if (D1_DETAIL_CODES.has(code)) return i18n.t(`errors:valuation.d1.${code}`);
    if (body?.error?.code === 'ERR_VALUATION_D1_REFRESH') return i18n.t('errors:valuation.d1.allFailed');
    const reason = await safeReadError(res, `HTTP ${res.status}`);
    return BARE_CODE.test(reason) ? fallback : `${fallback}: ${reason}`;
}

export class ValuationRefreshError extends Error {
    constructor(message: string, public readonly status: number) {
        super(message);
        this.name = 'ValuationRefreshError';
    }
}

type D1Action = 'load' | 'loadAnchors' | 'refresh' | 'saveManual' | 'clearManual' | 'saveAnchor' | 'deleteAnchor';

async function d1Request<T>(path: string, action: D1Action, method = 'GET', body?: object): Promise<T> {
    const fallback = i18n.t(`errors:valuation.d1.${action}`);
    const init: RequestInit = body
        ? { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
        : { method };
    let res: Response;
    try {
        res = await authFetch(`${API_BASE}/valuation${path}`, init);
    } catch (err) {
        console.error(`D1 request ${method} ${path} got no answer:`, err);
        throw new Error(`${fallback}: ${i18n.t('errors:valuation.d1.noAnswer')}`);
    }
    if (!res.ok) throw new ValuationRefreshError(await d1ErrorText(res, fallback), res.status);
    return res.json();
}

const anchorPath = (ticker: string, metric: AnchorMetric) => `/anchors/${encodeURIComponent(ticker)}/${metric}`;

export const valuationApi = {
    // ── Valuation API ─────────────────────────────────────────────────────────

    getValuationSnapshots: async (): Promise<any[]> => {
        const res = await ensureOk(await authFetch(`${API_BASE}/valuation/snapshot/latest`));
        return res.json();
    },

    getValuationHistory: async (ticker: string, days = 365): Promise<any[]> => {
        const res = await authFetch(`${API_BASE}/valuation/snapshot/history?ticker=${encodeURIComponent(ticker)}&days=${days}`);
        if (!res.ok) throw new Error(i18n.t('errors:valuation.history', { ticker }));
        return res.json();
    },

    triggerValuationRefresh: async (): Promise<{ status: string; refreshed_count: number; failed: any[] }> => {
        const res = await authFetch(`${API_BASE}/valuation/refresh`, { method: 'POST' });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new ValuationRefreshError(
                errorData?.detail || i18n.t('errors:valuation.refresh', { status: res.status }),
                res.status,
            );
        }
        return res.json();
    },

    getValuationReference: async (): Promise<any[]> => {
        const res = await ensureOk(await authFetch(`${API_BASE}/valuation/reference`));
        return res.json();
    },

    updateValuationReference: async (
        ticker: string,
        metric: string,
        body: { low_threshold: number; high_threshold: number; historical_mean?: number | null; rate_sensitive?: boolean; notes?: string | null }
    ): Promise<{ ticker: string; metric: string; status: string }> => {
        const res = await authFetch(`${API_BASE}/valuation/reference/${encodeURIComponent(ticker)}/${encodeURIComponent(metric)}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail || i18n.t('errors:valuation.updateReference', { status: res.status }));
        }
        return res.json();
    },

    getValuationMacro: async (): Promise<{ us10y: number; rate_adjustment_factor: number; source: string; fallback_used: boolean; usd_cny?: number | null; usd_cny_date?: string | null; usd_cny_source?: string | null; usd_cny_fallback?: boolean }> => {
        const res = await ensureOk(await authFetch(`${API_BASE}/valuation/macro`));
        return res.json();
    },

    getValuationWatchlist: async (): Promise<Array<{
        ticker: string;
        display_name: string;
        asset_type: string;
        note: string | null;
        added_at: string;
    }>> => {
        const res = await authFetch(`${API_BASE}/valuation/watchlist`);
        if (!res.ok) throw new Error(i18n.t('errors:valuation.getWatchlist', { status: res.status }));
        return res.json();
    },

    addValuationWatchlist: async (item: {
        ticker: string;
        display_name: string;
        asset_type: string;
        note?: string;
    }): Promise<{ ticker: string; status: string; backfill_status: string }> => {
        const res = await authFetch(`${API_BASE}/valuation/watchlist`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(item),
        });
        if (!res.ok) {
            const err = await res.json().catch(() => null);
            throw new Error(err?.detail || i18n.t('errors:valuation.addWatchlist', { status: res.status }));
        }
        return res.json();
    },

    deleteValuationWatchlist: async (ticker: string): Promise<{ ticker: string; status: string }> => {
        const res = await authFetch(`${API_BASE}/valuation/watchlist/${encodeURIComponent(ticker)}`, { method: 'DELETE' });
        if (!res.ok) throw new Error(i18n.t('errors:valuation.deleteWatchlist', { status: res.status }));
        return res.json();
    },

    // ── D1 percentiles and valuation anchors ──────────────────────────────────

    getValuationD1: (): Promise<D1PanelData> => d1Request('/d1', 'load'),

    /** Answers when the run is done, which can take minutes. */
    refreshValuationD1: (body: D1RefreshRequest = {}): Promise<D1RefreshResponse> =>
        d1Request('/d1/refresh', 'refresh', 'POST', body),

    putD1ManualOverride: (key: D1SeriesKey, body: D1ManualOverrideRequest): Promise<D1Reading> =>
        d1Request(`/d1/manual-override/${key}`, 'saveManual', 'PUT', body),

    /** Clears the latest manual value. `remaining` counts the older ones still stored. */
    deleteD1ManualOverride: (key: D1SeriesKey): Promise<D1ManualClearResponse> =>
        d1Request(`/d1/manual-override/${key}`, 'clearManual', 'DELETE'),

    getValuationAnchors: async (): Promise<ValuationAnchor[]> =>
        (await d1Request<{ anchors: ValuationAnchor[] }>('/anchors', 'loadAnchors')).anchors,

    putValuationAnchor: (ticker: string, metric: AnchorMetric, body: AnchorSettingsRequest): Promise<ValuationAnchor> =>
        d1Request(anchorPath(ticker, metric), 'saveAnchor', 'PUT', body),

    deleteValuationAnchor: (ticker: string, metric: AnchorMetric): Promise<{ deleted: boolean }> =>
        d1Request(anchorPath(ticker, metric), 'deleteAnchor', 'DELETE'),
};
