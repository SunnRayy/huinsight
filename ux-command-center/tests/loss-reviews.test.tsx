import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import { cleanup, render, screen, waitFor, within } from '../test-utils';
import { ValueTrapReviews } from '../pages/ValueTrapReviews';
import type { ValueTrapContext, ValueTrapReview, ValueTrapScanRun } from '../src/services/api/types';

// Loss-review loop (docs/api-specs/loss-review-loop.md Section B): last-scanned header,
// tab counts, Ruling / Since-ruling columns, the read-only ruled view with Re-rule, and the
// stale-price refusal with "Refresh price". Synthetic persona funds only.

const m = vi.hoisted(() => ({
  getValueTrapReviews: vi.fn(),
  getLatestValueTrapScan: vi.fn(),
  getValueTrapContext: vi.fn(),
  submitValueTrapRuling: vi.fn(),
  reruleValueTrapReview: vi.fn(),
  scanValueTraps: vi.fn(),
  refreshMarketData: vi.fn(),
}));

vi.mock('../src/services/api', async () => {
  const actual = await vi.importActual<Record<string, any>>('../src/services/api');
  const { refreshMarketData, ...apiMocks } = m;
  return {
    ...actual,
    api: { ...actual.api, ...apiMocks },
    SettingsAPI: { ...actual.SettingsAPI, refreshMarketData },
  };
});

