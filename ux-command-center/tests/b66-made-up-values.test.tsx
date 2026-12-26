/** B65/B66: what a page shows when a request fails, or answers "no value". Synthetic data. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '../test-utils';
import { api, SettingsAPI, AnalyticsAPI, OperationsAPI } from '../src/services/api';
import { BalanceSheet } from '../pages/BalanceSheet';
import { IncomeExpense } from '../pages/IncomeExpense';
import { Valuation } from '../pages/Valuation';
import { Audit } from '../pages/Audit';
import { ImportWorkbench } from '../pages/ImportWorkbench';
import { ActionCenter } from '../pages/dashboard/DashboardCards';
import { BriefStatusLine } from '../components/advisor/BriefStatusLine';
import { MarketDataStatus } from '../components/settings/MarketDataStatus';
import { AdvancedSimulation } from '../components/forecast/AdvancedSimulation';

/** Answers by URL fragment; anything else is a 500. */
function serve(routes: Record<string, unknown>) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    const key = Object.keys(routes).find((k) => url.includes(k));
    return key ? new Response(JSON.stringify(routes[key]), { status: 200, headers: { 'X-Reporting-Currency': 'CNY' } })
      : new Response('{"error":{"code":"ERR_X","message":"RuntimeError"}}', { status: 500 });
  }));
}
beforeEach(() => { for (const m of ['error', 'warn'] as const) vi.spyOn(console, m).mockImplementation(() => {}); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const SHEET = { 合计总资产: 1000, 现金_活期: 1000 };
const LEDGER = { 收入_工资: 500 };

describe('statements: one failed request leaves the other half', () => {
  it.each([
    ['balance sheet, history failed', BalanceSheet, '/balance-sheet/summary', { latest_snapshot: '2026-11-01', snapshot_count: 7, rows: [{ record_key: 'a', ...SHEET }] }, /7/],
    ['income, history failed', IncomeExpense, '/income-expense/summary', { latest_month: '2026-11-01', rows: [{ record_key: 'a', ...LEDGER }] }, /2026-11-01/],
  ] as const)('%s', async (_n, Page, url, body, shown) => {
    serve({ [url]: body });
    const { container } = render(<Page />);
    await screen.findByText(/unable to load|could not/i);
    expect(container.textContent).toMatch(shown);
    expect(container.textContent).not.toMatch(/no trend data/i);
  });

  it.each([['balance sheet', BalanceSheet, '/balance-sheet/history', { snapshots: [] }], ['income', IncomeExpense, '/income-expense/history', { months: [] }]] as const)(
    '%s, summary failed: no "no records"', async (_n, Page, url, body) => {
      serve({ [url]: body });
      const { container } = render(<Page />);
      await screen.findByText(/unable to load|could not/i);
      expect(container.textContent).not.toMatch(/no [a-z]+ records/i);
      expect(container.textContent).toMatch(/no trend data/i); // the history did load, and is empty
    });
});

describe('Valuation', () => {
  it('a failed macro is unknown and the snapshots stay', async () => {
    serve({ '/valuation/snapshot/latest': [], '/valuation/watchlist': [] });
    const { container } = render(<Valuation />);
    await screen.findByText(/failed to load/i);
    expect(container.textContent).not.toMatch(/4\.26|2\.31%|Neutral|0 errors/);
    expect(container.textContent).toMatch(/Refreshed 0 items/);
  });
  it('a fallback yield is not shown as a reading; a stored one is', async () => {
    const base = { '/valuation/snapshot/latest': [], '/valuation/watchlist': [] };
    serve({ ...base, '/valuation/macro': { us10y: 4.26, rate_adjustment_factor: 0.8944, source: 'fallback', fallback_used: true } });
    const first = render(<Valuation />);
    expect(await screen.findByText(/no current yield/i)).toBeTruthy();
    expect(first.container.textContent).not.toMatch(/4\.26|0\.894/);
    first.unmount();
    serve({ ...base, '/valuation/macro': { us10y: 4.11, rate_adjustment_factor: 0.903, source: 'x', fallback_used: false } });
    render(<Valuation />);
    expect(await screen.findByText('4.11%')).toBeTruthy();
  });
  it('failed snapshots are not "Refreshed 0 items"', async () => {
    serve({ '/valuation/macro': { us10y: 4.11, rate_adjustment_factor: 0.9, source: 'x', fallback_used: false }, '/valuation/watchlist': [] });
    const { container } = render(<Valuation />);
    expect(await screen.findByText('Snapshots could not be loaded')).toBeTruthy();
    expect(container.textContent).not.toMatch(/Refreshed 0|0 \/ 0/);
  });
});

it('attribution: {error} with 200 is "too little data"; a failure throws', async () => {
  serve({ '/performance/attribution': { error: 'Insufficient data for attribution analysis' } });
  expect(await api.getAttribution('all_time')).toBeNull();
  serve({});
  await expect(api.getAttribution('all_time')).rejects.toThrow();
});

it('Action Center: a check that could not run is not "no active flags"', () => {
  render(<ActionCenter alerts={[]} partial />);
  expect(screen.getByTestId('alerts-partial')).toBeTruthy();
  expect(screen.queryByText(/no active flags/i)).toBeNull();
});

it('Brief status line says when items could not be checked', async () => {
  serve({});
  render(<BriefStatusLine />);
  expect(await screen.findByTestId('brief-status-unchecked')).toBeTruthy();
});

it('Market data status: a failed load is unknown, not "never"', async () => {
  vi.spyOn(SettingsAPI, 'getMarketDataStatus').mockRejectedValue(new Error('boom'));
  const { container } = render(<MarketDataStatus />);
  await screen.findByText('Failed to load market data status');
  await waitFor(() => expect(container.textContent).toMatch(/Unknown/));
  expect(container.textContent).not.toMatch(/never|no refresh recorded|checking|no active/i);
});

it('Custom simulation names the fields that hold a generic number', async () => {
  vi.spyOn(AnalyticsAPI, 'getProjectionDefaults').mockResolvedValue({ suggested_return: 0.05, suggested_volatility: null, suggested_contribution_run_rate: null } as never);
  render(<AdvancedSimulation />);
  fireEvent.click(screen.getByText('Advanced: Custom Simulation'));
  const note = await screen.findByTestId('simulation-generic-defaults');
  expect(note.textContent).toContain('Volatility');
  expect(note.textContent).toContain('Monthly Contribution');
  expect(note.textContent).not.toContain('Expected Return');
  expect(screen.queryByText(/defaults to live run-rate/)).toBeNull();
});

it('Audit: checks that could not run are not a 0% score', async () => {
  vi.spyOn(OperationsAPI, 'getPortfolioAudit').mockResolvedValue({
    last_sync_timestamp: null, integrity: null, integrity_grouped: [], open_anomalies: null, reader_warnings: 0, legacy_influence_cases: 0,
    global_health: [], asset_classes: [], source_strip: [], sync_changelog: [], source_reconciliation: [],
  } as never);
  const { container } = render(<Audit />);
  await waitFor(() => expect(screen.getAllByText('the checks could not run').length).toBeGreaterThan(1));
  expect(container.textContent).not.toMatch(/0%|0\/0/);
});

it('Import preview: a failure is shown', async () => {
  serve({});
  render(<ImportWorkbench />);
  fireEvent.click(await screen.findByRole('button', { name: /preview/i }));
  expect(await screen.findByText(/preview.*(fail|could not|unable)|(fail|could not|unable).*preview/i)).toBeTruthy();
});
