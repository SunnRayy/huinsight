/** Frontend tests for Phase 2A Rules, Deadlines, Earmarks, Theses & Watchers (docs/api-specs/rules-and-watchers.md G2). Synthetic fixtures only. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import { api } from '../src/services/api';
import { watchersApi } from '../src/services/api/watchers';
import { WatchDeskTab } from '../components/watchers/WatchDeskTab';
import { ValuationReviewsTab } from '../components/watchers/ValuationReviewsTab';
import { StrategyAlignmentCards } from '../components/advisor/StrategyAlignmentCards';
import { ActionCenter, alertHref, selectDashboardAlerts } from '../pages/dashboard/DashboardCards';
import type { ByDesignDeviation, DecisionAlert } from '../src/services/api';
import type {
  AssetThesesResponse,
  CashEarmarksResponse,
  DeviationExemptionsResponse,
  ObligationsListResponse,
  ValuationReviewsResponse,
} from '../components/watchers/watcherTypes';

const apiMocks = vi.hoisted(() => ({
  getObligations: vi.fn(),
  createObligation: vi.fn(),
  updateObligation: vi.fn(),
  transitionObligation: vi.fn(),
  deleteObligation: vi.fn(),
  getCashEarmarks: vi.fn(),
  createCashEarmark: vi.fn(),
  updateCashEarmark: vi.fn(),
  deleteCashEarmark: vi.fn(),
  getAssetTheses: vi.fn(),
  upsertAssetThesis: vi.fn(),
  reviewAssetThesis: vi.fn(),
  deleteAssetThesis: vi.fn(),
  getDeviationExemptions: vi.fn(),
  createDeviationExemption: vi.fn(),
  updateDeviationExemption: vi.fn(),
  deleteDeviationExemption: vi.fn(),
  getValuationReviews: vi.fn(),
  scanValuationReviews: vi.fn(),
  submitValuationRuling: vi.fn(),
  getStrategyAlignment: vi.fn(),
}));

const authFetchMock = vi.hoisted(() => vi.fn());

vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return {
    ...actual,
    getStrategyAlignment: apiMocks.getStrategyAlignment,
    api: { ...actual.api, ...apiMocks },
  };
});

vi.mock('../src/services/authFetch', () => ({
  authFetch: authFetchMock,
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

const makeObligations = (): ObligationsListResponse => ({
  as_of: '2026-12-24',
  summary: { active: 2, overdue: 1, due_soon: 1, snoozed: 0, completed: 1 },
  obligations: [
    {
      id: 1,
      title: 'Renew quarterly standing buy order',
      category: 'standing_order',
      due_date: '2026-12-20',
      days_until_due: -4,
      remind_days_before: 14,
      status: 'active',
      urgency: 'overdue',
      snoozed_until: null,
      snooze_expired: false,
      recurrence_months: 3,
      recurrence_anchor_day: 20,
      parent_obligation_id: null,
      asset_id: 'DEMO_EQ_A',
      asset_name: 'Demo Equity A',
      group_key: null,
      rule_bucket: 'value',
      target_quantity: 100,
      notes: 'Keep limit order active',
      completed_at: null,
      created_at: '2026-12-01T00:00:00',
      updated_at: '2026-12-01T00:00:00',
    },
    {
      id: 2,
      title: 'Compliance window check',
      category: 'compliance_window',
      due_date: '2026-12-28',
      days_until_due: 4,
      remind_days_before: 7,
      status: 'snoozed',
      urgency: 'due_soon',
      snoozed_until: '2026-12-23',
      snooze_expired: true,
      recurrence_months: null,
      recurrence_anchor_day: 28,
      parent_obligation_id: null,
      asset_id: null,
      asset_name: null,
      group_key: null,
      rule_bucket: 'compliance',
      target_quantity: null,
      notes: null,
      completed_at: null,
      created_at: '2026-12-01T00:00:00',
      updated_at: '2026-12-01T00:00:00',
    },
  ],
});

const makeEarmarks = (over: Partial<CashEarmarksResponse> = {}): CashEarmarksResponse => ({
  reporting_currency: 'CNY',
  fx_rate: 7.0,
  fx_as_of: '2026-12-24',
  currency_meta: {
    requested: 'CNY',
    requested_from: 'default',
    fx_pair: 'USDCNY',
    fx_source: 'fred',
    fx_basis: 'stored',
    reason: null,
  },
  as_of: '2026-12-24',
  reconciliation: {
    emergency_fund_source: 'ratio_management_1b',
    emergency_fund_mode: 'linked_assets',
    emergency_fund_status: 'configured',
    emergency_fund_amount: 100000,
    emergency_fund_reason: null,
    emergency_fund_in_liquid: 100000,
    emergency_fund_in_liquid_reason: null,
    emergency_fund_linked_asset_ids: ['DEMO_CASH_B'],
    emergency_fund_non_liquid_asset_ids: ['DEMO_BOND_C'],
    active_earmarks_count: 1,
    active_earmarks_total: 50000,
    active_earmarks_reason: null,
    liquid_earmarks_total: 50000,
    liquid_earmarks_reason: null,
    non_liquid_earmarks_total: 10000,
    non_liquid_earmarks_reason: null,
    liquid_cash_total: 200000,
    liquid_cash_reason: null,
    unencumbered_cash: 50000,
    unencumbered_cash_reason: null,
    overlap_warnings: [{ earmark_id: 10, earmark_name: 'Dry Powder Pool', asset_id: 'DEMO_CASH_B' }],
    over_allocated_assets: [{ asset_id: 'DEMO_CASH_B', earmarked_total: 120000, holding_value: 100000 }],
  },
  earmarks: [
    {
      id: 10,
      name: 'Dry Powder Pool',
      purpose: 'Staged equity deployment',
      category: 'deployment_pool',
      allocation_mode: 'linked_asset_amount',
      asset_id: 'DEMO_CASH_B',
      asset_name: 'Demo Cash Reserve',
      account_label: 'Broker Cash',
      amount: 50000,
      currency: 'CNY',
      shares: null,
      status: 'active',
      deadline_date: '2027-03-31',
      obligation_id: 42,
      notes: null,
      created_at: '2026-12-01T00:00:00',
      updated_at: '2026-12-01T00:00:00',
      holding_currency: 'CNY',
      in_liquid_set: true,
      resolved_value: 50000,
      resolved_value_reason: null,
      holding_value: 100000,
      holding_value_reason: null,
      overlaps_emergency_fund: true,
      exceeds_holding_value: false,
    },
  ],
  candidate_assets: [
    { asset_id: 'DEMO_CASH_B', asset_name: 'Demo Cash Reserve', asset_class: 'Cash', asset_class_cn: '现金', currency: 'CNY', is_cash_like: true, in_liquid_set: true },
  ],
  ...over,
});

const makeTheses = (): AssetThesesResponse => ({
  as_of: '2026-12-24',
  summary: {
    total_active: 1,
    held_with_thesis: 1,
    held_rebalanceable_non_cash_total: 3,
    review_due_count: 1,
    anchor_invalidated_count: 1,
  },
  theses: [
    {
      asset_id: 'DEMO_EQ_A',
      asset_name: 'Demo Equity A',
      asset_class: 'Equity',
      asset_class_cn: '股票',
      is_held: true,
      thesis_summary: 'Compounder with durable moat',
      invalidation_criteria: 'Operating margin falls below 15%',
      exit_plan: 'Trim in two tranches over 60 days',
      rule_bucket: 'value',
      effective_bucket: 'value',
      next_review_date: '2026-12-20',
      review_cadence_days: 90,
      review_due: true,
      anchor_ticker: 'ACME',
      linked_anchor: {
        ticker: 'ACME',
        metric: 'pe_ttm',
        current_value: 31.5,
        invalidation_threshold: 30.0,
        recovery_threshold: 18.0,
        status: 'invalidated',
        status_reason: null,
        invalidation_distance_pct: 5.0,
        price_is_stale: true,
        denominator_is_stale: false,
      },
      source_memo_id: 9,
      recent_decision_count: 2,
      status: 'active',
      last_reviewed_at: '2026-09-15T00:00:00',
      created_at: '2026-09-15T00:00:00',
      updated_at: '2026-09-15T00:00:00',
    },
  ],
  candidate_assets: [
    { asset_id: 'DEMO_EQ_A', asset_name: 'Demo Equity A', asset_class: 'Equity', asset_class_cn: '股票', has_thesis: true, effective_bucket: 'value' },
    { asset_id: 'DEMO_EQ_C', asset_name: 'Demo Equity C', asset_class: 'Equity', asset_class_cn: '股票', has_thesis: false, effective_bucket: 'value' },
  ],
});

const makeExemptions = (): DeviationExemptionsResponse => ({
  as_of: '2026-12-24',
  exemptions: [
    {
      id: 1,
      asset_class: 'Cash',
      asset_class_cn: '现金',
      direction: 'overweight',
      max_exempt_drift_pp: 15,
      reason_code: 'earmarked_staging_pool',
      reason_note: 'Temporary cash staging pool for Q1 buys',
      expires_on: '2027-03-31',
      is_expired: false,
      earmark_id: 10,
      earmark_lapsed: false,
      obligation_id: null,
      is_active: true,
      effective_state: 'active',
      created_at: '2026-12-01T00:00:00',
      updated_at: '2026-12-01T00:00:00',
    },
    {
      id: 2,
      asset_class: 'Equity',
      asset_class_cn: '股票',
      direction: 'underweight',
      max_exempt_drift_pp: 10,
      reason_code: 'strategic_transition',
      reason_note: 'Expired transition window',
      expires_on: '2026-12-01',
      is_expired: true,
      earmark_id: null,
      earmark_lapsed: false,
      obligation_id: null,
      is_active: true,
      effective_state: 'expired',
      created_at: '2026-11-01T00:00:00',
      updated_at: '2026-11-01T00:00:00',
    },
  ],
  candidate_classes: [
    { name: 'Equity', name_cn: '股票' },
    { name: 'Cash', name_cn: '现金' },
  ],
});

const makeValuationReviews = (): ValuationReviewsResponse => ({
  as_of: '2026-12-24',
  counts: {
    needs_decision: 1,
    unruled_high: 1,
    due_for_recheck: 0,
    ruled_active: 1,
    resolved: 0,
    not_assessed: 2,
  },
  reviews: [
    {
      id: null,
      asset_id: 'DEMO_EQ_A',
      asset_name: 'Demo Equity A',
      asset_class: 'Equity',
      asset_class_cn: '股票',
      is_held: true,
      live_state: 'triggered',
      trigger_source: 'anchor_invalidated',
      trigger_metric: 'pe_ttm',
      trigger_value: 31.5,
      trigger_percentile: 92.4,
      ruled_metric: null,
      ruled_value: null,
      ruled_percentile: null,
      current_metric: 'pe_ttm',
      current_value: 31.5,
      current_percentile: 92.4,
      status: 'pending_scan',
      is_latest: true,
      ruling: null,
      rationale: null,
      next_review_date: null,
      recheck_percentile_step: 5.0,
      recheck_due: false,
      recheck_reason: null,
      needs_decision: true,
      thesis_summary: 'Compounder with durable moat',
      invalidation_criteria: 'Operating margin falls below 15%',
      opened_at: null,
      last_reviewed_at: null,
      resolved_at: null,
    },
    {
      id: 7,
      asset_id: 'DEMO_EQ_B',
      asset_name: 'Demo Equity B',
      asset_class: 'Equity',
      asset_class_cn: '股票',
      is_held: true,
      live_state: 'triggered',
      trigger_source: 'valuation_high',
      trigger_metric: 'pe_ttm',
      trigger_value: 28.0,
      trigger_percentile: 86.0,
      ruled_metric: 'pe_ttm',
      ruled_value: 28.0,
      ruled_percentile: 86.0,
      current_metric: 'pe_ttm',
      current_value: 28.5,
      current_percentile: 87.0,
      status: 'ruled',
      is_latest: true,
      ruling: 'pause_buying',
      rationale: 'Keep core shares but pause new buys until valuation cools',
      next_review_date: '2027-02-20',
      recheck_percentile_step: 5.0,
      recheck_due: false,
      recheck_reason: null,
      needs_decision: false,
      thesis_summary: null,
      invalidation_criteria: null,
      opened_at: '2026-12-10T00:00:00',
      last_reviewed_at: '2026-12-12T00:00:00',
      resolved_at: null,
    },
  ],
});

beforeEach(async () => {
  vi.clearAllMocks();
  authFetchMock.mockResolvedValue({ ok: false, status: 404, json: async () => null });
  await act(async () => {
    await i18n.changeLanguage('en');
  });
  apiMocks.getObligations.mockResolvedValue(makeObligations());
  apiMocks.createObligation.mockResolvedValue(makeObligations().obligations[0]);
  apiMocks.transitionObligation.mockResolvedValue({ obligation: makeObligations().obligations[0], next_obligation: null });
  apiMocks.deleteObligation.mockResolvedValue({ id: 1, deleted: true });
  apiMocks.getCashEarmarks.mockResolvedValue(makeEarmarks());
  apiMocks.createCashEarmark.mockResolvedValue(makeEarmarks().earmarks[0]);
  apiMocks.updateCashEarmark.mockResolvedValue(makeEarmarks().earmarks[0]);
  apiMocks.deleteCashEarmark.mockResolvedValue({ id: 10, deleted: true });
  apiMocks.getAssetTheses.mockResolvedValue(makeTheses());
  apiMocks.upsertAssetThesis.mockResolvedValue(makeTheses().theses[0]);
  apiMocks.reviewAssetThesis.mockResolvedValue(makeTheses().theses[0]);
  apiMocks.deleteAssetThesis.mockResolvedValue({ asset_id: 'DEMO_EQ_A', deleted: true });
  apiMocks.getDeviationExemptions.mockResolvedValue(makeExemptions());
  apiMocks.createDeviationExemption.mockResolvedValue(makeExemptions().exemptions[0]);
  apiMocks.updateDeviationExemption.mockResolvedValue(makeExemptions().exemptions[0]);
  apiMocks.deleteDeviationExemption.mockResolvedValue({ id: 1, deleted: true });
  apiMocks.getValuationReviews.mockResolvedValue(makeValuationReviews());
  apiMocks.scanValuationReviews.mockResolvedValue({
    as_of: '2026-12-24', scanned: 8, opened: 1, refreshed: 1, resolved_cooled: 0, resolved_sold: 0, not_assessed: 2,
  });
  apiMocks.submitValuationRuling.mockResolvedValue(makeValuationReviews().reviews[1]);
});

afterEach(async () => {
  cleanup();
  await act(async () => {
    await i18n.changeLanguage('en');
  });
});

describe('Strategy → Watch Desk (all 4 sections)', () => {
  it('renders Obligations, completes recurring item with advance_next, and handles snooze error', async () => {
    apiMocks.transitionObligation.mockRejectedValueOnce(
      new Error('Hard deadlines and compliance windows cannot be snoozed past their due date.'),
    );
    render(<WatchDeskTab />);

    const row1 = await screen.findByTestId('obligation-row-1');
    expect(within(row1).getByText('Renew quarterly standing buy order')).toBeInTheDocument();
    expect(within(row1).getByText('Overdue')).toBeInTheDocument();
    expect(within(screen.getByTestId('obligation-row-2')).getByText('Snooze expired')).toBeInTheDocument();

    // Snooze on already-overdue obligation pre-fills today + 7d (2026-12-24 + 7d = 2026-12-31)
    fireEvent.click(within(row1).getByRole('button', { name: /Snooze/ }));
    const overdueSnoozeDialog = screen.getByRole('dialog');
    expect(within(overdueSnoozeDialog).getByLabelText('Snooze until')).toHaveValue('2026-12-31');
    fireEvent.click(within(overdueSnoozeDialog).getByRole('button', { name: 'Cancel' }));

    // Snooze failure keeps modal open and shows error banner
    fireEvent.click(within(screen.getByTestId('obligation-row-2')).getByRole('button', { name: /Snooze/ }));
    const dialog = screen.getByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Snooze' }));
    expect(await screen.findByTestId('obligation-snooze-error')).toHaveTextContent('cannot be snoozed past their due date');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    // 2-click inline delete confirmation
    fireEvent.click(within(row1).getByRole('button', { name: 'Delete' }));
    expect(apiMocks.deleteObligation).not.toHaveBeenCalled();
    fireEvent.click(within(row1).getByRole('button', { name: 'Confirm Delete' }));
    await waitFor(() => expect(apiMocks.deleteObligation).toHaveBeenCalledWith(1));

    // Complete recurring obligation with advance_next=true
    fireEvent.click(within(row1).getByRole('button', { name: /Complete/ }));
    const compDialog = screen.getByRole('dialog');
    expect(within(compDialog).getByText(/Create next cycle automatically/)).toBeInTheDocument();
    fireEvent.click(within(compDialog).getByRole('button', { name: 'Mark Completed' }));
    await waitFor(() =>
      expect(apiMocks.transitionObligation).toHaveBeenLastCalledWith(1, { action: 'complete', advance_next: true }),
    );
  });

  it('switches to Cash Earmarks, shows 1B reconciliation, overlap & non-liquid notices, honest EF unset, and sends status on PUT', async () => {
    render(<WatchDeskTab />);
    fireEvent.click(await screen.findByTestId('watch-desk-section-earmarks'));

    const strip = await screen.findByTestId('earmarks-reconciliation-strip');
    expect(strip).toHaveTextContent('200,000');
    expect(strip).toHaveTextContent('100,000');
    expect(screen.getByText(/overlaps emergency-fund asset DEMO_CASH_B/)).toBeInTheDocument();
    expect(screen.getByText(/Asset DEMO_CASH_B is over-allocated/)).toBeInTheDocument();
    expect(screen.getByText(/DEMO_BOND_C/)).toBeInTheDocument();

    // Edit earmark -> PUT must always include status AND preserve obligation_id
    const row = screen.getByTestId('earmark-row-10');
    fireEvent.click(within(row).getByRole('button', { name: 'Edit' }));
    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Status'), { target: { value: 'released' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(apiMocks.updateCashEarmark).toHaveBeenCalledWith(
        10,
        expect.objectContaining({
          status: 'released',
          allocation_mode: 'linked_asset_amount',
          asset_id: 'DEMO_CASH_B',
          obligation_id: 42,
        }),
      ),
    );

    // Honest EF unset state (never ¥0)
    cleanup();
    const base = makeEarmarks();
    apiMocks.getCashEarmarks.mockResolvedValue(
      makeEarmarks({
        reconciliation: {
          ...base.reconciliation,
          emergency_fund_mode: 'unset',
          emergency_fund_status: 'not_set',
          emergency_fund_in_liquid: null,
          emergency_fund_in_liquid_reason: 'not_set',
          unencumbered_cash: 150000,
          unencumbered_cash_reason: 'gross_ef_unset',
          overlap_warnings: [],
          over_allocated_assets: [],
          emergency_fund_non_liquid_asset_ids: [],
          non_liquid_earmarks_total: 0,
        },
      }),
    );
    render(<WatchDeskTab />);
    fireEvent.click(await screen.findByTestId('watch-desk-section-earmarks'));
    expect(await screen.findByTestId('earmarks-ef-kpi')).toHaveTextContent('Emergency fund not set');
    expect(screen.getByTestId('earmarks-unencumbered-kpi')).toHaveTextContent('Gross (emergency fund not set)');
  });

  it('switches to Asset Theses, renders coverage KPI, linked 1A anchor, and triggers 1-click Mark Reviewed', async () => {
    render(<WatchDeskTab />);
    fireEvent.click(await screen.findByTestId('watch-desk-section-theses'));

    expect(await screen.findByTestId('theses-summary-strip')).toHaveTextContent('1 / 3');
    const card = screen.getByTestId('thesis-card-DEMO_EQ_A');
    expect(within(card).getByText('Compounder with durable moat')).toBeInTheDocument();
    const anchor = screen.getByTestId('thesis-anchor-DEMO_EQ_A');
    expect(anchor).toHaveTextContent('ACME');
    expect(anchor).toHaveTextContent('Invalidated');
    expect(anchor).toHaveTextContent('+5.0%');
    expect(anchor).toHaveTextContent('Stale reading');

    fireEvent.click(within(card).getByRole('button', { name: /Mark Reviewed/ }));
    await waitFor(() => expect(apiMocks.reviewAssetThesis).toHaveBeenCalledWith('DEMO_EQ_A', {}));

    // Edit thesis -> PUT must preserve source_memo_id
    fireEvent.click(within(card).getByRole('button', { name: 'Edit' }));
    const dialog = screen.getByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(apiMocks.upsertAssetThesis).toHaveBeenCalledWith(
        'DEMO_EQ_A',
        expect.objectContaining({ source_memo_id: 9, status: 'active' }),
      ),
    );

    // Add Thesis dropdown excludes assets that already have a thesis
    fireEvent.click(screen.getByRole('button', { name: /Add Thesis/ }));
    const addDialog = screen.getByRole('dialog');
    const assetSelect = within(addDialog).getByLabelText('Asset');
    expect(within(assetSelect).queryByText(/DEMO_EQ_A/)).not.toBeInTheDocument();
    expect(within(assetSelect).getByText(/DEMO_EQ_C/)).toBeInTheDocument();
    fireEvent.click(within(addDialog).getByRole('button', { name: 'Cancel' }));
  });

  it('switches to Exemptions, shows expired notice, enforces cap-or-expiry guard, and creates exemption', async () => {
    render(<WatchDeskTab />);
    fireEvent.click(await screen.findByTestId('watch-desk-section-exemptions'));

    expect(await screen.findByText(/1 exemption has expired/)).toBeInTheDocument();
    expect(within(screen.getByTestId('exemption-row-1')).getByText('Active')).toBeInTheDocument();
    expect(within(screen.getByTestId('exemption-row-2')).getByText('Expired')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Add Exemption/ }));
    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText(/Reason note/), { target: { value: 'Planned dry powder buffer' } });
    // Clear both cap and expiry -> Save button must disable (guard required)
    fireEvent.change(within(dialog).getByLabelText(/Max exempt drift/), { target: { value: '' } });
    expect(within(dialog).getByRole('button', { name: 'Save' })).toBeDisabled();

    fireEvent.change(within(dialog).getByLabelText(/Max exempt drift/), { target: { value: '12' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(apiMocks.createDeviationExemption).toHaveBeenCalledWith(
        expect.objectContaining({ asset_class: 'Equity', max_exempt_drift_pp: 12, is_active: true }),
      ),
    );
  });
});

describe('Strategy Alignment "By design" pill & Reviews Valuation Reviews tab', () => {
  it('renders "By design" pill and verbatim reason note on exempted class in StrategyAlignmentCards', async () => {
    apiMocks.getStrategyAlignment.mockResolvedValue({
      as_of: '2026-12-24',
      allocation: {
        risk_profile: { id: 1, name: '均衡型', name_en: 'Balanced', is_default: false },
        classes: [
          {
            class_name: 'Cash',
            class_name_cn: '现金',
            actual_pct: 12,
            target_pct: 2,
            drift_pct: 10,
            tolerance_pct: 5,
            status: 'over',
            by_design_exemption: {
              id: 1,
              reason_code: 'earmarked_staging_pool',
              reason_note: 'Temporary cash staging pool for Q1 buys',
              expires_on: '2027-03-31',
              max_exempt_drift_pp: 15,
            },
          },
        ],
        largest_drift: { class_name: 'Cash', class_name_cn: '现金', drift_pct: 10 },
        drifting_count: 1,
        exempted_drifting_count: 1,
        report_path: '/compass',
      },
      memo_share: { days: 90, from: '2026-09-25', to: '2026-12-24', decisions: 0, memo_linked: 0, pct: null },
      trading_frequency: { max_decisions_per_30_days: null, threshold_source: 'default', windows: [] },
      errors: {},
    });
    render(<StrategyAlignmentCards />);

    expect(await screen.findByTestId('by-design-pill-Cash')).toHaveTextContent('By design');
    expect(screen.getByText('Temporary cash staging pool for Q1 buys')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Manage exemptions' }))
      .toHaveAttribute('href', '/advisor/strategy?tab=watch-desk&section=exemptions');
    expect(screen.getByTestId('allocation-largest')).toHaveTextContent('1 by design');
  });

  it('renders ValuationReviewsTab live trigger, not_assessed pill, Scan Now, and 1-click Ruling modal', async () => {
    render(<ValuationReviewsTab />);

    expect(await screen.findByTestId('valuation-not-assessed-pill')).toHaveTextContent('2 holdings not assessed');
    const row = screen.getByTestId('valuation-review-row-DEMO_EQ_A');
    expect(within(row).getByText('Anchor invalidated')).toBeInTheDocument();
    expect(within(row).getByTestId('valuation-review-thesis-DEMO_EQ_A')).toHaveTextContent('Compounder with durable moat');

    // Scan Now
    fireEvent.click(screen.getByRole('button', { name: /Scan Now/ }));
    expect(await screen.findByText(/Scanned 8 holdings/)).toBeInTheDocument();

    // 1-click Ruling on live pending_scan candidate (sends asset_id)
    fireEvent.click(within(row).getByRole('button', { name: /Record Ruling/ }));
    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Ruling'), { target: { value: 'start_trim_review' } });
    fireEvent.change(within(dialog).getByLabelText('Rationale'), { target: { value: 'Anchor breached above 30x; begin staged trim' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save Ruling' }));

    await waitFor(() =>
      expect(apiMocks.submitValuationRuling).toHaveBeenCalledWith(
        expect.objectContaining({
          asset_id: 'DEMO_EQ_A',
          ruling: 'start_trim_review',
          rationale: 'Anchor breached above 30x; begin staged trim',
        }),
      ),
    );
  });

  it('places superseded older ruled rows (is_latest=false) in Resolved tab instead of Ruled tab', async () => {
    const base = makeValuationReviews();
    const latestRuled = { ...base.reviews[1], id: 7, is_latest: true, rationale: 'Latest ruling rationale' };
    const supersededRuled = {
      ...base.reviews[1],
      id: 6,
      is_latest: false,
      ruling: 'hold_overvalued' as const,
      rationale: 'Older superseded ruling',
    };
    apiMocks.getValuationReviews.mockResolvedValue({
      as_of: '2026-12-24',
      counts: { needs_decision: 0, unruled_high: 0, due_for_recheck: 0, ruled_active: 1, resolved: 1, not_assessed: 0 },
      reviews: [latestRuled, supersededRuled],
    });
    render(<ValuationReviewsTab />);

    // Ruled (active) tab shows only the 1 latest ruling
    fireEvent.click(await screen.findByTestId('valuation-review-filter-ruled_active'));
    expect(screen.getAllByTestId('valuation-review-row-DEMO_EQ_B')).toHaveLength(1);
    expect(screen.getByText('Latest ruling rationale')).toBeInTheDocument();
    expect(screen.queryByText('Older superseded ruling')).not.toBeInTheDocument();

    // Resolved tab shows the 1 superseded ruling
    fireEvent.click(screen.getByTestId('valuation-review-filter-resolved'));
    expect(screen.getAllByTestId('valuation-review-row-DEMO_EQ_B')).toHaveLength(1);
    expect(screen.getByText('Older superseded ruling')).toBeInTheDocument();
    expect(screen.queryByText('Latest ruling rationale')).not.toBeInTheDocument();
  });

  it('renders live current_metric/value/percentile triple together without mixing stored trigger_metric/percentile', async () => {
    const base = makeValuationReviews();
    const escalated = {
      ...base.reviews[1],
      id: 9,
      asset_id: 'DEMO_EQ_ESC',
      asset_name: 'Demo Escalated',
      trigger_source: 'valuation_high' as const,
      trigger_metric: 'pe_forward',
      trigger_value: 30,
      trigger_percentile: 88,
      current_metric: 'pb_ratio',
      current_value: 6.0,
      current_percentile: null,
      recheck_due: true,
      recheck_reason: 'anchor_escalated' as const,
      needs_decision: true,
      is_latest: true,
    };
    apiMocks.getValuationReviews.mockResolvedValue({
      as_of: '2026-12-24',
      counts: { needs_decision: 1, unruled_high: 0, due_for_recheck: 1, ruled_active: 0, resolved: 0, not_assessed: 0 },
      reviews: [escalated],
    });
    render(<ValuationReviewsTab />);

    const row = await screen.findByTestId('valuation-review-row-DEMO_EQ_ESC');
    expect(row).toHaveTextContent('pb_ratio');
    expect(row).toHaveTextContent('6.00');
    expect(row).not.toHaveTextContent('pe_forward');
    expect(row).not.toHaveTextContent('88.0%');
  });
});

describe('Dashboard ActionCenter watcher alerts, protection & zh-CN localization', () => {
  const mk = (category: DecisionAlert['category'], priority: DecisionAlert['priority'], data: Record<string, unknown>): DecisionAlert => ({
    category, priority, title: `raw ${category}`, message: 'raw msg', data,
  });

  it('routes all 4 watcher alert categories, protects high-priority obligation & valuation_review, and renders muted by_design_deviations chip', () => {
    const ob = mk('obligation', 'high', { kind: 'obligation_overdue', count: 1, link: '/advisor/strategy?tab=watch-desk&section=obligations' });
    const th = mk('thesis_review', 'medium', { kind: 'thesis_review_due', count: 2 });
    const ex = mk('exemption', 'medium', { kind: 'exemption_expired', count: 1 });
    const vr = mk('valuation_review', 'high', { kind: 'unruled_high', count: 1, link: '/advisor/reviews?tab=valuation-reviews' });

    expect(alertHref(ob)).toBe('/advisor/strategy?tab=watch-desk&section=obligations');
    expect(alertHref(th)).toBe('/advisor/strategy?tab=watch-desk&section=theses');
    expect(alertHref(ex)).toBe('/advisor/strategy?tab=watch-desk&section=exemptions');
    expect(alertHref(vr)).toBe('/advisor/reviews?tab=valuation-reviews');

    const filler = Array.from({ length: 6 }, (_, i) => mk('strategy', 'low', { idx: i }));
    const selected = selectDashboardAlerts([...filler, ob, vr], 6);
    expect(selected).toHaveLength(6);
    expect(selected).toContain(ob);
    expect(selected).toContain(vr);

    const byDesign: ByDesignDeviation[] = [{
      asset_class: 'Cash', asset_class_cn: '现金', drift_pct: 8.2, actual_pct: 10.2, target_pct: 2.0,
      exemption_id: 1, reason_code: 'earmarked_staging_pool', reason_note: 'Temporary cash staging', expires_on: '2027-03-31',
    }];
    render(<ActionCenter alerts={[ob, th, ex, vr]} byDesignDeviations={byDesign} />);

    expect(screen.getByText('1 reminder overdue')).toBeInTheDocument();
    expect(screen.getByText('2 asset theses due for review')).toBeInTheDocument();
    expect(screen.getByText('1 deviation exemption expired or lapsed')).toBeInTheDocument();
    expect(screen.getByText('1 overvalued holding needs a ruling')).toBeInTheDocument();
    expect(screen.getByTestId('by-design-deviations-chip')).toHaveAttribute('href', '/advisor/strategy?tab=alignment');
    expect(screen.getByTestId('by-design-deviations-chip')).toHaveTextContent('1 by-design deviation noted');
  });

  it('renders localized zh-CN copy for Watch Desk, Valuation Reviews, ActionCenter, and translated API error codes', async () => {
    await act(async () => {
      await i18n.changeLanguage('zh-CN');
    });

    const ob = mk('obligation', 'high', { kind: 'obligation_overdue', count: 2 });
    const vr = mk('valuation_review', 'high', { kind: 'unruled_high', count: 1 });
    render(<ActionCenter alerts={[ob, vr]} />);
    expect(screen.getByText('2 项到期提醒已逾期')).toBeInTheDocument();
    expect(screen.getByText('1 项高估持仓待裁决')).toBeInTheDocument();

    // Error-code translation via watchersApi (never leaks raw snake_case code)
    authFetchMock.mockResolvedValueOnce({
      ok: false,
      status: 422,
      clone() { return this; },
      json: async () => ({ detail: 'obligation_snooze_past_deadline' }),
    });
    await expect(
      watchersApi.transitionObligation(1, { action: 'snooze', snoozed_until: '2027-01-01' }),
    ).rejects.toThrow('硬性截止日与合规处置窗口不得延后至截止日期之后。');
  });
});
