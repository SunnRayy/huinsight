import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import { cleanup, render, screen, within } from '../test-utils';
import { ReviewsScoreboard } from '../components/advisor/ReviewsScoreboard';
import { AdvisorReviews } from '../pages/advisor/AdvisorReviews';
import type { ScoreboardResponse } from '../src/services/api/advisor';

// Program RVW WS-4 — the verdict scoreboard on the Reviews page's Review tab
// (spec docs/api-specs/advisor-decisions-reviews.md, Section C item 10 plus the states).

const apiMocks = vi.hoisted(() => ({
  getReviewsScoreboard: vi.fn(),
  getLlmStatus: vi.fn(),
}));

vi.mock('../src/services/api', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('../src/services/api');
  return { ...actual, getReviewsScoreboard: apiMocks.getReviewsScoreboard, getLlmStatus: apiMocks.getLlmStatus };
});

vi.mock('../src/services/authFetch', () => ({
  authFetch: vi.fn(async () => ({ ok: false, status: 404, json: async () => null })),
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

// The rest of the Review tab is covered by its own tests; here it only has to render.
vi.mock('../components/ai-advisor/CrossCheckAudit', () => ({
  CrossCheckAudit: () => <div data-testid="stub-CrossCheckAudit" />,
}));
vi.mock('../components/ai-advisor/ReviewFlow', () => ({
  ReviewFlow: ({ initialReportId }: { initialReportId?: number | null }) => (
    <div data-testid="stub-ReviewFlow">{initialReportId == null ? 'none' : `report ${initialReportId}`}</div>
  ),
}));
vi.mock('../pages/ValueTrapReviews', () => ({ ValueTrapReviews: () => <div data-testid="stub-ValueTrapReviews" /> }));

const BOARD: ScoreboardResponse = {
  window: { from: '2025-11-15', to: '2026-11-15', months: 12 },
  hit_rate: { rate: 60, good_calls: 3, decisive: 5, neutral: 2 },
  by_verdict: { good_call: 3, regret: 1, missed_opportunity: 1, bullet_dodged: 0, neutral: 2 },
  by_who: { owner: 4, auto: 3 },
  months: [
    { month: '2026-10', good_call: 2, regret: 0, missed_opportunity: 1, bullet_dodged: 0, neutral: 1 },
    { month: '2026-08', good_call: 1, regret: 1, missed_opportunity: 0, bullet_dodged: 0, neutral: 1 },
  ],
  awaiting_verdict: 4,
  due_for_verdict: 2,
  loss_reviews: null,
};

beforeEach(() => {
  apiMocks.getReviewsScoreboard.mockReset();
  apiMocks.getLlmStatus.mockResolvedValue({ configured: true });
});

afterEach(() => cleanup());

describe('Reviews scoreboard', () => {
  it('renders the hit rate, the five verdict counts, the own share, the months and the awaiting link', async () => {
    apiMocks.getReviewsScoreboard.mockResolvedValue(BOARD);
    render(<ReviewsScoreboard />);

    const rate = await screen.findByTestId('scoreboard-hit-rate');
    expect(rate).toHaveTextContent('60.0%');
    expect(rate).toHaveTextContent('3 good of 5 decisive');
    expect(rate).toHaveTextContent('2 neutral, not counted');

    expect(screen.getByTestId('scoreboard-count-good_call')).toHaveTextContent('Good Call3');
    expect(screen.getByTestId('scoreboard-count-regret')).toHaveTextContent('Regret1');
    expect(screen.getByTestId('scoreboard-count-missed_opportunity')).toHaveTextContent('Missed Opportunity1');
    expect(screen.getByTestId('scoreboard-count-bullet_dodged')).toHaveTextContent('Bullet Dodged0');
    expect(screen.getByTestId('scoreboard-count-neutral')).toHaveTextContent('Neutral2');

    expect(screen.getByText('4 of 7 verdicts are your own')).toBeInTheDocument();
    const rows = screen.getAllByRole('row');
    expect(rows).toHaveLength(3); // header + two months, newest first
    expect(rows[1]).toHaveTextContent('2026-10');
    expect(rows[2]).toHaveTextContent('2026-08');

    expect(screen.getByRole('link', { name: '4 trades await your verdict, 2 ready now' }))
      .toHaveAttribute('href', '/advisor/decisions?tab=awaiting-verdict');
    // loss_reviews is null until WS-5: no loss-review line.
    expect(screen.queryByRole('link', { name: /loss review/ })).not.toBeInTheDocument();
  });

  it('shows the loss-review line when loss_reviews is present', async () => {
    apiMocks.getReviewsScoreboard.mockResolvedValue({ ...BOARD, loss_reviews: { open: 3, overdue: 1, due_for_recheck: 0 } });
    render(<ReviewsScoreboard />);

    expect(await screen.findByRole('link', { name: '3 loss reviews open, 1 overdue' }))
      .toHaveAttribute('href', '/advisor/reviews?tab=loss-reviews');
  });

  it('a window without verdicts shows "—" and a one-line empty state, not an empty table', async () => {
    apiMocks.getReviewsScoreboard.mockResolvedValue({
      ...BOARD,
      hit_rate: { rate: null, good_calls: 0, decisive: 0, neutral: 0 },
      by_verdict: { good_call: 0, regret: 0, missed_opportunity: 0, bullet_dodged: 0, neutral: 0 },
      by_who: { owner: 0, auto: 0 },
      months: [],
    });
    render(<ReviewsScoreboard />);

    const rate = await screen.findByTestId('scoreboard-hit-rate');
    expect(rate).toHaveTextContent('—');
    expect(rate).toHaveTextContent('no decisive verdicts yet');
    expect(rate).not.toHaveTextContent('0%');
    expect(screen.getByText('No verdicts in this window yet.')).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it('shows the error in the card and retries', async () => {
    const user = userEvent.setup();
    apiMocks.getReviewsScoreboard.mockRejectedValueOnce(new Error('HTTP 503 down'));
    apiMocks.getReviewsScoreboard.mockResolvedValueOnce(BOARD);
    render(<ReviewsScoreboard />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The scoreboard could not be loaded.');
    expect(alert).toHaveTextContent('HTTP 503 down');
    await user.click(within(alert).getByRole('button', { name: /Retry/ }));
    expect(await screen.findByTestId('scoreboard-hit-rate')).toHaveTextContent('60.0%');
  });

  it('?report_id= is handed to the review flow to open that saved review (WS-7); junk is ignored', async () => {
    apiMocks.getReviewsScoreboard.mockResolvedValue(BOARD);
    render(<AdvisorReviews />, { initialEntries: ['/advisor/reviews?report_id=42'] });
    expect(await screen.findByTestId('stub-ReviewFlow')).toHaveTextContent('report 42');
    cleanup();
    render(<AdvisorReviews />, { initialEntries: ['/advisor/reviews?report_id=abc'] });
    expect(await screen.findByTestId('stub-ReviewFlow')).toHaveTextContent('none');
  });

  it('the Review tab still renders its existing content when the scoreboard fails', async () => {
    apiMocks.getReviewsScoreboard.mockRejectedValue(new Error('HTTP 500'));
    render(<AdvisorReviews />, { initialEntries: ['/advisor/reviews'] });

    expect(await screen.findByRole('alert')).toHaveTextContent('The scoreboard could not be loaded.');
    expect(screen.getByTestId('stub-CrossCheckAudit')).toBeInTheDocument();
    expect(screen.getByTestId('stub-ReviewFlow')).toBeInTheDocument();
    expect(screen.getByText('Verdict scoreboard')).toBeInTheDocument();
  });
});
