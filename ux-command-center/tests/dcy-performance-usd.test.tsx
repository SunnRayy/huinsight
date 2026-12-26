/**
 * Performance, the currency-effect section and the lifetime bridge in the served currency
 * (Program DCY WS-6 session 6-2; use-money.md U1, U5, U6.1, U6.3, U7.2 rows 3-7).
 * Bodies are synthetic; the tag is set the way the API functions set it (`withServed` on a response with headers).
 */
import React from 'react';
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '../test-utils';
import { Performance } from '../pages/Performance';
import { LifetimeBridge } from '../components/performance/LifetimeBridge';
import { CurrencySection } from '../components/performance/CurrencySection';
import { withServed } from '../src/services/servedCurrency';
import { setRequestCurrency } from '../src/services/reportingCurrency';

vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  AreaChart: () => <div />,
  ComposedChart: ({ data }: { data: unknown }) => <div data-testid="account-chart">{JSON.stringify(data)}</div>,
  BarChart: ({ data }: { data: unknown }) => <div data-testid="bar-chart">{JSON.stringify(data)}</div>,
  Line: () => null, Area: () => null, CartesianGrid: () => null, Legend: () => null, Bar: () => null,
  XAxis: () => null, YAxis: () => null, Tooltip: () => null, Cell: () => null, ReferenceLine: () => null, LabelList: () => null,
}));

const apiMocks = vi.hoisted(() => ({
  getPerformanceHistory: vi.fn(), getPerformanceSummary: vi.fn(), getGainsAnalysis: vi.fn(),
  getPerformanceByClass: vi.fn(), getReturns: vi.fn(), getAttribution: vi.fn(), getPerformanceRiskMetrics: vi.fn(),
  getFxEffect: vi.fn(), getFxEffectSeries: vi.fn(), getLifetimeBridge: vi.fn(),
}));
vi.mock('../src/services/api', () => ({ api: apiMocks, ExportAPI: { downloadAiContext: vi.fn() } }));

const resIn = (code: 'CNY' | 'USD') => ({ headers: new Headers({ 'X-Reporting-Currency': code }) }) as unknown as Response;
const served = <T,>(code: 'CNY' | 'USD', body: T): T => withServed(resIn(code), body);

afterEach(() => setRequestCurrency(null));

const summary = (over: Record<string, unknown> = {}) => ({
  net_worth: 1_000_000, total_cost_basis: 800_000, total_unrealized_pl: 150_000, unrealized_pl_pct: 15,
  total_realized_pl: 50_000, total_lifetime_pl: 200_000, asset_count: 10, snapshot_date: '2026-03-15', ...over,
});
const byClass = (over: Record<string, unknown> = {}) => ({
  total_market_value: 1_000_000, total_cost_basis: 800_000, sub_classes: [],
  top_classes: [{
    class_name: 'Equity', class_name_cn: '股票', market_value: 600_000, cost_basis: 500_000, unrealized_pl: 100_000,
    realized_pl: 20_000, lifetime_pl: 120_000, unrealized_pct: 20, lifetime_return_pct: 24, weight_pct: 60,
  }],
  ...over,
});
const gainsAsset = (over: Record<string, unknown> = {}) => ({
  asset_id: 'A1', name: 'Alpha Fund', top_class: 'Equity', currency: 'CNY', cost_basis: 1000, market_value: 1200,
  unrealized_pl: 200, realized_pl: 0, return_pct: 20, unrealized_pct: 20, lifetime_return_pct: 20, ...over,
});

function seed(
  code: 'CNY' | 'USD',
  over: { summary?: Record<string, unknown>; byClass?: Record<string, unknown>; gains?: Record<string, unknown> } = {},
) {
  apiMocks.getPerformanceHistory.mockResolvedValue(served(code, []));
  apiMocks.getPerformanceSummary.mockResolvedValue(served(code, summary(over.summary)));
  apiMocks.getGainsAnalysis.mockResolvedValue(served(code, over.gains ?? { assets: [gainsAsset()] }));
  apiMocks.getPerformanceByClass.mockResolvedValue(served(code, byClass(over.byClass)));
  apiMocks.getFxEffect.mockRejectedValue(new Error('none'));
  apiMocks.getFxEffectSeries.mockRejectedValue(new Error('none'));
}

