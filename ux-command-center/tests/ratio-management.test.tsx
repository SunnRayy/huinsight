/** Frontend tests for Phase 1B ratio management (docs/api-specs/ratio-management.md, G2). Synthetic data only. */
import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '../test-utils';
import i18n from '../src/i18n';
import { api } from '../src/services/api';
import { RatioManagementBar } from '../components/ratio/RatioManagementBar';
import { RatioRulesCard } from '../components/settings/RatioRulesCard';
import { AllocationCard } from '../pages/dashboard/AllocationCard';
import { Valuation } from '../pages/Valuation';
import type { RatioManagementStatus, RatioSettingsResponse } from '../components/ratio/ratioTypes';

vi.mock('../src/services/api', () => ({
  api: {
    getRatioManagementStatus: vi.fn(),
    getRatioSettings: vi.fn(),
    updateRatioDenominator: vi.fn(),
    createRatioGroup: vi.fn(),
    updateRatioGroup: vi.fn(),
    deleteRatioGroup: vi.fn(),
    getValuationSnapshots: vi.fn(),
    getValuationMacro: vi.fn(),
    getValuationWatchlist: vi.fn(),
    getValuationD1: vi.fn(),
    getValuationAnchors: vi.fn(),
    triggerValuationRefresh: vi.fn(),
    addValuationWatchlist: vi.fn(),
    deleteValuationWatchlist: vi.fn(),
  },
}));

const makeStatus = (over: Partial<RatioManagementStatus> = {}): RatioManagementStatus => ({
  reporting_currency: 'CNY',
  fx_rate: 7.0,
  fx_as_of: '2026-12-22',
  currency_meta: {
    requested: 'CNY',
    requested_from: 'default',
    fx_pair: 'USDCNY',
    fx_source: 'fred',
    fx_basis: 'stored',
    reason: null,
  },
  as_of_date: '2026-12-22',
  oldest_snapshot_date: '2026-12-20',
  excludes_pending_trades: true,
  denominator: {
    mode: 'fixed_amount',
    basis: 'net_of_emergency_fund',
    investable_net_worth: 1100000,
    investable_net_worth_reason: null,
    total_net_worth: 1350000,
    total_net_worth_reason: null,
    emergency_fund_status: 'configured',
    emergency_fund_amount: 100000,
    emergency_fund_reason: null,
    emergency_fund_fixed_amount: 100000,
    emergency_fund_fixed_currency: 'CNY',
    emergency_fund_linked_asset_ids: [],
    emergency_fund_unmatched_asset_ids: [],
    emergency_fund_notes: 'Reserve buffer',
    effective_denominator: 1000000,
    effective_denominator_reason: null,
  },
  groups: [
    {
      group_key: 'metal_basket',
      name: 'Metal Basket',
      name_cn: '贵金属篮子',
      target_pct: 7.0,
      buy_below_pct: 6.0,
      sell_above_pct: 8.0,
      exception_low_pct: 4.0,
      exception_high_pct: 11.0,
      rounding_step: 100,
      funding_source_note: 'Cash reserve account',
      notes: null,
      match_asset_ids: [],
      match_classes: ['Gold'],
      matched_assets: [
        {
          asset_id: 'DEMO_METAL_01',
          asset_name: 'Sample Metal Trust',
          asset_class: 'Gold',
          snapshot_date: '2026-12-22',
          market_value: 68500,
          market_value_reason: null,
          share_pct: 6.85,
        },
      ],
      oldest_snapshot_date: '2026-12-22',
      excluded_emergency_fund_asset_ids: [],
      excluded_non_rebalanceable_asset_ids: [],
      invalid_match_references: [],
      group_value: 68500,
      group_value_reason: null,
      current_pct: 6.85,
      current_pct_reason: null,
      drift_from_target_pct: -0.15,
      status: 'hold',
      status_reason: null,
      action_direction: 'none',
      action_reason: null,
      action_target_pct: null,
      raw_action_amount: null,
      action_amount: null,
      requires_exception_review: false,
    },
    {
      group_key: 'alt_sleeve',
      name: 'Alt Sleeve',
      name_cn: '另类组合',
      target_pct: 3.0,
      buy_below_pct: 2.0,
      sell_above_pct: 4.0,
      exception_low_pct: 1.0,
      exception_high_pct: 6.5,
      rounding_step: 100,
      funding_source_note: 'Unallocated bond ETF',
      notes: null,
      match_asset_ids: ['DEMO_ALT_A', 'DEMO_ALT_B'],
      match_classes: [],
      matched_assets: [
        {
          asset_id: 'DEMO_ALT_A',
          asset_name: 'Sample Alt Fund A',
          asset_class: 'Crypto',
          snapshot_date: '2026-12-22',
          market_value: 9500,
          market_value_reason: null,
          share_pct: 0.95,
        },
        {
          asset_id: 'DEMO_ALT_B',
          asset_name: 'Sample Alt Fund B',
          asset_class: 'Crypto',
          snapshot_date: '2026-12-22',
          market_value: 6950,
          market_value_reason: null,
          share_pct: 0.7,
        },
      ],
      oldest_snapshot_date: '2026-12-22',
      excluded_emergency_fund_asset_ids: [],
      excluded_non_rebalanceable_asset_ids: [],
      invalid_match_references: [],
      group_value: 16450,
      group_value_reason: null,
      current_pct: 1.65,
      current_pct_reason: null,
      drift_from_target_pct: -1.35,
      status: 'buy',
      status_reason: null,
      action_direction: 'buy',
      action_reason: null,
      action_target_pct: 2.0,
      raw_action_amount: 3550,
      action_amount: 3500,
      requires_exception_review: false,
    },
  ],
  overlap_warnings: [],
  ...over,
});

