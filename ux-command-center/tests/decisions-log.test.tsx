import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useLocation } from 'react-router-dom';
import userEvent from '@testing-library/user-event';
import { cleanup, render, screen, waitFor, within } from '../test-utils';
import { DecisionsLog, PAGE_SIZE } from '../components/advisor/DecisionsLog';
import type { Decision, DecisionsResponse, DecisionSummary } from '../src/services/api/advisor';
import i18n from '../src/i18n';

// Program RVW WS-3 — the Decisions page's Log tab (spec docs/api-specs/advisor-decisions-reviews.md,
// Section C item 9 plus the states). The client function is mocked; i18n is the real EN catalog.

const apiMocks = vi.hoisted(() => ({
  getAdvisorDecisions: vi.fn(),
  getMatchCandidates: vi.fn(),
  matchTrade: vi.fn(),
  updateTradeCurrency: vi.fn(),
}));

vi.mock('../src/services/api', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('../src/services/api');
  return {
    ...actual,
    getAdvisorDecisions: apiMocks.getAdvisorDecisions,
    aiAdvisorVerify: {
      ...(actual.aiAdvisorVerify as Record<string, unknown>),
      getMatchCandidates: apiMocks.getMatchCandidates,
      matchTrade: apiMocks.matchTrade,
      updateTradeCurrency: apiMocks.updateTradeCurrency,
    },
  };
});

