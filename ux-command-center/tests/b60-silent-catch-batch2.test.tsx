/**
 * B60 batch 2: a failed request must not read as "none", "never" or "saved".
 * The first block works at the HTTP level: `fetch` resolves on 4xx/5xx, so a client function that does not
 * check the status hands the error body to the page as data and no `catch` runs.
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '../test-utils';
import * as advisor from '../src/services/api/ai-advisor';
import { AnalyticsAPI, BalanceSheetAPI, IncomeExpenseAPI } from '../src/services/api/financials';
import { SettingsAPI } from '../src/services/api/settings';
import { api } from '../src/services/api';
import { northStarApi } from '../src/services/api/north-star';
import { forecastApi } from '../src/services/api/forecast';
import { ActionCenter, Intelligence, RecentActivity } from '../pages/dashboard/DashboardCards';
import { AdvisorLessons } from '../pages/advisor/AdvisorLessons';
import { InsightManager } from '../components/ai-advisor/InsightManager';
import { AdvancedSimulation } from '../components/forecast/AdvancedSimulation';
import { ContributionsRSU } from '../components/forecast/ContributionsRSU';
import { WhereToFocus } from '../components/forecast/WhereToFocus';
import { CnLedgerCorrections } from '../components/settings/CnLedgerCorrections';
import { ReturnsInputs } from '../components/settings/ReturnsInputs';
import { AccountManager } from '../components/settings/AccountManager';
import { RuledReviewPanel } from '../components/value-trap/RuledReviewPanel';

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

/** Every request answers with `body`/`status`; `except` overrides by URL fragment. */
function serve(body: unknown, status = 200, except: Record<string, () => Response> = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const hit = Object.keys(except).find((k) => String(input).includes(k));
    return hit ? except[hit]() : json(body, status);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

beforeEach(() => { vi.spyOn(console, 'error').mockImplementation(() => {}); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('an HTTP error rejects, with the server reason', () => {
  const calls: Record<string, () => Promise<unknown>> = {
    getLatestBrief: () => advisor.getLatestBrief(),
    getBriefHistory: () => advisor.getBriefHistory(),
    getReviewHistory: () => advisor.getReviewHistory(),
    listInsights: () => advisor.listInsights(),
    promoteInsight: () => advisor.promoteInsight(1),
    addValidatedCase: () => advisor.addValidatedCase(1, 'x'),
    setRuleLayer: () => advisor.setRuleLayer(1, 'principle'),
    computeBehavioralMetrics: () => advisor.computeBehavioralMetrics(),
    balanceSheet: () => BalanceSheetAPI.getSummary(),
    incomeExpense: () => IncomeExpenseAPI.getSummary(),
    listGoals: () => AnalyticsAPI.listGoals(),
    createGoal: () => AnalyticsAPI.createGoal({} as never),
    updateGoal: () => AnalyticsAPI.updateGoal(1, {}),
    deleteGoal: () => AnalyticsAPI.deleteGoal(1),
    getProjection: () => AnalyticsAPI.getProjection(),
    getLLMSettings: () => SettingsAPI.getLLMSettings(),
    getAuditSummary: () => api.getAuditSummary(),
    getPerformanceHistory: () => api.getPerformanceHistory('all_time'),
    getAttribution: () => api.getAttribution('all_time'),
    getPerformanceRiskMetrics: () => api.getPerformanceRiskMetrics('all_time'),
  };
  it.each(Object.keys(calls))('%s', async (name) => {
    serve({ detail: 'database is locked' }, 500);
    await expect(calls[name]()).rejects.toThrow('database is locked');
  });

  it('reads the error envelope too, and still returns null for "no brief yet"', async () => {
    serve({ error: { code: 'X', message: 'goal currency missing' } }, 422);
    await expect(AnalyticsAPI.updateGoal(1, {})).rejects.toThrow('goal currency missing');
    serve(null);
    await expect(advisor.getLatestBrief()).resolves.toBeNull();
  });
});

describe('Dashboard cards', () => {
  it('a failed card does not say "none"; an empty one still does', () => {
    const { rerender } = render(<><ActionCenter alerts={[]} failed /><Intelligence intelligence={null} failed /><RecentActivity items={[]} failed /></>);
    expect(screen.getAllByRole('alert')).toHaveLength(3);
    rerender(<ActionCenter alerts={[]} />);
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('Lessons', () => {
  it('a library that failed to load is not shown as empty', async () => {
    serve({ detail: 'database is locked' }, 500);
    render(<AdvisorLessons />);
    expect((await screen.findByTestId('insights-load-error')).textContent).toContain('database is locked');
    expect(screen.getByTestId('behavior-metrics-load-error')).toBeTruthy();
    expect(screen.queryByText('Insight Library')).toBeNull();
  });

  it('a failed promotion is shown and does not refresh the list', async () => {
    serve({ detail: 'not eligible' }, 409);
    const onRefresh = vi.fn();
    const insight = {
      id: 7, title: 'Trim early', body: '', status: 'raw', category: null, recurrence_count: 1,
      validated_cases: 3, promote_eligible: true, merged_from: [], created_at: '2026-12-01T00:00:00',
    };
    render(<InsightManager insights={[insight as never]} onRefresh={onRefresh} />);
    fireEvent.click(screen.getByRole('button', { name: /arrow_upward|promote|recurring/i }));
    expect((await screen.findByTestId('insight-error')).textContent).toContain('not eligible');
    expect(onRefresh).not.toHaveBeenCalled();
  });
});

describe('Forecast', () => {
  it('Custom simulation: generic defaults are labelled, and a failed run is shown', async () => {
    serve({ detail: 'boom' }, 500);
    render(<AdvancedSimulation />);
    fireEvent.click(screen.getByText('Advanced: Custom Simulation'));
    expect(await screen.findByTestId('simulation-defaults-error')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }));
    expect(await screen.findByTestId('simulation-run-error')).toBeTruthy();
  });

  it('Contribution trend: a failure is not "no history"', async () => {
    vi.spyOn(northStarApi, 'getContributions').mockRejectedValue(new Error('boom'));
    render(<ContributionsRSU contributions12={null} runRateMonthly={null} />);
    expect(await screen.findByTestId('contributions-trend-error')).toBeTruthy();
  });

  it('Where To Focus: held figures are labelled as not matching the sliders', async () => {
    vi.spyOn(forecastApi, 'getLevers').mockRejectedValue(new Error('boom'));
    render(<WhereToFocus baseLevers={{ base: {}, levers: {} } as never} baseLoading={false} onNavigateToCashFlow={() => {}} />);
    expect(await screen.findByTestId('levers-stale')).toBeTruthy();
  });
});

describe('Settings and loss reviews', () => {
  it('CN ledger corrections: a failed check is shown; nothing to archive stays hidden', async () => {
    serve({ detail: 'boom' }, 500);
    const { unmount } = render(<CnLedgerCorrections />);
    expect(await screen.findByTestId('cn-ledger-error')).toBeTruthy();
    unmount();
    const fetchMock = serve({ items: [], count: 0 });
    render(<CnLedgerCorrections />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByTestId('cn-ledger-error')).toBeNull();
  });

  it('Month-end data: a failed load is shown and does not claim the workbook matches', async () => {
    serve({ error: { message: 'boom' } }, 500);
    render(<ReturnsInputs />);
    expect((await screen.findByTestId('month-end-error')).textContent).toContain('boom');
    expect(screen.queryByText(/nothing to approve/i)).toBeNull();
  });

  it('Profile: a form that did not load cannot be saved over the stored profile', async () => {
    serve({ detail: 'boom' }, 500);
    render(<AccountManager />);
    expect(await screen.findByTestId('profile-load-error')).toBeTruthy();
    expect((screen.getByRole('button', { name: /save profile/i }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('Ruled review: an unknown mistakes log does not offer to log it again', async () => {
    serve({ detail: 'boom' }, 500);
    render(<RuledReviewPanel review={{ id: 3, status: 'ruled', ruling: 'trim' } as never} reruling={false} onRerule={() => {}} />);
    expect(await screen.findByTestId('loss-review-mistake-error')).toBeTruthy();
    expect(screen.queryByTestId('loss-review-mistake-link')).toBeNull();
  });
});
