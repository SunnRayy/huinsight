/**
 * Dashboard in both currencies from served-currency tags (use-money.md U7, U8, U1.2, U5.4).
 * Bodies are synthetic; the tag is set the way the API functions set it (`withServed` on a response with headers).
 */
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '../test-utils';
import { Dashboard } from '../pages/Dashboard';
import { withServed, withUnknownPoints } from '../src/services/servedCurrency';

const apiMocks = vi.hoisted(() => ({
  getKPI: vi.fn(), getAuditSummary: vi.fn(), getPerformanceHistory: vi.fn(), getReturns: vi.fn(),
  getCompassAllocation: vi.fn(), getGainsAnalysis: vi.fn(), getDecisionsIntelligence: vi.fn(),
  getDecisionAlerts: vi.fn(), getDecisionsTimeline: vi.fn(), getValuationMacro: vi.fn(),
  getFxEffect: vi.fn(), getPerformanceRiskMetrics: vi.fn(), getMovers: vi.fn(),
  getRatioManagementStatus: vi.fn(),
}));
const sentimentApiMocks = vi.hoisted(() => ({ getCached: vi.fn() }));
const analyticsApiMocks = vi.hoisted(() => ({ getCashFlowTrends: vi.fn() }));

vi.mock('../src/services/api', () => ({
  api: apiMocks,
  SentimentAPI: sentimentApiMocks,
  FxRateAPI: { get: vi.fn().mockResolvedValue({ rate: null, as_of: null, reason: 'no_rate_stored', stale: true, changes: {} }) },
  AnalyticsAPI: analyticsApiMocks,
  ExportAPI: { downloadAiContext: vi.fn() },
  API_BASE: '/api',
}));
vi.mock('../src/context/usePortfolioFilter', () => ({
  usePortfolioFilter: () => ({ includeNonRebalanceable: false, setIncludeNonRebalanceable: vi.fn() }),
  PortfolioFilterProvider: ({ children }: { children: React.ReactNode }) => children,
}));

const resIn = (code: 'CNY' | 'USD', extra: Record<string, string> = {}) =>
  ({ headers: new Headers({ 'X-Reporting-Currency': code, ...extra }) }) as unknown as Response;
const served = <T,>(code: 'CNY' | 'USD', body: T, extra: Record<string, string> = {}): T => withServed(resIn(code, extra), body);

function seed(code: 'CNY' | 'USD', opts: { historyCode?: 'CNY' | 'USD'; avgExpense?: number | null; unknownMonths?: number } = {}) {
  const { historyCode = code, avgExpense = 10000, unknownMonths = 0 } = opts;
  apiMocks.getKPI.mockResolvedValue(served(code, { net_worth: 1_000_000, pnl_24h: null, market_pulse: null, market_pulse_sentiment: null, cash_available: 45000, snapshot_date: '2026-03-15' }));
  apiMocks.getAuditSummary.mockResolvedValue({ total_logs: 0, last_sync_timestamp: '2026-02-14T10:00:00Z', unresolved_conflicts: 0 });
  const history = served(historyCode, [{ name: '2026-02-15', value: 950000 }, { name: '2026-03-15', value: 1000000 }]);
  apiMocks.getPerformanceHistory.mockResolvedValue(unknownMonths ? withUnknownPoints(resIn(historyCode, { 'X-History-Points-Unknown': String(unknownMonths) }), history) : history);
  apiMocks.getReturns.mockResolvedValue({ twr_ytd: 12.3, mwr_xirr: 8.7 });
  apiMocks.getCompassAllocation.mockResolvedValue(served(code, { rows: [], meta: null }));
  apiMocks.getGainsAnalysis.mockResolvedValue(served(code, { assets: [] }));
  apiMocks.getDecisionsIntelligence.mockResolvedValue(null);
  apiMocks.getDecisionAlerts.mockResolvedValue({ alerts: [], counts: { high: 0, medium: 0, low: 0 } });
  apiMocks.getDecisionsTimeline.mockResolvedValue({ items: [], summary: { total: 0, adopted: 0, pending: 0 } });
  apiMocks.getFxEffect.mockRejectedValue(new Error('none'));
  apiMocks.getPerformanceRiskMetrics.mockResolvedValue({ volatility_annual: null });
  apiMocks.getMovers.mockResolvedValue(served(code, { window: '30d', window_start: '2026-02-15', level: 'asset', movers: [], excluded_unpriced_count: 0 }));
  apiMocks.getRatioManagementStatus.mockResolvedValue(served(code, { groups: [], overlap_warnings: [], denominator: { mode: 'unset', basis: 'gross_investable_ef_unset', emergency_fund_status: 'not_set', emergency_fund_amount: null } }));
  analyticsApiMocks.getCashFlowTrends.mockResolvedValue(served(code, { trends: { avg_income: 30000, avg_expense: avgExpense, avg_net: 20000 } }));
  sentimentApiMocks.getCached.mockResolvedValue({ indicators: [] });
}

