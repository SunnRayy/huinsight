import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, waitFor } from '../test-utils';
import { BriefStatusLine } from '../components/advisor/BriefStatusLine';
import { ActionCenter, alertHref } from '../pages/dashboard/DashboardCards';
import type { DecisionAlert } from '../src/services/api';
import type { ScoreboardResponse } from '../src/services/api/advisor';
import i18n from '../src/i18n';

// Program RVW WS-7: the Brief status line and the Dashboard alert links. Client functions are
// mocked; i18n is the real catalog. Invented counts only.

const m = vi.hoisted(() => ({
  getReviewsScoreboard: vi.fn(),
  getDecisionAlerts: vi.fn(),
}));

vi.mock('../src/services/api', async () => {
  const actual = await vi.importActual<Record<string, any>>('../src/services/api');
  return {
    ...actual,
    getReviewsScoreboard: m.getReviewsScoreboard,
    api: { ...actual.api, getDecisionAlerts: m.getDecisionAlerts },
  };
});

vi.mock('../src/services/authFetch', () => ({
  authFetch: vi.fn(async () => ({ ok: false, status: 404, json: async () => null })),
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

function board(over: Partial<ScoreboardResponse> = {}): ScoreboardResponse {
  return {
    window: { from: '2025-11-15', to: '2026-11-15', months: 12 },
    hit_rate: { rate: null, good_calls: 0, decisive: 0, neutral: 0 },
    by_verdict: { good_call: 0, regret: 0, missed_opportunity: 0, bullet_dodged: 0, neutral: 0 },
    by_who: { owner: 0, auto: 0 },
    months: [],
    awaiting_verdict: 5,
    due_for_verdict: 2,
    loss_reviews: { open: 3, overdue: 1, due_for_recheck: 0 },
    ...over,
  };
}

const alert = (category: DecisionAlert['category'], data: Record<string, unknown> = {}): DecisionAlert => ({
  category, priority: 'medium', title: `A ${category} alert`, message: 'Something to look at', data,
});

beforeEach(() => {
  m.getReviewsScoreboard.mockReset();
  m.getDecisionAlerts.mockReset();
});

afterEach(async () => {
  cleanup();
  vi.restoreAllMocks();
  await act(async () => {
    await i18n.changeLanguage('en');
  });
});

describe('Brief status line', () => {
  it('links each waiting count to the page that acts on it', async () => {
    m.getReviewsScoreboard.mockResolvedValue(board());
    m.getDecisionAlerts.mockResolvedValue({ alerts: [alert('drift'), alert('loss_review')], counts: { high: 0, medium: 2, low: 0 } });
    render(<BriefStatusLine />);

    expect(await screen.findByRole('link', { name: '5 trades await your verdict, 2 ready now' }))
      .toHaveAttribute('href', '/advisor/decisions?tab=awaiting-verdict');
    expect(screen.getByRole('link', { name: '3 loss reviews open, 1 overdue' }))
      .toHaveAttribute('href', '/advisor/reviews?tab=loss-reviews');
    expect(await screen.findByRole('link', { name: '2 alerts on the Dashboard' })).toHaveAttribute('href', '/');
  });

  it('shows only the parts above zero, and nothing at all when everything is zero', async () => {
    m.getReviewsScoreboard.mockResolvedValue(board({ awaiting_verdict: 0, due_for_verdict: 0 }));
    m.getDecisionAlerts.mockResolvedValue({ alerts: [], counts: { high: 0, medium: 0, low: 0 } });
    render(<BriefStatusLine />);
    expect(await screen.findByRole('link', { name: '3 loss reviews open, 1 overdue' })).toBeInTheDocument();
    expect(screen.queryByText(/await your verdict/)).toBeNull();
    expect(screen.queryByText(/alerts? on the Dashboard/)).toBeNull();
    cleanup();

    m.getReviewsScoreboard.mockResolvedValue(board({
      awaiting_verdict: 0, due_for_verdict: 0, loss_reviews: { open: 0, overdue: 0, due_for_recheck: 0 },
    }));
    render(<BriefStatusLine />);
    await waitFor(() => expect(m.getDecisionAlerts).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(m.getReviewsScoreboard).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId('brief-status-line')).toBeNull();
  });

  it('a failed request drops only its own part, with a console warning', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    m.getReviewsScoreboard.mockRejectedValue(new Error('HTTP 500'));
    m.getDecisionAlerts.mockResolvedValue({ alerts: [alert('drift')], counts: { high: 0, medium: 1, low: 0 } });
    render(<BriefStatusLine />);

    expect(await screen.findByRole('link', { name: '1 alert on the Dashboard' })).toBeInTheDocument();
    expect(screen.queryByText(/await your verdict/)).toBeNull();
    await waitFor(() => expect(warn).toHaveBeenCalledTimes(1));
    expect(String(warn.mock.calls[0][0])).toContain('scoreboard');
  });

  it('says some items could not be checked (and warns twice) when both requests fail', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    m.getReviewsScoreboard.mockRejectedValue(new Error('HTTP 500'));
    m.getDecisionAlerts.mockRejectedValue(new Error('HTTP 500'));
    render(<BriefStatusLine />);
    await waitFor(() => expect(warn).toHaveBeenCalledTimes(2));
    expect(screen.getByTestId('brief-status-unchecked')).toBeTruthy();
  });

  it('reads in Chinese', async () => {
    await act(async () => {
      await i18n.changeLanguage('zh-CN');
    });
    m.getReviewsScoreboard.mockResolvedValue(board({ loss_reviews: null }));
    m.getDecisionAlerts.mockResolvedValue({ alerts: [alert('drift')], counts: { high: 0, medium: 1, low: 0 } });
    render(<BriefStatusLine />);
    expect(await screen.findByRole('link', { name: '5 笔交易等待你评判，2 笔现在可评判' })).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: '仪表盘有 1 条提醒' })).toBeInTheDocument();
  });
});

describe('Dashboard alerts link to the page that acts on them', () => {
  it.each([
    ['drift', {}, '/advisor/strategy?tab=alignment'],
    ['trading', {}, '/advisor/strategy?tab=alignment'],
    ['strategy', {}, '/advisor/strategy'],
    ['verification', {}, '/advisor/decisions?tab=awaiting-verdict'],
    ['loss_review', {}, '/advisor/reviews?tab=loss-reviews'],
    ['loss_review', { link: '/advisor/reviews?tab=loss-reviews&review_id=4' }, '/advisor/reviews?tab=loss-reviews&review_id=4'],
  ] as const)('%s %j → %s', (category, data, href) => {
    expect(alertHref(alert(category, data))).toBe(href);
  });

  it('renders each row title as a link, with the loss-review tag label', () => {
    render(<ActionCenter alerts={[alert('loss_review', { link: '/advisor/reviews?tab=loss-reviews' }), alert('verification')]} />);

    expect(screen.getByRole('link', { name: 'A loss_review alert' }))
      .toHaveAttribute('href', '/advisor/reviews?tab=loss-reviews');
    expect(screen.getByRole('link', { name: 'A verification alert' }))
      .toHaveAttribute('href', '/advisor/decisions?tab=awaiting-verdict');
    expect(screen.getByText('Loss review')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Decisions →' })).toHaveAttribute('href', '/advisor/decisions');
  });
});
