/** Phase 2B Monthly-Check Cockpit tests (docs/api-specs/monthly-check-cockpit.md Section E2). */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render as bareRender } from '@testing-library/react';
import { act, fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import { withServed } from '../src/services/servedCurrency';
import { Compass } from '../pages/Compass';
import { ActionCenter } from '../pages/dashboard/DashboardCards';
import { MonthEndIntakeDesk } from '../components/intake/MonthEndIntakeDesk';
import type { MonthlyCheckResponse } from '../components/monthly-check/monthlyCheckTypes';

const apiMocks = vi.hoisted(() => ({
  getCompassSummary: vi.fn(),
  getCompassAllocation: vi.fn(),
  getRatioManagementStatus: vi.fn(),
  getMonthlyCheckSnapshot: vi.fn(),
  getLatestIntakeRun: vi.fn(),
  createIntakeBatch: vi.fn(),
  uploadIntakeFile: vi.fn(),
  validateIntakeBatch: vi.fn(),
  commitIntakeBatch: vi.fn(),
}));

vi.mock('../src/services/api', () => ({ api: apiMocks }));
vi.mock('../src/context/usePortfolioFilter', () => ({
  usePortfolioFilter: () => ({ includeNonRebalanceable: false, setIncludeNonRebalanceable: vi.fn() }),
  PortfolioFilterProvider: ({ children }: { children: React.ReactNode }) => children,
}));

const resIn = (code: 'CNY' | 'USD') =>
  ({ headers: new Headers({ 'X-Reporting-Currency': code }) }) as unknown as Response;

function makeSnapshot(overrides: Partial<MonthlyCheckResponse> = {}): MonthlyCheckResponse {
  const base: MonthlyCheckResponse = {
    reporting_currency: 'CNY',
    fx_rate: 7.0,
    fx_as_of: '2026-12-24',
    currency_meta: {
      requested: 'CNY',
      requested_from: 'default',
      fx_pair: 'USDCNY',
      fx_source: 'FRED:DEXCHUS',
      fx_basis: 'stored',
      reason: null,
    },
    as_of: '2026-12-24',
    checklist_summary: {
      overall_status: 'attention_needed',
      partial: false,
      has_blockers: false,
      blocker_reasons: [],
      data_ready: true,
      month_end_waiting_incomplete: false,
      month_end_overdue: false,
      stale_sources_count: 0,
      unknown_sources_count: 0,
      month_end_state: 'included',
      ratio_actions_count: 1,
      ratio_exception_count: 0,
      unexempted_drifting_count: 1,
      valuation_recheck_count: 1,
      valuation_vetoed_count: 0,
      valuation_incomplete_count: 0,
      anchors_alert_count: 0,
      deadlines_overdue_count: 0,
      deadlines_due_soon_count: 1,
      theses_due_count: 1,
      exemptions_expired_count: 0,
      decisions_required_count: 3,
      valuation_not_assessed_count: 1,
    },
    failed_sections: [],
    intake_and_freshness: {
      coverage: {
        frozen_end: '2026-11-30',
        coverage_end: '2026-12-31',
        next_month: '2027-01',
        in_progress: false,
        blockers_count: 0,
        queued_open_count: 0,
        current_month_item: {
          month: '2026-12',
          end: '2026-12-31',
          state: 'waiting',
          overdue: false,
          done: 3,
          total: 7,
          inputs: [
            { code: 'fs_row', done: false, latest_date: '2026-11-30', needed_through: '2026-12-31', action: 'upload_reader:financial_summary' },
            { code: 'ttfund', done: false, latest_date: '2026-11-30', needed_through: '2026-12-31', action: 'upload_reader:cn_fund' },
            { code: 'source', source: 'Schwab', source_system: 'Schwab_CSV', done: false, latest_date: '2026-12-10', needed_through: '2026-12-31', action: 'upload_reader:schwab' },
            { code: 'source', source: 'IBKR', source_system: 'Broker_IBKR', done: false, latest_date: '2026-12-12', needed_through: '2026-12-31', action: 'upload_reader:ibkr' },
          ],
        },
      },
      sources_summary: {
        total_enabled: 7,
        fresh: 7,
        aging: 0,
        stale: 0,
        exempt: 0,
        unknown: 0,
        stale_sources: [],
        unknown_sources: [],
      },
      latest_intake_run: {
        batch_id: 'batch-demo-01',
        target_month: '2026-12',
        file_count: 5,
        pass_count: 4,
        warn_count: 1,
        fail_count: 0,
        committed_at: '2026-12-24T10:00:00Z',
      },
      links: { intake: '/import', data_sources: '/data-sources#month-end' },
    },
    ratio_management: {
      status: {
        as_of_date: '2026-12-24',
        oldest_snapshot_date: '2026-12-20',
        excludes_pending_trades: true,
        denominator: {
          mode: 'fixed_amount',
          basis: 'net_of_emergency_fund',
          investable_net_worth: 1_100_000,
          investable_net_worth_reason: null,
          total_net_worth: 1_200_000,
          total_net_worth_reason: null,
          emergency_fund_status: 'configured',
          emergency_fund_amount: 100_000,
          emergency_fund_reason: null,
          emergency_fund_fixed_amount: 100_000,
          emergency_fund_fixed_currency: 'CNY',
          emergency_fund_linked_asset_ids: [],
          emergency_fund_unmatched_asset_ids: [],
          emergency_fund_notes: null,
          effective_denominator: 1_000_000,
          effective_denominator_reason: null,
        },
        groups: [
          {
            group_key: 'metal_basket',
            name: 'Metal Basket',
            name_cn: '金属组合',
            target_pct: 7,
            buy_below_pct: 5,
            sell_above_pct: 9,
            exception_low_pct: 3,
            exception_high_pct: 12,
            rounding_step: 1000,
            funding_source_note: null,
            notes: null,
            match_asset_ids: ['DEMO_METAL_A'],
            match_classes: [],
            matched_assets: [],
            oldest_snapshot_date: '2026-12-24',
            excluded_emergency_fund_asset_ids: [],
            excluded_non_rebalanceable_asset_ids: [],
            invalid_match_references: [],
            group_value: 70_000,
            group_value_reason: null,
            current_pct: 7,
            current_pct_reason: null,
            drift_from_target_pct: 0,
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
            name_cn: '另类仓位',
            target_pct: 5,
            buy_below_pct: 3,
            sell_above_pct: 8,
            exception_low_pct: 1,
            exception_high_pct: 10,
            rounding_step: 1000,
            funding_source_note: null,
            notes: null,
            match_asset_ids: ['DEMO_ALT_A'],
            match_classes: [],
            matched_assets: [],
            oldest_snapshot_date: '2026-12-24',
            excluded_emergency_fund_asset_ids: [],
            excluded_non_rebalanceable_asset_ids: [],
            invalid_match_references: [],
            group_value: 20_000,
            group_value_reason: null,
            current_pct: 2,
            current_pct_reason: null,
            drift_from_target_pct: -3,
            status: 'buy',
            status_reason: null,
            action_direction: 'buy',
            action_reason: null,
            action_target_pct: 5,
            raw_action_amount: 30_000,
            action_amount: 30_000,
            requires_exception_review: false,
          },
        ],
        overlap_warnings: [],
      },
      allocation_summary: {
        risk_profile_name: 'Balanced',
        drifting_count: 2,
        exempted_drifting_count: 1,
        unexempted_drifting_classes: [
          { class_name: 'Equity', class_name_cn: '股票', actual_pct: 58, target_pct: 50, drift_pct: 8, status: 'over' },
        ],
        by_design_deviations: [
          {
            class_name: 'Cash',
            class_name_cn: '现金',
            drift_pct: 6,
            reason_code: 'earmarked_staging_pool',
            reason_note: 'Staging pool',
            expires_on: '2027-03-31',
          },
        ],
      },
      links: { compass: '/compass', settings: '/settings', alignment: '/advisor/strategy?tab=alignment' },
    },
    valuation: {
      d1: {
        evaluated_for: '2026-12-24',
        method: { decision_lines: [20, 50, 80], near_pp: 0.1 },
        csi: [
          {
            series_key: 'csi_000300',
            code: '000300',
            name: 'CSI 300',
            name_cn: '沪深300',
            in_use: 'auto',
            is_manual: false,
            not_in_use_reason: null,
            needs_recheck: false,
            recheck_reasons: [],
            auto: {
              pe_ttm: 12.5,
              percentile: 50,
              as_of_date: '2026-12-24',
              age_days: 0,
              max_age_days: 7,
              is_expired: false,
              window_start: '2016-12-24',
              window_end: '2026-12-24',
              first_date: '2016-12-24',
              sample_count: 2400,
              count_le: 1200,
              actual_years: 10,
              is_short_history: false,
              history_status: 'full',
              near_decision_lines: [],
              data_source: 'csindex',
              latest_point_source: 'csindex',
              frequency: 'daily',
              gap_missing_days: 0,
              uncertainty_band: null,
              unusable_reason: null,
              calendar: null,
              fetched_at: '2026-12-24T08:00:00Z',
            },
            manual: null,
            max_age_days: 7,
            last_attempt: { status: 'ok', error_code: null, attempted_at: '2026-12-24T08:00:00Z' },
            veto_gate: 'pass',
            dca_multiplier: 1,
            dca_reason: null,
          },
        ],
        hsi: {
          sources: [
            {
              series_key: 'hsi_official',
              code: 'HSI',
              name: 'Hang Seng',
              name_cn: '恒生指数',
              in_use: 'auto',
              is_manual: false,
              not_in_use_reason: null,
              needs_recheck: false,
              recheck_reasons: [],
              auto: {
                pe_ttm: 10,
                percentile: 40,
                as_of_date: '2026-12-24',
                age_days: 0,
                max_age_days: 7,
                is_expired: false,
                window_start: '2016-12-24',
                window_end: '2026-12-24',
                first_date: '2016-12-24',
                sample_count: 500,
                count_le: 200,
                actual_years: 10,
                is_short_history: false,
                history_status: 'full',
                near_decision_lines: [],
                data_source: 'hsi',
                latest_point_source: 'hsi',
                frequency: 'weekly',
                gap_missing_days: 0,
                uncertainty_band: null,
                unusable_reason: null,
                calendar: null,
                fetched_at: '2026-12-24T08:00:00Z',
              },
              manual: null,
              max_age_days: 7,
              last_attempt: { status: 'ok', error_code: null, attempted_at: '2026-12-24T08:00:00Z' },
              at_or_above_veto_line: false,
            },
          ],
          veto_gate: 'pass',
          uses_manual: false,
          dca_pause: false,
        },
      },
      anchors: [
        {
          ticker: 'DEMO-A',
          metric: 'pb_ratio',
          invalidation_threshold: 2.0,
          recovery_threshold: 1.2,
          historical_median: 1.5,
          manual_denominator: 100,
          denominator_as_of: '2026-09-30',
          notes: null,
          current_value: 1.5,
          price: 150,
          price_currency: 'USD',
          price_date: '2026-12-24',
          price_source: 'market_daily',
          price_is_stale: false,
          denominator: {
            value: 100,
            as_of: '2026-09-30',
            source: 'manual',
            share_class_ratio: 1,
            is_stale: false,
            sec_check: 'verified',
          },
          invalidation: { distance_pct: 33.3, target_price: 200 },
          recovery: { distance_pct: -20, target_price: 120 },
          status: 'neutral',
          status_reason: null,
          last_attempt: { status: 'ok', error_code: null, attempted_at: '2026-12-24T08:00:00Z' },
        },
      ],
      links: { valuation: '/valuation' },
    },
    watchers: {
      obligations_summary: { active: 2, overdue: 0, due_soon: 1, snoozed: 0, completed: 3 },
      urgent_obligations: [
        {
          id: 1,
          title: 'Renew standing buy order',
          category: 'standing_order',
          due_date: '2026-12-30',
          days_until_due: 6,
          remind_days_before: 14,
          status: 'active',
          urgency: 'due_soon',
          snoozed_until: null,
          snooze_expired: false,
          recurrence_months: 3,
          recurrence_anchor_day: 30,
          parent_obligation_id: null,
          asset_id: null,
          asset_name: null,
          group_key: null,
          rule_bucket: 'ratio',
          target_quantity: null,
          notes: null,
          completed_at: null,
          created_at: '2026-10-01T00:00:00Z',
          updated_at: '2026-10-01T00:00:00Z',
        },
      ],
      earmarks_reconciliation: {
        emergency_fund_source: 'ratio_management_1b',
        emergency_fund_mode: 'fixed_amount',
        emergency_fund_status: 'configured',
        emergency_fund_amount: 100_000,
        emergency_fund_reason: null,
        emergency_fund_in_liquid: 100_000,
        emergency_fund_in_liquid_reason: null,
        emergency_fund_linked_asset_ids: [],
        emergency_fund_non_liquid_asset_ids: [],
        active_earmarks_count: 1,
        active_earmarks_total: 50_000,
        active_earmarks_reason: null,
        liquid_earmarks_total: 50_000,
        liquid_earmarks_reason: null,
        non_liquid_earmarks_total: 0,
        non_liquid_earmarks_reason: null,
        liquid_cash_total: 200_000,
        liquid_cash_reason: null,
        unencumbered_cash: 50_000,
        unencumbered_cash_reason: null,
        overlap_warnings: [],
        over_allocated_assets: [],
      },
      active_earmarks: [],
      theses_summary: {
        total_active: 3,
        held_with_thesis: 3,
        held_rebalanceable_non_cash_total: 8,
        review_due_count: 1,
        anchor_invalidated_count: 0,
      },
      due_theses: [
        {
          asset_id: 'DEMO_EQ_A',
          asset_name: 'Demo Equity A',
          asset_class: 'Equity',
          asset_class_cn: '股票',
          is_held: true,
          thesis_summary: 'Core compounder',
          invalidation_criteria: 'Margin collapse',
          exit_plan: null,
          rule_bucket: 'value',
          next_review_date: '2026-12-20',
          review_cadence_days: 180,
          review_due: true,
          anchor_ticker: null,
          linked_anchor: null,
          source_memo_id: null,
          recent_decision_count: 0,
          status: 'active',
          last_reviewed_at: null,
          created_at: '2026-01-01T00:00:00Z',
          updated_at: '2026-01-01T00:00:00Z',
          effective_bucket: 'value',
        },
      ],
      expired_exemptions_count: 0,
      links: { watch_desk: '/advisor/strategy?tab=watch-desk' },
    },
    decisions_queue: {
      overvalued: {
        counts: { needs_decision: 1, unruled_high: 1, due_for_recheck: 0, ruled_active: 0, resolved: 0, not_assessed: 1 },
        items: [
          {
            id: 11,
            asset_id: 'DEMO_EQ_A',
            asset_name: 'Demo Equity A',
            asset_class: 'Equity',
            asset_class_cn: '股票',
            is_held: true,
            live_state: 'triggered',
            trigger_source: 'valuation_high',
            trigger_metric: 'PE',
            trigger_value: 30,
            trigger_percentile: 80,
            ruled_metric: null,
            ruled_value: null,
            ruled_percentile: null,
            current_metric: 'PE',
            current_value: 30,
            current_percentile: 80,
            status: 'open',
            is_latest: true,
            ruling: null,
            rationale: null,
            next_review_date: null,
            recheck_percentile_step: 5,
            recheck_due: false,
            recheck_reason: null,
            needs_decision: true,
            thesis_summary: null,
            invalidation_criteria: null,
            opened_at: '2026-12-20T00:00:00Z',
            last_reviewed_at: null,
            resolved_at: null,
          },
        ],
      },
      loss_reviews: {
        counts: { open: 1, overdue: 0, due_for_recheck: 0 },
        items: [
          {
            id: 21,
            asset_id: 'DEMO_EQ_C',
            asset_name: 'Demo Equity C',
            status: 'open',
            unrealized_return_pct: -25.0,
            trigger_threshold_pct: -20.0,
            ruling: null,
            next_review_date: null,
            days_open: 5,
            recheck_due: false,
          },
        ],
      },
      awaiting_verdict: {
        counts: { awaiting_verdict: 2, due_for_verdict: 1, due_not_verifiable: 0 },
        truncated: false,
        items: [
          {
            id: 31,
            log_date: '2026-12-01',
            asset_id: 'DEMO_EQ_B',
            asset_name: 'Demo Equity B',
            action: 'buy',
            verification_status: 'unmatched',
            verdict_status: 'due',
            currency: 'USD',
          },
        ],
      },
      links: {
        valuation_reviews: '/advisor/reviews?tab=valuation-reviews',
        loss_reviews: '/advisor/reviews?tab=loss-reviews',
        awaiting_verdict: '/advisor/decisions?tab=awaiting-verdict',
      },
    },
  };
  return withServed(resIn('CNY'), { ...base, ...overrides });
}

beforeEach(() => {
  vi.clearAllMocks();
  apiMocks.getCompassSummary.mockResolvedValue({
    total_net_worth: 1_000_000,
    drift_index: 2.0,
    classes_in_drift: 0,
    total_classes: 3,
    last_sync_date: '2026-12-24',
    last_sync_source: 'demo',
  });
  apiMocks.getCompassAllocation.mockResolvedValue({
    rows: [
      {
        asset_class: 'Equity',
        class_name: 'Equity',
        class_name_cn: '股票',
        current_value: 500_000,
        currency: 'CNY',
        current_pct: 50,
        target_pct: 50,
        drift_pct: 0,
        tolerance_pct: 5,
        status: 'within_range',
        has_target: true,
        is_top_level: true,
        parent_class: null,
      },
    ],
    meta: null,
  });
  apiMocks.getRatioManagementStatus.mockResolvedValue({
    groups: [],
    overlap_warnings: [],
    denominator: {
      mode: 'unset',
      basis: 'gross_investable_ef_unset',
      emergency_fund_status: 'not_set',
      emergency_fund_amount: null,
    },
  });
  apiMocks.getMonthlyCheckSnapshot.mockResolvedValue(makeSnapshot());
  apiMocks.getLatestIntakeRun.mockResolvedValue({ latest: null });
});

afterEach(async () => {
  await act(() => i18n.changeLanguage('en'));
});

describe('Compass tab shell & Monthly-Check Cockpit', () => {
  it('default /compass renders Allocation Report without calling GET /monthly-check', async () => {
    render(<Compass />, { initialEntries: ['/compass'] });
    await screen.findByTestId('compass-page');
    expect(apiMocks.getMonthlyCheckSnapshot).not.toHaveBeenCalled();
    expect(screen.getByTestId('compass-tab-allocation')).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('compass-tab-monthly-check')).toHaveAttribute('aria-selected', 'false');
  });

  it('router-less <Compass /> safely renders Allocation via CompassStaticShell without throwing', async () => {
    bareRender(<Compass />);
    await screen.findByTestId('compass-page');
    expect(apiMocks.getMonthlyCheckSnapshot).not.toHaveBeenCalled();
  });

  it('/compass?tab=monthly-check renders all 5 sections with deep links and does not call allocation APIs', async () => {
    render(<Compass />, { initialEntries: ['/compass?tab=monthly-check'] });
    await screen.findByTestId('monthly-check-readiness-strip');

    expect(apiMocks.getMonthlyCheckSnapshot).toHaveBeenCalledTimes(1);
    expect(apiMocks.getCompassSummary).not.toHaveBeenCalled();
    expect(apiMocks.getCompassAllocation).not.toHaveBeenCalled();

    // Readiness + all 5 sections
    expect(screen.getByTestId('monthly-check-overall-status')).toHaveTextContent('Attention needed');
    expect(screen.getByTestId('cockpit-section-intake')).toBeInTheDocument();
    expect(screen.getByTestId('cockpit-section-ratio')).toBeInTheDocument();
    expect(screen.getByTestId('cockpit-section-valuation')).toBeInTheDocument();
    expect(screen.getByTestId('cockpit-section-watchers')).toBeInTheDocument();
    expect(screen.getByTestId('cockpit-section-decisions')).toBeInTheDocument();

    // Spot-check key rendered data across sections (including distinct translated missing month-end inputs)
    expect(screen.getByText('3 / 7 inputs complete')).toBeInTheDocument();
    const missingInputs = screen.getByTestId('cockpit-missing-inputs');
    expect(missingInputs).toHaveTextContent('Financial Summary');
    expect(missingInputs).toHaveTextContent('TTFund');
    expect(missingInputs).toHaveTextContent('Schwab');
    expect(missingInputs).toHaveTextContent('IBKR');
    expect(missingInputs).not.toHaveTextContent('fs_row');
    expect(screen.getByTestId('cockpit-ratio-group-metal_basket')).toBeInTheDocument();
    expect(screen.getByTestId('cockpit-by-design-chips')).toHaveTextContent('Staging pool');
    expect(screen.getByTestId('cockpit-hsi-block')).toHaveTextContent('DCA Pause: Continue');
    expect(screen.getByTestId('cockpit-valuation-anchors')).toHaveTextContent('$150.00');
    expect(screen.getByText('Renew standing buy order')).toBeInTheDocument();
    expect(screen.getByTestId('cockpit-queue-overvalued')).toHaveTextContent('80.00%');
    expect(screen.getByTestId('cockpit-queue-loss')).toHaveTextContent('−25.0%');
    expect(screen.getByTestId('cockpit-queue-verdict')).toHaveTextContent('Due');

    // Deep links
    expect(screen.getByTestId('cockpit-link-intake')).toHaveAttribute('href', '/import');
    expect(screen.getByTestId('cockpit-link-data-sources')).toHaveAttribute('href', '/data-sources#month-end');
    expect(screen.getByTestId('cockpit-link-compass')).toHaveAttribute('href', '/compass');
    expect(screen.getByTestId('cockpit-link-alignment')).toHaveAttribute('href', '/advisor/strategy?tab=alignment');
    expect(screen.getByTestId('cockpit-link-settings')).toHaveAttribute('href', '/settings');
    expect(screen.getByTestId('cockpit-link-valuation')).toHaveAttribute('href', '/valuation');
    expect(screen.getByTestId('cockpit-link-watch-desk')).toHaveAttribute('href', '/advisor/strategy?tab=watch-desk');
    expect(screen.getByTestId('cockpit-link-valuation-reviews')).toHaveAttribute('href', '/advisor/reviews?tab=valuation-reviews');
    expect(screen.getByTestId('cockpit-link-loss-reviews')).toHaveAttribute('href', '/advisor/reviews?tab=loss-reviews');
    expect(screen.getByTestId('cockpit-link-awaiting-verdict')).toHaveAttribute('href', '/advisor/decisions?tab=awaiting-verdict');
  });

  it('renders all 4 overall_status states and shows BOTH partial notice and blocker notices when partial === true', async () => {
    const base = makeSnapshot();
    const statuses: Array<{ status: 'ready' | 'attention_needed' | 'blocked_data' | 'partial_error'; label: string }> = [
      { status: 'ready', label: 'Ready' },
      { status: 'attention_needed', label: 'Attention needed' },
      { status: 'blocked_data', label: 'Data blocked' },
      { status: 'partial_error', label: 'Partial error' },
    ];

    for (const { status, label } of statuses) {
      apiMocks.getMonthlyCheckSnapshot.mockResolvedValueOnce(
        makeSnapshot({
          checklist_summary: {
            ...base.checklist_summary,
            overall_status: status,
            partial: status === 'partial_error',
            has_blockers: status === 'blocked_data' || status === 'partial_error',
            blocker_reasons: status === 'blocked_data' || status === 'partial_error' ? ['sources_stale', 'valuation_gate_incomplete'] : [],
          },
          failed_sections: status === 'partial_error' ? [{ section: 'watchers', error_type: 'RuntimeError' }] : [],
          watchers: status === 'partial_error' ? null : base.watchers,
        }),
      );
      const { unmount } = render(<Compass />, { initialEntries: ['/compass?tab=monthly-check'] });
      const badge = await screen.findByTestId('monthly-check-overall-status');
      expect(badge).toHaveTextContent(label);

      if (status === 'partial_error') {
        expect(screen.getByTestId('monthly-check-partial-notice')).toHaveTextContent('Rules & Reminders');
        expect(screen.getByTestId('monthly-check-partial-notice')).not.toHaveTextContent('RuntimeError');
        expect(screen.getByTestId('monthly-check-blockers')).toHaveTextContent('stale');
        expect(screen.getByTestId('monthly-check-blockers')).toHaveTextContent('incomplete');
        expect(within(screen.getByTestId('cockpit-section-watchers')).getByRole('status')).toBeInTheDocument();
      }
      unmount();
    }
  });

  it('displays honest unset/null states for emergency fund and unencumbered cash without showing ¥0', async () => {
    const base = makeSnapshot();
    apiMocks.getMonthlyCheckSnapshot.mockResolvedValueOnce(
      makeSnapshot({
        ratio_management: {
          ...base.ratio_management!,
          status: {
            ...base.ratio_management!.status,
            denominator: {
              ...base.ratio_management!.status.denominator,
              mode: 'unset',
              basis: 'gross_investable_ef_unset',
              emergency_fund_status: 'not_set',
              emergency_fund_amount: null,
              effective_denominator: 1_100_000,
            },
          },
          allocation_summary: {
            ...base.ratio_management!.allocation_summary,
            drifting_count: null,
            unexempted_drifting_classes: [],
          },
        },
        watchers: {
          ...base.watchers!,
          earmarks_reconciliation: {
            ...base.watchers!.earmarks_reconciliation,
            emergency_fund_mode: 'unset',
            emergency_fund_status: 'not_set',
            emergency_fund_amount: null,
            emergency_fund_in_liquid: null,
            unencumbered_cash: 150_000,
            unencumbered_cash_reason: 'gross_ef_unset',
          },
        },
      }),
    );

    render(<Compass />, { initialEntries: ['/compass?tab=monthly-check'] });
    await screen.findByTestId('cockpit-cash-isolation-strip');

    expect(screen.getByTestId('cockpit-ef-value')).toHaveTextContent('Not set');
    expect(screen.getByTestId('cockpit-ef-value')).not.toHaveTextContent('¥0');
    expect(screen.getByTestId('cockpit-unencumbered-cash')).toHaveTextContent('¥150,000');
    expect(screen.getByTestId('cockpit-unencumbered-caveat')).toHaveTextContent('Before emergency fund (not set)');
    expect(screen.getByTestId('cockpit-section-ratio')).toHaveTextContent('No targets set');
  });

  it('handles total load error with Retry and supports Refresh button re-fetch', async () => {
    apiMocks.getMonthlyCheckSnapshot
      .mockRejectedValueOnce(new Error('Could not load monthly-check snapshot'))
      .mockResolvedValueOnce(makeSnapshot())
      .mockResolvedValueOnce(makeSnapshot());

    render(<Compass />, { initialEntries: ['/compass?tab=monthly-check'] });
    const errBox = await screen.findByTestId('monthly-check-error');
    expect(errBox).toHaveTextContent('Could not load monthly-check snapshot');

    fireEvent.click(within(errBox).getByRole('button', { name: 'Retry' }));
    await screen.findByTestId('monthly-check-readiness-strip');
    expect(apiMocks.getMonthlyCheckSnapshot).toHaveBeenCalledTimes(2);

    fireEvent.click(screen.getByRole('button', { name: /Refresh/i }));
    await waitFor(() => expect(apiMocks.getMonthlyCheckSnapshot).toHaveBeenCalledTimes(3));
  });

  it('renders localized zh-CN copy across tabs, readiness strip, and sections', async () => {
    await act(() => i18n.changeLanguage('zh-CN'));
    render(<Compass />, { initialEntries: ['/compass?tab=monthly-check'] });
    await screen.findByTestId('monthly-check-readiness-strip');

    expect(screen.getByTestId('compass-tab-allocation')).toHaveTextContent('资产配置报告');
    expect(screen.getByTestId('compass-tab-monthly-check')).toHaveTextContent('月检驾驶舱');
    expect(screen.getByTestId('monthly-check-overall-status')).toHaveTextContent('有项待处理');
    expect(screen.getByTestId('cockpit-section-decisions')).toHaveTextContent('必做裁决');
    expect(screen.getByTestId('cockpit-ratio-group-metal_basket')).toHaveTextContent('金属组合');
  });

  it('renders Monthly Check CTA links on Dashboard ActionCenter and post-commit MonthEndIntakeDesk', async () => {
    render(<ActionCenter alerts={[]} />);
    expect(screen.getByTestId('action-center-monthly-check-link')).toHaveAttribute('href', '/compass?tab=monthly-check');

    apiMocks.createIntakeBatch.mockResolvedValue({ batch_id: 'b-1', target_month: '2026-12', files: [], sync_allowed: false });
    apiMocks.uploadIntakeFile.mockResolvedValue({
      batch_id: 'b-1',
      target_month: '2026-12',
      sync_allowed: false,
      files: [
        {
          file_id: 'f-1',
          original_filename: 'demo.xlsx',
          commit_filename: 'demo.xlsx',
          size_bytes: 1000,
          reader_key: 'financial_summary',
          role: 'financial_summary',
          detected_by: 'content',
          confidence: 'high',
          renamed: false,
        },
      ],
    });
    apiMocks.validateIntakeBatch.mockResolvedValue({
      batch_id: 'b-1',
      target_month: '2026-12',
      can_commit: true,
      requires_ack: false,
      fail_count: 0,
      warn_count: 0,
      pass_count: 1,
      checks: [],
    });
    apiMocks.commitIntakeBatch.mockResolvedValue({
      batch_id: 'b-1',
      target_month: '2026-12',
      committed_files: ['demo.xlsx'],
      sync_started_at: null,
      sync_skipped_reason: null,
    });

    render(<MonthEndIntakeDesk />);
    const fileInput = screen.getByTestId('intake-file-input');
    const demoFile = new File(['demo'], 'demo.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    fireEvent.change(fileInput, { target: { files: [demoFile] } });

    const commitBtn = await screen.findByRole('button', { name: /Commit files/i });
    await waitFor(() => expect(commitBtn).not.toBeDisabled());
    fireEvent.click(commitBtn);

    const cta = await screen.findByTestId('intake-open-monthly-check-link');
    expect(cta).toHaveAttribute('href', '/compass?tab=monthly-check');
  });
});
