import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '../test-utils';

import { RiskMatrix } from '../pages/RiskMatrix';
import { api } from '../src/services/api';

vi.mock('../src/context/usePortfolioFilter', () => ({
  usePortfolioFilter: () => ({
    includeNonRebalanceable: false,
    toggleNonRebalanceable: vi.fn(),
  }),
  PortfolioFilterProvider: ({ children }: { children: React.ReactNode }) => children,
}));

vi.mock('../src/services/api', () => ({
  api: {
    getRiskMetrics: vi.fn(),
    getRiskCorrelation: vi.fn(),
  },
  ExportAPI: {
    downloadAiContext: vi.fn(),
  },
  API_BASE: '/api',
}));

describe('RiskMatrix correlation null rendering (P10 F1/F2)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (api.getRiskMetrics as ReturnType<typeof vi.fn>).mockResolvedValue({
      volatility: 12.1,
      volatility_status: 'MED',
      sharpe: 0.5,
      sharpe_status: 'AVG',
      var_95: 1.2,
      var_95_status: 'LOW',
      beta: 1.0,
      div_score: 6,
    });
    (api.getRiskCorrelation as ReturnType<typeof vi.fn>).mockResolvedValue({
      method: 'empirical_holdings',
      assets: ['Equity', 'Fixed Income'],
      matrix: [
        {
          asset: 'Equity',
          correlations: {
            Equity: { value: 1.0, overlap: 12, low_confidence: false },
            'Fixed Income': { value: null, overlap: 4, low_confidence: false },
          },
        },
        {
          asset: 'Fixed Income',
          correlations: {
            Equity: { value: null, overlap: 4, low_confidence: false },
            'Fixed Income': { value: 1.0, overlap: 12, low_confidence: false },
          },
        },
      ],
      insufficient_pairs: 1,
      total_pairs: 1,
      measured_pairs: 0,
      effective_periods: 2,
      overlap_min: 0,
      overlap_median: 0,
      min_overlap_periods: 8,
      window_start: '2025-09-15',
      window_end: '2026-03-12',
      excluded_jump_points_count: 2,
      winsor_p_low: 0.05,
      winsor_p_high: 0.95,
    });
  });

  it('renders null correlations as dash with plain summary sentence, color legend, and closed disclosure', async () => {
    render(<RiskMatrix />);

    await waitFor(() => {
      expect(api.getRiskCorrelation).toHaveBeenCalled();
    });

    expect(screen.getByTestId('risk-matrix-summary')).toHaveTextContent(
      'Measured weekly, 2025-09-15 to 2026-03-12 · 0 of 1 class pairs have enough shared history; the rest show –.',
    );
    expect(screen.getByTestId('risk-matrix-legend')).toHaveTextContent('Red: move together (>0.5)');
    expect(screen.getByTestId('risk-matrix-legend')).toHaveTextContent('–: not enough shared history yet');
    expect(screen.queryByTestId('risk-how-measured-body')).not.toBeInTheDocument();
    expect(screen.getAllByText('–').length).toBeGreaterThan(0);
  });

  it('P10 A3: no invented calculation time; beta and diversification say they are rules of thumb', async () => {
    render(<RiskMatrix />);
    await waitFor(() => expect(api.getRiskMetrics).toHaveBeenCalled());
    expect(document.body.textContent).not.toMatch(/AI-driven|Last .*calculation/i);
    expect(screen.queryByTestId('risk-computed-at')).not.toBeInTheDocument();
    expect(await screen.findByText('Rule of thumb: classes above 5% of the portfolio')).toBeInTheDocument();
    expect(screen.getByText('Rule of thumb from your equity share, not measured')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Based on asset correlation|vs S&P 500/);
  });

  it('discloses the grid, the carried endpoints and the refused periods behind How this is measured', async () => {
    (api.getRiskCorrelation as ReturnType<typeof vi.fn>).mockResolvedValue({
      method: 'empirical_holdings',
      assets: ['Equity', 'Cash'],
      matrix: [
        {
          asset: 'Equity',
          correlations: {
            Equity: { value: 1.0, overlap: 24, low_confidence: false, bridged_share: 0 },
            Cash: { value: 0.31, overlap: 22, low_confidence: false, bridged_share: 0.1 },
          },
        },
        {
          asset: 'Cash',
          correlations: {
            Equity: { value: 0.31, overlap: 22, low_confidence: false, bridged_share: 0.1 },
            Cash: { value: 1.0, overlap: 22, low_confidence: false, bridged_share: 0 },
          },
        },
      ],
      insufficient_pairs: 0,
      total_pairs: 1,
      measured_pairs: 1,
      effective_periods: 26,
      overlap_min: 22,
      overlap_median: 22,
      min_overlap_periods: 8,
      window_start: '2024-06-30',
      window_end: '2026-08-28',
      excluded_jump_points_count: 0,
      winsor_p_low: 0.05,
      winsor_p_high: 0.95,
      grid_frequency: 'ME',
      grid_label: 'monthly',
      window_days: 841,
      bridged_return_share: 0.12,
      fabricated_returns_suppressed: 7,
    });

    render(<RiskMatrix />);
    await waitFor(() => expect(api.getRiskCorrelation).toHaveBeenCalled());

    expect(screen.getByTestId('risk-matrix-summary')).toHaveTextContent(
      'Measured monthly, 2024-06-30 to 2026-08-28 · 1 of 1 class pairs have enough shared history',
    );
    fireEvent.click(screen.getByTestId('risk-how-measured-toggle'));
    const body = await screen.findByTestId('risk-how-measured-body');
    expect(body).toHaveTextContent(/Weeks that reused a class's last value: 12%/i);
    expect(body).toHaveTextContent(/Weeks skipped because a class had no value: 7/i);
    expect(body).toHaveTextContent(/26 periods over 841 days/i);
  });

  it('shows clock icon and reader tooltip when backend reports a stale class with measured cells', async () => {
    (api.getRiskCorrelation as ReturnType<typeof vi.fn>).mockResolvedValue({
      method: 'empirical_holdings',
      assets: ['Equity', 'Pension'],
      matrix: [
        {
          asset: 'Equity',
          correlations: {
            Equity: { value: 1.0, overlap: 24, low_confidence: false, bridged_share: 0 },
            Pension: { value: 0.4, overlap: 20, low_confidence: false, bridged_share: 0 },
          },
        },
        {
          asset: 'Pension',
          correlations: {
            Equity: { value: 0.4, overlap: 20, low_confidence: false, bridged_share: 0 },
            Pension: { value: 1.0, overlap: 20, low_confidence: false, bridged_share: 0 },
          },
        },
      ],
      insufficient_pairs: 0,
      total_pairs: 1,
      measured_pairs: 1,
      effective_periods: 26,
      overlap_min: 20,
      overlap_median: 20,
      min_overlap_periods: 8,
      window_start: '2024-06-30',
      window_end: '2026-08-28',
      excluded_jump_points_count: 0,
      winsor_p_low: 0.05,
      winsor_p_high: 0.95,
      grid_frequency: 'ME',
      grid_label: 'monthly',
      window_days: 841,
      stale_threshold_days: 30,
      stale_class_readers: {
        Pension: {
          reader_key: 'financial_summary',
          reader_label: 'Financial Summary',
          last_observed: '2026-03-15',
          age_days: 166,
        },
      },
    });

    render(<RiskMatrix />);
    await waitFor(() => expect(api.getRiskCorrelation).toHaveBeenCalled());

    expect(screen.getByTestId('stale-clock-Pension')).toBeInTheDocument();
    expect(screen.queryByTestId('stale-clock-Equity')).not.toBeInTheDocument();
    fireEvent.click(within(screen.getByTestId('stale-tip-Pension')).getByRole('button'));
    expect(await screen.findByText(/Last value 2026-03-15/i)).toBeInTheDocument();
    expect(screen.getByText(/Update: Financial Summary file/i)).toBeInTheDocument();
  });

  it('renders low-confidence dot + InfoTip instead of raw LC badge', async () => {
    (api.getRiskCorrelation as ReturnType<typeof vi.fn>).mockResolvedValue({
      method: 'empirical_holdings',
      assets: ['Equity', 'Fixed Income'],
      matrix: [
        {
          asset: 'Equity',
          correlations: {
            Equity: { value: 1.0, overlap: 12, low_confidence: false },
            'Fixed Income': { value: 0.22, overlap: 9, low_confidence: true },
          },
        },
        {
          asset: 'Fixed Income',
          correlations: {
            Equity: { value: 0.22, overlap: 9, low_confidence: true },
            'Fixed Income': { value: 1.0, overlap: 12, low_confidence: false },
          },
        },
      ],
      insufficient_pairs: 0,
      total_pairs: 1,
      measured_pairs: 1,
      effective_periods: 12,
      overlap_min: 9,
      overlap_median: 9,
      min_overlap_periods: 8,
      window_start: '2025-09-15',
      window_end: '2026-03-12',
      excluded_jump_points_count: 0,
      winsor_p_low: 0.05,
      winsor_p_high: 0.95,
    });

    render(<RiskMatrix />);

    await waitFor(() => {
      expect(api.getRiskCorrelation).toHaveBeenCalled();
    });

    expect(screen.queryByText('LC')).not.toBeInTheDocument();
    expect(screen.getAllByTestId('low-confidence-indicator').length).toBeGreaterThan(0);
    expect(screen.getAllByLabelText('Low confidence: few shared weeks').length).toBeGreaterThan(0);
  });
});
