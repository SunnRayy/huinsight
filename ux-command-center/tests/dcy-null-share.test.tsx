/**
 * F1 (third ultrareview): a USD allocation row whose share is unknown (current_pct / drift_pct null, with a reason)
 * renders "—" with the reason on Compass and the Dashboard allocation card; it never throws and never prints 0%.
 * The CNY rendering of a known row is unchanged. Synthetic numbers only.
 */
import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '../test-utils';
import { Compass } from '../pages/Compass';
import { AllocationCard } from '../pages/dashboard/AllocationCard';
import { servedOf, withServed } from '../src/services/servedCurrency';

const apiMocks = vi.hoisted(() => ({ getCompassSummary: vi.fn(), getCompassAllocation: vi.fn() }));
vi.mock('../src/services/api', () => ({ api: apiMocks }));
vi.mock('../src/context/usePortfolioFilter', () => ({
  usePortfolioFilter: () => ({ includeNonRebalanceable: false, setIncludeNonRebalanceable: vi.fn() }),
  PortfolioFilterProvider: ({ children }: { children: React.ReactNode }) => children,
}));

const resIn = (code: 'CNY' | 'USD') => ({ headers: new Headers({ 'X-Reporting-Currency': code }) }) as unknown as Response;
const base = { tolerance_pct: 2.5, has_target: true, is_top_level: true, parent_class: null };
const KNOWN = { ...base, asset_class: 'Equity', current_value: 600000, currency: 'USD', current_pct: 60, target_pct: 50, drift_pct: 10, status: 'over' as const };
const UNKNOWN = {
  ...base, asset_class: 'Bond', current_value: 0, currency: 'USD', current_pct: null, current_pct_reason: 'missing_native',
  target_pct: 30, drift_pct: null, status: 'unknown' as const,   // what build_compass_allocation sends with a null share
};
const SUMMARY = { total_net_worth: 1_000_000, drift_index: 3, classes_in_drift: 1, total_classes: 2, last_sync_date: '2026-06-19', last_sync_source: 'Schwab' };

beforeEach(() => {
  vi.clearAllMocks();
  apiMocks.getCompassSummary.mockResolvedValue(withServed(resIn('USD'), SUMMARY));
});

describe('Compass with a null-share row in USD', () => {
  it('renders dashes with the reason, keeps the known row, and copies "unknown (reason)"', async () => {
    apiMocks.getCompassAllocation.mockResolvedValue(withServed(resIn('USD'), { rows: [KNOWN, UNKNOWN], meta: null }));
    render(<Compass />);
    const page = await screen.findByTestId('compass-page');
    await waitFor(() => expect(within(page).getAllByText('60.00%').length).toBeGreaterThan(0));
    expect(page.querySelectorAll('[data-reason="missing_native"]').length).toBeGreaterThanOrEqual(3);
    expect(page.textContent).not.toMatch(/NaN/);
    expect(page.textContent).toContain('unknown (missing_native)');   // the copy-as-markdown preview
    expect(page.textContent).toContain('| **Bond** | unknown (missing_native) |');
    expect(page.textContent).toContain('| unknown (missing_native) | unknown |');   // status "unknown", never "ok"
  });

  it('CNY known rows render as before', async () => {
    apiMocks.getCompassSummary.mockResolvedValue(withServed(resIn('CNY'), SUMMARY));
    apiMocks.getCompassAllocation.mockResolvedValue(withServed(resIn('CNY'), { rows: [{ ...KNOWN, currency: 'CNY' }], meta: null }));
    render(<Compass />);
    const page = await screen.findByTestId('compass-page');
    await waitFor(() => expect(within(page).getAllByText('60.00%').length).toBeGreaterThan(0));
    expect(within(page).getAllByText('+10.00%').length).toBeGreaterThan(0);
    expect(page.querySelector('[data-reason]')).toBeNull();
  });
});

describe('Dashboard allocation card with a null-share row in USD', () => {
  it('renders dashes with the reason and does not throw', () => {
    const rows = withServed(resIn('USD'), [KNOWN, UNKNOWN]);
    const { container } = render(<AllocationCard compassData={rows} served={servedOf(rows)} />);
    expect(container.querySelectorAll('[data-reason="missing_native"]').length).toBe(2);
    expect(container.textContent).toContain('60.0%');
    expect(container.textContent).not.toMatch(/NaN/);
  });

  it('CNY known rows render as before', () => {
    const { container } = render(<AllocationCard compassData={[{ ...KNOWN, currency: 'CNY' }]} />);
    expect(container.textContent).toContain('60.0%');
    expect(container.textContent).toContain('+10.0%');
    expect(container.querySelector('[data-reason]')).toBeNull();
  });
});
