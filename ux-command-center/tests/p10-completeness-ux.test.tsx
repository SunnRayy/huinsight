/** Phase 1C tests: P10 Workstreams E, F1, G1 and B68 #5 Dashboard baseline. */
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import { CashFlowClassification } from '../pages/CashFlowClassification';
import { RiskMatrix } from '../pages/RiskMatrix';
import { ActionCenter, alertHref, selectDashboardAlerts } from '../pages/dashboard/DashboardCards';
import { selectMonthBaseline } from '../pages/Dashboard';
import type { DecisionAlert } from '../src/services/api';

const apiMocks = vi.hoisted(() => ({
  getUnclassifiedFlows: vi.fn(),
  getClassifiedFlows: vi.fn(),
  untagFlows: vi.fn(),
  tagFlow: vi.fn(),
  tagFlowsBulk: vi.fn(),
  classifyFlows: vi.fn(),
  revertFlowClassify: vi.fn(),
  getRiskMetrics: vi.fn(),
  getRiskCorrelation: vi.fn(),
}));

vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return {
    ...actual,
    api: { ...actual.api, ...apiMocks },
    ExportAPI: { downloadAiContext: vi.fn() },
  };
});

beforeEach(async () => {
  vi.clearAllMocks();
  await i18n.changeLanguage('en');
});

describe('Workstream E: Cash Flow Classification orphans & Notice', () => {
  it('shows Notice banners, filters to orphaned rows via Show the N, and bulk-untags them', async () => {
    apiMocks.getUnclassifiedFlows.mockResolvedValue([
      {
        source_table: 'transactions',
        source_row_key: 'u-1',
        flow_date: '2026-11-10',
        transaction_type: 'deposit',
        asset_id: 'CASH_A',
        amount: 5000,
      },
    ]);
    apiMocks.getClassifiedFlows.mockResolvedValue([
      {
        source_table: 'transactions',
        source_row_key: 'c-ok',
        flow_date: '2026-11-01',
        transaction_type: 'deposit',
        asset_id: 'CASH_A',
        amount: 10000,
        classification: 'external_contribution',
        tagged_by: 'manual',
        rule_id: null,
        note: null,
        orphaned: false,
      },
      {
        source_table: 'transactions',
        source_row_key: 'c-orph-1',
        flow_date: '2026-10-12',
        transaction_type: 'transfer',
        asset_id: 'CASH_B',
        amount: -2000,
        classification: 'internal_transfer',
        tagged_by: 'heuristic',
        rule_id: 'R1',
        note: null,
        orphaned: true,
      },
      {
        source_table: 'transactions',
        source_row_key: 'c-orph-2',
        flow_date: '2026-10-15',
        transaction_type: 'dividend',
        asset_id: 'FUND_X',
        amount: 450,
        classification: 'income_reinvested',
        tagged_by: 'manual',
        rule_id: null,
        note: null,
        orphaned: true,
      },
    ]);
    apiMocks.untagFlows.mockResolvedValue({ untagged: 2 });

    render(<CashFlowClassification />);

    expect(await screen.findByTestId('pending-classification-notice')).toHaveTextContent('1 flow not tagged yet');
    expect(screen.getByTestId('orphaned-tags-notice')).toHaveTextContent('2 tags point to transactions');

    // Click "Show the 2" CTA -> switches to Classified tab with Orphaned-only filter
    fireEvent.click(screen.getByTestId('show-orphaned-btn'));
    const toggle = await screen.findByTestId('orphaned-only-toggle');
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByText('CASH_A')).not.toBeInTheDocument();
    expect(screen.getAllByText('Orphaned')).toHaveLength(2);

    // Select all orphaned rows and bulk untag
    fireEvent.click(screen.getByLabelText('Select all on page'));
    fireEvent.click(screen.getByRole('button', { name: /Untag selected/i }));

    await waitFor(() =>
      expect(apiMocks.untagFlows).toHaveBeenCalledWith({
        items: [
          { source_table: 'transactions', source_row_key: 'c-orph-1' },
          { source_table: 'transactions', source_row_key: 'c-orph-2' },
        ],
      }),
    );
  });

  it('auto-clears orphanedOnly when last orphan is untagged and clears it on clicking Classified tab', async () => {
    const cleanRow = {
      source_table: 'transactions' as const,
      source_row_key: 'c-ok',
      flow_date: '2026-11-01',
      transaction_type: 'deposit',
      asset_id: 'CASH_CLEAN',
      amount: 10000,
      classification: 'external_contribution' as const,
      tagged_by: 'manual' as const,
      rule_id: null,
      note: null,
      orphaned: false,
    };
    const orphanRow = {
      source_table: 'transactions' as const,
      source_row_key: 'c-orph-only',
      flow_date: '2026-10-12',
      transaction_type: 'transfer',
      asset_id: 'CASH_ORPHAN',
      amount: -500,
      classification: 'internal_transfer' as const,
      tagged_by: 'manual' as const,
      rule_id: null,
      note: null,
      orphaned: true,
    };
    apiMocks.getUnclassifiedFlows.mockResolvedValue([]);
    apiMocks.getClassifiedFlows
      .mockResolvedValueOnce([cleanRow, orphanRow])
      .mockResolvedValueOnce([cleanRow]);
    apiMocks.untagFlows.mockResolvedValue({ untagged: 1 });

    render(<CashFlowClassification />);

    // Enter orphan-only view via "Show the 1"
    fireEvent.click(await screen.findByTestId('show-orphaned-btn'));
    expect(await screen.findByTestId('orphaned-only-toggle')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByText('CASH_CLEAN')).not.toBeInTheDocument();

    // Clicking Classified tab chip resets orphanedOnly
    fireEvent.click(screen.getByRole('button', { name: /^Classified\b/ }));
    expect(await screen.findByText('CASH_CLEAN')).toBeInTheDocument();

    // Re-enable orphanedOnly and untag the last orphan -> Classified tab auto-clears filter instead of staying empty
    fireEvent.click(screen.getByTestId('orphaned-only-toggle'));
    expect(screen.queryByText('CASH_CLEAN')).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('Select all on page'));
    fireEvent.click(screen.getByRole('button', { name: /Untag selected/i }));

    expect(await screen.findByText('CASH_CLEAN')).toBeInTheDocument();
    expect(screen.queryByTestId('orphaned-only-toggle')).not.toBeInTheDocument();
  });
});