// The providers in the test wrapper fetch on mount; answer every call with a 404.
vi.mock('../src/services/authFetch', () => ({
  authFetch: vi.fn(async () => ({ ok: false, status: 404, json: async () => null })),
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

const SUMMARY: DecisionSummary = {
  decision_count: 3,
  awaiting_verdict: 2,
  due_for_verdict: 1,
  hit_rate: { rate: 50, good_calls: 1, decisive: 2, neutral: 1 },
};

function decision(overrides: Partial<Decision> & { id: number }): Decision {
  return {
    date: '2026-10-01',
    asset_id: 'TEST_ASSET_A',
    asset_name: 'Test Asset A',
    action: 'Buy',
    amount: 1000,
    currency: 'CNY',
    why: { reason: 'Reason A', memo: null, source: 'manual' },
    verdict: { label: null, by: null, narrative: null, outcome_pct: null, verified_on: null, status: 'awaiting' },
    links: { verify: true, transaction_id: null, review_ids: [] },
    ...overrides,
  };
}

const JUDGED = decision({
  id: 1,
  date: '2026-09-01',
  asset_id: 'TEST_ASSET_J',
  asset_name: 'Judged Asset',
  why: { reason: 'Bought on the memo plan', memo: { id: 7, title: 'Test memo', date: '2026-08-30' }, source: 'memo' },
  verdict: {
    label: 'good_call', by: 'owner', narrative: 'It worked as planned', outcome_pct: 12.5,
    verified_on: '2026-10-05', status: 'judged',
  },
  links: { verify: false, transaction_id: 11, review_ids: [42] },
});
const DUE = decision({
  id: 2,
  asset_name: 'Due Asset',
  verdict: { label: null, by: null, narrative: null, outcome_pct: -3.2, verified_on: null, status: 'due' },
});

function response(rows: Decision[], overrides: Partial<DecisionsResponse> = {}): DecisionsResponse {
  return { summary: SUMMARY, total: rows.length, decisions: rows, ...overrides };
}

function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="location">{loc.pathname + loc.search}</div>;
}

function renderLog(url = '/advisor/decisions') {
  return render(
    <>
      <DecisionsLog />
      <LocationProbe />
    </>,
    { initialEntries: [url] },
  );
}

beforeEach(() => {
  apiMocks.getAdvisorDecisions.mockReset();
  apiMocks.getMatchCandidates.mockReset();
  apiMocks.matchTrade.mockReset();
  apiMocks.updateTradeCurrency.mockReset();
});

afterEach(() => cleanup());

describe('Decisions log', () => {
  it('renders the summary line, one row per decision, and the memo, verify and review links', async () => {
    apiMocks.getAdvisorDecisions.mockResolvedValue(response([JUDGED, DUE]));
    renderLog();

    const summary = await screen.findByTestId('decisions-summary');
    expect(summary).toHaveTextContent('3 decisions');
    expect(summary).toHaveTextContent('50.0%');
    expect(summary).toHaveTextContent('1 good of 2 decisive');
    expect(summary).toHaveTextContent('1 neutral, not counted');
    expect(summary).toHaveTextContent('2 awaiting a verdict');
    expect(within(summary).getByRole('link', { name: 'of which 1 is ready to judge' }))
      .toHaveAttribute('href', '/advisor/decisions?tab=awaiting-verdict');

    expect(screen.getByRole('link', { name: 'Judged Asset' }))
      .toHaveAttribute('href', '/asset-case-file?asset_id=TEST_ASSET_J');
    expect(screen.getByRole('link', { name: 'Memo: Test memo' })).toHaveAttribute('href', '/advisor/strategy');
    expect(screen.getByText('Good Call')).toBeInTheDocument();
    expect(screen.getByText('you')).toBeInTheDocument();
    expect(screen.getByText('+12.5% since the trade')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Review' })).toHaveAttribute('href', '/advisor/reviews?report_id=42');

    // The due row: no label yet, so "Ready to judge" and a link to the verify form.
    expect(screen.getByText('Ready to judge')).toBeInTheDocument();
    const verify = screen.getAllByRole('link', { name: 'Give verdict' });
    expect(verify).toHaveLength(1);
    expect(verify[0]).toHaveAttribute('href', '/advisor/decisions?tab=awaiting-verdict&trade_id=2');

    expect(screen.getByText('2 of 2')).toBeInTheDocument();
    expect(apiMocks.getAdvisorDecisions).toHaveBeenCalledWith({ status: 'all', memo_id: null, limit: PAGE_SIZE, offset: 0 });
  });

  it('shows the action in the page language: Buy in English, 买入 in Chinese (B28)', async () => {
    apiMocks.getAdvisorDecisions.mockResolvedValue(response([JUDGED]));
    renderLog();
    expect(await screen.findByText('Buy')).toBeInTheDocument();
    cleanup();
    await i18n.changeLanguage('zh-CN');
    try {
      renderLog();
      expect(await screen.findByText('买入')).toBeInTheDocument();
      expect(screen.queryByText('Buy')).toBeNull();
    } finally {
      await i18n.changeLanguage('en');
    }
  });

  it('offers both "Give verdict" and "Match trade" on an unmatched due decision, and opens the match modal', async () => {
    const user = userEvent.setup();
    const unmatched = decision({
      id: 3,
      asset_name: 'Unmatched Asset',
      verification_status: 'unmatched',
      verdict: { label: null, by: null, narrative: null, outcome_pct: null, verified_on: null, status: 'due' },
      links: { verify: true, can_match: true, transaction_id: null, review_ids: [] },
    });
    apiMocks.getAdvisorDecisions.mockResolvedValue(response([unmatched]));
    apiMocks.getMatchCandidates.mockResolvedValue({
      trade_id: 3, asset_id: 'TEST_ASSET_A', asset_name: 'Unmatched Asset',
      log_date: '2026-10-01', action: 'Buy', amount: 1000, currency: 'CNY',
      window_days: 30, candidates: [],
    });
    renderLog();

    expect(await screen.findByText('Unmatched')).toBeInTheDocument();
    const giveVerdict = screen.getByRole('link', { name: 'Give verdict' });
    expect(giveVerdict).toHaveAttribute('href', '/advisor/decisions?tab=awaiting-verdict&trade_id=3');

    const matchBtn = screen.getByRole('button', { name: 'Match trade' });
    await user.click(matchBtn);
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(apiMocks.getMatchCandidates).toHaveBeenCalledWith(3, 30);
  });

  it('shows "Blocked" without "Give verdict" on a verification_blocked trade', async () => {
    const blocked = decision({
      id: 4,
      asset_name: 'Blocked Asset',
      verification_status: 'verification_blocked',
      verdict: { label: null, by: null, narrative: null, outcome_pct: null, verified_on: null, status: 'due' },
      links: { verify: false, can_match: false, transaction_id: null, review_ids: [] },
    });
    apiMocks.getAdvisorDecisions.mockResolvedValue(response([blocked]));
    renderLog();

    expect(await screen.findByText('Blocked')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Give verdict' })).toBeNull();
  });

  it('shows resolved currency and inline "Set currency" picker for null-currency rows', async () => {
    const user = userEvent.setup();
    const usdRow = decision({ id: 10, asset_name: 'USD Asset', amount: 500, currency: 'USD' });
    const nullRow = decision({ id: 11, asset_name: 'Unknown Cur Asset', amount: 250, currency: null });
    apiMocks.getAdvisorDecisions.mockResolvedValueOnce(response([usdRow, nullRow]));
    apiMocks.updateTradeCurrency.mockResolvedValueOnce({ id: 11, currency: 'USD', updated_at: '2026-10-02T00:00:00' });
    apiMocks.getAdvisorDecisions.mockResolvedValueOnce(
      response([usdRow, { ...nullRow, currency: 'USD' }]),
    );
    renderLog();

    expect(await screen.findByText('$500')).toBeInTheDocument();
    const setBtn = screen.getByRole('button', { name: 'Set currency' });
    await user.click(setBtn);

    // Dismissing via Cancel closes the picker without calling the API
    await user.click(screen.getByRole('button', { name: 'Cancel currency edit' }));
    expect(apiMocks.updateTradeCurrency).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Set currency' }));
    const usdChoice = screen.getByRole('button', { name: 'USD' });
    await user.click(usdChoice);

    await waitFor(() => expect(apiMocks.updateTradeCurrency).toHaveBeenCalledWith(11, 'USD'));
    expect(await screen.findByText('$250')).toBeInTheDocument();
  });

  it('shows "—" with a reason for a null hit rate, never 0%', async () => {
    apiMocks.getAdvisorDecisions.mockResolvedValue(response([DUE], {
      summary: { ...SUMMARY, decision_count: 1, hit_rate: { rate: null, good_calls: 0, decisive: 0, neutral: 0 } },
    }));
    renderLog();

    const summary = await screen.findByTestId('decisions-summary');
    expect(summary).toHaveTextContent('Hit rate — no decisive verdicts yet');
    expect(summary).not.toHaveTextContent('0%');
  });

  it('shows the error with the message and retries', async () => {
    const user = userEvent.setup();
    apiMocks.getAdvisorDecisions.mockRejectedValueOnce(new Error('HTTP 500 boom'));
    apiMocks.getAdvisorDecisions.mockResolvedValueOnce(response([JUDGED]));
    renderLog();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The decision log could not be loaded.');
    expect(alert).toHaveTextContent('HTTP 500 boom');
    expect(screen.queryByTestId('decisions-empty')).not.toBeInTheDocument();

    await user.click(within(alert).getByRole('button', { name: /Retry/ }));
    expect(await screen.findByRole('link', { name: 'Judged Asset' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('explains what makes a decision when there are none, and links to Record trade', async () => {
    apiMocks.getAdvisorDecisions.mockResolvedValue(response([], {
      summary: { decision_count: 0, awaiting_verdict: 0, due_for_verdict: 0, hit_rate: { rate: null, good_calls: 0, decisive: 0, neutral: 0 } },
    }));
    renderLog();

    const empty = await screen.findByTestId('decisions-empty');
    expect(empty).toHaveTextContent('No decisions yet');
    expect(empty).toHaveTextContent('a trade you recorded with a reason, linked to a memo, or judged yourself');
    expect(within(empty).getByRole('link', { name: 'Record a trade' }))
      .toHaveAttribute('href', '/advisor/decisions?tab=record-trade');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('sends ?memo_id= to the client, shows a chip, and the chip clears it', async () => {
    const user = userEvent.setup();
    apiMocks.getAdvisorDecisions.mockResolvedValue(response([JUDGED]));
    renderLog('/advisor/decisions?memo_id=7');

    const chip = await screen.findByTestId('memo-filter-chip');
    await waitFor(() => expect(chip).toHaveTextContent('Memo: Test memo'));
    expect(apiMocks.getAdvisorDecisions).toHaveBeenLastCalledWith(expect.objectContaining({ memo_id: 7 }));

    await user.click(within(chip).getByRole('button', { name: 'Clear the memo filter' }));
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(/^\/advisor\/decisions$/));
    expect(screen.queryByTestId('memo-filter-chip')).not.toBeInTheDocument();
    await waitFor(() =>
      expect(apiMocks.getAdvisorDecisions).toHaveBeenLastCalledWith(expect.objectContaining({ memo_id: null })),
    );
  });

  it('sends the status filter to the client', async () => {
    const user = userEvent.setup();
    apiMocks.getAdvisorDecisions.mockResolvedValue(response([JUDGED]));
    renderLog();
    await screen.findByTestId('decisions-summary');

    await user.click(screen.getByRole('button', { name: 'Judged' }));
    await waitFor(() =>
      expect(apiMocks.getAdvisorDecisions).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'judged', offset: 0 })),
    );
  });

  it('expanding a row shows the full reason and the owner narrative', async () => {
    const user = userEvent.setup();
    apiMocks.getAdvisorDecisions.mockResolvedValue(response([JUDGED]));
    renderLog();

    await screen.findByRole('link', { name: 'Judged Asset' });
    expect(screen.queryByText('It worked as planned')).not.toBeInTheDocument();

    const toggle = screen.getByRole('button', { name: 'Show details of the 2026-09-01 decision' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await user.click(screen.getByText('Bought on the memo plan'));

    expect(screen.getByText('Your verdict note')).toBeInTheDocument();
    expect(screen.getByText('It worked as planned')).toBeInTheDocument();
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
  });

  it('"Load more" asks for the next page and appends it', async () => {
    const user = userEvent.setup();
    apiMocks.getAdvisorDecisions.mockResolvedValueOnce(response([JUDGED], { total: 2 }));
    apiMocks.getAdvisorDecisions.mockResolvedValueOnce(response([DUE], { total: 2 }));
    renderLog();

    expect(await screen.findByText('1 of 2')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Load more/ }));

    expect(await screen.findByText('2 of 2')).toBeInTheDocument();
    expect(apiMocks.getAdvisorDecisions).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 1, limit: PAGE_SIZE }));
    expect(screen.getByRole('link', { name: 'Judged Asset' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Due Asset' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Load more/ })).not.toBeInTheDocument();
  });
});
