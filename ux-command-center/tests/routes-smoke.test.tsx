import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '../test-utils';
import { Dashboard } from '../pages/Dashboard';
import { RiskMatrix } from '../pages/RiskMatrix';
import { Performance } from '../pages/Performance';
import { WealthOS } from '../pages/WealthOS';
import { Compass } from '../pages/Compass';

const apiMocks = vi.hoisted(() => ({
  getKPI: vi.fn(),
  getInsights: vi.fn(),
  getAllocation: vi.fn(),
  getAuditSummary: vi.fn(),
  getPerformanceHistory: vi.fn(),
  getRiskMetrics: vi.fn(),
  getRiskCorrelation: vi.fn(),
  getPerformanceSummary: vi.fn(),
  getGainsAnalysis: vi.fn(),
  getPerformanceByClass: vi.fn(),
  getWealthOSAssets: vi.fn(),
  getWealthOSSummary: vi.fn(),
  getCompassSummary: vi.fn(),
  getCompassAllocation: vi.fn(),
  getCompassMarkdown: vi.fn(),
  getDecisionsTimeline: vi.fn(),
  getDecisionsIntelligence: vi.fn(),
  getDecisionAlerts: vi.fn(),
  getStrategyMemos: vi.fn(),
  // Dashboard (hero KPIs, net-worth trend, movers, header FX strip)
  getReturns: vi.fn(),
  getValuationMacro: vi.fn(),
  getFxEffect: vi.fn(),
  getFxEffectSeries: vi.fn(),
  getPerformanceRiskMetrics: vi.fn(),
  getMovers: vi.fn(),
  getUnforcedErrors: vi.fn(),
  getRatioManagementStatus: vi.fn(),
}));

const analyticsApiMocks = vi.hoisted(() => ({
  getMarketRegime: vi.fn(),
  getCashFlowTrends: vi.fn(),
}));

const sentimentApiMocks = vi.hoisted(() => ({
  getCached: vi.fn(),
  refresh: vi.fn(),
}));

const manualPnlApiMocks = vi.hoisted(() => ({
  listManualPnl: vi.fn(),
}));

vi.mock('../src/services/api', () => ({
  api: apiMocks,
  AnalyticsAPI: analyticsApiMocks,
  SentimentAPI: sentimentApiMocks,
  FxRateAPI: { get: vi.fn().mockResolvedValue({ rate: null, as_of: null, reason: 'no_rate_stored', stale: true, changes: {} }) },
  manualPnlApi: manualPnlApiMocks,
  ExportAPI: { downloadAiContext: vi.fn() },
}));

