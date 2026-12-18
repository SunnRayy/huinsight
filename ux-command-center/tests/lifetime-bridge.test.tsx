import React from 'react';
import { render, screen, waitFor, fireEvent } from '../test-utils';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { LifetimeBridge } from '../components/performance/LifetimeBridge';
import { api, LifetimeBridgeResponse } from '../src/services/api';

// The bridge's keys as renamed in WS-5c-3 (field-renames-cny.md rows 14-21; returns-in-usd.md A7).
vi.mock('../src/services/api', () => ({
    api: { getLifetimeBridge: vi.fn() },
}));

const bridge: LifetimeBridgeResponse = {
    available: true,
    period_start: '2026-08-31', as_of: '2026-09-30', last_month_end: '2026-09-30', today: '2026-10-20',
    overview_lifetime: 12800,
    returns_gain: 2800,
    lines: [
        { key: 'returns_gain', label: '', amount: 2800 },
        { key: 'fx', label: '', amount: 0 },
        { key: 'before_window', label: '', amount: 10000 },
        { key: 'remainder', label: '', amount: 0 },
    ],
    by_source: [{
        group: 'gold', label: 'Gold', overview_lifetime: 0, returns_gain: 0, after_window: 0, to_today: 0,
        fx_flows: 0, fx_opening: 0, before_window: 0, remainder: 6200,
        items: [{ month: '2026-09', amount: 6200, kind: 'money_in_gap' }],
    }],
    closing_error: 0,
    unexplained: 0,
    threshold: 5000,
    within_threshold: true,
};

describe('LifetimeBridge (renamed keys)', () => {
    beforeEach(() => {
        vi.mocked(api.getLifetimeBridge).mockResolvedValue(bridge);
    });

    it('reads amount, overview_lifetime, remainder, unexplained and threshold', async () => {
        render(<LifetimeBridge includeNonRebalanceable={false} />);
        const details = screen.getByTestId('lifetime-bridge') as HTMLDetailsElement;
        details.open = true;
        fireEvent(details, new Event('toggle'));
        await waitFor(() => expect(screen.getByTestId('bridge-source-gold')).toBeInTheDocument());
        const text = details.textContent ?? '';
        expect(text).toMatch(/2,800/);            // lines[].amount
        expect(text).toMatch(/12,800/);           // overview_lifetime
        expect(text).toMatch(/6,200/);            // by_source[].remainder and items[].amount
        expect(text).toMatch(/5,000/);            // threshold
        expect(text).not.toMatch(/NaN/);
        expect(text).not.toMatch(/opening value at each date's rate/);   // a zero fx line is hidden
    });

    it('labels a non-zero fx line in currency-neutral words', async () => {
        vi.mocked(api.getLifetimeBridge).mockResolvedValue({
            ...bridge, lines: [...bridge.lines!, { key: 'fx', label: '', amount: 351.73 }],
        });
        render(<LifetimeBridge includeNonRebalanceable={false} />);
        const details = screen.getByTestId('lifetime-bridge') as HTMLDetailsElement;
        details.open = true;
        fireEvent(details, new Event('toggle'));
        await waitFor(() => expect(details.textContent).toMatch(/Money in and the opening value at each date's rate instead of today's/));
        expect(details.textContent).not.toMatch(/USD money in/);
    });
});
