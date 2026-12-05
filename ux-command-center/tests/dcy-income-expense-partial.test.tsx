/**
 * F4 (third ultrareview): in a USD view a group with an unconverted (null, listed) column is unknown, not a
 * partial sum. Its KPI and average are "—" (column_not_converted); other groups stay known; CNY is unchanged.
 * Synthetic numbers only.
 */
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '../test-utils';
import { IncomeExpense } from '../pages/IncomeExpense';
import { withServed } from '../src/services/servedCurrency';

const ie = vi.hoisted(() => ({ getSummary: vi.fn(), getHistory: vi.fn(), getDates: vi.fn() }));
const apiMocks = vi.hoisted(() => ({ getContributions: vi.fn() }));
vi.mock('../src/services/api', () => ({ IncomeExpenseAPI: ie, api: apiMocks }));
vi.mock('../src/context/usePortfolioFilter', () => ({
  usePortfolioFilter: () => ({ includeNonRebalanceable: false, setIncludeNonRebalanceable: vi.fn() }),
  PortfolioFilterProvider: ({ children }: { children: React.ReactNode }) => children,
}));
class RO { observe() {} unobserve() {} disconnect() {} }
window.ResizeObserver = RO as never;

const resIn = (code: 'CNY' | 'USD') => ({ headers: new Headers({ 'X-Reporting-Currency': code }) }) as unknown as Response;

function seed(code: 'CNY' | 'USD', unconverted: string[]) {
  const bonus = unconverted.length ? null : 1000;
  ie.getSummary.mockResolvedValue(withServed(resIn(code), {
    latest_month: '2026-01', month_count: 2, total_rows: 1,
    rows: [{ record_key: 'IE_1', '收入_薪水': 5000, '收入_奖金': bonus, '必要开支_房租': 2000 }],
    columns_not_converted: unconverted,
  }));
  ie.getHistory.mockResolvedValue(withServed(resIn(code), {
    months: [
      { month: '2026-01-01', items: [{ record_key: 'IE_1', '收入_薪水': 5000, '收入_奖金': bonus, '必要开支_房租': 2000 }] },
      { month: '2025-12-01', items: [{ record_key: 'IE_0', '收入_薪水': 5000, '收入_奖金': bonus, '必要开支_房租': 2000 }] },
    ],
    columns_not_converted: unconverted,
  }));
  apiMocks.getContributions.mockResolvedValue({ investment: { series: [], savings_rate_ttm: null, investment_rate_ttm: null } });
}

beforeEach(() => vi.clearAllMocks());

describe('Income/Expense group totals with unconverted columns', () => {
  it('USD: the income group is unknown, the expense group stays known', async () => {
    seed('USD', ['收入_奖金']);
    render(<IncomeExpense />);
    const page = await screen.findByTestId('income-expense-page');
    await waitFor(() => expect(page.textContent).toContain('$2,000'));
    const unknown = page.querySelectorAll('[data-reason="column_not_converted"]');
    // KPI income + KPI net + average income + average net
    expect(unknown.length).toBe(4);
    expect(page.textContent).not.toContain('$3,000');   // never the partial net (5,000 - 2,000)
  });

  it('CNY: nothing is unknown and the totals are summed as before', async () => {
    seed('CNY', []);
    render(<IncomeExpense />);
    const page = await screen.findByTestId('income-expense-page');
    await waitFor(() => expect(page.textContent).toContain('¥6,000'));
    expect(page.querySelector('[data-reason]')).toBeNull();
  });
});