const makeSettings = (): RatioSettingsResponse => ({
  denominator: {
    mode: 'fixed_amount',
    fixed_amount: 100000,
    fixed_currency: 'CNY',
    linked_asset_ids: [],
    notes: 'Reserve buffer',
    updated_at: '2026-12-23T00:00:00+00:00',
  },
  groups: [
    {
      group_key: 'metal_basket',
      name: 'Metal Basket',
      name_cn: '贵金属篮子',
      match_asset_ids: [],
      match_classes: ['Gold'],
      target_pct: 7.0,
      buy_below_pct: 6.0,
      sell_above_pct: 8.0,
      exception_low_pct: 4.0,
      exception_high_pct: 11.0,
      rounding_step: 100,
      funding_source_note: 'Cash reserve account',
      notes: null,
    },
  ],
  candidate_assets: [
    { asset_id: 'CASH_RESERVE_01', asset_name: 'Reserve Cash', asset_class: 'Cash', asset_class_cn: '现金', is_cash_like: true },
    { asset_id: 'DEMO_ALT_A', asset_name: 'Sample Alt Fund A', asset_class: 'Crypto', asset_class_cn: '加密货币', is_cash_like: false },
  ],
  candidate_classes: [
    { name: 'Gold', name_cn: '黄金', parent_name: 'Commodity' },
    { name: 'Crypto', name_cn: '加密货币', parent_name: 'Alternative' },
  ],
  max_groups: 20,
});

