/**
 * WealthOS, Compass, Risk Matrix and Monthly Attribution in the served currency
 * (Program DCY WS-6 session 6-2; use-money.md U1, U5.4, U6.1, U6.3, U9.1, L4).
 * Bodies are synthetic; the tag is set the way the API functions set it.
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '../test-utils';
import { WealthOS } from '../pages/WealthOS';
import { Compass } from '../pages/Compass';
import { RiskMatrix } from '../pages/RiskMatrix';
import { MonthlyAttribution } from '../pages/MonthlyAttribution';
import { withServed } from '../src/services/servedCurrency';
import { setRequestCurrency } from '../src/services/reportingCurrency';

vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  BarChart: ({ data }: { data: unknown }) => <div data-testid="bar-chart">{JSON.stringify(data)}</div>,
  PieChart: () => <div />, Pie: () => null, Bar: () => null, Cell: () => null, LabelList: () => null,
  XAxis: () => null, YAxis: () => null, Tooltip: () => null,
}));

const apiMocks = vi.hoisted(() => ({
  getWealthOSAssets: vi.fn(), getWealthOSSummary: vi.fn(),
  getCompassSummary: vi.fn(), getCompassAllocation: vi.fn(),
  getRiskMetrics: vi.fn(), getRiskCorrelation: vi.fn(),
  getMonthlyAttribution: vi.fn(), getAttributionSummary: vi.fn(), recomputeAttribution: vi.fn(),
}));
vi.mock('../src/services/api', () => ({
  api: apiMocks,
  manualPnlApi: { listManualPnl: vi.fn().mockResolvedValue([]) },
  ExportAPI: { downloadAiContext: vi.fn() },
}));
vi.mock('../src/context/usePortfolioFilter', () => ({
  usePortfolioFilter: () => ({ includeNonRebalanceable: false, toggleNonRebalanceable: vi.fn() }),
  PortfolioFilterProvider: ({ children }: { children: React.ReactNode }) => children,
}));

const resIn = (code: 'CNY' | 'USD') => ({ headers: new Headers({ 'X-Reporting-Currency': code }) }) as unknown as Response;
const served = <T,>(code: 'CNY' | 'USD', body: T): T => withServed(resIn(code), body);

afterEach(() => setRequestCurrency(null));
beforeEach(() => vi.clearAllMocks());

describe('WealthOS', () => {
  const summary = { total_lifetime_gain: 12_345, remaining_cost_basis: 9_000, annualized_return: 4.3, active_asset_count: 1, total_asset_count: 1 };
  const asset = (over: Record<string, unknown> = {}) => ({
    name: 'Test Asset', code: 'TEST_1', type: 'Equity (股票)', period: '1y', status: 'ACTIVE',
    invested: 1_000, cur: 1_200, pl: 200, pl_native: 200, pnl_currency: 'CNY', ret: 20, ...over,
  });
  const seed = (code: 'CNY' | 'USD', assets: object[]) => {
    apiMocks.getWealthOSSummary.mockResolvedValue(served(code, summary));
    apiMocks.getWealthOSAssets.mockResolvedValue(served(code, { assets, non_rebalanceable_assets: [] }));
  };

  it('USD: summary and rows are $ figures; the return is labelled "in USD terms"', async () => {
    seed('USD', [asset({ pl_native: 200, pnl_currency: 'USD' })]);
    render(<WealthOS />);
    const page = await screen.findByTestId('wealth-page');
    await waitFor(() => expect(within(page).getByText('+$12,345')).toBeInTheDocument());
    expect(within(page).getByText('$1,200')).toBeInTheDocument();
    expect(within(page).getByText('$1,000')).toBeInTheDocument();
    expect(within(page).getByTestId('wealth-in-terms')).toHaveTextContent('in USD terms');
    // A P&L in the asset's own currency keeps that currency (code beside it, no symbol), as before.
    expect(page.textContent).toMatch(/\+200\.00USD/);
  });

  it('CNY: the same page keeps the yuan sign and has no label', async () => {
    seed('CNY', [asset()]);
    render(<WealthOS />);
    const page = await screen.findByTestId('wealth-page');
    await waitFor(() => expect(within(page).getByText('+¥12,345')).toBeInTheDocument());
    expect(within(page).getByText('¥1,200')).toBeInTheDocument();
    expect(page.textContent).toMatch(/\+¥200\.00/);
    expect(page.textContent).not.toMatch(/\$/);
    expect(screen.queryByTestId('wealth-in-terms')).toBeNull();
  });

  it('USD: a P&L served in the view currency (no native figure) takes the $ sign', async () => {
    seed('USD', [asset({ pl: 55, pl_native: null, pnl_currency: 'CNY' })]);
    render(<WealthOS />);
    const page = await screen.findByTestId('wealth-page');
    await waitFor(() => expect(page.textContent).toMatch(/\+\$55\.00/));
  });
});

describe('Compass', () => {
  const summary = { total_net_worth: 2_000_000, drift_index: 3, classes_in_drift: 1, total_classes: 5, last_sync_date: '2026-06-19', last_sync_source: 'Schwab' };
  const row = (over: Record<string, unknown> = {}) => ({
    asset_class: 'Equity', current_value: 1_000_000, currency: 'CNY', current_pct: 50, target_pct: 45, drift_pct: 5,
    tolerance_pct: 2.5, status: 'over', is_top_level: true, parent_class: null, ...over,
  });
  const seed = (code: 'CNY' | 'USD', rows: object[], meta: object | null = null) => {
    apiMocks.getCompassSummary.mockResolvedValue(served(code, summary));
    apiMocks.getCompassAllocation.mockResolvedValue(served(code, { rows, meta }));
  };

  it('USD: net worth and the class values are $ figures, a HKD row keeps its own symbol', async () => {
    seed('USD', [row({ currency: 'USD' }), row({ asset_class: 'Hong Kong Stock', currency: 'HKD', current_value: 5_000, is_top_level: false })]);
    render(<Compass />);
    const page = await screen.findByTestId('compass-page');
    await waitFor(() => expect(within(page).getByText('$2,000,000.00')).toBeInTheDocument());
    expect(within(page).getByText('$1,000,000.00')).toBeInTheDocument();
    expect(within(page).getByText('HK$5,000.00')).toBeInTheDocument();
    expect(page.textContent).not.toMatch(/¥/);
  });

  it('CNY: unchanged yuan figures', async () => {
    seed('CNY', [row()]);
    render(<Compass />);
    const page = await screen.findByTestId('compass-page');
    await waitFor(() => expect(within(page).getByText('¥2,000,000.00')).toBeInTheDocument());
    expect(within(page).getByText('¥1,000,000.00')).toBeInTheDocument();
    expect(page.textContent).not.toMatch(/\$/);
  });

  it('USD: the pending-trade delta column is headed Delta (USD) and shows the served delta', async () => {
    seed('USD', [row({ currency: 'USD', provisional_pct: 42.5, provisional_value: 900_000, provisional_delta: -100_000 })], { pending_trade_count: 2, is_provisional: true });
    render(<Compass />);
    await screen.findByTestId('compass-page');
    fireEvent.click(screen.getByRole('checkbox'));
    expect(await screen.findByText('Delta (USD)')).toBeInTheDocument();
    expect(screen.getByText('$-100,000.00')).toBeInTheDocument();
  });

  it('the copied markdown states the served currency, not a hardcoded CNY', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    seed('USD', [row({ currency: 'USD' })]);
    render(<Compass />);
    await screen.findByTestId('compass-page');
    fireEvent.click(await screen.findByText('Copy Markdown'));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    const md = writeText.mock.calls[0][0] as string;
    expect(md).toContain('Total Net Worth: $2,000,000 USD');
    expect(md).not.toMatch(/¥|CNY/);
  });

  it('the copied markdown of a CNY view reads as before', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    seed('CNY', [row()]);
    render(<Compass />);
    await screen.findByTestId('compass-page');
    fireEvent.click(await screen.findByText('Copy Markdown'));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    expect(writeText.mock.calls[0][0]).toContain('Total Net Worth: ¥2,000,000 CNY');
  });
});

describe('Risk Matrix', () => {
  const metrics = { volatility: 12.1, volatility_status: 'MED', sharpe: 0.5, sharpe_status: 'AVG', var_95: 1.2, var_95_status: 'LOW', beta: 1, div_score: 6 };
  const correlation = { method: 'empirical_holdings', assets: ['Equity'], matrix: [{ asset: 'Equity', correlations: { Equity: { value: 1, overlap: 12, low_confidence: false } } }] };

  it('USD: volatility, Sharpe and VaR say "in USD terms"; the correlation card says "in CNY terms"', async () => {
    apiMocks.getRiskMetrics.mockResolvedValue(served('USD', metrics));
    apiMocks.getRiskCorrelation.mockResolvedValue(served('USD', correlation));
    render(<RiskMatrix />);
    const page = await screen.findByTestId('risk-page');
    await waitFor(() => expect(within(page).getAllByTestId('risk-in-terms')).toHaveLength(3));
    expect(within(page).getAllByTestId('risk-in-terms')[0]).toHaveTextContent('in USD terms');
    expect(within(page).getByTestId('correlation-in-terms')).toHaveTextContent('in CNY terms');
  });

  it('CNY: no labels anywhere', async () => {
    apiMocks.getRiskMetrics.mockResolvedValue(served('CNY', metrics));
    apiMocks.getRiskCorrelation.mockResolvedValue(served('CNY', correlation));
    render(<RiskMatrix />);
    const page = await screen.findByTestId('risk-page');
    await waitFor(() => expect(within(page).getByText('12.1%')).toBeInTheDocument());
    expect(page.textContent).not.toMatch(/in (USD|CNY) terms/);
  });
});

describe('Monthly Attribution', () => {
  const prevMonth = (() => {
    const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
  })();
  const row = (over: Record<string, unknown> = {}) => ({
    key: 'Equity', top_class: 'Equity', mv_start: 100_000, mv_end: 130_000, delta: 30_000, price_effect: 10_000, fx_effect: 5_000,
    trade_effect: 12_000, transfer_effect: 0, income_effect: 3_000, residual: 0, fx_not_included: 0, unknown_reason: null,
    unknown_assets: 0, dq_flag: false, ...over,
  });
  const totals = (over: Record<string, unknown> = {}) => ({
    delta: 30_000, price_effect: 10_000, fx_effect: 5_000, trade_effect: 12_000, transfer_effect: 0, income_effect: 3_000,
    residual: 0, fx_not_included: 0, unknown_reason: null, unknown_assets: 0, ...over,
  });
  const monthly = (code: 'CNY' | 'USD', over: Record<string, unknown> = {}) => served(code, {
    month: prevMonth, level: 'top_class', rows: [row()], totals: totals(), dq_flagged_assets: [], computed_at: '2026-12-01T00:00:00',
    available: true, unavailable_reason: null, ...over,
  });
  const summaryResp = (code: 'CNY' | 'USD', over: Record<string, unknown> = {}) => served(code, {
    months: [{
      month: prevMonth, delta: 30_000, price_effect: 10_000, fx_effect: 5_000, trade_effect: 12_000, transfer_effect: 0, income_effect: 3_000,
      residual: 0, fx_not_included: 0, unknown_reason: null, unknown_assets: 0, flows: { external_in: 15_000, external_out: 3_000, net_external: 12_000 },
      flows_reason: null, savings_rate: null, invest_ratio: 0.4, dq_count: 0,
    }],
    available: true, unavailable_reason: null, ...over,
  });
  const waterfallNames = () => (JSON.parse(screen.getAllByTestId('bar-chart')[0].textContent ?? '[]') as { name: string }[]).map(d => d.name);

  it('USD: KPIs and the roll-up are $ figures, no yuan sign', async () => {
    apiMocks.getMonthlyAttribution.mockResolvedValue(monthly('USD'));
    apiMocks.getAttributionSummary.mockResolvedValue(summaryResp('USD'));
    render(<MonthlyAttribution />);
    await waitFor(() => expect(screen.getAllByText('+$30.0K').length).toBeGreaterThan(0));
    expect(document.body.textContent).not.toMatch(/¥/);
    expect(screen.getByText('MV End (USD)')).toBeInTheDocument();
  });

  it('CNY: the same figures in yuan under the MV End (CNY) head', async () => {
    apiMocks.getMonthlyAttribution.mockResolvedValue(monthly('CNY'));
    apiMocks.getAttributionSummary.mockResolvedValue(summaryResp('CNY'));
    render(<MonthlyAttribution />);
    await waitFor(() => expect(screen.getAllByText('+¥30.0K').length).toBeGreaterThan(0));
    expect(screen.getByText('MV End (CNY)')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\$/);
  });

  it('the waterfall has no bar for an unknown currency effect, and the chart says so', async () => {
    apiMocks.getMonthlyAttribution.mockResolvedValue(monthly('CNY', { totals: totals({ fx_effect: null }), rows: [row({ fx_effect: null })] }));
    apiMocks.getAttributionSummary.mockResolvedValue(summaryResp('CNY'));
    render(<MonthlyAttribution />);
    await screen.findByTestId('waterfall-fx-not-separated');
    expect(waterfallNames().some(n => /currency|fx/i.test(n))).toBe(false);
    expect(waterfallNames()).toHaveLength(7);   // start, price, trade, transfer, income, residual, end
  });

  it('USD, not yet computed: the summary card says not computed, not "attribution may not be computed" (B27)', async () => {
    apiMocks.getMonthlyAttribution.mockResolvedValue(monthly('USD', { rows: [], totals: null, available: false, unavailable_reason: 'not_computed' }));
    apiMocks.getAttributionSummary.mockResolvedValue(summaryResp('USD', { months: [], available: false, unavailable_reason: 'not_computed' }));
    render(<MonthlyAttribution />);
    const empty = await screen.findByTestId('attribution-summary-empty');
    expect(empty).toHaveTextContent('Not yet computed in this currency.');
    expect(document.body.textContent).not.toMatch(/may not be computed/);
  });

  it('a known currency effect keeps its bar', async () => {
    apiMocks.getMonthlyAttribution.mockResolvedValue(monthly('CNY'));
    apiMocks.getAttributionSummary.mockResolvedValue(summaryResp('CNY'));
    render(<MonthlyAttribution />);
    await waitFor(() => expect(screen.getAllByTestId('bar-chart').length).toBeGreaterThan(0));
    expect(waterfallNames()).toHaveLength(8);
    expect(screen.queryByTestId('waterfall-fx-not-separated')).toBeNull();
  });

  it('USD, a month unknown in USD: no chart and no zeros; the row shows a dash with its reason', async () => {
    const unknownRow = row({
      mv_start: null, mv_end: null, delta: null, price_effect: null, fx_effect: null, trade_effect: null, transfer_effect: null,
      income_effect: null, residual: null, unknown_reason: 'missing_rate', unknown_assets: 1,
    });
    apiMocks.getMonthlyAttribution.mockResolvedValue(monthly('USD', {
      rows: [unknownRow],
      totals: totals({ delta: null, price_effect: null, fx_effect: null, trade_effect: null, transfer_effect: null, income_effect: null, residual: null, unknown_reason: 'missing_rate', unknown_assets: 1 }),
    }));
    apiMocks.getAttributionSummary.mockResolvedValue(summaryResp('USD'));
    render(<MonthlyAttribution />);
    expect(await screen.findByText('No exchange rate is stored for this date.')).toBeInTheDocument();   // waterfall empty state
    expect(screen.queryByTestId('bar-chart')).toBeNull();
    const cell = document.querySelector('td [data-reason="missing_rate"]');
    expect(cell).not.toBeNull();
    expect(document.body.textContent).not.toMatch(/\$0\b/);
  });

  it('USD, a month not yet computed in USD: says so instead of "no rows"', async () => {
    apiMocks.getMonthlyAttribution.mockResolvedValue(monthly('USD', { rows: [], totals: null, available: false, unavailable_reason: 'not_computed' }));
    apiMocks.getAttributionSummary.mockResolvedValue(summaryResp('USD', { months: [], available: false, unavailable_reason: 'not_computed' }));
    render(<MonthlyAttribution />);
    await waitFor(() => expect(screen.getAllByText('Not yet computed in this currency.').length).toBeGreaterThan(0));
  });

  it('USD: a trailing-12-month cash figure that is unknown shows its reason, not $0', async () => {
    apiMocks.getMonthlyAttribution.mockResolvedValue(monthly('USD'));
    apiMocks.getAttributionSummary.mockResolvedValue(summaryResp('USD', { undeployed_cash_ttm: null, ttm_unavailable_reason: 'missing_rate' }));
    render(<MonthlyAttribution />);
    await waitFor(() => expect(document.querySelector('[data-reason="missing_rate"]')).not.toBeNull());
  });
});