describe('Workstream F1: Risk Matrix summary, legend, disclosure, basis, and stale readers', () => {
  it('renders plain summary, legend, closed disclosure, API computed_at, field_basis pills, and conditional stale clock', async () => {
    apiMocks.getRiskMetrics.mockResolvedValue({
      volatility: 14.2,
      volatility_status: 'MED',
      sharpe: 0.85,
      sharpe_status: 'GOOD',
      var_95: 2.1,
      var_95_status: 'LOW',
      beta: 1.04,
      div_score: 7,
      data_points: 42,
      computed_at: '2026-12-23T12:00:00Z',
      field_basis: {
        volatility: 'measured',
        sharpe: 'measured',
        var_95: 'measured',
        beta: 'model',
        div_score: 'model',
      },
    });
    apiMocks.getRiskCorrelation.mockResolvedValue({
      assets: ['Equity', 'Fixed Income', 'Alternatives'],
      method: 'pearson',
      grid_frequency: 'W-FRI',
      window_start: '2026-06-01',
      window_end: '2026-12-01',
      total_pairs: 3,
      insufficient_pairs: 2,
      measured_pairs: 1,
      min_overlap_periods: 8,
      excluded_jump_points_count: 2,
      winsor_p_low: 0.05,
      winsor_p_high: 0.95,
      effective_periods: 24,
      window_days: 180,
      bridged_return_share: 0.12,
      fabricated_returns_suppressed: 3,
      stale_threshold_days: 30,
      stale_class_readers: {
        // Stale WITH 1 measured cell -> gets BOTH clock icon and tooltip
        'Fixed Income': { reader_key: 'cn_fund', reader_label: 'CN Fund Workbook', last_observed: '2026-10-15', age_days: 47 },
        // Stale WITH 0 measured cells -> gets tooltip ONLY, NO clock icon
        Alternatives: { reader_key: 'schwab', reader_label: 'Schwab CSV', last_observed: '2026-10-01', age_days: 61 },
      },
      matrix: [
        {
          asset: 'Equity',
          correlations: {
            Equity: { value: 1.0, overlap: 24, low_confidence: false },
            'Fixed Income': { value: 0.25, overlap: 10, low_confidence: true },
            Alternatives: { value: null, overlap: 3, low_confidence: true },
          },
        },
        {
          asset: 'Fixed Income',
          correlations: {
            Equity: { value: 0.25, overlap: 10, low_confidence: true },
            'Fixed Income': { value: 1.0, overlap: 24, low_confidence: false },
            Alternatives: { value: null, overlap: 3, low_confidence: true },
          },
        },
        {
          asset: 'Alternatives',
          correlations: {
            Equity: { value: null, overlap: 3, low_confidence: true },
            'Fixed Income': { value: null, overlap: 3, low_confidence: true },
            Alternatives: { value: 1.0, overlap: 10, low_confidence: false },
          },
        },
      ],
    });

    render(<RiskMatrix />);

    expect(await screen.findByTestId('risk-computed-at')).toHaveTextContent(/Calculated/i);
    expect(screen.getAllByText('Measured')).toHaveLength(3);
    expect(screen.getAllByText('Rule of thumb')).toHaveLength(2);

    // 1 summary sentence, 1 legend row, 1 closed disclosure
    expect(screen.getByTestId('risk-matrix-summary')).toHaveTextContent(
      'Measured weekly, 2026-06-01 to 2026-12-01 · 1 of 3 class pairs have enough shared history; the rest show –.',
    );
    expect(screen.getByTestId('risk-matrix-legend')).toHaveTextContent('Red: move together (>0.5)');
    expect(screen.queryByTestId('risk-how-measured-body')).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId('risk-how-measured-toggle'));
    expect(await screen.findByTestId('risk-how-measured-body')).toHaveTextContent('Shared weeks needed per pair: 8');

    // Stale class clock icon ONLY on Fixed Income (measured), tooltip on BOTH Fixed Income & Alternatives
    expect(screen.getByTestId('stale-clock-Fixed Income')).toBeInTheDocument();
    expect(screen.queryByTestId('stale-clock-Alternatives')).not.toBeInTheDocument();
    expect(screen.getByTestId('stale-tip-Fixed Income')).toBeInTheDocument();
    expect(screen.getByTestId('stale-tip-Alternatives')).toBeInTheDocument();

    // Open Alternatives tooltip -> shows Schwab CSV & link to /data-sources#sources-table, rendered fixed to escape overflow-x-auto
    fireEvent.click(within(screen.getByTestId('stale-tip-Alternatives')).getByRole('button'));
    const tooltip = await screen.findByRole('tooltip');
    expect(tooltip).toHaveStyle({ position: 'fixed' });
    expect(within(tooltip).getByText(/Schwab CSV/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Open Data Sources/i })).toHaveAttribute('href', '/data-sources#sources-table');

    // No raw "LC" badge text
    expect(screen.queryByText('LC')).not.toBeInTheDocument();
    expect(screen.getAllByTestId('low-confidence-indicator').length).toBeGreaterThan(0);
  });
});

