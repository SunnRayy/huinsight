/**
 * Performance → Returns: the latest point after the last confirmed month-end (docs/api-specs/returns-latest-point.md).
 * The net-worth reconciliation under the chart was removed on 12-04 (the owner: keep Returns concise).
 * Synthetic numbers only.
 */
import React from 'react';
import { render, screen } from '../test-utils';
import { beforeEach, describe, expect, it } from 'vitest';
import i18n from '../src/i18n';
import { ReturnsTab } from '../components/performance/ReturnsTab';
import type { PerformanceReturns } from '../src/services/api';

const base = {
    twr_cumulative: 12.5, twr_ytd: 3.1, twr_1y: 4.2, mwr_xirr: 5.0, mwr_solver_status: 'solved',
    twr_as_of: '2026-10-31', twr_review_state: 'reviewed', coverage_status: null,
    investment_bridge: { period_start: '2025-12-31', period_end: '2026-10-31', opening_value: 900000,
        net_external_flow: 50000, investment_gain: 50000, closing_value: 1000000 },
    account_series: [
        { date: '2026-09-30', value: 980000, invested: 900000 },
        { date: '2026-10-31', value: 1000000, invested: 950000 },
    ],
    latest_point: { date: '2026-12-01', value: 1100000, invested: 1060000, source: 'readers' },
    scope_reconciliation: {
        investment_accounts: 1100000, excluded_from_net_worth: 0,
        outside: [
            { asset_class: 'Cash Checking', asset_class_cn: '活期', value: 300000 },
            { asset_class: 'CN Bonds', asset_class_cn: null, value: 100000 },
        ],
        net_worth: 1500000, include_non_rebalanceable: false,
    },
} as unknown as PerformanceReturns;

beforeEach(async () => { await i18n.changeLanguage('en'); });

describe('Returns chart latest point', () => {
    it('explains the dashed segment with its date and the confirmed month-end', () => {
        render(<ReturnsTab returns={base} />);
        expect(screen.getByTestId('returns-latest-note')).toHaveTextContent(
            "today's value from your accounts (2026-12-01). The return figures use confirmed month-ends through 2026-10-31.");
    });

    it('keeps the page to the chart: no net-worth reconciliation under it (the owner, 12-04)', () => {
        render(<ReturnsTab returns={base} />);
        expect(screen.queryByTestId('returns-reconciliation')).not.toBeInTheDocument();
        expect(screen.queryByText(/adds up to your net worth/i)).not.toBeInTheDocument();
    });

    it('draws nothing extra when there is no newer point', () => {
        render(<ReturnsTab returns={{ ...base, latest_point: null, scope_reconciliation: null } as PerformanceReturns} />);
        expect(screen.queryByTestId('returns-latest-note')).not.toBeInTheDocument();
        expect(screen.queryByTestId('returns-reconciliation')).not.toBeInTheDocument();
    });
});
