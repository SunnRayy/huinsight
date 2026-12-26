/**
 * SinceLastSyncCard (docs/api-specs/since-last-sync.md Sections B, D): the Sync History check. Synthetic bodies; the served
 * currency is tagged the way the API client tags it (`withServed` on a response with headers).
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from '@testing-library/react';
import { render, screen, waitFor, fireEvent } from '../test-utils';
import i18n from '../src/i18n';
import { withServed } from '../src/services/servedCurrency';
import type { SinceLastSyncResponse } from '../src/services/api';
import { SinceLastSyncCard } from '../components/sinceLastSync/SinceLastSyncCard';

const apiMocks = vi.hoisted(() => ({ getSinceLastSync: vi.fn() }));
vi.mock('../src/services/api', () => ({ api: apiMocks }));
const filter = vi.hoisted(() => ({ include: false }));
vi.mock('../src/context/usePortfolioFilter', () => ({
  usePortfolioFilter: () => ({ includeNonRebalanceable: filter.include, setIncludeNonRebalanceable: vi.fn() }),
  PortfolioFilterProvider: ({ children }: { children: React.ReactNode }) => children,
}));

const served = <T,>(code: 'CNY' | 'USD', body: T): T =>
  withServed({ headers: new Headers({ 'X-Reporting-Currency': code }) } as unknown as Response, body);

function body(overrides: Partial<SinceLastSyncResponse> = {}): SinceLastSyncResponse {
  return {
    start: { sync_id: 1, recorded_at: '2026-12-05T08:00:00+00:00', as_of: '2026-12-05', snapshot_date: '2026-12-04', started_by: 'owner', usd_cny: 7.12, sync_audit_id: 'audit-1' },
    end: { sync_id: 2, recorded_at: '2026-12-12T08:00:00+00:00', as_of: '2026-12-12', snapshot_date: '2026-12-11', started_by: 'agent', usd_cny: 7.08, sync_audit_id: 'audit-2' },
    start_rule: 'previous_day', scope: 'rebalanceable',
    net_worth: {
      before: 2_000_000, after: 2_050_000, change: 50_000, change_pct: 2.5,
      causes: [
        { key: 'market', amount: 40_000, asset_count: 9, reason: null },
        { key: 'currency', amount: -5_000, asset_count: 14, reason: null },
        { key: 'trades', amount: 16_000, asset_count: 3, reason: null },
        { key: 'balances', amount: -1_000, asset_count: 11, reason: null },
        { key: 'constant_value', amount: 0, asset_count: 0, reason: 'not_recorded' },
      ],
      not_attributed: 0, recorded_before: 2_002_000, recorded_after: 2_053_000,
      valuation_basis_before: 2_000, valuation_basis_after: 3_000, external_money_in: 16_000,
      assets: [
        { asset_id: 'US_STK_VTI', name: 'Total Market ETF', name_cn: null, top_class: 'Equity', status: 'continuing', method: 'exact',
          value_before: 600_000, value_after: 630_000, change: 30_000, market: 34_000, currency: -4_000, trades: 0, balances: null, constant_value: null },
        { asset_id: 'US_STK_SGOV', name: 'T-Bill ETF', name_cn: null, top_class: 'Fixed Income', status: 'new', method: 'exact',
          value_before: 0, value_after: 16_000, change: 16_000, market: 0, currency: 0, trades: 16_000, balances: null, constant_value: null },
      ],
      new_assets: ['US_STK_SGOV'], removed_assets: [], unknown_assets: [],
      reclassified: null, reclassified_reason: 'classes_not_recorded', not_included_note: { count: 2, value_after: 50_000 },
    },
    net_worth_reason: null,
    pnl: { lifetime: { before: 300_000, after: 340_000, change: 40_000 }, unrealized: { before: 1, after: 1, change: 0 }, realized: { before: 1, after: 1, change: 0 } },
    pnl_reason: null,
    forecast: {
      evaluation_currency: 'CNY', years_before: 10, years_after: 12, change: 2, crossing_year_before: 2036, crossing_year_after: 2038,
      steps: [{ key: 'net_worth', change: -0.5, reason: null }, { key: 'contribution', change: 3, reason: null },
              { key: 'return', change: -0.5, reason: null }, { key: 'target', change: 0, reason: null }],
      inputs_before: { current_nw: 1, monthly_contribution: 10_000, contribution_status: 'available', expected_return: 0.07, volatility: 0.12, return_basis: 'measured', target: 1 },
      inputs_after: { current_nw: 1, monthly_contribution: 0, contribution_status: 'assumed', expected_return: 0.07, volatility: 0.12, return_basis: 'measured', target: 1 },
    },
    forecast_reason: null, problems: [], computed_at: '2026-12-12T09:00:00+00:00',
    ...overrides,
  };
}

beforeEach(() => { vi.clearAllMocks(); filter.include = false; });
afterEach(async () => { await act(() => i18n.changeLanguage('en')); });

describe('SinceLastSyncCard', () => {
  it('header: date range, reconciled and scope pills; the three KPIs; causes; By asset starts collapsed', async () => {
    apiMocks.getSinceLastSync.mockResolvedValue(served('CNY', body()));
    render(<SinceLastSyncCard />);
    await waitFor(() => expect(screen.getByTestId('since-last-sync-change')).toHaveTextContent('+¥50,000'));
    expect(apiMocks.getSinceLastSync).toHaveBeenCalledWith(false);
    expect(screen.getByTestId('since-last-sync-range')).toHaveTextContent('Dec 5 → Dec 12');
    expect(screen.getByTestId('since-last-sync-status')).toHaveTextContent('Reconciled');
    expect(screen.getByTestId('since-last-sync')).toHaveTextContent('Rebalanceable');
    expect(screen.getByTestId('since-last-sync-agent')).toHaveTextContent('Agent');
    expect(screen.getByTestId('since-last-sync-pnl')).toHaveTextContent('+¥40,000');
    expect(screen.getByTestId('since-last-sync-forecast')).toHaveTextContent('+2.0 yrs');
    expect(screen.getByTestId('since-last-sync-forecast')).toHaveTextContent('10.0 → 12.0 years');
    expect(screen.getByTestId('since-last-sync-cause-trades')).toHaveTextContent('(of which ¥16,000 new money)');
    expect(screen.getByTestId('since-last-sync-cause-constant_value')).toHaveTextContent('insurance value not recorded');
    expect(screen.getByTestId('since-last-sync-chips')).toHaveTextContent('T-Bill ETF');
    expect(screen.getByTestId('since-last-sync-chips')).toHaveTextContent('not recorded at the earlier sync');
    expect(screen.getByTestId('since-last-sync-valuation')).toHaveTextContent('Dashboard net worth ¥2,053,000');
    expect(screen.queryByTestId('since-last-sync-gap')).not.toBeInTheDocument();
    expect(screen.queryByTestId('since-last-sync-assets')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('since-last-sync-assets-toggle'));
    expect(screen.getByTestId('since-last-sync-assets')).toHaveTextContent('Total Market ETF');
  });

  it('the QDII note is an info tip on the Market row', async () => {
    apiMocks.getSinceLastSync.mockResolvedValue(served('CNY', body()));
    render(<SinceLastSyncCard />);
    const tip = await screen.findByTestId('since-last-sync-qdii');
    fireEvent.mouseEnter(tip.firstElementChild!);
    expect(await screen.findByRole('tooltip')).toHaveTextContent('2 QDII funds');
  });

  it('USD view: $ amounts, P&L said in words, the goal currency in the forecast tip', async () => {
    apiMocks.getSinceLastSync.mockResolvedValue(served('USD', body({ pnl: null, pnl_reason: 'stored_cny_only' })));
    render(<SinceLastSyncCard />);
    await waitFor(() => expect(screen.getByTestId('since-last-sync-change')).toHaveTextContent('+$50,000'));
    expect(screen.getByTestId('since-last-sync-pnl')).toHaveTextContent('CNY only');
    expect(screen.getByTestId('since-last-sync-pnl')).toHaveTextContent('stored in CNY only');
    expect(screen.getByTestId('since-last-sync').textContent).not.toMatch(/¥/);
    fireEvent.click(screen.getByRole('button', { name: 'How the forecast steps are read' }));
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Evaluated in CNY');
  });

  it('a forecast not yet recorded is a quiet sentence, not a figure', async () => {
    apiMocks.getSinceLastSync.mockResolvedValue(served('CNY', body({ forecast: null, forecast_reason: 'forecast_not_recorded' })));
    render(<SinceLastSyncCard />);
    await waitFor(() => expect(screen.getByTestId('since-last-sync-forecast')).toHaveTextContent('Not recorded yet'));
    expect(screen.getByTestId('since-last-sync-forecast')).toHaveTextContent('appears after two more syncs');
  });

  it('fewer than two syncs: a sentence, no figure', async () => {
    apiMocks.getSinceLastSync.mockResolvedValue(served('CNY', body({ start: null, end: null, net_worth: null, net_worth_reason: 'no_previous_sync_snapshot' })));
    render(<SinceLastSyncCard />);
    await waitFor(() => expect(screen.getByTestId('since-last-sync-reason')).toHaveTextContent('Needs two syncs'));
    expect(screen.queryByTestId('since-last-sync-change')).not.toBeInTheDocument();
    expect(screen.queryByTestId('since-last-sync-status')).not.toBeInTheDocument();
  });

  it('a failed request is shown, not hidden', async () => {
    apiMocks.getSinceLastSync.mockRejectedValue(new Error('server said no'));
    render(<SinceLastSyncCard />);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('server said no');
  });

  it('a same-day pair says it used the run before; a bridge gap turns the pill and raises a notice', async () => {
    const b = body({ start_rule: 'previous_run', problems: ['bridge_gap'] });
    b.start!.as_of = '2026-12-12';
    b.net_worth!.not_attributed = 4_000;
    apiMocks.getSinceLastSync.mockResolvedValue(served('CNY', b));
    render(<SinceLastSyncCard />);
    await waitFor(() => expect(screen.getByTestId('since-last-sync-previous-run')).toBeInTheDocument());
    expect(screen.getByTestId('since-last-sync-status')).toHaveTextContent('Gap');
    expect(screen.getByTestId('since-last-sync-gap')).toHaveTextContent('+¥4,000');
  });

  it('unknown assets raise a notice', async () => {
    const b = body(); b.net_worth!.unknown_assets = ['US_STK_X'];
    apiMocks.getSinceLastSync.mockResolvedValue(served('CNY', b));
    render(<SinceLastSyncCard />);
    await waitFor(() => expect(screen.getByTestId('since-last-sync-unknown')).toHaveTextContent('1 asset without a value'));
  });

  it('follows the scope switch', async () => {
    filter.include = true;
    apiMocks.getSinceLastSync.mockResolvedValue(served('CNY', body({ scope: 'all_assets' })));
    render(<SinceLastSyncCard />);
    await waitFor(() => expect(apiMocks.getSinceLastSync).toHaveBeenCalledWith(true));
    expect(await screen.findByText('All assets')).toBeInTheDocument();
  });

  it('reloads when the page bumps refreshKey, and an older answer never overwrites a newer one', async () => {
    let resolveFirst: (v: SinceLastSyncResponse) => void = () => {};
    apiMocks.getSinceLastSync
      .mockImplementationOnce(() => new Promise((r) => { resolveFirst = r; }))
      .mockResolvedValueOnce(served('CNY', body()));
    const { rerender } = render(<SinceLastSyncCard refreshKey={0} />);
    rerender(<SinceLastSyncCard refreshKey={1} />);
    await waitFor(() => expect(screen.getByTestId('since-last-sync-change')).toHaveTextContent('+¥50,000'));
    const stale = body(); stale.net_worth!.change = 1;
    await act(async () => { resolveFirst(served('CNY', stale)); });
    expect(apiMocks.getSinceLastSync).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('since-last-sync-change')).toHaveTextContent('+¥50,000');
  });

  it('an unreachable target is said in words, never a bare dash', async () => {
    const b = body();
    b.forecast!.years_after = null; b.forecast!.change = null;
    b.forecast!.steps[2] = { key: 'return', change: null, reason: 'unreachable' };
    b.forecast!.steps[3] = { key: 'target', change: null, reason: 'unreachable' };
    apiMocks.getSinceLastSync.mockResolvedValue(served('CNY', b));
    render(<SinceLastSyncCard />);
    await waitFor(() => expect(screen.getByTestId('since-last-sync-forecast')).toHaveTextContent('10.0 → not reached years'));
    expect(screen.getByTestId('since-last-sync-steps')).toHaveTextContent('not reached');
    expect(screen.getByTestId('since-last-sync-forecast').textContent).not.toMatch(/—/);
  });

  it('By asset: 10 rows, then all', async () => {
    const b = body();
    b.net_worth!.assets = Array.from({ length: 12 }, (_, i) => ({ ...b.net_worth!.assets[0], asset_id: `A${i}`, name: `Asset ${i}` }));
    apiMocks.getSinceLastSync.mockResolvedValue(served('CNY', b));
    render(<SinceLastSyncCard />);
    fireEvent.click(await screen.findByTestId('since-last-sync-assets-toggle'));
    expect(screen.getByTestId('since-last-sync-assets')).not.toHaveTextContent('Asset 11');
    fireEvent.click(screen.getByText('Show all 12'));
    expect(screen.getByTestId('since-last-sync-assets')).toHaveTextContent('Asset 11');
  });

  it('zh-CN labels, and a remainder row shows its Chinese label', async () => {
    await act(() => i18n.changeLanguage('zh-CN'));
    const b = body();
    b.net_worth!.assets.push({ asset_id: 'us_brokers:remainder', name: 'USD cash and unassigned', name_cn: '美元现金及未分配',
      top_class: null, status: 'continuing', method: 'exact', value_before: 50, value_after: 60, change: 10,
      market: null, currency: -1, trades: 0, balances: 11, constant_value: null });
    apiMocks.getSinceLastSync.mockResolvedValue(served('CNY', b));
    render(<SinceLastSyncCard />);
    await waitFor(() => expect(screen.getByTestId('since-last-sync')).toHaveTextContent('同步变动核验'));
    expect(await screen.findByTestId('since-last-sync-cause-market')).toHaveTextContent('市场');   // the title shows before the data
    expect(screen.getByTestId('since-last-sync-cause-trades')).toHaveTextContent('买卖与资金');
    expect(screen.getByTestId('since-last-sync-status')).toHaveTextContent('已对齐');
    expect(screen.getByTestId('since-last-sync-steps')).toHaveTextContent('月投入 +3.0');
    fireEvent.click(screen.getByTestId('since-last-sync-assets-toggle'));
    expect(screen.getByTestId('since-last-sync-assets')).toHaveTextContent('美元现金及未分配');
  });

  it('hides a rounding remainder with no asset behind it, not a small real cause (B67)', async () => {
    const b = body();
    b.net_worth!.causes = [
      { key: 'market', amount: 0.3, asset_count: 1, reason: null },
      { key: 'currency', amount: -0.01, asset_count: 0, reason: null },
      { key: 'balances', amount: 0.01, asset_count: 0, reason: null },
      { key: 'trades', amount: 5, asset_count: 0, reason: null },
    ];
    apiMocks.getSinceLastSync.mockResolvedValue(served('USD', b));
    render(<SinceLastSyncCard />);
    expect(await screen.findByText('Market')).toBeInTheDocument();
    expect(screen.queryByText('Balances')).toBeNull();
    expect(screen.queryByText('Currency')).toBeNull();
    expect(screen.getByText('Trades and money moved')).toBeInTheDocument();
  });
});