describe('Workstream G1: Dashboard data alerts & 6-alert cap preservation', () => {
  const mkAlert = (idx: number, overrides: Partial<DecisionAlert> = {}): DecisionAlert => ({
    category: 'drift',
    priority: 'medium',
    title: `Alert ${idx}`,
    message: `Msg ${idx}`,
    data: {},
    ...overrides,
  });

  it('preserves data alerts when alerts exceed the 6-alert cap and links to #month-end / #sources-table', () => {
    const monthEndAlert: DecisionAlert = {
      category: 'data',
      priority: 'medium',
      title: 'Month-end data overdue for 2026-11',
      message: '2/4 month-end inputs ready for 2026-11.',
      data: {
        kind: 'month_end_overdue',
        month: '2026-11',
        done: 2,
        total: 4,
        missing_readers: ['gold'],
        link: '/data-sources#month-end',
      },
    };
    const staleAlert: DecisionAlert = {
      category: 'data',
      priority: 'medium',
      title: '1 data source stale',
      message: 'Stale sources: Gold.',
      data: {
        kind: 'sources_stale',
        count: 1,
        readers: ['gold'],
        reader_labels: ['Gold'],
        link: '/data-sources#sources-table',
      },
    };

    const many = [mkAlert(1), mkAlert(2), mkAlert(3), mkAlert(4), mkAlert(5), mkAlert(6), monthEndAlert, staleAlert];
    const selected = selectDashboardAlerts(many, 6);
    expect(selected).toHaveLength(6);
    expect(selected).toContain(monthEndAlert);
    expect(selected).toContain(staleAlert);
    expect(alertHref(monthEndAlert)).toBe('/data-sources#month-end');
    expect(alertHref(staleAlert)).toBe('/data-sources#sources-table');

    render(<ActionCenter alerts={many} />);
    expect(screen.getAllByText('Data')).toHaveLength(2);
    expect(screen.getByRole('link', { name: /Month-end data overdue for 2026-11/i })).toHaveAttribute('href', '/data-sources#month-end');
    expect(screen.getByRole('link', { name: /1 data source stale/i })).toHaveAttribute('href', '/data-sources#sources-table');

    // Regression: [5 non-data, data1, data2] must keep BOTH data1 and data2 without evicting data1
    const fivePlusTwo = [mkAlert(1), mkAlert(2), mkAlert(3), mkAlert(4), mkAlert(5), monthEndAlert, staleAlert];
    const kept = selectDashboardAlerts(fivePlusTwo, 6);
    expect(kept).toHaveLength(6);
    expect(kept).toContain(monthEndAlert);
    expect(kept).toContain(staleAlert);
    expect(kept.slice(0, 4)).toEqual([mkAlert(1), mkAlert(2), mkAlert(3), mkAlert(4)]);
  });
});

