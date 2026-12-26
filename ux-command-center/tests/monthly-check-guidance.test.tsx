/** Tests for Monthly-Check 3-step guide strip and direct next-step CTAs on empty/unset/incomplete states. Synthetic fixtures only. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, within } from '../test-utils';
import i18n from '../src/i18n';
import { withServed } from '../src/services/servedCurrency';
import { MonthlyCheckCockpit } from '../components/monthly-check/MonthlyCheckCockpit';
import type { MonthlyCheckResponse } from '../components/monthly-check/monthlyCheckTypes';

const getMonthlyCheckSnapshot = vi.hoisted(() => vi.fn());

vi.mock('../src/services/api', () => ({
  api: { getMonthlyCheckSnapshot },
}));

const cnyResp = () => ({ headers: new Headers({ 'X-Reporting-Currency': 'CNY' }) }) as unknown as Response;

function makeEmptyAndIncompleteSnapshot(over: Partial<MonthlyCheckResponse> = {}): MonthlyCheckResponse {
  const base: MonthlyCheckResponse = {
    reporting_currency: 'CNY',
    fx_rate: 7.0,
    fx_as_of: '2026-12-24',
    currency_meta: {
      requested: 'CNY', requested_from: 'default', fx_pair: 'USDCNY',
      fx_source: 'FRED:DEXCHUS', fx_basis: 'stored', reason: null,
    },
    as_of: '2026-12-24',
    checklist_summary: {
      overall_status: 'blocked_data',
      partial: false,
      has_blockers: true,
      blocker_reasons: ['no_coverage_data', 'valuation_gate_incomplete'],
      data_ready: false,
      month_end_waiting_incomplete: false,
      month_end_overdue: false,
      stale_sources_count: 0,
      unknown_sources_count: 1,
      month_end_state: null,
      ratio_actions_count: 0,
      ratio_exception_count: 0,
      unexempted_drifting_count: null,
      valuation_recheck_count: 0,
      valuation_vetoed_count: 0,
      valuation_incomplete_count: 1,
      anchors_alert_count: 0,
      deadlines_overdue_count: 0,
      deadlines_due_soon_count: 0,
      theses_due_count: 0,
      exemptions_expired_count: 0,
      decisions_required_count: 0,
      valuation_not_assessed_count: 2,
    },
    failed_sections: [],
    intake_and_freshness: {
      coverage: {
        frozen_end: null, coverage_end: null, next_month: null,
        in_progress: false, blockers_count: 0, queued_open_count: 0, current_month_item: null,
      },
      sources_summary: {
        total_enabled: 2, fresh: 1, aging: 0, stale: 0, exempt: 0, unknown: 1,
        stale_sources: [], unknown_sources: [],
      },
      latest_intake_run: null,
      links: { intake: '/import', data_sources: '/data-sources#month-end' },
    },
    ratio_management: {
      status: {
        as_of_date: '2026-12-24',
        oldest_snapshot_date: '2026-12-20',
        excludes_pending_trades: true,
        denominator: {
          mode: 'unset',
          basis: 'gross_investable_ef_unset',
          investable_net_worth: 500000,
          investable_net_worth_reason: null,
          total_net_worth: 500000,
          total_net_worth_reason: null,
          emergency_fund_status: 'not_set',
          emergency_fund_amount: null,
          emergency_fund_reason: 'not_set',
          emergency_fund_fixed_amount: null,
          emergency_fund_fixed_currency: null,
          emergency_fund_linked_asset_ids: [],
          emergency_fund_unmatched_asset_ids: [],
          emergency_fund_notes: null,
          effective_denominator: 500000,
          effective_denominator_reason: null,
        },
        groups: [],
        overlap_warnings: [],
      },
      allocation_summary: {
        risk_profile_name: null,
        drifting_count: null,
        exempted_drifting_count: 0,
        unexempted_drifting_classes: [],
        by_design_deviations: [],
      },
      links: { compass: '/compass', settings: '/settings', alignment: '/advisor/strategy?tab=alignment' },
    },
    valuation: {
      d1: {
        evaluated_for: '2026-12-24',
        method: { decision_lines: [25, 50, 75], near_pp: 0.1 },
        csi: [],
        hsi: { sources: [], veto_gate: 'incomplete', uses_manual: false, dca_pause: null },
      },
      anchors: [],
      links: { valuation: '/valuation' },
    },
    watchers: {
      obligations_summary: { active: 0, overdue: 0, due_soon: 0, snoozed: 0, completed: 0 },
      urgent_obligations: [],
      earmarks_reconciliation: {
        emergency_fund_source: 'ratio_management_1b',
        emergency_fund_mode: 'unset',
        emergency_fund_status: 'not_set',
        emergency_fund_amount: null,
        emergency_fund_reason: 'not_set',
        emergency_fund_in_liquid: null,
        emergency_fund_in_liquid_reason: 'not_set',
        emergency_fund_linked_asset_ids: [],
        emergency_fund_non_liquid_asset_ids: [],
        active_earmarks_count: 0,
        active_earmarks_total: 0,
        active_earmarks_reason: null,
        liquid_earmarks_total: 0,
        liquid_earmarks_reason: null,
        non_liquid_earmarks_total: 0,
        non_liquid_earmarks_reason: null,
        liquid_cash_total: 100000,
        liquid_cash_reason: null,
        unencumbered_cash: 100000,
        unencumbered_cash_reason: 'gross_ef_unset',
        overlap_warnings: [],
        over_allocated_assets: [],
      },
      active_earmarks: [],
      theses_summary: {
        total_active: 0, held_with_thesis: 0, held_rebalanceable_non_cash_total: 4,
        review_due_count: 0, anchor_invalidated_count: 0,
      },
      due_theses: [],
      expired_exemptions_count: 0,
      links: { watch_desk: '/advisor/strategy?tab=watch-desk' },
    },
    decisions_queue: {
      overvalued: {
        counts: { needs_decision: 0, unruled_high: 0, due_for_recheck: 0, ruled_active: 0, resolved: 0, not_assessed: 2 },
        items: [],
      },
      loss_reviews: { counts: { open: 0, overdue: 0, due_for_recheck: 0 }, items: [] },
      awaiting_verdict: { counts: { awaiting_verdict: 0, due_for_verdict: 0, due_not_verifiable: 0 }, truncated: false, items: [] },
      links: {
        valuation_reviews: '/advisor/reviews?tab=valuation-reviews',
        loss_reviews: '/advisor/reviews?tab=loss-reviews',
        awaiting_verdict: '/advisor/decisions?tab=awaiting-verdict',
      },
    },
  };
  return withServed(cnyResp(), { ...base, ...over });
}

beforeEach(async () => {
  vi.clearAllMocks();
  await act(async () => {
    await i18n.changeLanguage('en');
  });
});

afterEach(async () => {
  cleanup();
  await act(async () => {
    await i18n.changeLanguage('en');
  });
});

describe('MonthlyCheckCockpit 3-step guide & next-step CTAs', () => {
  it('renders the 3-step guide strip in EN and zh-CN and provides direct CTAs across all 5 sections', async () => {
    getMonthlyCheckSnapshot.mockResolvedValue(makeEmptyAndIncompleteSnapshot());
    render(<MonthlyCheckCockpit />);

    await screen.findByTestId('monthly-check-readiness-strip');
    const guide = screen.getByTestId('monthly-check-steps-guide');
    expect(guide).toHaveTextContent('3-Step Monthly Check');
    expect(guide).toHaveTextContent('1. Confirm data ready');
    expect(guide).toHaveTextContent('2. Review ratio & valuation lights');
    expect(guide).toHaveTextContent('3. Handle deadlines & required decisions');

    // Section 1 (Intake) CTAs -> /import
    expect(screen.getByTestId('cockpit-no-coverage-cta')).toHaveAttribute('href', '/import');
    expect(screen.getByTestId('cockpit-no-batch-cta')).toHaveAttribute('href', '/import');

    // Section 2 (Ratio) CTAs -> /settings & /risk-profiles
    expect(screen.getByTestId('cockpit-ef-unset-cta')).toHaveAttribute('href', '/settings');
    expect(screen.getByTestId('cockpit-empty-groups-cta')).toHaveAttribute('href', '/settings');
    expect(screen.getByTestId('cockpit-no-targets-cta')).toHaveAttribute('href', '/risk-profiles');

    // Section 3 (Valuation) incomplete & empty CTAs -> /valuation
    expect(screen.getByTestId('cockpit-valuation-incomplete-cta')).toHaveAttribute('href', '/valuation');
    expect(screen.getByTestId('cockpit-valuation-empty-cta')).toHaveAttribute('href', '/valuation');

    // Section 4 (Watchers) unset EF -> /settings
    expect(screen.getByTestId('cockpit-watchers-ef-settings-link')).toHaveAttribute('href', '/settings');

    // Section 5 (Decisions) not_assessed -> /valuation
    expect(screen.getByTestId('cockpit-overvalued-refresh-valuation-link')).toHaveAttribute('href', '/valuation');

    // Switch to zh-CN and verify localized 3-step strip
    await act(async () => {
      await i18n.changeLanguage('zh-CN');
    });
    expect(guide).toHaveTextContent('月检3步走');
    expect(guide).toHaveTextContent('1. 确认数据齐备');
    expect(guide).toHaveTextContent('2. 看比例与估值红绿灯');
    expect(guide).toHaveTextContent('3. 处理到期提醒与必做裁决');
  });

  it('links unavailable denominator notice directly to /settings', async () => {
    const snap = makeEmptyAndIncompleteSnapshot();
    snap.ratio_management!.status.denominator.basis = 'unavailable';
    snap.ratio_management!.status.denominator.effective_denominator = null;
    snap.ratio_management!.status.denominator.effective_denominator_reason = 'emergency_fund_exceeds_portfolio';
    getMonthlyCheckSnapshot.mockResolvedValue(snap);

    render(<MonthlyCheckCockpit />);
    const ratioSection = await screen.findByTestId('cockpit-section-ratio');
    expect(within(ratioSection).getByTestId('cockpit-denom-unavailable-cta')).toHaveAttribute('href', '/settings');
  });
});