vi.mock('../src/services/authFetch', () => ({
  authFetch: vi.fn(async () => ({ ok: false, status: 404, json: async () => null })),
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

function review(id: number, over: Partial<ValueTrapReview>): ValueTrapReview {
  return {
    id, asset_id: `CN_FUND_9000${id}`, asset_name: `Persona Fund ${id}`, status: 'open',
    trigger_threshold_pct: -25, unrealized_return_pct: -30, memo_id: null,
    opened_at: '2026-11-01 08:00:00', refreshed_at: null,
    thesis_restated: null, falsification_check: null, would_buy_today: null,
    ruling: null, adversarial_ack: false, next_review_date: null, last_reviewed_at: null,
    last_ruling: null, next_trigger_threshold_pct: null, days_open: 15, overdue: false,
    ruled_at: null, recheck_due: false, since_ruling: null, resolved_at: null,
    resolved_return_pct: null, escalation_step_pp: 10,
    ...over,
  };
}

const RULED_ANSWERS = {
  thesis_restated: 'Index thesis intact.',
  falsification_check: 'Tracking error above 1% would break it.',
  would_buy_today: 'Yes, at this price.',
};

const REVIEWS: ValueTrapReview[] = [
  review(1, { overdue: true, days_open: 20 }),
  review(2, {}),
  review(3, {
    status: 'ruled', ruling: 'trim', ruled_at: '2026-09-01 10:00:00', last_reviewed_at: '2026-09-01 10:00:00',
    next_review_date: '2026-10-31', recheck_due: true, next_trigger_threshold_pct: -35, ...RULED_ANSWERS,
    since_ruling: { return_at_ruling_pct: -31, return_now_pct: -20, position_change: 'reduced', trades_since: 2 },
  }),
  review(4, {
    status: 'ruled', ruling: 'hold_with_thesis', ruled_at: '2026-11-10 10:00:00', next_review_date: '2027-01-09',
    since_ruling: { return_at_ruling_pct: -28, return_now_pct: -27, position_change: 'unchanged', trades_since: 0 },
  }),
  review(5, { status: 'resolved_recovered', resolved_at: '2026-11-12 08:00:00', resolved_return_pct: -12 }),
  review(6, { status: 'resolved_sold', resolved_at: '2026-11-13 08:00:00', resolved_return_pct: -33 }),
];

const SCAN: ValueTrapScanRun = {
  id: 7, started_at: '2026-11-15T08:30:12', finished_at: '2026-11-15T08:30:13', trigger: 'sync',
  evaluated: 12, opened: 1, refreshed: 3, resolved: 1, deferred_stale: 2, error: null,
};

function context(id: number, fresh: boolean, priceDate = '2026-11-14'): ValueTrapContext {
  return {
    review_id: id, asset_id: `CN_FUND_9000${id}`,
    position: {
      qty: 100, cost_price_unit: 1.5, market_price_unit: 1.0, price: 1.0, market_value: 100,
      snapshot_date: priceDate, currency: 'CNY', price_date: priceDate,
      freshness: { price_date: priceDate, price: 1.0, freshness_class: 'fast', fresh },
    },
    loss: { unrealized_return_pct: -30, trigger_threshold_pct: -25, days_open: 15 },
    memo_linkage: { state: 'linked', memos: [], display_text: null },
    decision_history: [], decision_history_total: 0, lot_detail: null,
    case_file: { asset_id: `CN_FUND_9000${id}` },
  };
}

beforeEach(() => {
  Object.values(m).forEach((fn) => fn.mockReset());
  m.getValueTrapReviews.mockResolvedValue(REVIEWS);
  m.getLatestValueTrapScan.mockResolvedValue(SCAN);
  m.getValueTrapContext.mockImplementation(async (id: number) => context(id, true));
});

afterEach(() => cleanup());

describe('Loss reviews page', () => {
  it('shows when the last scan ran, from the recorded scan', async () => {
    render(<ValueTrapReviews />);
    expect(await screen.findByTestId('loss-review-last-scanned')).toHaveTextContent(
      'Last scanned 2026-11-15 08:30 · 12 evaluated, 2 skipped for stale prices');
    expect(screen.queryByText(/\(F2\)|frozen contract|value-trap\.v1/)).toBeNull();
  });

  it('says "Not scanned yet" only when no scan row exists', async () => {
    m.getLatestValueTrapScan.mockResolvedValue(null);
    m.getValueTrapReviews.mockResolvedValue([]);
    render(<ValueTrapReviews />);
    expect(await screen.findByTestId('loss-review-last-scanned')).toHaveTextContent('Not scanned yet');
    expect(screen.getByTestId('loss-review-empty')).toHaveTextContent(/Not scanned yet/);
  });

  it('counts each tab with the same filter it lists, and Due lists overdue and re-check rows', async () => {
    const user = userEvent.setup();
    render(<ValueTrapReviews />);
    await screen.findByTestId('loss-review-row-1');
    expect(m.getValueTrapReviews).toHaveBeenCalledWith('all');
    const counts = { open: 2, due: 2, ruled: 2, resolved: 2, all: 6 };
    for (const [tab, n] of Object.entries(counts)) {
      expect(screen.getByTestId(`loss-review-tab-${tab}`)).toHaveTextContent(`(${n})`);
    }
    await user.click(screen.getByTestId('loss-review-tab-due'));
    expect(screen.getByTestId('loss-review-row-1')).toBeInTheDocument();
    expect(screen.getByTestId('loss-review-row-3')).toBeInTheDocument();
    expect(screen.queryByTestId('loss-review-row-2')).toBeNull();
    expect(screen.queryByTestId('loss-review-row-4')).toBeNull();

    await user.click(screen.getByTestId('loss-review-tab-resolved'));
    expect(screen.getByTestId('loss-review-row-5')).toHaveTextContent('Closed · recovered');
    expect(screen.getByTestId('loss-review-row-6')).toHaveTextContent('Closed · sold');
  });

  it('shows the Ruling and Since-ruling columns', async () => {
    const user = userEvent.setup();
    render(<ValueTrapReviews />);
    await screen.findByTestId('loss-review-row-1');
    await user.click(screen.getByTestId('loss-review-tab-ruled'));
    expect(screen.getByTestId('loss-review-ruling-3')).toHaveTextContent('Trim');
    expect(screen.getByTestId('loss-review-ruling-3')).toHaveTextContent('2026-09-01');
    const since = screen.getByTestId('loss-review-since-3');
    expect(since).toHaveTextContent('-31.0% → -20.0%');
    expect(since).toHaveTextContent('Position reduced · 2 trades since');
    expect(screen.getByTestId('loss-review-row-3')).toHaveTextContent('Re-check due');
    expect(screen.getByTestId('loss-review-ruling-4')).toHaveTextContent('Hold');
  });

  it('opens a ruled review read-only; Re-rule saves through the new-review path, never over it', async () => {
    const user = userEvent.setup();
    m.reruleValueTrapReview.mockResolvedValue(review(9, { status: 'ruled', ruling: 'trim' }));
    render(<ValueTrapReviews />);
    await screen.findByTestId('loss-review-row-1');
    await user.click(screen.getByTestId('loss-review-tab-ruled'));
    await user.click(screen.getByTestId('loss-review-row-3'));

    const panel = screen.getByTestId('loss-review-readonly');
    expect(panel).toHaveTextContent(RULED_ANSWERS.thesis_restated);
    expect(panel).toHaveTextContent(RULED_ANSWERS.falsification_check);
    expect(panel).toHaveTextContent(RULED_ANSWERS.would_buy_today);
    expect(within(panel).getByTestId('loss-review-since-panel')).toHaveTextContent('-31.0% → -20.0%');
    expect(screen.queryAllByRole('textbox')).toHaveLength(0);
    expect(screen.queryByRole('button', { name: 'Save Ruling' })).toBeNull();

    await user.click(screen.getByRole('button', { name: 'Re-rule' }));
    expect(screen.getByTestId('loss-review-rerule-note')).toBeInTheDocument();
    const boxes = await screen.findAllByRole('textbox');
    expect(boxes).toHaveLength(3);
    expect(boxes.every((b) => (b as HTMLTextAreaElement).value === '')).toBe(true);
    await user.type(boxes[0], 'Re-checked.');
    await user.selectOptions(screen.getByRole('combobox'), 'trim');
    await user.click(screen.getByRole('button', { name: 'Save Ruling' }));

    await waitFor(() => expect(m.reruleValueTrapReview).toHaveBeenCalledTimes(1));
    expect(m.reruleValueTrapReview.mock.calls[0][0]).toBe(3);
    expect(m.reruleValueTrapReview.mock.calls[0][1]).toMatchObject({ ruling: 'trim', thesis_restated: 'Re-checked.' });
    expect(m.submitValueTrapRuling).not.toHaveBeenCalled();
  });

  it('?review_id= opens that review on the tab that lists it (WS-7 deep link)', async () => {
    render(<ValueTrapReviews />, { initialEntries: ['/advisor/reviews?tab=loss-reviews&review_id=3'] });
    const panel = await screen.findByTestId('loss-review-readonly');
    expect(panel).toHaveTextContent(RULED_ANSWERS.thesis_restated);
    expect(screen.getByTestId('loss-review-tab-ruled').className).toContain('bg-blue-600');
    expect(screen.queryByTestId('loss-review-row-1')).toBeNull();
  });

  it('?review_id= for a review that is not in the list is ignored', async () => {
    render(<ValueTrapReviews />, { initialEntries: ['/advisor/reviews?tab=loss-reviews&review_id=999'] });
    expect(await screen.findByTestId('loss-review-row-1')).toBeInTheDocument();
    expect(screen.queryByTestId('loss-review-readonly')).toBeNull();
    expect(screen.queryAllByRole('textbox')).toHaveLength(0);
    expect(screen.getByTestId('loss-review-tab-open').className).toContain('bg-blue-600');
  });

  it('shows the stale-price refusal with the price date and a Refresh price action', async () => {
    const user = userEvent.setup();
    const stale = 'price data stale as of 2026-10-20 — refresh before ruling';
    m.submitValueTrapRuling.mockRejectedValue(new Error(stale));
    m.getValueTrapContext
      .mockResolvedValueOnce(context(2, true))
      .mockResolvedValueOnce(context(2, false, '2026-10-20'))
      .mockResolvedValue(context(2, true));
    m.refreshMarketData.mockResolvedValue({});
    render(<ValueTrapReviews />);
    await user.click(await screen.findByTestId('loss-review-row-2'));
    await screen.findAllByRole('textbox');
    await user.selectOptions(screen.getByRole('combobox'), 'trim');
    await user.click(screen.getByRole('button', { name: 'Save Ruling' }));

    expect(await screen.findByTestId('loss-review-submit-error')).toHaveTextContent(stale);
    const banner = await screen.findByTestId('loss-review-stale-banner');
    expect(banner).toHaveTextContent('2026-10-20');
    await user.click(within(banner).getByRole('button', { name: 'Refresh price' }));
    await waitFor(() => expect(m.refreshMarketData).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByTestId('loss-review-stale-banner')).toBeNull());
    expect(m.getValueTrapContext).toHaveBeenCalledTimes(3);
  });
});