describe('B68 #5: Dashboard baseline uses pure YYYY-MM prefix comparison against kpi.snapshot_date', () => {
  it('(a) live tail 2026-12-23 present -> picks 2026-11-01', () => {
    const history = [
      { name: '2026-10-01', value: 900_000 },
      { name: '2026-12-23', value: 1_050_000 },
      { name: '2026-11-01', value: 1_000_000 },
    ];
    const { baseline } = selectMonthBaseline(history, '2026-12-23');
    expect(baseline?.name).toBe('2026-11-01');
  });

  it('(b) live tail missing -> still picks 2026-11-01 (not 2026-10-01)', () => {
    const history = [
      { name: '2026-10-01', value: 900_000 },
      { name: '2026-11-01', value: 1_000_000 },
    ];
    const { baseline } = selectMonthBaseline(history, '2026-12-23');
    expect(baseline?.name).toBe('2026-11-01');
  });

  it('(c) 2026-12-01 BS point vs 2026-12-31 KPI -> picks 2026-11-01 (NOT 2026-12-01)', () => {
    const history = [
      { name: '2026-11-01', value: 1_000_000 },
      { name: '2026-12-01', value: 1_040_000 },
    ];
    const { baseline } = selectMonthBaseline(history, '2026-12-31');
    expect(baseline?.name).toBe('2026-11-01');
  });

  it('(d) only same-month point or null snapshot_date -> baseline is null', () => {
    expect(selectMonthBaseline([{ name: '2026-12-01', value: 1_000_000 }], '2026-12-23').baseline).toBeNull();
    expect(selectMonthBaseline([{ name: '2026-11-01', value: 1_000_000 }], null).baseline).toBeNull();
  });
});
