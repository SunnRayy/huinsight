import React from 'react';
import { render, screen, waitFor, fireEvent } from '../test-utils';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { HeadlineDrilldownDrawer } from '../components/drilldown/HeadlineDrilldownDrawer';
import { ReturnsTab } from '../components/performance/ReturnsTab';
import { HeroKpis } from '../pages/dashboard/HeroKpis';
import {
  api,
  type LifetimeGainDrilldown,
  type UnrealizedPnlDrilldown,
  type XirrDrilldown,
  type PerformanceReturns,
} from '../src/services/api';

vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      getLifetimeGainDrilldown: vi.fn(),
      getUnrealizedPnlDrilldown: vi.fn(),
      getXirrDrilldown: vi.fn(),
    },
  };
});

const LIFETIME_DATA: LifetimeGainDrilldown = {
  metric: 'lifetime_gain',
  period: 'all_time',
  start_date: null,
  snapshot_date: '2026-06-30',
  headline: {
    lifetime_pl: 20200,
    lifetime_pl_reason: null,
    unrealized_pl: 16000,
    unrealized_pl_reason: null,
    realized_pl: 4200,
    realized_pl_reason: null,
    cost_basis: 104000,
    cost_basis_reason: null,
    net_worth: 145000,
    net_worth_reason: null,
  },
  scope: {
    key: 'rebalanceable_portfolio',
    include_non_rebalanceable: false,
    included_groups: ['active_costed', 'closed_realized', 'cash_flat'],
    excluded_groups: ['non_rebalanceable', 'uncosted_balance_only', 'fx_translation'],
    fx_basis: 'constant_fx_price_only',
    period_note: 'all_time_cumulative',
  },
  by_status: {
    active_costed: { count: 2, unrealized: 16000, realized: 0, lifetime: 16000 },
    closed: { count: 1, realized: 4200, lifetime: 4200 },
    cash_flat: { count: 1, market_value: 14000, realized: 0 },
    uncosted: { count: 1, market_value: 25000, realized: 0 },
    excluded_by_toggle: { count: 1, market_value: 230000, realized: 0 },
  },
  assets: [
    {
      asset_id: 'US_STK_ACME',
      name: 'ACME Corp',
      top_class: 'Equity',
      top_class_cn: '股票',
      sub_class: 'US Equity',
      status: 'ACTIVE',
      treatment: 'traded',
      market_value: 91000,
      cost_basis: 70000,
      unrealized: 21000,
      realized: 0,
      lifetime: 21000,
      native_currency: 'USD',
      unrealized_native: 3000,
      realized_native: 0,
      share_of_lifetime_pct: 103.96,
      first_acquired: '2024-12-10',
      has_manual_data: false,
    },
    {
      asset_id: 'US_STK_CLOSED',
      name: 'Closed ACME Beta',
      top_class: 'Equity',
      top_class_cn: '股票',
      sub_class: 'US Equity',
      status: 'CLOSED',
      treatment: 'traded',
      market_value: 0,
      cost_basis: 0,
      unrealized: 0,
      realized: 4200,
      lifetime: 4200,
      native_currency: 'USD',
      unrealized_native: null,
      realized_native: 600,
      share_of_lifetime_pct: 20.79,
      first_acquired: '2025-01-05',
      has_manual_data: false,
    },
  ],
  uncosted_assets: [
    { asset_id: 'BOND_UNCOSTED', name: 'Uncosted Bond', top_class: 'Fixed Income', market_value: 25000, realized: 0, reason: 'balance_only' },
  ],
  excluded_assets: [
    { asset_id: 'PROP_HOME', name: 'Synthetic Home', top_class: 'Real Estate', market_value: 230000, realized: 0, reason: 'non_rebalanceable' },
  ],
  periods: {
    basis: 'investment_accounts_monthly',
    years: [
      { year: 2025, start_date: '2024-12-31', end_date: '2025-12-31', opening_value: 72600, net_external_flow: 17400, investment_gain: 19000, closing_value: 109000, month_count: 12 },
    ],
    bridge_to_headline: {
      period_start: '2024-12-31',
      as_of: '2025-12-31',
      last_month_end: '2025-12-31',
      today: '2026-06-30',
      returns_investment_gain: 19000,
      overview_lifetime_pl: 20200,
      lines: [
        { key: 'returns_gain', label: 'RAW ENGLISH LABEL SHOULD NEVER RENDER', amount: 19000 },
        { key: 'unknown_cost', label: 'RAW UNKNOWN COST LABEL', amount: 1200 },
      ],
    },
    unavailable_reason: null,
    bridge_unavailable_reason: null,
  },
  reconciliation: { assets_sum: 20200, headline_amount: 20200, difference: 0, reconciled: true },
};

