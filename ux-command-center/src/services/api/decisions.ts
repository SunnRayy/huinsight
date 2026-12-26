import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { API_BASE } from './base';
import type {
    ByDesignDeviation, DecisionTimeline, DecisionIntelligence, DecisionAlert, StrategyMemo,
} from './types';

export const decisionsApi = {
    getDecisionsTimeline: async (limit = 50, type = 'all'): Promise<DecisionTimeline> => {
        const res = await authFetch(`${API_BASE}/decisions/timeline?limit=${limit}&type=${type}`);
        if (!res.ok) throw new Error(i18n.t('errors:decisions.timeline'));
        return res.json();
    },

    getDecisionsIntelligence: async (): Promise<DecisionIntelligence> => {
        const res = await authFetch(`${API_BASE}/decisions/intelligence`);
        if (!res.ok) throw new Error(i18n.t('errors:decisions.intelligence'));
        return res.json();
    },

    getDecisionAlerts: async (): Promise<{
        alerts: DecisionAlert[];
        by_design_deviations?: ByDesignDeviation[];
        counts: {high: number; medium: number; low: number};
        failed_checks?: string[];
    }> => {
        const res = await authFetch(`${API_BASE}/decisions/alerts`);
        if (!res.ok) throw new Error(i18n.t('errors:decisions.alerts'));
        return res.json();
    },

    getStrategyMemos: async (includeContent = false): Promise<{memos: StrategyMemo[]}> => {
        const res = await authFetch(`${API_BASE}/strategy/memos${includeContent ? '?include_content=true' : ''}`);
        if (!res.ok) throw new Error(i18n.t('errors:decisions.memos'));
        return res.json();
    },

    getStrategyMemo: async (id: number): Promise<StrategyMemo> => {
        const res = await authFetch(`${API_BASE}/strategy/memos/${id}`);
        if (!res.ok) throw new Error(i18n.t('errors:decisions.memoById', { id }));
        return res.json();
    },

    createStrategyMemo: async (content: string, memoDate?: string): Promise<StrategyMemo> => {
        const payload: Record<string, string> = { content };
        if (memoDate) payload.memo_date = memoDate;

        const res = await authFetch(`${API_BASE}/strategy/memos`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail?.message || errorData?.detail || i18n.t('errors:decisions.createMemo'));
        }
        return res.json();
    },

    updateStrategyMemo: async (id: number, updates: { content?: string; title?: string; memo_date?: string }): Promise<StrategyMemo> => {
        const res = await authFetch(`${API_BASE}/strategy/memos/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(updates),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail || i18n.t('errors:decisions.updateMemo'));
        }
        return res.json();
    },

    deleteStrategyMemo: async (id: number): Promise<void> => {
        const res = await authFetch(`${API_BASE}/strategy/memos/${id}`, { method: 'DELETE' });
        if (!res.ok) throw new Error(i18n.t('errors:decisions.deleteMemo', { id }));
    },

};
