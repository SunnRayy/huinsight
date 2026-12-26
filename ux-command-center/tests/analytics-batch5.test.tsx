import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '../test-utils';
import { Analytics } from '../pages/Analytics';
import type { ForecastLevers } from '../src/services/api/types';

// pages/Analytics.tsx is "Forecast & Planning": two tabs, "Your Path"
// (components/forecast/YourPath.tsx, W-5 rebuild 2026-07-26) and "Goals".
// Your Path fetches from three modules: the AnalyticsAPI barrel export,
// forecastApi (GET /forecast/levers) and northStarApi (contributions + panel).

const analyticsApiMocks = vi.hoisted(() => ({
    getProjection: vi.fn(),
    getProjectionDefaults: vi.fn(),
    listGoals: vi.fn(),
    createGoal: vi.fn(),
    deleteGoal: vi.fn(),
    updateGoal: vi.fn(),
    getGoalProbability: vi.fn(),
}));

const forecastApiMocks = vi.hoisted(() => ({
    getLevers: vi.fn(),
}));

const northStarApiMocks = vi.hoisted(() => ({
    getContributions: vi.fn(),
    getNorthStarPanel: vi.fn(),
}));

vi.mock('../src/services/api', () => ({
    AnalyticsAPI: analyticsApiMocks,
    // test-utils' render() wraps every test in CurrencyProvider, which imports
    // API_BASE from services/api/base — this mock replaces the whole barrel
    // (services/api), so it must still provide that re-exported constant.
    API_BASE: '/api',
}));

vi.mock('../src/services/api/forecast', () => ({
    forecastApi: forecastApiMocks,
}));

vi.mock('../src/services/api/north-star', () => ({
    northStarApi: northStarApiMocks,
}));

const LEVERS: ForecastLevers = {
    base: {
        current_nw: 1_350_000,
        expected_return: 0.09,
        volatility: 0.15,
        median_return: 0.0785,
        monthly_contribution: 10_000,
        target: 5_000_000,
        years_to_target: 16.4,
        crossing_years: { p25: 13.1, p50: 16.4, p75: 21.0 },
    },
    levers: { savings: [], return: [], volatility: [] },
    combined: { label: 'combined', years_to_target: null, delta_years: null },
    goal: {
        target_amount: 5_000_000,
        source: 'goals',
        goal_id: 1,
        name: 'Retirement Fund',
        target_date: '2046-01-01',
        fallback_reason: null,
    },
};

beforeEach(() => {
    vi.clearAllMocks();

    forecastApiMocks.getLevers.mockResolvedValue(LEVERS);
    northStarApiMocks.getContributions.mockResolvedValue({
        ytd_sum: 0,
        trailing_12m_sum: 0,
        unclassified_count: 0,
        by_classification: { external_contribution: 0, internal_transfer: 0, income_reinvested: 0 },
        investment: {
            series: [],
            net_external_ttm: 180_000,
            investment_rate_ttm: 0.42,
        },
        rsu: {
            vest_gross_ttm: 90_000,
            retained_ttm: 60_000,
            retained_shares: 12,
            oversold_shares: 0,
            window_start_month: '2025-12',
            window_end_month: '2026-11',
        },
    });
    northStarApiMocks.getNorthStarPanel.mockResolvedValue({
        time_in_market: { insufficient_data: true, reason: 'not enough history' },
    });

    analyticsApiMocks.getProjectionDefaults.mockResolvedValue({
        suggested_return: 0.08,
        suggested_volatility: 0.15,
        avg_monthly_investment_12m: 20000,
        avg_monthly_investment_36m: 18000,
        suggested_contribution_run_rate: 20000,
    });
    analyticsApiMocks.getProjection.mockResolvedValue({
        years: [0, 1, 2],
        percentiles: {
            p10: [1000, 1050, 1100],
            p25: [1000, 1070, 1150],
            p50: [1000, 1100, 1200],
            p75: [1000, 1130, 1250],
            p90: [1000, 1150, 1300],
        },
        final_value_stats: { mean: 1210, median: 1200, std: 50, min: 1100, max: 1300 },
        assumptions: { annual_return: 0.08, annual_volatility: 0.15, annual_contribution: 0, num_simulations: 1000 },
        goal_probability: 0.85,
        goal_target: 1150,
    });

    analyticsApiMocks.listGoals.mockResolvedValue([
        {
            id: 1,
            name: 'Retirement Fund',
            target_amount: 5000000,
            target_date: '2046-01-01',
            // Legacy stored columns — the card must show the live values instead.
            current_amount: 1200000,
            monthly_contribution: 10000,
            goal_type: 'retirement',
            status: 'active',
            notes: null,
            created_at: '2026-01-01T00:00:00Z',
            months_remaining: 240,
            live: { current_amount: 1350000, monthly_contribution: 12500, run_rate_status: 'ok' },
            // Served by the backend (goals-target-currency.md G2, G3): the page reads progress_pct, it never divides.
            target_currency: 'CNY',
            target_in_view: 5000000,
            progress_pct: 27,
        },
    ]);
    analyticsApiMocks.getGoalProbability.mockResolvedValue({ goal_id: 1, probability: 0.72 });
});

