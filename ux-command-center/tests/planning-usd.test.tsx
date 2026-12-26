/**
 * Session 6-3: planning, flows and workbook pages in the served currency (use-money.md U1.2, U5.3, U6.4, U8).
 * Bodies are synthetic; tags are set the way the API functions set them (`withServed` on a response with headers).
 */
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '../test-utils';
import { Analytics } from '../pages/Analytics';
import { BalanceSheet } from '../pages/BalanceSheet';
import { IncomeExpense } from '../pages/IncomeExpense';
import { CashFlowClassification } from '../pages/CashFlowClassification';
import { FlowReviewCard } from '../components/performance/FlowReviewCard';
import { AdvancedSimulation } from '../components/forecast/AdvancedSimulation';
import { withServed } from '../src/services/servedCurrency';
import type { ForecastLevers } from '../src/services/api/types';

const apiMocks = vi.hoisted(() => ({
  getContributions: vi.fn(), getUnclassifiedFlows: vi.fn(), getClassifiedFlows: vi.fn(), getFlowReview: vi.fn(), saveFlowReview: vi.fn(),
}));
const analyticsApiMocks = vi.hoisted(() => ({
  getProjection: vi.fn(), getProjectionDefaults: vi.fn(), listGoals: vi.fn(), createGoal: vi.fn(),
  deleteGoal: vi.fn(), updateGoal: vi.fn(), getGoalProbability: vi.fn(),
}));
const bsMocks = vi.hoisted(() => ({ getSummary: vi.fn(), getHistory: vi.fn() }));
const ieMocks = vi.hoisted(() => ({ getSummary: vi.fn(), getHistory: vi.fn() }));
const forecastMocks = vi.hoisted(() => ({ getLevers: vi.fn() }));
const northStarMocks = vi.hoisted(() => ({ getContributions: vi.fn(), getNorthStarPanel: vi.fn() }));
const viewCurrency = vi.hoisted(() => ({ code: 'CNY' as 'CNY' | 'USD' }));

vi.mock('../src/services/api', () => ({
  api: apiMocks,
  AnalyticsAPI: analyticsApiMocks,
  BalanceSheetAPI: bsMocks,
  IncomeExpenseAPI: ieMocks,
  API_BASE: '/api',
}));
vi.mock('../src/services/api/forecast', () => ({ forecastApi: forecastMocks }));
vi.mock('../src/services/api/north-star', () => ({ northStarApi: northStarMocks }));
vi.mock('../src/context/useCurrency', () => ({
  CurrencyProvider: ({ children }: { children: React.ReactNode }) => children,
  useCurrency: () => ({ currency: viewCurrency.code, usdAvailable: true, switchEpoch: 0 }),
}));

const resIn = (code: 'CNY' | 'USD', extra: Record<string, string> = {}) =>
  ({ headers: new Headers({ 'X-Reporting-Currency': code, ...extra }) }) as unknown as Response;
const served = <T,>(code: 'CNY' | 'USD', body: T, extra: Record<string, string> = {}): T => withServed(resIn(code, extra), body);

beforeEach(() => {
  vi.clearAllMocks();
  viewCurrency.code = 'CNY';
  forecastMocks.getLevers.mockResolvedValue(null);
  northStarMocks.getContributions.mockResolvedValue(null);
  northStarMocks.getNorthStarPanel.mockResolvedValue({ time_in_market: null });
  analyticsApiMocks.getProjectionDefaults.mockResolvedValue({});
  apiMocks.getContributions.mockResolvedValue(null);
});

// ── Goals ────────────────────────────────────────────────────────────────────

const goal = (over: Record<string, unknown> = {}) => ({
  id: 1, name: 'Retirement Fund', target_amount: 100_000, target_date: '2046-01-01', current_amount: 0,
  monthly_contribution: 0, goal_type: 'retirement', status: 'active', notes: null, created_at: null, months_remaining: 240,
  live: { current_amount: 650_000, monthly_contribution: 12_500, run_rate_status: 'ok' },
  target_currency: 'USD', target_in_view: 700_000, progress_pct: 92.86, ...over,
});

async function openGoals() {
  render(<Analytics />);
  fireEvent.click(screen.getByRole('button', { name: 'Goals' }));
  await screen.findByText('Retirement Fund');
}

