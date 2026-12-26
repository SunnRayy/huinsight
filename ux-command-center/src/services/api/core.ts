import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { readServed } from '../servedCurrency';
import { API_BASE, ensureOk } from './base';
import type {
    AssetSearchResult, CreateTradeRequest, TradeLogEntry,
    ProcessChecksResponse, UpdateProcessChecksRequest,
    KPI, AuditLog, AuditSummary,
} from './types';

export const coreApi = {
    searchAssets: async (q: string): Promise<{ assets: AssetSearchResult[] }> => {
        if (q.length < 2) return { assets: [] };
        const res = await authFetch(`${API_BASE}/ai-advisor/assets/search?q=${encodeURIComponent(q)}`);
        if (!res.ok) throw new Error(i18n.t('errors:core.searchAssets'));
        return res.json();
    },

    createTrade: async (trade: CreateTradeRequest): Promise<TradeLogEntry> => {
        const res = await authFetch(`${API_BASE}/ai-advisor/trades`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(trade),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail?.message || errorData?.detail || i18n.t('errors:core.createTrade'));
        }
        return res.json();
    },

    listTrades: async (limit = 50): Promise<{ trades: TradeLogEntry[] }> => {
        const res = await authFetch(`${API_BASE}/ai-advisor/trades?limit=${limit}`);
        if (!res.ok) throw new Error(i18n.t('errors:core.listTrades'));
        return res.json();
    },

    deleteTrade: async (id: number): Promise<void> => {
        const res = await authFetch(`${API_BASE}/ai-advisor/trades/${id}`, { method: 'DELETE' });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail || i18n.t('errors:core.deleteTrade', { id }));
        }
    },

    updateProcessChecks: async (
        id: number,
        body: UpdateProcessChecksRequest,
    ): Promise<ProcessChecksResponse> => {
        const res = await authFetch(`${API_BASE}/ai-advisor/trades/${id}/process-checks`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail || i18n.t('errors:core.updateProcessChecks'));
        }
        return res.json();
    },

    getKPI: async (includeNonRebalanceable = false): Promise<KPI> => {
        const res = await authFetch(`${API_BASE}/dashboard/kpi?include_non_rebalanceable=${includeNonRebalanceable}`);
        if (!res.ok) throw new Error(i18n.t('errors:core.kpi'));
        return readServed(res);
    },

    getAuditLogs: async (limit = 50): Promise<AuditLog[]> => {
        const res = await authFetch(`${API_BASE}/audit/logs?limit=${limit}`);
        if (!res.ok) throw new Error(i18n.t('errors:core.auditLogs'));
        return res.json();
    },

    getAuditSummary: async (): Promise<AuditSummary> => {
        // An HTTP failure is an error, never "never synced" (B60). The route still answers 200 with zeros when
        // its own query fails (backlog B65).
        const res = await ensureOk(await authFetch(`${API_BASE}/audit/summary`));
        return res.json();
    },

    getInsights: async (): Promise<any[]> => {
        const res = await authFetch(`${API_BASE}/insights`);
        if (!res.ok) throw new Error(i18n.t('errors:core.insights', { status: res.status }));
        return res.json();
    },

    startSync: async (): Promise<{ status: string }> => {
        const res = await authFetch(`${API_BASE}/sync/start`, { method: 'POST' });
        if (!res.ok) throw new Error(i18n.t('errors:core.startSync'));
        return res.json();
    },
};
