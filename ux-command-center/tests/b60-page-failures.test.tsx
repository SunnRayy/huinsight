/**
 * B60 batch 2, whole pages with one request failing (review findings): no figure from the previous scope,
 * no page lost to a request it does not show, no 0 or "none" beside the error. Synthetic data.
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '../test-utils';
import { api, SettingsAPI, AnalyticsAPI, SentimentAPI, FxRateAPI, manualPnlApi } from '../src/services/api';
import { usePortfolioFilter } from '../src/context/usePortfolioFilter';
import { Dashboard } from '../pages/Dashboard';
import { Performance } from '../pages/Performance';
import { BalanceSheet } from '../pages/BalanceSheet';
import { IncomeExpense } from '../pages/IncomeExpense';
import { WealthOS } from '../pages/WealthOS';
import { AdvisorBrief } from '../pages/advisor/AdvisorBrief';

const boom = () => new Error('boom');
beforeEach(() => {
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  localStorage.removeItem('uis-include-non-rebalanceable');
  // Anything a test does not stub fails, as a server that is down would.
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{"detail":"boom"}', { status: 500 })));
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const ScopeToggle = () => {
  const { toggleNonRebalanceable } = usePortfolioFilter();
  return <button onClick={toggleNonRebalanceable}>switch scope</button>;
};

describe('Dashboard', () => {
  it('a failed history after a scope toggle does not give a change against the other scope', async () => {
    vi.spyOn(api, 'getKPI').mockImplementation(async (all) => ({ net_worth: all ? 5_000_000 : 1_000_000, cash_available: 1 }) as never);
    const history = vi.spyOn(api, 'getPerformanceHistory')
      .mockResolvedValueOnce([{ name: '2026-02-15', value: 950_000 }, { name: '2026-03-15', value: 1_000_000 }] as never)
      .mockRejectedValue(boom());
    vi.spyOn(AnalyticsAPI, 'getCashFlowTrends').mockRejectedValue(boom());
    vi.spyOn(SentimentAPI, 'getCached').mockRejectedValue(boom());
    vi.spyOn(FxRateAPI, 'get').mockRejectedValue(boom());
    render(<><ScopeToggle /><Dashboard /></>);
    await waitFor(() => expect(screen.getAllByText('+5.3%').length).toBeGreaterThan(0));
    fireEvent.click(screen.getByText('switch scope'));
    await waitFor(() => expect(history).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getAllByText('¥5.00M').length).toBeGreaterThan(0));
    expect(screen.getByTestId('dashboard-page').textContent).not.toMatch(/\+\d+(\.\d+)?%/);
    expect(screen.getByTestId('dashboard-load-error')).toBeTruthy();
    expect(screen.queryByText(/no performance history/i)).toBeNull();
  });
});

describe('Performance', () => {
  it('a failed overview keeps the tabs and says why', async () => {
    render(<Performance />);
    expect(await screen.findByText('Unable to load overview data. Please refresh.')).toBeTruthy();
    expect(screen.getByRole('button', { name: /^returns$/i })).toBeTruthy();
  });

  it('does not request the history it never shows', async () => {
    const history = vi.spyOn(api, 'getPerformanceHistory');
    render(<Performance />);
    await screen.findByText('Unable to load overview data. Please refresh.');
    expect(history).not.toHaveBeenCalled();
  });

  it('a failed attribution is not "no data"', async () => {
    render(<Performance />);
    await screen.findByText('Unable to load overview data. Please refresh.');
    fireEvent.click(screen.getByRole('button', { name: /attribution/i }));
    expect(await screen.findByText('Unable to load attribution data. Please refresh.')).toBeTruthy();
    expect(screen.queryByText(/no attribution data/i)).toBeNull();
  });
});

describe('statements that failed to load show unknown, not 0', () => {
  it.each([['balance sheet', BalanceSheet, 'balance-sheet-page'], ['income & expense', IncomeExpense, 'income-expense-page']] as const)('%s', async (_n, Page, id) => {
    render(<Page />);
    const page = await screen.findByTestId(id);
    await waitFor(() => expect(page.textContent).toMatch(/unable to load|failed to load|could not/i));
    expect(page.textContent).not.toMatch(/¥\s?0/);
  });
});

describe('WealthOS', () => {
  it('a stored P&L entry cannot be edited while the stored entries are unknown', async () => {
    const row = { code: 'BANK1', name: 'Bank product', type: 'Bank', status: 'ACTIVE', period: '', invested: 1, cur: 1, pl: 1, ret: 1, has_manual_data: true, can_log_manual_pnl: true };
    vi.spyOn(api, 'getWealthOSAssets').mockResolvedValue({ assets: [row], non_rebalanceable_assets: [] } as never);
    const list = vi.spyOn(manualPnlApi, 'listManualPnl').mockRejectedValue(boom());
    const { unmount } = render(<WealthOS />);
    expect(await screen.findByTestId('wealth-manual-error')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Logged' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId('wealth-summary-error')).toBeTruthy();
    expect(screen.getByTestId('wealth-page').textContent).not.toContain('0 / 0');
    unmount();
    list.mockResolvedValue([]);
    render(<WealthOS />);
    expect((await screen.findByRole('button', { name: 'Logged' }) as HTMLButtonElement).disabled).toBe(false);
  });
});

describe('Brief', () => {
  it('a failed load is neither "no brief yet" nor "set up your profile"', async () => {
    const profile = vi.spyOn(SettingsAPI, 'getProfile').mockRejectedValue(boom());
    render(<AdvisorBrief />);
    expect((await screen.findByTestId('brief-load-error')).textContent).toContain('boom');
    expect(await screen.findByTestId('brief-history-error')).toBeTruthy();
    await act(async () => { await Promise.allSettled(profile.mock.results.map((r) => r.value)); });
    expect(screen.queryByText(/set it up/i)).toBeNull();
    expect(screen.queryByText(/no brief yet/i)).toBeNull();
  });
});
