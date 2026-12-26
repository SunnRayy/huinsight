/**
 * B59: with no allocation targets (a new install, an empty or zeroed risk profile) the Allocation page
 * guides the user to set targets. It shows no "breached" drift, does not crash on a null drift index,
 * and does not draw untargeted classes at 0.00% on the drift ladder.
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, act, within } from '../test-utils';
import i18n from '../src/i18n';
import { Compass } from '../pages/Compass';

const apiMocks = vi.hoisted(() => ({
    getCompassSummary: vi.fn(),
    getCompassAllocation: vi.fn(),
    getRatioManagementStatus: vi.fn(),
}));
vi.mock('../src/services/api', () => ({ api: apiMocks }));
vi.mock('../src/context/usePortfolioFilter', () => ({
    usePortfolioFilter: () => ({ includeNonRebalanceable: false, setIncludeNonRebalanceable: vi.fn() }),
    PortfolioFilterProvider: ({ children }: { children: React.ReactNode }) => children,
}));

const untargeted = (asset_class: string, class_name: string) => ({
    asset_class, class_name, class_name_cn: null,
    current_value: 100, currency: 'CNY', current_pct: 50, target_pct: 0, drift_pct: 0,
    tolerance_pct: 5, status: 'no_target' as const, has_target: false,
    is_top_level: true, parent_class: null,
});

beforeEach(() => {
    apiMocks.getCompassSummary.mockResolvedValue({
        total_net_worth: 200, drift_index: null, drift_index_reason: 'no_targets', classes_in_drift: 0,
        total_classes: 2, has_targets: false, last_sync_date: '2026-10-25', last_sync_source: 'demo',
    });
    apiMocks.getCompassAllocation.mockResolvedValue({
        rows: [untargeted('Equity (股票)', 'Equity'), untargeted('Cash (现金)', 'Cash')],
        meta: null,
    });
    apiMocks.getRatioManagementStatus.mockResolvedValue({
        groups: [],
        overlap_warnings: [],
        denominator: { mode: 'unset', basis: 'gross_investable_ef_unset', emergency_fund_status: 'not_set', emergency_fund_amount: null },
    });
});
afterEach(async () => { await act(() => i18n.changeLanguage('en')); });

describe('Compass without targets', () => {
    it('shows the set-targets guide instead of a breach', async () => {
        render(<Compass />);
        const guide = await screen.findByTestId('compass-no-targets-guide');
        expect(within(guide).getByText('No allocation targets yet')).toBeTruthy();
        expect(within(guide).getByRole('link').getAttribute('href')).toBe('/risk-profiles');
        expect(screen.getByTestId('compass-drift-no-targets').textContent).toBe('—');
        expect(screen.queryByText(/breached/i)).toBeNull();
        expect(screen.queryByText('0.00%')).toBeNull();      // the ladder no longer draws untargeted rows at 0
        expect(screen.queryByText('+0.00%')).toBeNull();
    });

    it('reads in Chinese on the Chinese UI', async () => {
        await act(() => i18n.changeLanguage('zh-CN'));
        render(<Compass />);
        const guide = await screen.findByTestId('compass-no-targets-guide');
        expect(within(guide).getByText('还没有配置目标')).toBeTruthy();
        expect(within(guide).getByText('设置目标')).toBeTruthy();
    });

    it('does not crash on a null drift index when targets exist but the value is unknown', async () => {
        apiMocks.getCompassSummary.mockResolvedValue({
            total_net_worth: null, drift_index: null, drift_index_reason: 'missing_native', classes_in_drift: null,
            total_classes: 2, has_targets: true, last_sync_date: '2026-10-25', last_sync_source: 'demo',
        });
        render(<Compass />);
        await waitFor(() => expect(screen.getByTestId('compass-page')).toBeTruthy());
        expect(screen.queryByTestId('compass-no-targets-guide')).toBeNull();
    });
});