beforeEach(() => {
  apiMocks.getKPI.mockResolvedValue({
    net_worth: 1000000,
    pnl_24h: 1200,
    market_pulse: 62,
    market_pulse_sentiment: 'Neutral',
    snapshot_date: '2026-02-14',
  });
  apiMocks.getInsights.mockResolvedValue([]);
  apiMocks.getAllocation.mockResolvedValue([]);
  apiMocks.getAuditSummary.mockResolvedValue({
    total_logs: 0,
    last_sync_timestamp: '2026-02-14T10:00:00Z',
    unresolved_conflicts: 0,
  });
  apiMocks.getRatioManagementStatus.mockResolvedValue({
    groups: [],
    overlap_warnings: [],
    denominator: { mode: 'unset', basis: 'gross_investable_ef_unset', emergency_fund_status: 'not_set', emergency_fund_amount: null },
  });
  apiMocks.getPerformanceHistory.mockResolvedValue([]);
  apiMocks.getRiskMetrics.mockResolvedValue({ volatility: 0, sharpe: 0, var_95: 0, beta: 1, div_score: 5 });
  apiMocks.getRiskCorrelation.mockResolvedValue({ matrix: [], assets: [], method: 'pearson' });
  apiMocks.getPerformanceSummary.mockResolvedValue({
    net_worth: 1000000,
    total_cost_basis: 900000,
    total_unrealized_pl: 50000,
    unrealized_pl_pct: 5,
    total_realized_pl: 20000,
    total_lifetime_pl: 70000,
    asset_count: 2,
    snapshot_date: '2026-02-14',
  });
  apiMocks.getGainsAnalysis.mockResolvedValue({
    total_unrealized_pl: 50000,
    total_realized_pl: 20000,
    total_lifetime_pl: 70000,
    total_cost_basis: 900000,
    total_market_value: 1000000,
    unrealized_pl_pct: 5,
    assets: [],
  });
  apiMocks.getPerformanceByClass.mockResolvedValue({
    total_market_value: 1000000,
    total_cost_basis: 900000,
    top_classes: [],
    sub_classes: [],
  });
  apiMocks.getReturns.mockResolvedValue({ twr_ytd: null, mwr_xirr: null });
  apiMocks.getValuationMacro.mockResolvedValue({ usd_cny: null });
  apiMocks.getFxEffect.mockRejectedValue(new Error('no currency effect in this test'));
  apiMocks.getFxEffectSeries.mockRejectedValue(new Error('no series in this test'));
  apiMocks.getPerformanceRiskMetrics.mockResolvedValue({ volatility_annual: null });
  apiMocks.getUnforcedErrors.mockResolvedValue([]);
  apiMocks.getMovers.mockResolvedValue({ window: '30d', window_start: '2026-01-15', level: 'asset', movers: [], excluded_unpriced_count: 0 });
  sentimentApiMocks.getCached.mockResolvedValue({ indicators: [] });
  analyticsApiMocks.getCashFlowTrends.mockResolvedValue(null);
  manualPnlApiMocks.listManualPnl.mockResolvedValue([]);
  // getWealthOSAssets returns { assets, non_rebalanceable_assets }, not a bare array.
  apiMocks.getWealthOSAssets.mockResolvedValue({ assets: [], non_rebalanceable_assets: [] });
  apiMocks.getWealthOSSummary.mockResolvedValue({
    total_lifetime_gain: 0,
    lifetime_gain_pct: 0,
    annualized_return: null,
    active_asset_count: 0,
    total_asset_count: 0,
  });
  apiMocks.getCompassSummary.mockResolvedValue({
    total_net_worth: 1000000,
    drift_index: 1,
    classes_in_drift: 0,
    total_classes: 5,
    last_sync_date: '2026-02-14',
    last_sync_source: 'test',
  });
  apiMocks.getCompassAllocation.mockResolvedValue({ rows: [], meta: null });
  apiMocks.getCompassMarkdown.mockResolvedValue({
    top_level_table: 'top',
    sub_class_table: 'sub',
    generated_at: '2026-02-14',
  });
  apiMocks.getDecisionsTimeline.mockResolvedValue({
    items: [],
    summary: { total: 0, adopted: 0, pending: 0 },
  });
  apiMocks.getDecisionsIntelligence.mockResolvedValue({
    decision_patterns: {
      funnel: {
        total: 0, adopted: 0, rejected: 0, pending: 0,
        good_call: 0, regret: 0, missed_opportunity: 0, bullet_dodged: 0,
      },
      leaderboard: [],
      sources: [],
    },
    growth_timeline: [],
    raw_sections: [],
  });
  apiMocks.getDecisionAlerts.mockResolvedValue({ alerts: [], counts: { high: 0, medium: 0, low: 0 } });
  apiMocks.getStrategyMemos.mockResolvedValue({ memos: [] });

  analyticsApiMocks.getMarketRegime.mockResolvedValue({
    trend: 'Neutral',
    volatility_level: 'Normal',
    volatility_30d: 0.15,
    drawdown_pct: -0.05,
    ma50: 100,
    ma200: 95,
    ma_signal: 'Neutral',
    score: 50,
    data_points: 252,
    benchmark_symbol: 'SPY'
  });
});

describe('route-level page smoke coverage', () => {
  it('dashboard renders in day shell', async () => {
    render(<Dashboard />);
    const page = await screen.findByTestId('dashboard-page');
    // The dashboard is themed through design tokens (inline var(--color-bg)),
    // not the Tailwind bg-gray-50 shell the older pages use.
    expect(page.style.background).toBe('var(--color-bg)');
    expect(screen.getByRole('heading', { level: 1, name: 'Unified Portfolio' })).toBeInTheDocument();
    expect(screen.getByText('NET WORTH')).toBeInTheDocument();
  });

  it('risk matrix renders in day shell', async () => {
    render(<RiskMatrix />);
    const page = await screen.findByTestId('risk-page');
    expect(page.className).toContain('bg-gray-50');
    expect(screen.getByText('Risk Matrix & Sensitivity Analysis')).toBeInTheDocument();
  });

  it('performance renders in day shell', async () => {
    render(<Performance />);
    const page = await screen.findByTestId('performance-page');
    expect(page.className).toContain('bg-gray-50');
    expect(screen.getByText('Performance Analysis')).toBeInTheDocument();
  });

  it('wealthos renders in day shell', async () => {
    render(<WealthOS />);
    const page = await screen.findByTestId('wealth-page');
    expect(page.className).toContain('bg-gray-50');
    expect(screen.getByText('Lifetime Asset Performance')).toBeInTheDocument();
  });

  it('compass renders in day shell', async () => {
    render(<Compass />);
    const page = await screen.findByTestId('compass-page');
    expect(page.className).toContain('bg-gray-50');
    // Program BIL / WS-2: owner-approved rename, EN "Compass Report" →
    // "Allocation Report" (docs/i18n-glossary.md), to match the already-
    // shipped zh-CN "资产配置报告". The one deliberate exception to this
    // program's byte-identical-EN rule.
    expect(screen.getByText('Hierarchical Allocation Report')).toBeInTheDocument();
  });
});