beforeEach(() => vi.clearAllMocks());

describe('Dashboard money follows the served currency', () => {
  it('USD: headline, change and the amount chip are $ figures, no ¥ anywhere', async () => {
    seed('USD');
    render(<Dashboard />);
    await waitFor(() => expect(screen.getAllByText('+5.3%').length).toBeGreaterThan(0));
    const main = screen.getByTestId('dashboard-page');
    expect(within(main).getAllByText('$1.00M').length).toBeGreaterThan(0);
    expect(within(main).getAllByText('+$50.00K').length).toBeGreaterThan(0); // 1,000,000 - 950,000 as served, no division
    expect(main.textContent).not.toMatch(/¥/);
    expect(within(main).getByText(/Amounts in USD/)).toBeInTheDocument();
    expect(main.textContent).not.toMatch(/approx/i);
  });

  it('CNY: the same Dashboard shows ¥ and "Amounts in CNY"', async () => {
    seed('CNY');
    render(<Dashboard />);
    await waitFor(() => expect(screen.getAllByText('+5.3%').length).toBeGreaterThan(0));
    const main = screen.getByTestId('dashboard-page');
    expect(within(main).getAllByText('¥1.00M').length).toBeGreaterThan(0);
    expect(within(main).getAllByText('+¥50.00K').length).toBeGreaterThan(0);
    expect(within(main).getByText(/Amounts in CNY/)).toBeInTheDocument();
    expect(main.textContent).not.toMatch(/\$/);
  });

  it('an untagged response (no envelope) formats as CNY, as before', async () => {
    seed('CNY');
    apiMocks.getKPI.mockResolvedValue({ net_worth: 1_000_000, pnl_24h: null, market_pulse: null, market_pulse_sentiment: null, cash_available: 45000, snapshot_date: '2026-03-15' });
    render(<Dashboard />);
    await waitFor(() => expect(screen.getAllByText('¥1.00M').length).toBeGreaterThan(0));
  });
});

describe('unknown is never fabricated', () => {
  it('the 30-day change is unknown when the KPI and the history came back in different currencies', async () => {
    seed('USD', { historyCode: 'CNY' });
    render(<Dashboard />);
    const card = (await screen.findByText('VS Feb 2026')).parentElement as HTMLElement;
    await waitFor(() => expect(within(screen.getByTestId('dashboard-page')).getAllByText('$1.00M').length).toBeGreaterThan(0));
    expect(within(card).queryByText(/\+?\$?50/)).toBeNull();
    expect(card.textContent).not.toMatch(/\+5\.3%/);
    expect(card.querySelector('[title="Two figures came back in different currencies. Reload the page."]')).not.toBeNull();
  });

  it('months of cash is a dash, not 0, when avg_expense is missing', async () => {
    seed('CNY', { avgExpense: null });
    render(<Dashboard />);
    const card = (await screen.findByText('EMERGENCY FUND')).parentElement as HTMLElement;
    await waitFor(() => expect(within(card).getByText('—')).toBeInTheDocument());
    expect(card.textContent).not.toMatch(/\b0(\.0)?\b.*mo of spending/);
    expect(card.textContent).not.toMatch(/0% of a 6-month target/);
    expect(within(card).getByText('6-month target')).toBeInTheDocument();
  });

  it('months of cash is a dash when the two responses are in different currencies', async () => {
    seed('USD');
    analyticsApiMocks.getCashFlowTrends.mockResolvedValue(served('CNY', { trends: { avg_income: 1, avg_expense: 10000, avg_net: 1 } }));
    render(<Dashboard />);
    const card = (await screen.findByText('EMERGENCY FUND')).parentElement as HTMLElement;
    await waitFor(() => expect(card.querySelector('[title="Two figures came back in different currencies. Reload the page."]')).not.toBeNull());
  });
});

describe('Net Worth Trend', () => {
  it('notes the months left out because they have no figure in the served currency', async () => {
    seed('USD', { unknownMonths: 3 });
    render(<Dashboard />);
    expect((await screen.findByTestId('net-worth-unknown-months')).textContent).toBe('3 month(s) unknown in USD');
  });

  it('says nothing when no month is unknown', async () => {
    seed('USD');
    render(<Dashboard />);
    await screen.findAllByText('$1.00M');
    expect(screen.queryByTestId('net-worth-unknown-months')).toBeNull();
  });
});