beforeEach(() => { vi.clearAllMocks(); localStorage.removeItem('uis-include-non-rebalanceable'); });

describe('Performance overview follows the served currency', () => {
  it('USD: cards, class table and performers are $ figures with "in USD terms", no yuan sign', async () => {
    seed('USD');
    render(<Performance />);
    const page = await screen.findByTestId('performance-page');
    await waitFor(() => expect(within(page).getAllByText('$1.00M').length).toBeGreaterThan(0));
    expect(within(page).getAllByText('$100,000.00').length).toBeGreaterThan(0);   // class unrealized, as served
    expect(within(page).getByText('$1,200.00')).toBeInTheDocument();             // performer market value
    expect(page.textContent).not.toMatch(/¥/);
    expect(within(page).getByTestId('overview-in-terms')).toHaveTextContent('in USD terms');
    expect(within(page).getByTestId('class-in-terms')).toBeInTheDocument();
    expect(within(page).getByTestId('gains-in-terms')).toBeInTheDocument();
  });

  it('CNY: the same page shows yuan figures and no "in … terms" label', async () => {
    seed('CNY');
    render(<Performance />);
    const page = await screen.findByTestId('performance-page');
    await waitFor(() => expect(within(page).getAllByText('¥1.00M').length).toBeGreaterThan(0));
    expect(within(page).getByText('¥1,200.00')).toBeInTheDocument();
    expect(page.textContent).not.toMatch(/\$/);
    expect(page.textContent).not.toMatch(/in (USD|CNY) terms/);
  });

  it('an untagged response is CNY, as before', async () => {
    seed('CNY');
    apiMocks.getPerformanceSummary.mockResolvedValue(summary());
    render(<Performance />);
    await waitFor(() => expect(screen.getAllByText('¥1.00M').length).toBeGreaterThan(0));
  });

  it('USD: a null money field is a dash with its reason, never $0.00', async () => {
    seed('USD', {
      gains: { assets: [gainsAsset({ cost_basis: null, cost_basis_reason: 'missing_native', unrealized_pl: null, unrealized_pl_reason: 'missing_rate', realized_pl: 5 })] },
    });
    render(<Performance />);
    const page = await screen.findByTestId('performance-page');
    await waitFor(() => expect(within(page).getByText('Alpha Fund')).toBeInTheDocument());
    const row = within(page).getByText('Alpha Fund').closest('tr') as HTMLElement;
    expect(row.textContent).not.toMatch(/\$0\.00/);
    expect(row.querySelector('[data-reason="missing_native"]')).not.toBeNull();
    expect(row.querySelector('[data-reason="missing_rate"]')).not.toBeNull();
  });

  it('a native-currency P&L keeps its own currency in the USD view; a served one takes the $ sign', async () => {
    seed('USD', {
      gains: { assets: [
        gainsAsset({ asset_id: 'S1', name: 'Broker Stock', currency: 'USD', unrealized_pl: 7_000, unrealized_pl_native: 1_000, realized_pl: 0, realized_pl_native: 0, pnl_currency: 'USD' }),
        gainsAsset({ asset_id: 'F1', name: 'Local Fund', unrealized_pl: 55, unrealized_pl_native: undefined, realized_pl: 0 }),
      ] },
    });
    render(<Performance />);
    const page = await screen.findByTestId('performance-page');
    const stock = (await within(page).findByText('Broker Stock')).closest('tr') as HTMLElement;
    expect(stock.textContent).toMatch(/\+1,000\.00USD/);   // native, no symbol, code beside it
    const fund = within(page).getByText('Local Fund').closest('tr') as HTMLElement;
    expect(fund.textContent).toMatch(/\+\$55\.00/);
  });

  it('the lifetime waterfall leaves out a class whose P&L is unknown instead of drawing a 0 bar', async () => {
    seed('USD', { byClass: byClass({ top_classes: [
      { ...byClass().top_classes[0] },
      { ...byClass().top_classes[0], class_name: 'Bonds', class_name_cn: '债券', lifetime_pl: null },
    ] }) });
    render(<Performance />);
    const chart = await screen.findAllByTestId('bar-chart');
    const data = JSON.parse(chart[0].textContent ?? '[]') as { name: string }[];
    expect(data.map(d => d.name)).toEqual(['Equity', 'Total']);
  });

  it('USD requested but CNY served: the page says so', async () => {
    setRequestCurrency('USD');
    seed('CNY');
    apiMocks.getPerformanceSummary.mockResolvedValue(withServed(
      { headers: new Headers({ 'X-Reporting-Currency': 'CNY' }) } as unknown as Response,
      { ...summary(), reporting_currency: 'CNY', currency_meta: { reason: 'rate_unavailable' } },
    ));
    render(<Performance />);
    const note = await screen.findByTestId('served-cny-note');
    expect(note).toHaveTextContent('Shown in CNY: No USD/CNY rate is stored, so amounts are shown in CNY.');
  });

  it('the fx hint names the two currencies of the view', async () => {
    seed('USD');
    render(<Performance />);
    const page = await screen.findByTestId('performance-page');
    const [button] = await within(page).findAllByRole('button', { name: /P&L is in local-currency price terms/ });
    fireEvent.focus(button);
    expect(await screen.findByRole('tooltip')).toHaveTextContent(/Gains and costs of CNY assets are measured in CNY and converted to USD at today's USD\/CNY rate/);
  });
});

describe('Performance returns and risk tabs', () => {
  const returns = () => ({
    investment_bridge: { period_start: '2025-08-31', period_end: '2026-08-31', opening_value: 1000, net_external_flow: 200, investment_gain: 50, closing_value: 1250 },
    twr_as_of: '2026-08-31', account_series: [{ date: '2025-08-31', value: 1000, invested: 1000 }],
    twr_cumulative: 15.25, twr_ytd: 3.5, twr_1y: 12.8, mwr_xirr: 14.2,
  });

  it('USD: the account bridge is in $ and TWR / XIRR say "in USD terms"', async () => {
    seed('USD');
    apiMocks.getReturns.mockResolvedValue(served('USD', returns()));
    render(<Performance />);
    fireEvent.click(await screen.findByRole('button', { name: 'Returns' }));
    expect(await screen.findByText('$1,250')).toBeInTheDocument();
    expect(screen.getAllByTestId('returns-in-terms')).toHaveLength(4);
    expect(screen.getAllByTestId('returns-in-terms')[0]).toHaveTextContent('in USD terms');
    expect(screen.getByTestId('performance-page').textContent).not.toMatch(/¥/);
  });

  it('CNY: the same bridge is in yuan and carries no label', async () => {
    seed('CNY');
    apiMocks.getReturns.mockResolvedValue(served('CNY', returns()));
    render(<Performance />);
    fireEvent.click(await screen.findByRole('button', { name: 'Returns' }));
    expect(await screen.findByText('¥1,250')).toBeInTheDocument();
    expect(screen.queryByTestId('returns-in-terms')).toBeNull();
  });

  it('USD: the risk metrics are labelled "in USD terms"', async () => {
    seed('USD');
    apiMocks.getPerformanceRiskMetrics.mockResolvedValue(served('USD', {
      max_drawdown: 15.2, sharpe_ratio: 1.25, sortino_ratio: 1.8, calmar_ratio: 0.85, volatility_annual: 18.5, total_return: 42.5, data_points: 36,
    }));
    render(<Performance />);
    fireEvent.click(await screen.findByRole('button', { name: 'Risk Metrics' }));
    await waitFor(() => expect(screen.getAllByTestId('risk-in-terms').length).toBe(6));
  });
});

describe('Currency effect section follows the served currency', () => {
  const rateRef = { pair: 'USDCNY', date: '2026-11-17', rate: 6.6, source: 'live:yfinance' };
  const row = (over: Record<string, unknown> = {}) => ({
    key: 'us_brokers', label: 'US brokerage accounts', label_cn: '美元券商账户', group: 'us_brokers', currency: 'USD',
    currency_effect: -1_000, price_effect: 200, total_change: -800, method: 'exact', reason: null, price_reason: null,
    native_start: 0, native_end: 10_000, net_flows_native: 10_000, value_end: 10_000, is_remainder: false, ...over,
  });
  const effect = (code: 'CNY' | 'USD') => served(code, {
    period: 'all', from_date: null, to_date: '2026-11-17', reporting_currency: code,
    rates: { USDCNY: { start: null, end: rateRef, change_pct: null }, HKDCNY: { start: null, end: null, change_pct: null } },
    exposure_rates: {},
    total: { currency_effect: -1_000, price_effect: 200, total_change: -800, method: 'exact', reason: null, price_reason: null, price_scope: ['us_brokers'], complete: true, missing: [] },
    rows: [row()], not_included: { value: 0, asset_count: 0 }, reconciliation: null, problems: [], computed_at: '2026-11-17T10:00:00',
  });

  it('USD: headline and table use $, the subtitle and the total column say USD', async () => {
    apiMocks.getFxEffect.mockResolvedValue(effect('USD'));
    apiMocks.getFxEffectSeries.mockResolvedValue(served('USD', { months: 0, reporting_currency: 'USD', items: [], problems: [], computed_at: '' }));
    render(<CurrencySection />);
    const section = await screen.findByTestId('currency-section');
    await waitFor(() => expect(within(section).getByTestId('fx-total-currency')).toHaveTextContent('−$1,000'));
    expect(section.textContent).not.toMatch(/¥/);
    fireEvent.click(within(section).getByTestId('fx-toggle-accounts'));
    expect(within(section).getByText('Change in USD')).toBeInTheDocument();
    expect(within(section).getByLabelText(/Positive = gain in USD\./)).toBeInTheDocument();
  });

  it('CNY: unchanged wording and the yuan sign', async () => {
    apiMocks.getFxEffect.mockResolvedValue(effect('CNY'));
    apiMocks.getFxEffectSeries.mockResolvedValue(served('CNY', { months: 0, reporting_currency: 'CNY', items: [], problems: [], computed_at: '' }));
    render(<CurrencySection />);
    const section = await screen.findByTestId('currency-section');
    await waitFor(() => expect(within(section).getByTestId('fx-total-currency')).toHaveTextContent('−¥1,000'));
    fireEvent.click(within(section).getByTestId('fx-toggle-accounts'));
    expect(within(section).getByText('Change in CNY')).toBeInTheDocument();
    expect(within(section).getByLabelText(/Positive = gain in CNY\./)).toBeInTheDocument();
  });
});

describe('LifetimeBridge in the served currency', () => {
  const bridge = (code: 'CNY' | 'USD', over: Record<string, unknown> = {}) => served(code, {
    available: true, period_start: '2026-08-31', as_of: '2026-09-30', last_month_end: '2026-09-30', today: '2026-10-20',
    overview_lifetime: 12_800, returns_gain: 2_800,
    lines: [{ key: 'returns_gain', label: '', amount: 2_800 }], by_source: [],
    closing_error: 0, unexplained: 0, threshold: 5_000, within_threshold: true, ...over,
  });
  const open = async () => {
    render(<LifetimeBridge includeNonRebalanceable={false} />);
    const details = screen.getByTestId('lifetime-bridge') as HTMLDetailsElement;
    details.open = true;
    fireEvent(details, new Event('toggle'));
    await waitFor(() => expect(details.textContent).toMatch(/\d/));
    return details;
  };

  it('USD: every amount is a $ figure as served', async () => {
    apiMocks.getLifetimeBridge.mockResolvedValue(bridge('USD'));
    const details = await open();
    await waitFor(() => expect(details.textContent).toMatch(/\$12,800/));
    expect(details.textContent).toMatch(/\$5,000/);
    expect(details.textContent).not.toMatch(/¥/);
  });

  it('a missing overview figure is a dash, not 0', async () => {
    apiMocks.getLifetimeBridge.mockResolvedValue(bridge('CNY', { overview_lifetime: undefined, unexplained: undefined }));
    const details = await open();
    await waitFor(() => expect(details.textContent).toMatch(/—/));
    expect(details.textContent).not.toMatch(/¥0\b/);
  });
});