describe('Phase 1B Ratio Management UI', () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    await i18n.changeLanguage('en');
    (api.getRatioManagementStatus as any).mockResolvedValue(makeStatus());
    (api.getRatioSettings as any).mockResolvedValue(makeSettings());
    (api.updateRatioDenominator as any).mockResolvedValue(makeSettings().denominator);
    (api.createRatioGroup as any).mockResolvedValue(makeSettings().groups[0]);
    (api.updateRatioGroup as any).mockResolvedValue(makeSettings().groups[0]);
    (api.deleteRatioGroup as any).mockResolvedValue({ group_key: 'metal_basket', deleted: true });
  });

  it('renders denominator equation, hold and buy cards with floored top-up amount', async () => {
    render(<RatioManagementBar />);
    expect(await screen.findByTestId('ratio-denominator-strip')).toHaveTextContent('1,000,000');
    expect(screen.getByTestId('ratio-group-metal_basket')).toHaveTextContent('6.85%');
    expect(screen.getByTestId('ratio-group-metal_basket')).toHaveTextContent('Within band');
    expect(screen.getByTestId('ratio-group-alt_sleeve')).toHaveTextContent('1.65%');
    expect(screen.getByTestId('ratio-group-alt_sleeve')).toHaveTextContent('3,500');
    expect(screen.getByTestId('ratio-group-alt_sleeve')).toHaveTextContent('2.00%');
  });

  it('shows honest emergency-fund-not-set notice (never ¥0) and partial linked warning', async () => {
    const base = makeStatus();
    (api.getRatioManagementStatus as any).mockResolvedValueOnce(
      makeStatus({
        denominator: {
          ...base.denominator,
          mode: 'unset',
          basis: 'gross_investable_ef_unset',
          emergency_fund_status: 'not_set',
          emergency_fund_amount: null,
          emergency_fund_reason: 'not_set',
          effective_denominator: 1100000,
        },
      }),
    );
    const { unmount } = render(<RatioManagementBar />);
    expect(await screen.findByText(/Emergency fund not set/)).toBeInTheDocument();
    expect(screen.queryByTestId('ratio-denominator-strip')).toBeNull();
    unmount();

    (api.getRatioManagementStatus as any).mockResolvedValueOnce(
      makeStatus({
        denominator: {
          ...base.denominator,
          mode: 'linked_assets',
          emergency_fund_status: 'partial',
          emergency_fund_reason: 'partial_unmatched_assets',
          emergency_fund_unmatched_asset_ids: ['CASH_MISSING_1'],
        },
      }),
    );
    render(<RatioManagementBar />);
    expect(await screen.findByText(/CASH_MISSING_1/)).toBeInTheDocument();
  });

  it('handles exception review, below_rounding_step, overlap warning, and zh-CN copy', async () => {
    await i18n.changeLanguage('zh-CN');
    const base = makeStatus();
    (api.getRatioManagementStatus as any).mockResolvedValue(
      makeStatus({
        overlap_warnings: [{ asset_id: 'DEMO_ALT_A', group_keys: ['alt_sleeve', 'metal_basket'] }],
        groups: [
          {
            ...base.groups[1],
            current_pct: 0.85,
            status: 'exception_low',
            requires_exception_review: true,
            action_direction: 'buy',
            action_target_pct: 2.0,
            raw_action_amount: 11500,
            action_amount: 11500,
          },
          {
            ...base.groups[0],
            current_pct: 8.01,
            status: 'reduce',
            action_direction: 'none',
            action_reason: 'below_rounding_step',
            action_target_pct: 8.0,
            raw_action_amount: 42,
            action_amount: 0,
          },
        ],
      }),
    );
    render(<RatioManagementBar />);
    expect(await screen.findByText(/已触发例外评估线/)).toBeInTheDocument();
    expect(screen.getByText(/不足一个取整步长/)).toBeInTheDocument();
    expect(screen.getByText(/DEMO_ALT_A/)).toBeInTheDocument();
  });

  it('shows Retry when API fails without crashing', async () => {
    let failed = true;
    (api.getRatioManagementStatus as any).mockImplementation(() =>
      failed ? Promise.reject(new Error('Could not load ratio management status')) : Promise.resolve(makeStatus()),
    );
    render(<RatioManagementBar />);
    expect(await screen.findByText(/Could not load ratio management status/)).toBeInTheDocument();
    failed = false;
    fireEvent.click(screen.getByRole('button', { name: /Retry/ }));
    expect(await screen.findByTestId('ratio-denominator-strip')).toBeInTheDocument();
  });

  it('saves denominator and creates/deletes groups via RatioRulesCard (and handles 409 error)', async () => {
    (api.createRatioGroup as any).mockRejectedValueOnce(new Error('A ratio group with this key already exists.'));
    render(<RatioRulesCard />);
    expect(await screen.findByTestId('ratio-rules-card')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Save Denominator/ }));
    await waitFor(() => expect(api.updateRatioDenominator).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByRole('button', { name: /Add Group/ }));
    fireEvent.change(screen.getByLabelText(/Group Name/), { target: { value: 'Alt Sleeve' } });
    fireEvent.change(screen.getByLabelText(/Target %/), { target: { value: '3' } });
    fireEvent.change(screen.getByLabelText(/Buy Below %/), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText(/Reduce Above %/), { target: { value: '4' } });
    fireEvent.click(screen.getByRole('button', { name: 'Crypto' }));
    fireEvent.click(screen.getByRole('button', { name: /Save Group/ }));
    expect(await screen.findByTestId('ratio-group-save-error')).toHaveTextContent('already exists');

    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Delete' }));
    await waitFor(() => expect(api.deleteRatioGroup).toHaveBeenCalledWith('metal_basket'));
  });

  it('renders Dashboard AllocationCard compact ratio strip when ratioStatus is provided', () => {
    render(<AllocationCard compassData={[]} ratioStatus={makeStatus()} />);
    const strip = screen.getByTestId('dashboard-ratio-strip');
    expect(strip).toHaveTextContent('Metal Basket');
    expect(strip).toHaveTextContent('6.85%');
    expect(strip).toHaveTextContent('Alt Sleeve');
    expect(strip).toHaveTextContent('1.65%');
  });

  it('renders Valuation HoldingsTable Ratio-Managed subsection from band_position', async () => {
    (api.getValuationMacro as any).mockResolvedValue({ us10y: 4.2, rate_adjustment_factor: 1, source: 'FRED', fallback_used: false });
    (api.getValuationWatchlist as any).mockResolvedValue([]);
    (api.getValuationD1 as any).mockResolvedValue({
      evaluated_for: '2026-12-23',
      method: { decision_lines: [25, 50, 75], near_pp: 0.1 },
      csi: [],
      hsi: { sources: [], veto_gate: 'incomplete', uses_manual: false, dca_pause: null },
    });
    (api.getValuationAnchors as any).mockResolvedValue([]);
    (api.getValuationSnapshots as any).mockResolvedValue([
      {
        id: 10,
        snapshot_date: '2026-12-22',
        ticker: 'DEMO_ALT_A',
        display_name: 'Sample Alt Fund A',
        row_kind: 'holding',
        linked_ticker: null,
        asset_id: 'DEMO_ALT_A',
        asset_class: 'NON_ESTIMABLE',
        pe_ttm: null, pe_forward: null, pb_ratio: null, peg_ratio: null,
        fcf_yield: null, dividend_yield: null, ev_ebitda: null, sec_yield: null,
        pe_ttm_pct: null, pe_fwd_pct: null, pb_pct: null,
        percentile_value: null, percentile_metric: null, pct_years: null,
        valuation_signal: null, signal_basis: null, rate_adjustment_factor: 1,
        data_source: 'none', is_estimable: false, notes: null, created_at: '2026-12-22T01:00:00',
        display_mode: 'band_position',
        band_position: {
          group_key: 'alt_sleeve',
          group_name: 'Alt Sleeve',
          current_pct: 1.65,
          asset_pct: 0.95,
          denominator_basis: 'net_of_emergency_fund',
          target_band: { target_pct: 3.0, buy_below_pct: 2.0, sell_above_pct: 4.0, exception_low_pct: 1.0, exception_high_pct: 6.5 },
          status: 'buy',
          status_reason: null,
        },
      },
    ]);

    render(<Valuation />);
    const sec = await screen.findByTestId('valuation-ratio-managed');
    expect(sec).toHaveTextContent('Sample Alt Fund A');
    expect(sec).toHaveTextContent('Alt Sleeve');
    expect(sec).toHaveTextContent('1.65%');
    expect(sec).toHaveTextContent('2.00–4.00%');
    expect(sec).toHaveTextContent('Buy');
  });
});
