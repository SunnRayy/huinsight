import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { readServed } from '../servedCurrency';
import { API_BASE } from './base';
import type {
    SentimentResponse,
    SyncAuditSummary, SyncAuditDetail, IntegrityStatus, OnDemandAuditResult,
} from './types';

export type FxPair = 'USDCNY' | 'HKDCNY';
export type FxChangeBasis = '1m' | 'ytd' | '1y';

export interface FxRateChange {
    /** YYYY-MM-DD of the earlier row actually used. */
    from_date: string;
    from_rate: number;
    change: number;
    /** (rate / from_rate − 1) × 100; negative = the foreign currency fell. */
    change_pct: number;
}

/** GET /market/fx-rate — docs/api-specs/fx-rate.md A6. */
export interface FxRateResponse {
    /** Display form: "USD/CNY" or "HKD/CNY". */
    pair: string;
    pair_code: FxPair;
    /** CNY per unit, newest stored row; null when no row exists (never a fallback). */
    rate: number | null;
    /** YYYY-MM-DD of the row used, or null. */
    as_of: string | null;
    source: string | null;
    is_live: boolean | null;
    age_days: number | null;
    /** rate is null or age_days > 5. */
    stale: boolean;
    reason: 'no_rate_stored' | null;
    changes: Record<FxChangeBasis, FxRateChange | null>;
}

export const FxRateAPI = {
    /** Fetch today's stored USD/CNY rate (display-only conversion in Phase 1). */
    get: async (): Promise<FxRateResponse> => {
        const res = await authFetch(`${API_BASE}/market/fx-rate`);
        if (!res.ok) throw new Error(i18n.t('errors:market.fxRate'));
        return res.json();
    },
};

export const SentimentAPI = {
    getCached: async (): Promise<SentimentResponse> => {
        const res = await authFetch(`${API_BASE}/market/sentiment`);
        if (!res.ok) throw new Error(i18n.t('errors:market.fetchSentiment'));
        return res.json();
    },
    refresh: async (): Promise<SentimentResponse> => {
        const res = await authFetch(`${API_BASE}/market/sentiment/refresh`, { method: 'POST' });
        if (!res.ok) throw new Error(i18n.t('errors:market.refreshSentiment'));
        return res.json();
    },
    /** Diagnostics: which external keys are configured (server-side names only, no values). */
    diagnostics: async (): Promise<{ keys_configured: string[]; keys_missing: string[] }> => {
        const res = await authFetch(`${API_BASE}/market/sentiment/diagnostics`);
        if (!res.ok) return { keys_configured: [], keys_missing: [] };
        return res.json();
    }
};

export const ExportAPI = {
    downloadAiContext: async () => {
        const response = await authFetch(`${API_BASE}/export/ai-context`);
        if (!response.ok) throw new Error(i18n.t('errors:market.exportAiContext'));
        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `Personal_Investment_Analysis_Context_${new Date().toISOString().slice(0, 10).replace(/-/g, '')}.md`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
    }
};

export const AuditAPI = {
    getReports: async (limit = 20): Promise<{ reports: SyncAuditSummary[]; total: number }> => {
        const res = await authFetch(`${API_BASE}/audit/v2/reports?limit=${limit}`);
        if (!res.ok) throw new Error(i18n.t('errors:market.auditReports'));
        return readServed(res);
    },
    getReportDetail: async (id: string): Promise<SyncAuditDetail> => {
        const res = await authFetch(`${API_BASE}/audit/v2/reports/${id}`);
        if (!res.ok) throw new Error(i18n.t('errors:market.auditReportDetail'));
        return readServed(res);
    },
    getIntegrity: async (): Promise<IntegrityStatus> => {
        const res = await authFetch(`${API_BASE}/audit/v2/integrity`);
        if (!res.ok) throw new Error(i18n.t('errors:market.integrityChecks'));
        return readServed(res);
    },
    runOnDemandAudit: async (): Promise<OnDemandAuditResult> => {
        const res = await authFetch(`${API_BASE}/audit/v2/on-demand`, { method: 'POST' });
        if (!res.ok) throw new Error(i18n.t('errors:market.onDemandAudit'));
        return readServed(res);
    },
    getLatest: async (): Promise<SyncAuditSummary | null> => {
        const res = await authFetch(`${API_BASE}/audit/v2/latest`);
        if (!res.ok) return null;
        return readServed(res);
    },
};