const UNREALIZED_DATA: UnrealizedPnlDrilldown = {
  metric: 'unrealized_pnl',
  period: 'all_time',
  snapshot_date: '2026-06-30',
  headline: {
    unrealized_pl: 16000,
    unrealized_pl_reason: null,
    unrealized_pct: 15.38,
    non_cash_unrealized_pct: 17.78,
    cost_basis: 104000,
    non_cash_cost_basis: 90000,
    measurable_value: 120000,
    net_worth: 145000,
  },
  scope: {
    key: 'rebalanceable_portfolio',
    include_non_rebalanceable: false,
    included_groups: ['active_costed', 'cash_flat'],
    excluded_groups: ['non_rebalanceable', 'closed_realized'],
    fx_basis: 'constant_fx_price_only',
    denominator_includes_cash: true,
  },
  buckets: {
    losses: {
      count: 1,
      total_unrealized: -5000,
      cost_basis: 20000,
      market_value: 15000,
      assets: [
        {
          asset_id: 'CN_FUND_LOSS',
          name: 'Synthetic CN Loss Fund',
          top_class: 'Equity',
          top_class_cn: '股票',
          sub_class: 'CN Equity',
          treatment: 'traded',
          cost_basis: 20000,
          market_value: 15000,
          unrealized: -5000,
          unrealized_pct: -25.0,
          native_currency: 'CNY',
          unrealized_native: -5000,
          first_acquired: '2025-02-10',
        },
      ],
    },
    gains: {
      count: 1,
      total_unrealized: 21000,
      cost_basis: 70000,
      market_value: 91000,
      assets: [
        {
          asset_id: 'US_STK_ACME',
          name: 'ACME Corp',
          top_class: 'Equity',
          top_class_cn: '股票',
          sub_class: 'US Equity',
          treatment: 'traded',
          cost_basis: 70000,
          market_value: 91000,
          unrealized: 21000,
          unrealized_pct: 30.0,
          native_currency: 'USD',
          unrealized_native: 3000,
          first_acquired: '2024-12-10',
        },
      ],
    },
    flat_cash: {
      count: 1,
      total_unrealized: 0,
      cost_basis: 14000,
      market_value: 14000,
      assets: [
        {
          asset_id: 'CASH_USD',
          name: 'USD Cash',
          top_class: 'Cash',
          top_class_cn: '现金',
          sub_class: 'Cash Checking',
          treatment: 'cash',
          cost_basis: 14000,
          market_value: 14000,
          unrealized: 0,
          unrealized_pct: 0,
          native_currency: 'USD',
          unrealized_native: 0,
          first_acquired: null,
        },
      ],
    },
  },
  uncosted_assets: [],
  excluded_assets: [],
  by_class: [
    { top_class: 'Equity', top_class_cn: '股票', cost_basis: 90000, market_value: 106000, unrealized: 16000, unrealized_pct: 17.78, loss_count: 1, gain_count: 1 },
  ],
  by_vintage: [
    { year: '2024', count: 1, cost_basis: 70000, market_value: 91000, unrealized: 21000, unrealized_pct: 30.0 },
    { year: '2025', count: 1, cost_basis: 20000, market_value: 15000, unrealized: -5000, unrealized_pct: -25.0 },
  ],
  reconciliation: { gains_plus_losses: 16000, headline_amount: 16000, difference: 0, reconciled: true },
};