describe('Goals tab', () => {
  it('a USD goal in the CNY view: its target as typed, the in-view amount with the today-rate label, the served progress', async () => {
    analyticsApiMocks.listGoals.mockResolvedValue(served('CNY', [goal()], { 'X-FX-Rate': '7', 'X-FX-As-Of': '2026-11-20' }));
    analyticsApiMocks.getGoalProbability.mockResolvedValue({ goal_id: 1, probability: 0.5 });
    await openGoals();
    expect(screen.getByText('$100,000')).toBeInTheDocument();
    const inView = screen.getByTestId('goal-target-in-view');
    expect(inView.textContent).toContain('¥700,000');
    expect(inView.textContent).toContain("Shown in CNY at today's rate (7.00, 2026-11-20)");
    // 650,000 / 100,000 would be 650%: the bar and the percentage are the backend's progress_pct, clamped for the bar only.
    expect(screen.getByText('92.9%')).toBeInTheDocument();
  });

  it('a CNY goal in the USD view: target_in_view in $, current in $, no ¥', async () => {
    analyticsApiMocks.listGoals.mockResolvedValue(served('USD', [goal({
      target_currency: 'CNY', target_amount: 1_000_000, target_in_view: 142_857.14, progress_pct: 65,
      live: { current_amount: 92_857.14, monthly_contribution: 1_500, run_rate_status: 'ok' },
    })], { 'X-FX-Rate': '7', 'X-FX-As-Of': '2026-11-20' }));
    analyticsApiMocks.getGoalProbability.mockResolvedValue({ goal_id: 1, probability: 0.5 });
    await openGoals();
    expect(screen.getByText('¥1,000,000')).toBeInTheDocument(); // the goal as typed, in its own currency
    const inView = screen.getByTestId('goal-target-in-view');
    expect(inView.textContent).toContain('$142,857');
    expect(screen.getByText('$92,857')).toBeInTheDocument();
    expect(screen.getByText('65.0%')).toBeInTheDocument();
  });

  it('unknown progress and unknown target_in_view are "—", never 0%', async () => {
    analyticsApiMocks.listGoals.mockResolvedValue(served('USD', [goal({
      target_currency: 'CNY', target_in_view: null, target_in_view_reason: 'missing_rate', progress_pct: null, progress_reason: 'missing_rate',
    })]));
    analyticsApiMocks.getGoalProbability.mockResolvedValue({ goal_id: 1, probability: null });
    await openGoals();
    expect(screen.queryByText('0.0%')).not.toBeInTheDocument();
    expect(within(screen.getByTestId('goal-target-in-view')).getByText('—')).toBeInTheDocument();
    expect(screen.getByTitle('missing_rate').textContent).toBe('—');
  });

  it('the new-goal form defaults its currency to the view currency and sends target_currency', async () => {
    viewCurrency.code = 'USD';
    analyticsApiMocks.listGoals.mockResolvedValue(served('USD', [goal()]));
    analyticsApiMocks.getGoalProbability.mockResolvedValue({ goal_id: 1, probability: 0.5 });
    analyticsApiMocks.createGoal.mockResolvedValue({});
    await openGoals();
    fireEvent.click(screen.getByRole('button', { name: /New Goal/ }));
    const select = screen.getByLabelText('Goal currency') as HTMLSelectElement;
    expect(select.value).toBe('USD');
    expect(screen.getByText('Target ($)')).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText(/Dream House/), { target: { value: 'Trip' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save Goal' }));
    await waitFor(() => expect(analyticsApiMocks.createGoal).toHaveBeenCalled());
    expect(analyticsApiMocks.createGoal.mock.calls[0][0]).toMatchObject({ name: 'Trip', target_currency: 'USD' });
  });

  it('changing a goal currency in the edit form needs the amount typed again', async () => {
    analyticsApiMocks.listGoals.mockResolvedValue(served('CNY', [goal({ target_currency: 'CNY', target_amount: 500_000 })]));
    analyticsApiMocks.getGoalProbability.mockResolvedValue({ goal_id: 1, probability: 0.5 });
    analyticsApiMocks.updateGoal.mockResolvedValue({});
    await openGoals();
    fireEvent.click(screen.getByTitle('Edit Goal'));
    const save = screen.getByRole('button', { name: 'Save Changes' });
    expect(save).not.toBeDisabled();
    fireEvent.change(screen.getByLabelText('Goal currency'), { target: { value: 'USD' } });
    expect(screen.getByTestId('goal-currency-change-hint')).toBeInTheDocument();
    expect(save).toBeDisabled();
    const amount = screen.getAllByDisplayValue('').find(el => el.tagName === 'INPUT') as HTMLInputElement;
    fireEvent.change(amount, { target: { value: '90000' } });
    expect(save).not.toBeDisabled();
    fireEvent.click(save);
    await waitFor(() => expect(analyticsApiMocks.updateGoal).toHaveBeenCalled());
    expect(analyticsApiMocks.updateGoal.mock.calls[0][1]).toMatchObject({ target_amount: 90000, target_currency: 'USD' });
  });

  it('an unchanged currency is not sent on edit (CNY requests stay as they were)', async () => {
    analyticsApiMocks.listGoals.mockResolvedValue(served('CNY', [goal({ target_currency: 'CNY' })]));
    analyticsApiMocks.getGoalProbability.mockResolvedValue({ goal_id: 1, probability: 0.5 });
    analyticsApiMocks.updateGoal.mockResolvedValue({});
    await openGoals();
    fireEvent.click(screen.getByTitle('Edit Goal'));
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
    await waitFor(() => expect(analyticsApiMocks.updateGoal).toHaveBeenCalled());
    expect(analyticsApiMocks.updateGoal.mock.calls[0][1]).not.toHaveProperty('target_currency');
  });
});

// ── Your Path ────────────────────────────────────────────────────────────────

const LEVERS = (over: Record<string, unknown> = {}): ForecastLevers => ({
  base: {
    current_nw: 92_857, expected_return: 0.09, volatility: 0.15, median_return: 0.078, monthly_contribution: 1_500,
    target: 142_857, years_to_target: 10, crossing_years: { p25: 8, p50: 10, p75: 12 },
    target_currency: 'CNY', evaluation_currency: 'CNY', return_currency: 'CNY', amounts_rate_basis: 'today', ...over,
  },
  levers: { savings: [], return: [], volatility: [] },
  combined: { label: 'combined', years_to_target: null, delta_years: null },
  goal: { target_amount: 142_857, source: 'goals', goal_id: 1, name: 'FIRE', target_date: null, fallback_reason: null },
} as unknown as ForecastLevers);

describe('Your Path', () => {
  it('USD view: chips in $, "Evaluated in CNY" with the today-rate line, the return labelled in CNY terms', async () => {
    viewCurrency.code = 'USD';
    forecastMocks.getLevers.mockResolvedValue(served('USD', LEVERS(), { 'X-FX-Rate': '7', 'X-FX-As-Of': '2026-11-20' }));
    analyticsApiMocks.getProjection.mockResolvedValue(null);
    render(<Analytics />);
    await screen.findByText('$142,857');
    expect(screen.getByText('$92,857')).toBeInTheDocument();
    expect(screen.getByTestId('evaluated-in').textContent).toContain('Evaluated in CNY');
    expect(screen.getByTestId('evaluated-in').textContent).toContain("Shown in USD at today's rate (7.00, 2026-11-20)");
    expect(screen.getAllByText('in CNY terms').length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/¥/);
  });

  it('CNY view with a CNY goal: no evaluated-in line, no terms label (the home view is unlabelled)', async () => {
    forecastMocks.getLevers.mockResolvedValue(served('CNY', LEVERS()));
    analyticsApiMocks.getProjection.mockResolvedValue(null);
    render(<Analytics />);
    await screen.findByText('¥142,857');
    expect(screen.queryByTestId('evaluated-in')).not.toBeInTheDocument();
    expect(screen.queryByText(/terms/)).not.toBeInTheDocument();
  });

  it('a USD-terms return is labelled in the CNY view too', async () => {
    forecastMocks.getLevers.mockResolvedValue(served('CNY', LEVERS({ evaluation_currency: 'USD', return_currency: 'USD', target_currency: 'USD' })));
    analyticsApiMocks.getProjection.mockResolvedValue(null);
    render(<Analytics />);
    await screen.findByText('¥142,857');
    expect(screen.getAllByText('in USD terms').length).toBeGreaterThan(0);
    expect(screen.getByTestId('evaluated-in').textContent).toContain('Evaluated in USD');
  });

  it('contributions: USD figures in $; an unknown TTM is "—" with its reason, an unknown month is a gap', async () => {
    viewCurrency.code = 'USD';
    forecastMocks.getLevers.mockResolvedValue(served('USD', LEVERS({ target_currency: 'USD', evaluation_currency: 'USD', return_currency: 'USD' })));
    analyticsApiMocks.getProjection.mockResolvedValue(null);
    const inv = {
      series: [
        { month: '2026-07', by_destination: { cn_fund: 800, gold: 0 }, gross_invested: 800 },
        { month: '2026-08', by_destination: { cn_fund: null, gold: null }, gross_invested: null, unavailable_reason: 'missing_native' },
      ],
      net_external_ttm: null, unavailable_reason: 'missing_native', investment_rate_ttm: null,
    };
    northStarMocks.getContributions.mockResolvedValue(served('USD', { investment: inv, rsu: { vest_gross_ttm: 53_363, retained_ttm: 6_347 } }));
    render(<Analytics />);
    await screen.findByText('$53,363');
    expect(screen.getByText('$6,347')).toBeInTheDocument();
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
    await waitFor(() => expect(screen.getByTestId('contributions-unknown-note').textContent).toContain('own currency'));
  });
});

// ── Balance sheet ────────────────────────────────────────────────────────────

const bsRow = (over: Record<string, unknown> = {}) => ({
  record_key: 'BS_20261001', snapshot_date: '2026-10-01',
  'RMB存款_中行': 100_000, 'HKD存款_HSBC': 7_000, 'HKD存款_HSBC_HKD': 8_000, '美元存款_Chase': 14_000, '美元存款_Chase_USD': 2_000,
  '长期负债_房贷': 40_000, '合计总资产': null, ...over,
});

describe('Balance sheet', () => {
  it('USD: totals sum the served leaves in $, the HKD deposit counts once (not its native _HKD twin), a non-converted column is "—"', async () => {
    viewCurrency.code = 'USD';
    bsMocks.getSummary.mockResolvedValue(served('USD', {
      latest_snapshot: '2026-10-01', snapshot_count: 1, total_rows: 1, currency_reason: null,
      columns_not_converted: ['投资资产_另类投资_公司股份投资'],
      rows: [bsRow({ '投资资产_另类投资_公司股份投资': null })],
    }));
    bsMocks.getHistory.mockResolvedValue(served('USD', { snapshots: [] }));
    render(<BalanceSheet />);
    // 100,000 + 7,000 + 14,000 = 121,000 (HKD included once); liabilities 40,000
    expect(await screen.findAllByText('$121,000')).toHaveLength(1);
    expect(screen.getAllByText('$40,000').length).toBeGreaterThan(0);
    expect(screen.getAllByText('$81,000').length).toBeGreaterThan(0);
    expect(screen.getByText('HKD存款_HSBC')).toBeInTheDocument();
    expect(screen.queryByText('HKD存款_HSBC_HKD')).not.toBeInTheDocument();
    const notConverted = screen.getByText('投资资产_另类投资_公司股份投资').parentElement as HTMLElement;
    expect(within(notConverted).getByText('—')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/¥/);
  });

  it('a snapshot with currency_reason has "—" totals with the reason, not 0', async () => {
    viewCurrency.code = 'USD';
    bsMocks.getSummary.mockResolvedValue(served('USD', {
      latest_snapshot: '2026-10-01', snapshot_count: 1, total_rows: 1, currency_reason: 'no_snapshot_date', columns_not_converted: [],
      rows: [bsRow({ 'RMB存款_中行': null })],
    }));
    bsMocks.getHistory.mockResolvedValue(served('USD', { snapshots: [] }));
    render(<BalanceSheet />);
    await waitFor(() => expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(3));
    expect(screen.queryByText('$0')).not.toBeInTheDocument();
  });

  it('CNY: the page is unchanged (¥ totals)', async () => {
    bsMocks.getSummary.mockResolvedValue(served('CNY', {
      latest_snapshot: '2026-10-01', snapshot_count: 1, total_rows: 1, currency_reason: null, columns_not_converted: [], rows: [bsRow()],
    }));
    bsMocks.getHistory.mockResolvedValue(served('CNY', { snapshots: [] }));
    render(<BalanceSheet />);
    expect(await screen.findAllByText('¥121,000')).toHaveLength(1);
  });
});

// ── Income and expense ───────────────────────────────────────────────────────

const ieMonth = (month: string, income: number, expense: number, reason: string | null = null) => ({
  month, currency_reason: reason,
  items: [reason ? { record_key: `IE_${month}` } : { record_key: `IE_${month}`, '收入_主动收入_工资': income, '必要开支_房租': expense }],
});

describe('Income and expense', () => {
  const summaryIn = (code: 'CNY' | 'USD', reason: string | null = null) => served(code, {
    latest_month: '2026-10-01', month_count: 3, total_rows: 3, currency_reason: reason,
    rows: [{ record_key: 'IE_20261001', '收入_主动收入_工资': 30_000, '必要开支_房租': 10_000 }],
  });

  it('USD: KPI and averages in $, no ¥', async () => {
    viewCurrency.code = 'USD';
    ieMocks.getSummary.mockResolvedValue(summaryIn('USD'));
    ieMocks.getHistory.mockResolvedValue(served('USD', { months: [ieMonth('2026-10-01', 30_000, 10_000), ieMonth('2026-09-01', 20_000, 10_000)] }));
    render(<IncomeExpense />);
    await waitFor(() => expect(screen.getAllByText('$30,000').length).toBeGreaterThan(0));
    expect(screen.getAllByText('$25,000').length).toBeGreaterThan(0); // average income
    expect(document.body.textContent).not.toMatch(/¥/);
  });

  it('O4: one unknown month in the window makes all four averages "—" with the month\'s reason', async () => {
    viewCurrency.code = 'USD';
    ieMocks.getSummary.mockResolvedValue(summaryIn('USD'));
    ieMocks.getHistory.mockResolvedValue(served('USD', {
      months: [ieMonth('2026-10-01', 30_000, 10_000), ieMonth('2026-08-01', 0, 0, 'missing_native'), ieMonth('2026-07-01', 20_000, 10_000)],
    }));
    render(<IncomeExpense />);
    const panel = (await screen.findByText('Averages')).closest('div') as HTMLElement;
    await waitFor(() => expect(within(panel).getAllByText('—')).toHaveLength(4));
    expect(within(panel).queryByText('$0')).not.toBeInTheDocument();
    expect(panel.querySelectorAll('[data-reason="missing_native"]')).toHaveLength(4);
  });

  it('a summary month with currency_reason shows "—" KPIs', async () => {
    viewCurrency.code = 'USD';
    ieMocks.getSummary.mockResolvedValue(served('USD', { latest_month: '2026-08-01', month_count: 1, total_rows: 1, currency_reason: 'missing_native', rows: [{ record_key: 'IE_20260801' }] }));
    ieMocks.getHistory.mockResolvedValue(served('USD', { months: [ieMonth('2026-08-01', 0, 0, 'missing_native')] }));
    render(<IncomeExpense />);
    await waitFor(() => expect(document.querySelectorAll('[data-reason="missing_native"]').length).toBeGreaterThanOrEqual(4));
    expect(screen.queryByText('$0')).not.toBeInTheDocument();
  });

  it('CNY: ¥ figures, unchanged', async () => {
    ieMocks.getSummary.mockResolvedValue(summaryIn('CNY'));
    ieMocks.getHistory.mockResolvedValue(served('CNY', { months: [ieMonth('2026-10-01', 30_000, 10_000)] }));
    render(<IncomeExpense />);
    await waitFor(() => expect(screen.getAllByText('¥30,000').length).toBeGreaterThan(0));
  });
});

// ── Cash-flow classification ─────────────────────────────────────────────────

describe('Cash-flow classification', () => {
  const flow = (amount: number | null) => ({
    source_table: 'transactions', source_row_key: 'k1', flow_date: '2026-10-02', transaction_type: 'Deposit', asset_id: 'A', amount,
  });

  it('USD: amounts are $ as served (nothing divided), the header names USD', async () => {
    apiMocks.getUnclassifiedFlows.mockResolvedValue(served('USD', [flow(1_234)]));
    apiMocks.getClassifiedFlows.mockResolvedValue(served('USD', []));
    render(<CashFlowClassification />);
    expect(await screen.findByText('$1,234')).toBeInTheDocument();
    expect(screen.getByText('Amount (USD)')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/¥/);
  });

  it('CNY: ¥ amounts and "Amount (CNY)", unchanged', async () => {
    apiMocks.getUnclassifiedFlows.mockResolvedValue(served('CNY', [flow(-1_234)]));
    apiMocks.getClassifiedFlows.mockResolvedValue(served('CNY', []));
    render(<CashFlowClassification />);
    expect(await screen.findByText('−¥1,234')).toBeInTheDocument();
    expect(screen.getByText('Amount (CNY)')).toBeInTheDocument();
  });

  it('P10 A1: the intro names Monthly Attribution, not the run-rate; the cash-account legend sits by the table', async () => {
    apiMocks.getUnclassifiedFlows.mockResolvedValue(served('CNY', [{ ...flow(500), source_table: 'fs_cash_delta' }]));
    apiMocks.getClassifiedFlows.mockResolvedValue(served('CNY', []));
    render(<CashFlowClassification />);
    const legend = await screen.findByTestId('fs-cash-delta-legend');
    expect(legend.textContent).toContain('Internal transfer');
    expect(legend.textContent).not.toMatch(/spending\)|, spending,/i);
    const intro = screen.getByText(/Monthly Attribution uses the tags/);
    expect(intro.textContent).toContain('Returns and the North Star do not use these tags');
    expect(document.body.textContent).not.toMatch(/run-rate/i);
    expect(screen.getByText(/not tagged yet · Monthly Attribution leaves it unexplained/)).toBeInTheDocument();
  });

  it('a classified list served in another currency never prints under the unclassified one', async () => {
    apiMocks.getUnclassifiedFlows.mockResolvedValue(served('USD', []));
    apiMocks.getClassifiedFlows.mockResolvedValue(served('CNY', [{
      ...flow(9_999), classification: 'external_contribution', tagged_by: 'manual', rule_id: null, note: null, orphaned: false,
    }]));
    render(<CashFlowClassification />);
    fireEvent.click(await screen.findByRole('button', { name: /Classified/ }));
    await waitFor(() => expect(screen.getAllByText('Deposit').length).toBeGreaterThan(0));
    expect(document.body.textContent).not.toMatch(/9,999/);
  });
});

// ── Stored CNY records and the simulation ────────────────────────────────────

describe('Stored CNY records stay CNY in the USD view', () => {
  const fsZero = { event_key: 'k', event_date: '2026-09-30', source: 'Financial Summary', reason: 'fs_zero_with_position', column: 'x', estimate_cny: 12_345 };

  it('the flow-review estimate prints ¥ (no division) with one "stored in CNY" note in the USD view', async () => {
    viewCurrency.code = 'USD';
    apiMocks.getFlowReview.mockResolvedValue({ items: [fsZero] });
    render(<FlowReviewCard />);
    await waitFor(() => expect(document.body.textContent).toContain('¥12,345'));
    expect(screen.getByTestId('flow-review-stored-note').textContent).toBe('Stored at sync, in CNY');
  });

  it('CNY view: the same card, no note', async () => {
    apiMocks.getFlowReview.mockResolvedValue({ items: [fsZero] });
    render(<FlowReviewCard />);
    await waitFor(() => expect(document.body.textContent).toContain('¥12,345'));
    expect(screen.queryByTestId('flow-review-stored-note')).not.toBeInTheDocument();
  });
});

describe('Advanced simulation', () => {
  it('USD: the hint and the result cards are $ as served, the label carries the $ symbol, the return is labelled', async () => {
    viewCurrency.code = 'USD';
    analyticsApiMocks.getProjectionDefaults.mockResolvedValue(served('USD', {
      suggested_return: 0.07, suggested_volatility: 0.15, suggested_contribution_run_rate: 1_500, return_currency: 'USD',
    }));
    analyticsApiMocks.getProjection.mockResolvedValue(served('USD', {
      years: [0, 1], percentiles: { p10: [], p25: [], p50: [], p75: [], p90: [] },
      final_value_stats: { mean: 120_000, median: 110_000, std: 1, min: 90_000, max: 200_000 }, return_currency: 'USD',
    }));
    render(<AdvancedSimulation />);
    fireEvent.click(screen.getByText('Advanced: Custom Simulation'));
    await screen.findByText(/\$1,500/);
    expect(screen.getByText('Monthly Contribution $')).toBeInTheDocument();
    expect(screen.getByTestId('return-terms').textContent).toBe('in USD terms');
    fireEvent.click(screen.getByRole('button', { name: /Run/ }));
    expect(await screen.findByText('$120,000')).toBeInTheDocument();
    expect(screen.getByText('$200,000')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/¥/);
  });
});
