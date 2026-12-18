import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '../test-utils';
import { WealthOS } from '../pages/WealthOS';

const apiMocks = vi.hoisted(() => ({
  getWealthOSAssets: vi.fn(),
  getWealthOSSummary: vi.fn(),
}));

vi.mock('../src/services/api', () => ({
  api: apiMocks,
  manualPnlApi: { listManualPnl: vi.fn().mockResolvedValue([]) },
}));

describe('WealthOS regression', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    apiMocks.getWealthOSSummary.mockResolvedValue({
      total_lifetime_gain: 10,
      lifetime_gain_pct: 1,
      annualized_return: 4.34,
      account_returns: { mwr_xirr: 4.34, mwr_as_of: '2026-08-31' },
      active_asset_count: 1,
      total_asset_count: 1,
    });
  });

  it('shows account XIRR and its valuation date', async () => {
    apiMocks.getWealthOSAssets
      .mockResolvedValue({ assets: [
        {
          name: 'Test Asset',
          code: 'TEST_1',
          type: 'Equity (股票)',
          period: '1y',
          status: 'ACTIVE',
          invested: 100,
          cur: 120,
          pl: 20,
          ret: 20,
        },
      ], non_rebalanceable_assets: [] });

    render(<WealthOS />);

    await waitFor(() => {
      expect(apiMocks.getWealthOSAssets).toHaveBeenCalled();
    });

    expect(await screen.findByText('Test Asset')).toBeInTheDocument();
    expect(screen.getByTestId('wealth-page')).toHaveClass('w-full', 'min-w-0', 'max-w-full');
    expect(screen.getByRole('table').parentElement).toHaveClass('overflow-x-auto', 'w-full', 'min-w-0', 'max-w-full');
    expect(screen.getByText('4.34%')).toBeInTheDocument();
    expect(screen.getByText('As of 2026-08-31')).toBeInTheDocument();
  });

  it('keeps the account XIRR visible beside the one with the fixed assets', async () => {
    apiMocks.getWealthOSAssets.mockResolvedValue({ assets: [], non_rebalanceable_assets: [] });
    apiMocks.getWealthOSSummary.mockResolvedValue({
      total_lifetime_gain: 10, remaining_cost_basis: 5, annualized_return: 1.25,
      annualized_return_scope: 'investment_accounts_and_fixed_assets', annualized_return_reason: null,
      account_returns: { mwr_xirr: 4.34, mwr_as_of: '2026-08-31' }, active_asset_count: 1, total_asset_count: 1,
    });
    render(<WealthOS />);
    expect(await screen.findByText('1.25%')).toBeInTheDocument();
    expect(screen.getByTestId('wealth-xirr-accounts')).toHaveTextContent('Investment accounts only: 4.34%');
    expect(screen.getByTestId('wealth-xirr-scope')).toHaveTextContent('Investment accounts + fixed assets');
  });

  it('names the account scope and adds no second figure with the toggle off', async () => {
    apiMocks.getWealthOSAssets.mockResolvedValue({ assets: [], non_rebalanceable_assets: [] });
    render(<WealthOS />);
    expect(await screen.findByTestId('wealth-xirr-scope')).toHaveTextContent('Investment accounts');
    expect(screen.queryByTestId('wealth-xirr-accounts')).toBeNull();
  });
});
