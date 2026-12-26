import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '../test-utils';
import { Dashboard } from '../pages/Dashboard';

const apiMocks = vi.hoisted(() => ({
    getKPI: vi.fn(),
    getAuditSummary: vi.fn(),
    getPerformanceHistory: vi.fn(),
    getReturns: vi.fn(),
    getCompassAllocation: vi.fn(),
    getGainsAnalysis: vi.fn(),
    getDecisionsIntelligence: vi.fn(),
    getDecisionAlerts: vi.fn(),
    getDecisionsTimeline: vi.fn(),
    getValuationMacro: vi.fn(),
    getFxEffect: vi.fn(),
    getPerformanceRiskMetrics: vi.fn(),
    getMovers: vi.fn(),
    getRatioManagementStatus: vi.fn(),
}));

const sentimentApiMocks = vi.hoisted(() => ({
    getCached: vi.fn(),
}));

const analyticsApiMocks = vi.hoisted(() => ({
    getCashFlowTrends: vi.fn(),
}));

vi.mock('../src/services/api', () => ({
    api: apiMocks,
    SentimentAPI: sentimentApiMocks,
    FxRateAPI: { get: vi.fn().mockResolvedValue({ rate: null, as_of: null, reason: 'no_rate_stored', stale: true, changes: {} }) },
    AnalyticsAPI: analyticsApiMocks,
    ExportAPI: {
        downloadAiContext: vi.fn(),
    },
    // test-utils' render() wraps every test in CurrencyProvider, which imports
    // API_BASE from services/api/base — this mock replaces the whole barrel
    // (services/api), so it must still provide that re-exported constant.
    API_BASE: '/api',
}));

vi.mock('../src/context/usePortfolioFilter', () => ({
    usePortfolioFilter: () => ({
        includeNonRebalanceable: false,
        setIncludeNonRebalanceable: vi.fn(),
    }),
    // test-utils' render() wraps every test in the real PortfolioFilterProvider;
    // this mock replaces the whole module, so it must also provide a
    // pass-through for that wrapper to render, or nothing here would exist to import.
    PortfolioFilterProvider: ({ children }: { children: React.ReactNode }) => children,
}));

beforeEach(() => {
    apiMocks.getKPI.mockResolvedValue({
        net_worth: 1000000,
        pnl_24h: 1200,
        market_pulse: 62,
        market_pulse_sentiment: 'Neutral',
        cash_available: 45000,
        snapshot_date: '2026-03-15',
    });
    apiMocks.getAuditSummary.mockResolvedValue({
        total_logs: 0,
        last_sync_timestamp: '2026-02-14T10:00:00Z',
        unresolved_conflicts: 0,
    });
    apiMocks.getPerformanceHistory.mockResolvedValue([
        { name: '2026-02-15', value: 950000 },
        { name: '2026-03-15', value: 1000000 },
    ]);
    apiMocks.getReturns.mockResolvedValue({
        twr_ytd: 12.3,
        mwr_xirr: 8.7,
    });
    apiMocks.getCompassAllocation.mockResolvedValue({ rows: [], meta: null });
    apiMocks.getGainsAnalysis.mockResolvedValue({ assets: [] });
    apiMocks.getDecisionsIntelligence.mockResolvedValue(null);
    apiMocks.getDecisionAlerts.mockResolvedValue({ alerts: [], counts: { high: 0, medium: 0, low: 0 } });
    apiMocks.getDecisionsTimeline.mockResolvedValue({ items: [], summary: { total: 0, adopted: 0, pending: 0 } });
    apiMocks.getValuationMacro.mockResolvedValue({ usd_cny: null });
    apiMocks.getFxEffect.mockRejectedValue(new Error('no currency effect in this test'));
    apiMocks.getPerformanceRiskMetrics.mockResolvedValue({ volatility_annual: null });
    apiMocks.getMovers.mockResolvedValue({ window: '30d', window_start: '2026-02-15', level: 'asset', movers: [], excluded_unpriced_count: 0 });
    apiMocks.getRatioManagementStatus.mockResolvedValue({
        groups: [],
        overlap_warnings: [],
        denominator: { mode: 'unset', basis: 'gross_investable_ef_unset', emergency_fund_status: 'not_set', emergency_fund_amount: null },
    });

    // 45,000 cash / 10,000 average monthly spending = 4.5 months of a 6-month target (75%)
    analyticsApiMocks.getCashFlowTrends.mockResolvedValue({
        trends: { avg_income: 30000, avg_expense: 10000, avg_net: 20000 },
    });

    sentimentApiMocks.getCached.mockResolvedValue({
        indicators: [
            { section: 'equity_macro', zone_color: 'green' },
            { section: 'equity_macro', zone_color: 'red' },
            { section: 'gold', zone_color: 'yellow' },
            { section: 'crypto', zone_color: 'orange' },
        ],
    });
});

describe('Dashboard hero row - KPI cards', () => {
    it('renders net worth, change vs baseline, emergency fund and market status cards', async () => {
        render(<Dashboard />);

        await waitFor(() => {
            expect(screen.getByText('NET WORTH')).toBeInTheDocument();
            expect(screen.getByText('+12.3%')).toBeInTheDocument();
        });

        // Net worth card: returns from getReturns
        // YTD labels the net-worth return and (Program DCY) the currency-effect card.
        expect(screen.getAllByText('YTD').length).toBeGreaterThanOrEqual(1);
        expect(screen.getByTestId('hero-currency-effect')).toBeInTheDocument();
        expect(screen.getByText('XIRR · INVESTMENT ACCOUNTS')).toBeInTheDocument();
        expect(screen.getByText('+8.7%')).toBeInTheDocument();

        // Change card names the real baseline (the previous history point),
        // 1,000,000 vs 950,000 = +5.3%
        const changeCard = screen.getByText('VS Feb 2026').parentElement as HTMLElement;
        expect(within(changeCard).getByText('SINCE')).toBeInTheDocument();
        expect(within(changeCard).getByText('Feb 2026')).toBeInTheDocument();
        expect(within(changeCard).getByText('+5.3%')).toBeInTheDocument();

        // Emergency fund card
        expect(screen.getByText('EMERGENCY FUND')).toBeInTheDocument();
        // The since-last-sync check lives on Sync History only (D1, revised 2026-12-19).
        expect(screen.queryByTestId('since-last-sync')).not.toBeInTheDocument();
        expect(screen.getByText('4.5')).toBeInTheDocument();
        expect(screen.getByText('75% of a 6-month target')).toBeInTheDocument();

        // Market status: section averages 0 / 0 / -1 -> composite -0.33 -> Cautious
        expect(screen.getByText('MARKET STATUS')).toBeInTheDocument();
        expect(screen.getByText('Cautious')).toBeInTheDocument();
        expect(screen.getByText('1 red')).toBeInTheDocument();
        expect(screen.getByText('/ 4 total')).toBeInTheDocument();

        expect(screen.queryByText('Market Regime')).not.toBeInTheDocument();
        expect(screen.queryByText('Market Pulse')).not.toBeInTheDocument();
        expect(screen.queryByText('30-Day Change')).not.toBeInTheDocument();
        expect(screen.queryByText('VIX')).not.toBeInTheDocument();
    });
});
