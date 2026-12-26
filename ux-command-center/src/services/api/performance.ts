import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { readServed, withUnknownPoints } from '../servedCurrency';
import { API_BASE, ensureOk } from './base';
import type {
    HistoryItem, RiskMetrics, RiskCorrelation,
    PerformanceSummaryResponse, GainsResponse, PerformanceByClassResponse, LifetimeBridgeResponse,
    PerformanceReturns, PerformancePeriod, AttributionResult, PerformanceRiskMetrics,
    FxEffectResponse, FxEffectSeriesResponse, FxEffectPeriod, FxEffectGroupBy,
    SinceLastSyncResponse,
    MoversResponse, FlowReviewItem, FlowReviewDecision, TwrRereviewPreview, ReturnsOwnerResult, ReturnsInputsState, CnLedgerCorrection,
    LifetimeGainDrilldown, UnrealizedPnlDrilldown, XirrDrilldown, DrilldownSurface,
} from './types';

/** Owner actions return {error: {message}} with the reason on 422. */
async function ownerResult<T>(res: Response, fallback: string): Promise<T> {
    if (res.ok) return res.json();
    let message = fallback;
    try { message = (await res.json())?.error?.message || fallback; } catch { /* keep fallback */ }
    throw new Error(message);
}

export const performanceApi = {
    getFlowReview: async (): Promise<{ items: FlowReviewItem[] }> => {
        const res = await authFetch(`${API_BASE}/performance/flow-review`);
        if (!res.ok) throw new Error('Flow review request failed');
        return res.json();
    },

    saveFlowReview: async (key: string, decision: FlowReviewDecision): Promise<{ event_key: string; decision: string }> => {
        const res = await authFetch(`${API_BASE}/performance/flow-review/${encodeURIComponent(key)}`, {
            method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(decision),
        });
        if (!res.ok) throw new Error('Flow review save failed');
        return res.json();
    },

    getPerformanceHistory: async (
        period: PerformancePeriod = 'all_time',
        excludeNonBalanceable = false,
        includeNonRebalanceable?: boolean,
    ): Promise<HistoryItem[]> => {
        const params = new URLSearchParams({ period });
        if (includeNonRebalanceable !== undefined) {
            params.set('include_non_rebalanceable', String(includeNonRebalanceable));
        } else {
            params.set('exclude_non_balanceable', String(excludeNonBalanceable));
        }
        const res = await ensureOk(await authFetch(`${API_BASE}/performance/history?${params.toString()}`));
        return withUnknownPoints(res, await readServed<HistoryItem[]>(res));
    },

    /** Throws on failure — deliberately.
     *
     *  This used to return `{volatility: 0, sharpe: 0, var_95: 0, beta: 0,
     *  div_score: 0}` when the request failed, which the Risk Matrix page then
     *  rendered as five confident zeros. The page already renders "--" and a
     *  red banner when it has no metrics; it never got the chance, because a
     *  fabricated object is not falsy. A metric nobody could compute must not
     *  be displayed as a metric that came out to zero. */
    getRiskMetrics: async (includeNonRebalanceable = false): Promise<RiskMetrics> => {
        const res = await authFetch(`${API_BASE}/risk/metrics?include_non_rebalanceable=${includeNonRebalanceable}`);
        if (!res.ok) throw new Error(i18n.t('errors:risk.metrics'));
        return readServed(res);
    },

    /** Throws on failure, for the same reason. An empty `assets` array is a
     *  legitimate answer ("not enough shared history to correlate") and the
     *  page distinguishes it from both loading and failure — but it must mean
     *  that, and not double as the silent shape of a dead request. */
    getRiskCorrelation: async (level: 'top' | 'sub' = 'top', includeNonRebalanceable = false): Promise<RiskCorrelation> => {
        const res = await authFetch(`${API_BASE}/risk/correlation?level=${level}&include_non_rebalanceable=${includeNonRebalanceable}`);
        if (!res.ok) throw new Error(i18n.t('errors:risk.correlation'));
        return readServed(res);
    },

    getPerformanceSummary: async (
        period: PerformancePeriod = 'all_time',
        excludeNonBalanceable = false,
        includeNonRebalanceable?: boolean,
    ): Promise<PerformanceSummaryResponse> => {
        const params = new URLSearchParams({ period });
        if (includeNonRebalanceable !== undefined) {
            params.set('include_non_rebalanceable', String(includeNonRebalanceable));
        } else {
            params.set('exclude_non_balanceable', String(excludeNonBalanceable));
        }
        const res = await authFetch(`${API_BASE}/performance/summary?${params.toString()}`);
        if (!res.ok) throw new Error(i18n.t('errors:performance.summary'));
        return readServed(res);
    },

    getCnLedgerCorrections: async (): Promise<{ items: CnLedgerCorrection[]; count: number }> =>
        ownerResult(await authFetch(`${API_BASE}/data-sources/cn-ledger-corrections`), i18n.t('errors:performance.ownerAction')),

    /** `replacements`: old row id → the candidate the owner chose, for each `needs_choice` row (B32). */
    archiveCnLedgerCorrections: async (transactionIds: number[], replacements?: Record<number, number>): Promise<{ archived: number }> =>
        ownerResult(await authFetch(`${API_BASE}/data-sources/cn-ledger-corrections/archive`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(replacements ? { transaction_ids: transactionIds, replacements } : { transaction_ids: transactionIds }),
        }), i18n.t('errors:performance.ownerAction')),

    getReturnsInputs: async (): Promise<ReturnsInputsState> =>
        ownerResult(await authFetch(`${API_BASE}/performance/returns-inputs`), i18n.t('errors:performance.ownerAction')),

    getTwrRereview: async (): Promise<TwrRereviewPreview> =>
        ownerResult(await authFetch(`${API_BASE}/performance/twr-rereview`), i18n.t('errors:performance.ownerAction')),

    applyTwrRereview: async (reviewer: string, evidenceRef: string): Promise<ReturnsOwnerResult> =>
        ownerResult(await authFetch(`${API_BASE}/performance/twr-rereview`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ reviewer, evidence_ref: evidenceRef }),
        }), i18n.t('errors:performance.ownerAction')),

    importTtfundPull: async (file: File): Promise<ReturnsOwnerResult> => {
        const form = new FormData();
        form.append('file', file);
        return ownerResult(await authFetch(`${API_BASE}/performance/ttfund-cli-import`, { method: 'POST', body: form }),
            i18n.t('errors:performance.ownerAction'));
    },

    attestTtfund: async (coveredFrom: string, coveredTo: string, note: string): Promise<ReturnsOwnerResult> =>
        ownerResult(await authFetch(`${API_BASE}/performance/ttfund-attestation`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ covered_from: coveredFrom, covered_to: coveredTo, note }),
        }), i18n.t('errors:performance.ownerAction')),

    getLifetimeBridge: async (includeNonRebalanceable = false): Promise<LifetimeBridgeResponse> => {
        const res = await authFetch(`${API_BASE}/performance/lifetime-bridge?include_non_rebalanceable=${includeNonRebalanceable}`);
        if (!res.ok) throw new Error(i18n.t('errors:performance.lifetimeBridge'));
        return readServed(res);
    },

    /** GET /performance/fx-effect — docs/api-specs/fx-effect.md A3. Read-only. */
    getFxEffect: async (period: FxEffectPeriod = 'all', groupBy: FxEffectGroupBy = 'total'): Promise<FxEffectResponse> => {
        const res = await authFetch(`${API_BASE}/performance/fx-effect?period=${period}&group_by=${groupBy}`);
        if (!res.ok) throw new Error(i18n.t('errors:performance.fxEffect'));
        return readServed(res);
    },

    /** GET /performance/since-last-sync — docs/api-specs/since-last-sync.md A1. */
    getSinceLastSync: async (includeNonRebalanceable = false): Promise<SinceLastSyncResponse> => {
        const res = await authFetch(`${API_BASE}/performance/since-last-sync?include_non_rebalanceable=${includeNonRebalanceable}`);
        if (!res.ok) throw new Error(i18n.t('errors:performance.sinceLastSync'));
        return readServed(res);
    },

    /** GET /performance/fx-effect/series — docs/api-specs/fx-effect.md A5/A9.6. */
    getFxEffectSeries: async (months = 12): Promise<FxEffectSeriesResponse> => {
        const res = await authFetch(`${API_BASE}/performance/fx-effect/series?months=${months}`);
        if (!res.ok) throw new Error(i18n.t('errors:performance.fxEffect'));
        return readServed(res);
    },

    getGainsAnalysis: async (
        period: PerformancePeriod = 'all_time',
        excludeNonBalanceable = false,
        includeNonRebalanceable?: boolean,
    ): Promise<GainsResponse> => {
        const params = new URLSearchParams({ period });
        if (includeNonRebalanceable !== undefined) {
            params.set('include_non_rebalanceable', String(includeNonRebalanceable));
        } else {
            params.set('exclude_non_balanceable', String(excludeNonBalanceable));
        }
        const res = await authFetch(`${API_BASE}/performance/gains?${params.toString()}`);
        if (!res.ok) throw new Error(i18n.t('errors:performance.gainsAnalysis'));
        return readServed(res);
    },

    getPerformanceByClass: async (
        period: PerformancePeriod = 'all_time',
        excludeNonBalanceable = false,
        includeNonRebalanceable?: boolean,
    ): Promise<PerformanceByClassResponse> => {
        const params = new URLSearchParams({ period });
        if (includeNonRebalanceable !== undefined) {
            params.set('include_non_rebalanceable', String(includeNonRebalanceable));
        } else {
            params.set('exclude_non_balanceable', String(excludeNonBalanceable));
        }
        const res = await authFetch(`${API_BASE}/performance/by-class?${params.toString()}`);
        if (!res.ok) throw new Error(i18n.t('errors:performance.byClass'));
        return readServed(res);
    },

    getReturns: async (
        period: PerformancePeriod = 'all_time',
        excludeNonBalanceable = false,
        includeNonRebalanceable?: boolean,
    ): Promise<PerformanceReturns> => {
        const params = new URLSearchParams({ period });
        if (includeNonRebalanceable !== undefined) {
            params.set('include_non_rebalanceable', String(includeNonRebalanceable));
        } else {
            params.set('exclude_non_balanceable', String(excludeNonBalanceable));
        }
        const res = await authFetch(`${API_BASE}/performance/returns?${params.toString()}`);
        if (!res.ok) throw new Error(`Performance returns request failed (${res.status})`);
        return readServed(res);
    },

    getAttribution: async (period?: string, includeNonRebalanceable?: boolean): Promise<AttributionResult | null> => {
        const params = new URLSearchParams();
        if (period) params.set('period', period);
        if (includeNonRebalanceable !== undefined) {
            params.set('include_non_rebalanceable', String(includeNonRebalanceable));
        }
        const res = await ensureOk(await authFetch(`${API_BASE}/performance/attribution?${params.toString()}`));
        const data = await readServed<AttributionResult | { error: string }>(res);
        return 'error' in data ? null : data; // 200 {error}: too little data (a failure is a 5xx)
    },

    getPerformanceRiskMetrics: async (period?: string, includeNonRebalanceable?: boolean): Promise<PerformanceRiskMetrics> => {
        const params = new URLSearchParams();
        if (period) params.set('period', period);
        if (includeNonRebalanceable !== undefined) {
            params.set('include_non_rebalanceable', String(includeNonRebalanceable));
        }
        const res = await ensureOk(await authFetch(`${API_BASE}/performance/risk-metrics?${params.toString()}`));
        return readServed(res);
    },

    /**
     * GET /performance/movers — price-driven movement over a selectable window.
     * @param window  "7d"|"30d"|"3m"|"6m"|"12m"
     * @param level   "asset"|"sub_class"|"top_class" (default "asset")
     * @param limit   max rows (1-50, default 10)
     */
    getMovers: async (
        window: string = '30d',
        level: string = 'asset',
        limit: number = 10,
    ): Promise<MoversResponse> => {
        const params = new URLSearchParams({ window, level, limit: String(limit) });
        const res = await authFetch(`${API_BASE}/performance/movers?${params.toString()}`);
        if (!res.ok) throw new Error(i18n.t('errors:performance.movers', { status: res.status }));
        return readServed(res);
    },

    getLifetimeGainDrilldown: async (
        period: PerformancePeriod = 'all_time',
        includeNonRebalanceable = false,
    ): Promise<LifetimeGainDrilldown> => {
        const params = new URLSearchParams({
            period,
            include_non_rebalanceable: String(includeNonRebalanceable),
        });
        const res = await ensureOk(await authFetch(`${API_BASE}/performance/drilldown/lifetime-gain?${params.toString()}`));
        return readServed(res);
    },

    getUnrealizedPnlDrilldown: async (
        period: PerformancePeriod = 'all_time',
        includeNonRebalanceable = false,
    ): Promise<UnrealizedPnlDrilldown> => {
        const params = new URLSearchParams({
            period,
            include_non_rebalanceable: String(includeNonRebalanceable),
        });
        const res = await ensureOk(await authFetch(`${API_BASE}/performance/drilldown/unrealized-pnl?${params.toString()}`));
        return readServed(res);
    },

    getXirrDrilldown: async (
        period: PerformancePeriod = 'all_time',
        includeNonRebalanceable = false,
        surface: DrilldownSurface = 'returns',
    ): Promise<XirrDrilldown> => {
        const params = new URLSearchParams({
            period,
            include_non_rebalanceable: String(includeNonRebalanceable),
            surface,
        });
        const res = await ensureOk(await authFetch(`${API_BASE}/performance/drilldown/xirr?${params.toString()}`));
        return readServed(res);
    },
};