describe('Forecast & Planning (pages/Analytics)', () => {
    it('renders 2 tabs and defaults to Your Path', async () => {
        render(<Analytics />);
        expect(screen.getByRole('heading', { level: 1, name: 'Forecast & Planning' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Your Path' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Goals' })).toBeInTheDocument();

        // Your Path content: the headline is the live years_to_target from /forecast/levers.
        expect(await screen.findByText(/Years to Retirement Fund/)).toBeInTheDocument();
        expect(screen.getAllByText(/16\.4/).length).toBeGreaterThan(0);
        expect(screen.getByText('Advanced: Custom Simulation')).toBeInTheDocument();
        // Goals are only loaded when that tab is opened.
        expect(analyticsApiMocks.listGoals).not.toHaveBeenCalled();
    });

    it('runs the fan-chart projection from the live levers base case', async () => {
        render(<Analytics />);

        await waitFor(() => expect(analyticsApiMocks.getProjection).toHaveBeenCalledTimes(1));
        const [params] = analyticsApiMocks.getProjection.mock.calls[0];
        expect(params).toMatchObject({
            // horizon = max(20, min(32, ceil(p75 21.0 + 9)))
            years: '30',
            annual_return: '0.09',
            annual_volatility: '0.15',
            annual_contribution: '120000',
            goal_target: '5000000',
        });
    });

    it('renders the contributions & RSU section within Your Path', async () => {
        render(<Analytics />);

        await waitFor(() => {
            expect(northStarApiMocks.getContributions).toHaveBeenCalledWith('12');
        });

        const netNewCard = (await screen.findByText('Net New Invested')).closest('.kpi-card') as HTMLElement;
        await waitFor(() => expect(within(netNewCard).getByText(/180,000/)).toBeInTheDocument());
        expect(within(netNewCard).getByText('fixed 12m basis · 42.0% of income invested')).toBeInTheDocument();

        // Run-rate comes from levers.base.monthly_contribution
        const runRateCard = screen.getByText('Contribution Run-Rate').closest('.kpi-card') as HTMLElement;
        expect(within(runRateCard).getByText(/10,000/)).toBeInTheDocument();

        const rsuRetainedCard = screen.getByText('RSU Retained').closest('.kpi-card') as HTMLElement;
        expect(within(rsuRetainedCard).getByText(/60,000/)).toBeInTheDocument();
    });

    it('advanced simulation starts from the live defaults and runs a what-if projection', async () => {
        render(<Analytics />);
        await waitFor(() => expect(analyticsApiMocks.getProjection).toHaveBeenCalledTimes(1));

        expect(screen.queryByRole('button', { name: /Run Simulation/ })).not.toBeInTheDocument();
        fireEvent.click(screen.getByText('Advanced: Custom Simulation'));

        const runButton = await screen.findByRole('button', { name: /Run Simulation/ });
        const numberInputs = screen.getAllByRole('spinbutton') as HTMLInputElement[];
        // years, expected return %, volatility %, monthly contribution
        await waitFor(() => expect(numberInputs.map((i) => i.value)).toEqual(['10', '8', '15', '20000']));

        fireEvent.change(numberInputs[0], { target: { value: '20' } });
        fireEvent.click(runButton);

        await waitFor(() => expect(analyticsApiMocks.getProjection).toHaveBeenCalledTimes(2));
        expect(analyticsApiMocks.getProjection.mock.calls[1][0]).toMatchObject({
            years: '20',
            annual_return: '0.08',
            annual_volatility: '0.15',
            annual_contribution: '240000',
        });

        const meanCard = (await screen.findByText('Mean')).closest('.kpi-card') as HTMLElement;
        expect(within(meanCard).getByText(/1,210/)).toBeInTheDocument();
        const worstCard = screen.getByText('Worst (P1)').closest('.kpi-card') as HTMLElement;
        expect(within(worstCard).getByText(/1,100/)).toBeInTheDocument();
    });

    it('renders Goals tab with goal cards built from live values', async () => {
        render(<Analytics />);
        fireEvent.click(screen.getByRole('button', { name: 'Goals' }));

        expect(await screen.findByText('Retirement Fund')).toBeInTheDocument();
        expect(analyticsApiMocks.listGoals).toHaveBeenCalledTimes(1);
        expect(screen.getByText('¥5,000,000')).toBeInTheDocument(); // Target
        expect(screen.getByText('¥1,350,000')).toBeInTheDocument(); // live current
        expect(screen.getByText('¥12,500')).toBeInTheDocument(); // live monthly
        // the legacy stored current_amount is never displayed
        expect(screen.queryByText('¥1,200,000')).not.toBeInTheDocument();
        // progress = 1,350,000 / 5,000,000
        expect(screen.getByText('27.0%')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /New Goal/ })).toBeInTheDocument();

        expect(await screen.findByText('72.0%')).toBeInTheDocument();
        expect(analyticsApiMocks.getGoalProbability).toHaveBeenCalledWith(1);
    });

    it('goal card "View Your Path" switches back to the Your Path tab', async () => {
        render(<Analytics />);
        fireEvent.click(screen.getByRole('button', { name: 'Goals' }));
        await screen.findByText('Retirement Fund');
        expect(screen.queryByText('Advanced: Custom Simulation')).not.toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', { name: /View Your Path/ }));

        expect(await screen.findByText('Advanced: Custom Simulation')).toBeInTheDocument();
        expect(screen.queryByText('Retirement Fund')).not.toBeInTheDocument();
    });
});
