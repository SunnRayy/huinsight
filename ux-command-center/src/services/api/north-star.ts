import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { readServed } from '../servedCurrency';
import { API_BASE } from './base';
import type {
    NorthStarPanel, UnclassifiedFlow, FlowTagRequest, FlowTagResult, FlowClassifySummary,
    UnforcedError, UnforcedErrorCreate, UnforcedErrorPatch,
    MistakeProposalsResponse, MistakeProposalDismiss,
    ClassifiedFlow, BulkTagRequest, BulkTagResult, UntagRequest, UntagResult, ContributionsSummary,
    CashFlowClassification, ContributionsWindow,
} from './types';

export const northStarApi = {
    getNorthStarPanel: async (monthlyContribution: number = 0): Promise<NorthStarPanel> => {
        const res = await authFetch(`${API_BASE}/north-star/panel?monthly_contribution=${monthlyContribution}`);
        if (!res.ok) throw new Error(i18n.t('errors:northStar.panel'));
        return readServed(res);
    },

    classifyFlows: async (dryRun = false): Promise<FlowClassifySummary> => {
        const url = `${API_BASE}/north-star/flows/classify${dryRun ? '?dry_run=true' : ''}`;
        const res = await authFetch(url, { method: 'POST' });
        if (!res.ok) throw new Error(i18n.t('errors:northStar.classifyFlows'));
        return res.json();
    },

    revertFlowClassify: async (ids: number[]): Promise<{ deleted: number }> => {
        const res = await authFetch(`${API_BASE}/north-star/flows/classify/revert`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ids }),
        });
        if (!res.ok) throw new Error(i18n.t('errors:northStar.revertClassify'));
        return res.json();
    },

    getUnclassifiedFlows: async (): Promise<UnclassifiedFlow[]> => {
        const res = await authFetch(`${API_BASE}/north-star/flows/unclassified`);
        if (!res.ok) throw new Error(i18n.t('errors:northStar.unclassifiedFlows'));
        return readServed(res);
    },

    tagFlow: async (body: FlowTagRequest): Promise<FlowTagResult> => {
        const res = await authFetch(`${API_BASE}/north-star/flows/tag`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail || errorData?.error?.message || i18n.t('errors:northStar.tagFlow'));
        }
        return res.json();
    },

    getUnforcedErrors: async (): Promise<UnforcedError[]> => {
        const res = await authFetch(`${API_BASE}/north-star/unforced-errors`);
        if (!res.ok) throw new Error(i18n.t('errors:northStar.unforcedErrors'));
        return readServed(res);
    },

    createUnforcedError: async (body: UnforcedErrorCreate): Promise<UnforcedError> => {
        const res = await authFetch(`${API_BASE}/north-star/unforced-errors`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail || errorData?.error?.message || i18n.t('errors:northStar.createUnforcedError'));
        }
        return res.json();
    },

    updateUnforcedErrorCost: async (id: number, est_cost_cny: number | null): Promise<UnforcedError> => {
        const res = await authFetch(`${API_BASE}/north-star/unforced-errors/${id}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ est_cost_cny }),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail || errorData?.error?.message || i18n.t('errors:northStar.updateErrorCost'));
        }
        return res.json();
    },

    /** PATCH /north-star/unforced-errors/{id} — edit any subset of fields (mistakes-log spec). */
    updateUnforcedError: async (id: number, patch: UnforcedErrorPatch): Promise<UnforcedError> => {
        const res = await authFetch(`${API_BASE}/north-star/unforced-errors/${id}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(patch),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail || errorData?.error?.message || i18n.t('errors:northStar.updateUnforcedError'));
        }
        return res.json();
    },

    /** DELETE /north-star/unforced-errors/{id} — soft delete; undo with restoreUnforcedError. */
    deleteUnforcedError: async (id: number): Promise<UnforcedError> => {
        const res = await authFetch(`${API_BASE}/north-star/unforced-errors/${id}`, { method: 'DELETE' });
        if (!res.ok) throw new Error(i18n.t('errors:northStar.deleteUnforcedError'));
        return res.json();
    },

    /** POST /north-star/unforced-errors/{id}/restore — undo a delete. */
    restoreUnforcedError: async (id: number): Promise<UnforcedError> => {
        const res = await authFetch(`${API_BASE}/north-star/unforced-errors/${id}/restore`, { method: 'POST' });
        if (!res.ok) throw new Error(i18n.t('errors:northStar.restoreUnforcedError'));
        return res.json();
    },

    /** GET /north-star/unforced-errors/proposals — candidate entries (D7), read-only. */
    getUnforcedErrorProposals: async (): Promise<MistakeProposalsResponse> => {
        const res = await authFetch(`${API_BASE}/north-star/unforced-errors/proposals`);
        if (!res.ok) throw new Error(i18n.t('errors:northStar.unforcedErrorProposals'));
        return readServed(res);
    },

    /** POST /north-star/unforced-errors/proposals/dismiss — do not propose this again. */
    dismissUnforcedErrorProposal: async (body: MistakeProposalDismiss): Promise<{ source_type: string; source_key: string; dismissed_at: string }> => {
        const res = await authFetch(`${API_BASE}/north-star/unforced-errors/proposals/dismiss`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!res.ok) throw new Error(i18n.t('errors:northStar.dismissUnforcedErrorProposal'));
        return res.json();
    },

    /** POST /north-star/unforced-errors/proposals/restore — undo a dismissal (idempotent). */
    restoreUnforcedErrorProposal: async (body: MistakeProposalDismiss): Promise<{ source_type: string; source_key: string; restored: boolean }> => {
        const res = await authFetch(`${API_BASE}/north-star/unforced-errors/proposals/restore`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!res.ok) throw new Error(i18n.t('errors:northStar.restoreUnforcedErrorProposal'));
        return res.json();
    },

    /** GET /north-star/flows/classified?classification= — list already-tagged flows */
    getClassifiedFlows: async (classification?: CashFlowClassification): Promise<ClassifiedFlow[]> => {
        const url = classification
            ? `${API_BASE}/north-star/flows/classified?classification=${classification}`
            : `${API_BASE}/north-star/flows/classified`;
        const res = await authFetch(url);
        if (!res.ok) throw new Error(i18n.t('errors:northStar.classifiedFlows'));
        return readServed(res);
    },

    /** PUT /north-star/flows/tag/bulk — upsert-tag multiple flows */
    tagFlowsBulk: async (body: BulkTagRequest): Promise<BulkTagResult> => {
        const res = await authFetch(`${API_BASE}/north-star/flows/tag/bulk`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail || errorData?.error?.message || i18n.t('errors:northStar.bulkTagFlows'));
        }
        return res.json();
    },

    /** DELETE /north-star/flows/tag — remove tags (untag) */
    untagFlows: async (body: UntagRequest): Promise<UntagResult> => {
        const res = await authFetch(`${API_BASE}/north-star/flows/tag`, {
            method: 'DELETE',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!res.ok) {
            const errorData = await res.json().catch(() => null);
            throw new Error(errorData?.detail || errorData?.error?.message || i18n.t('errors:northStar.untagFlows'));
        }
        return res.json();
    },

    /** GET /north-star/contributions — YTD + trailing-12M contribution metrics.
     * `window` controls investment.* and rsu.* only ('12'/'36'/'all', default '12') —
     * ytd_sum/trailing_12m_sum/by_classification are always fixed trailing-12M/YTD. */
    getContributions: async (window: ContributionsWindow = '12'): Promise<ContributionsSummary> => {
        const res = await authFetch(`${API_BASE}/north-star/contributions?window_months=${window}`);
        if (!res.ok) throw new Error(i18n.t('errors:northStar.contributions'));
        return readServed(res);
    },
};