const XIRR_DATA: XirrDrilldown = {
  metric: 'xirr',
  surface: 'wealthos',
  period: 'all_time',
  start_date: '2024-12-31',
  end_date: '2026-06-30',
  headline: {
    xirr_pct: 14.2,
    xirr_reason: null,
    twr_pct: 22.5,
    accounts_only_xirr_pct: 18.4,
    opening_value: 72600,
    net_external_flow: 14930,
    investment_gain: 38470,
    closing_value: 126000,
    flow_count: 3,
  },
  scope: {
    key: 'investment_accounts_and_fixed_assets',
    include_non_rebalanceable: true,
    toggle_applies: true,
    included_accounts: ['Schwab', 'IBKR', 'TTFund', 'RSU', 'Paper Gold'],
    excluded_groups: ['Household Cash', 'Bank Wealth', 'Fixed Income', 'Pension', 'Insurance'],
    scope_reconciliation: {
      investment_accounts: 120000,
      net_worth: 375000,
      outside_total: 255000,
      outside: [{ asset_class: 'Real Estate', asset_class_cn: '房产', value: 230000 }],
      excluded_from_net_worth: 0,
    },
  },
  periods: [
    {
      year: 2025,
      start_date: '2024-12-31',
      end_date: '2025-12-31',
      opening_value: 72600,
      net_external_flow: 17400,
      investment_gain: 19000,
      closing_value: 109000,
      twr_pct: 21.3,
      xirr_pct: 20.1,
      flow_count: 2,
      months: [
        { month: '2025-01', opening_value: 72600, net_external_flow: 0, investment_gain: 3000, closing_value: 75600, twr_pct: 4.13 },
      ],
    },
  ],
  flows_by_source: [{ source: 'Schwab', inflows: 7130, outflows: 0, net_flow: 7130, count: 1 }],
  top_flows: [
    { event_date: '2025-06-15', source: 'Schwab', kind: 'external_contribution', amount: 7130, original_amount: 1000, original_currency: 'USD', evidence_status: 'verified' },
  ],
  by_account_xirr: {
    basis: 'transaction_constant_fx',
    portfolio_xirr_pct: 19.5,
    covered_pct: 100.0,
    accounts: [{ name: 'US brokerage (Schwab + IBKR)', xirr_pct: 22.0, covered_pct: 100.0, asset_count: 2 }],
    classes: [{ name: 'Equity', xirr_pct: 19.5, covered_pct: 100.0, asset_count: 2 }],
    assets: [{ asset_id: 'US_STK_ACME', name: 'ACME Corp', top_class: 'Equity', xirr_pct: 24.5, market_value: 91000 }],
  },
  fixed_asset_adjustment: { accounts_only_xirr_pct: 18.4, with_fixed_xirr_pct: 14.2, fixed_assets_count: 1 },
  reconciliation: {
    periods_gain_sum: 38470,
    bridge_gain: 38470,
    gain_difference: 0,
    periods_flow_sum: 14930,
    bridge_flow: 14930,
    flow_difference: 0,
    reconciled: true,
  },
};

describe('HeadlineDrilldownDrawer & entry-point triggers (P2)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getLifetimeGainDrilldown).mockResolvedValue(LIFETIME_DATA);
    vi.mocked(api.getUnrealizedPnlDrilldown).mockResolvedValue(UNREALIZED_DATA);
    vi.mocked(api.getXirrDrilldown).mockResolvedValue(XIRR_DATA);
  });

  it('renders Lifetime Gain panel with active/closed assets, reconciliation badge, and periods tab', async () => {
    render(
      <HeadlineDrilldownDrawer
        metric="lifetime_gain"
        period="all_time"
        includeNonRebalanceable={false}
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-lifetime-gain')).toBeInTheDocument());
    expect(screen.getByTestId('drilldown-reconciliation-badge')).toHaveTextContent(/Reconciled to headline/);
    expect(screen.getByText('ACME Corp')).toBeInTheDocument();
    expect(screen.getByText('Closed ACME Beta')).toBeInTheDocument();

    // Filter to CLOSED only
    fireEvent.click(screen.getByRole('button', { name: 'Closed' }));
    expect(screen.queryByText('ACME Corp')).not.toBeInTheDocument();
    expect(screen.getByText('Closed ACME Beta')).toBeInTheDocument();

    // Switch to By Period & Bridge tab
    fireEvent.click(screen.getByRole('button', { name: 'By Period & Bridge' }));
    expect(screen.getByText('2025')).toBeInTheDocument();
    expect(screen.getByText('Bridge to Overview Lifetime P&L')).toBeInTheDocument();
  });

  it('renders Unrealized P&L with losses expanded by default and dilution note', async () => {
    render(
      <HeadlineDrilldownDrawer
        metric="unrealized_pnl"
        period="all_time"
        includeNonRebalanceable={false}
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-unrealized-pnl')).toBeInTheDocument());
    // Losses section is expanded by default so losing fund is immediately visible
    expect(screen.getByText('Synthetic CN Loss Fund')).toBeInTheDocument();
    expect(screen.getByText(/Headline unrealized %/)).toBeInTheDocument();

    // Switch to By Vintage tab
    fireEvent.click(screen.getByRole('button', { name: 'By Vintage' }));
    expect(screen.getByText('2024')).toBeInTheDocument();
  });

  it('renders XIRR panel with scope reconciliation, expandable months, flows, and account XIRR', async () => {
    render(
      <HeadlineDrilldownDrawer
        metric="xirr"
        period="all_time"
        includeNonRebalanceable={true}
        surface="wealthos"
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-xirr')).toBeInTheDocument());
    // B4: XIRR badge says "Periods match investment bridge", NOT "Reconciled to headline"
    expect(screen.getByTestId('drilldown-reconciliation-badge')).toHaveTextContent(/Periods match investment bridge/);
    expect(screen.getByText(/cover Investment Accounts only, while the headline XIRR also includes fixed assets/)).toBeInTheDocument();
    expect(screen.getByTestId('xirr-scope-reconciliation')).toBeInTheDocument();
    expect(screen.getByText(/fixed assets \(1\)/)).toBeInTheDocument();

    // Expand 2025 monthly breakdown
    fireEvent.click(screen.getByRole('button', { name: /Toggle 2025 monthly breakdown/ }));
    expect(screen.getByText('2025-01')).toBeInTheDocument();

    // External Flows tab
    fireEvent.click(screen.getByRole('button', { name: 'External Flows' }));
    expect(screen.getAllByText('Schwab').length).toBeGreaterThan(0);

    // By Account & Asset XIRR tab
    fireEvent.click(screen.getByRole('button', { name: 'By Account & Asset XIRR' }));
    expect(screen.getByText(/Transaction-level constant-FX basis/)).toBeInTheDocument();
    expect(screen.getByText('US brokerage (Schwab + IBKR)')).toBeInTheDocument();
  });

  it('shows ActionErrorBanner + Retry on API failure and recovers on Retry (Rule 12)', async () => {
    vi.mocked(api.getLifetimeGainDrilldown)
      .mockRejectedValueOnce(new Error('500'))
      .mockResolvedValueOnce(LIFETIME_DATA);

    render(
      <HeadlineDrilldownDrawer
        metric="lifetime_gain"
        period="all_time"
        includeNonRebalanceable={false}
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-error')).toBeInTheDocument());
    fireEvent.click(screen.getByTestId('drilldown-retry'));
    await waitFor(() => expect(screen.getByTestId('drilldown-lifetime-gain')).toBeInTheDocument());
  });

  it('closes on Escape key press', async () => {
    const onClose = vi.fn();
    render(
      <HeadlineDrilldownDrawer
        metric="lifetime_gain"
        period="all_time"
        includeNonRebalanceable={false}
        onClose={onClose}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-lifetime-gain')).toBeInTheDocument());
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('wires ReturnsTab and HeroKpis drill-down buttons cleanly', () => {
    const onReturnsDrilldown = vi.fn();
    const mockReturns: PerformanceReturns = {
      twr_cumulative: 12.5,
      twr_ytd: 4.1,
      twr_1y: 10.2,
      mwr_xirr: 11.4,
      investment_bridge: {
        period_start: '2025-01-31',
        period_end: '2026-06-30',
        opening_value: 100000,
        net_external_flow: 10000,
        investment_gain: 15000,
        closing_value: 125000,
      },
      account_series: [],
    };
    render(<ReturnsTab returns={mockReturns} onDrilldown={onReturnsDrilldown} />);
    fireEvent.click(screen.getByTestId('returns-drilldown-xirr'));
    expect(onReturnsDrilldown).toHaveBeenCalledWith('xirr');
    fireEvent.click(screen.getByTestId('returns-drilldown-gain'));
    expect(onReturnsDrilldown).toHaveBeenLastCalledWith('xirr');

    const onOpenXirr = vi.fn();
    render(
      <HeroKpis
        kpi={{ net_worth: 300000, cash_available: 50000 } as any}
        perfReturns={mockReturns}
        marketStatus={null}
        cashFlow={null}
        sparkData={[]}
        delta30d={null}
        pct30d={null}
        sinceLabel="—"
        onOpenXirrDrilldown={onOpenXirr}
      />,
    );
    fireEvent.click(screen.getByTestId('dashboard-xirr-drilldown'));
    expect(onOpenXirr).toHaveBeenCalledTimes(1);
  });

  it('ignores stale out-of-order fetch responses when metric switches (B1)', async () => {
    let resolveSlow!: (v: LifetimeGainDrilldown) => void;
    const slowPromise = new Promise<LifetimeGainDrilldown>((res) => {
      resolveSlow = res;
    });
    vi.mocked(api.getLifetimeGainDrilldown).mockReturnValueOnce(slowPromise);
    vi.mocked(api.getUnrealizedPnlDrilldown).mockResolvedValueOnce(UNREALIZED_DATA);

    const { rerender } = render(
      <HeadlineDrilldownDrawer
        metric="lifetime_gain"
        period="all_time"
        includeNonRebalanceable={false}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByTestId('drilldown-loading')).toBeInTheDocument();

    // Switch metric before the first request completes
    rerender(
      <HeadlineDrilldownDrawer
        metric="unrealized_pnl"
        period="all_time"
        includeNonRebalanceable={false}
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-unrealized-pnl')).toBeInTheDocument());

    // Now the stale first request resolves; it must NOT overwrite unrealized_pnl
    resolveSlow(LIFETIME_DATA);
    await Promise.resolve();
    expect(screen.getByTestId('drilldown-unrealized-pnl')).toBeInTheDocument();
    expect(screen.queryByTestId('drilldown-lifetime-gain')).not.toBeInTheDocument();
  });

  it('propagates null uncosted market_value as dash and renders buckets.unknown warning (B2, B3, B5)', async () => {
    const withUnknown: UnrealizedPnlDrilldown = {
      ...UNREALIZED_DATA,
      buckets: {
        ...UNREALIZED_DATA.buckets,
        unknown: {
          count: 1,
          total_unrealized: null,
          cost_basis: null,
          market_value: 20000,
          assets: [
            {
              asset_id: 'BOND_UNK',
              name: 'Unknown Rate Bond',
              top_class: 'Fixed Income',
              sub_class: 'Bond',
              treatment: 'manual',
              cost_basis: null,
              cost_basis_reason: 'missing_rate',
              market_value: 20000,
              unrealized: null,
              unrealized_reason: 'missing_rate',
              unrealized_pct: null,
              native_currency: 'CNY',
              unrealized_native: null,
              first_acquired: null,
            },
          ],
        },
      },
      uncosted_assets: [
        {
          asset_id: 'MISSING_MV',
          name: 'Missing Native Asset',
          top_class: 'Fixed Income',
          market_value: null,
          market_value_reason: 'missing_native',
          realized: 0,
          reason: 'balance_only',
        },
      ],
      reconciliation: { gains_plus_losses: null, headline_amount: null, difference: null, reconciled: false },
    };
    vi.mocked(api.getUnrealizedPnlDrilldown).mockResolvedValueOnce(withUnknown);

    render(
      <HeadlineDrilldownDrawer
        metric="unrealized_pnl"
        period="all_time"
        includeNonRebalanceable={false}
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-unrealized-pnl')).toBeInTheDocument());
    // B2: null uncosted market_value must show dash, never 0
    const uncostedCard = screen.getByTestId('unrealized-summary-uncosted');
    expect(uncostedCard).toHaveTextContent('—');
    expect(uncostedCard).not.toHaveTextContent(/[¥$]0/);
    // B3: buckets.unknown renders warning section
    expect(screen.getByTestId('unrealized-unknown-section')).toBeInTheDocument();
    expect(screen.getByText('Unknown Rate Bond')).toBeInTheDocument();
    // B5: dilution note money figures carry .money-value class
    const maskedSpans = document.querySelectorAll('.money-value');
    expect(maskedSpans.length).toBeGreaterThan(2);
  });

  it('translates bridge lines and raw backend reason/flow codes without showing raw English labels (B1, B5)', async () => {
    const failedPeriods: LifetimeGainDrilldown = {
      ...LIFETIME_DATA,
      periods: {
        basis: 'investment_accounts_monthly',
        years: [],
        unavailable_reason: 'missing_rate',
        bridge_to_headline: LIFETIME_DATA.periods.bridge_to_headline,
        bridge_unavailable_reason: null,
      },
    };
    vi.mocked(api.getLifetimeGainDrilldown).mockResolvedValueOnce(failedPeriods);

    render(
      <HeadlineDrilldownDrawer
        metric="lifetime_gain"
        period="all_time"
        includeNonRebalanceable={false}
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-lifetime-gain')).toBeInTheDocument());

    // Open uncosted/excluded disclosure: raw 'balance_only' / 'non_rebalanceable' must be translated
    fireEvent.click(screen.getByTestId('drilldown-outside-toggle'));
    expect(screen.getByText('Balance only (no cost basis)')).toBeInTheDocument();
    expect(screen.queryByText('balance_only')).not.toBeInTheDocument();

    // Switch to By Period & Bridge: missing_rate translated, bridge lines translated (no raw backend label)
    fireEvent.click(screen.getByRole('button', { name: 'By Period & Bridge' }));
    expect(screen.getByText(/Missing historical FX rate for this window/)).toBeInTheDocument();
    expect(screen.queryByText('RAW ENGLISH LABEL SHOULD NEVER RENDER')).not.toBeInTheDocument();
    expect(screen.getByText(/Returns investment gain \(2024-12-31 → 2025-12-31\)/)).toBeInTheDocument();
    expect(screen.getByText(/Realized gain of assets of unknown cost/)).toBeInTheDocument();
  });

  it('shows neutral Could not verify badge and unavailable flows notice when data cannot be verified (Round-2 B2, B3)', async () => {
    const unverifiableXirr: XirrDrilldown = {
      ...XIRR_DATA,
      periods: [],
      periods_unavailable_reason: 'missing_rate',
      flows_by_source: [],
      top_flows: [],
      reconciliation: {
        periods_gain_sum: null,
        bridge_gain: null,
        gain_difference: null,
        periods_flow_sum: null,
        bridge_flow: null,
        flow_difference: null,
        reconciled: false,
      },
    };
    vi.mocked(api.getXirrDrilldown).mockResolvedValueOnce(unverifiableXirr);

    const { rerender } = render(
      <HeadlineDrilldownDrawer
        metric="xirr"
        period="all_time"
        includeNonRebalanceable={false}
        surface="returns"
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-xirr')).toBeInTheDocument());
    expect(screen.getByTestId('drilldown-reconciliation-badge')).toHaveTextContent('Could not verify');
    expect(screen.getByTestId('drilldown-reconciliation-badge')).not.toHaveTextContent(/do not match/);

    // External Flows tab shows missing_rate unavailable notice, NOT "No external flows"
    fireEvent.click(screen.getByRole('button', { name: 'External Flows' }));
    expect(screen.getByText(/External flows unavailable:.*Missing historical FX rate/)).toBeInTheDocument();
    expect(screen.queryByText(/No external flows recorded/)).not.toBeInTheDocument();

    // Lifetime Gain with difference: null shows "Could not verify" (not "Not reconciled")
    const unverifiableLifetime: LifetimeGainDrilldown = {
      ...LIFETIME_DATA,
      reconciliation: { assets_sum: null, headline_amount: null, difference: null, reconciled: false },
    };
    vi.mocked(api.getLifetimeGainDrilldown).mockResolvedValueOnce(unverifiableLifetime);
    rerender(
      <HeadlineDrilldownDrawer
        metric="lifetime_gain"
        period="all_time"
        includeNonRebalanceable={false}
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-lifetime-gain')).toBeInTheDocument());
    expect(screen.getByTestId('drilldown-reconciliation-badge')).toHaveTextContent('Could not verify');
    expect(screen.getByTestId('drilldown-reconciliation-badge')).not.toHaveTextContent('Not reconciled');
  });

  it('translates real flow_rules.py flow kinds such as schwab_moneylink (Round-2 B3)', async () => {
    const withRealFlow: XirrDrilldown = {
      ...XIRR_DATA,
      top_flows: [
        { event_date: '2025-06-15', source: 'Schwab', kind: 'schwab_moneylink', amount: 7130, original_amount: 1000, original_currency: 'USD', evidence_status: 'verified' },
      ],
    };
    vi.mocked(api.getXirrDrilldown).mockResolvedValueOnce(withRealFlow);

    render(
      <HeadlineDrilldownDrawer
        metric="xirr"
        period="all_time"
        includeNonRebalanceable={false}
        surface="returns"
        onClose={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('drilldown-xirr')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'External Flows' }));
    expect(screen.getByText('Schwab bank transfer')).toBeInTheDocument();
    expect(screen.queryByText('schwab_moneylink')).not.toBeInTheDocument();
  });
});
