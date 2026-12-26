import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import { cleanup, render, screen, waitFor, within } from '../test-utils';
import { MatchTransactionModal } from '../components/ai-advisor/MatchTransactionModal';
import { PendingVerificationList } from '../components/ai-advisor/PendingVerificationList';
import type { MatchCandidate, MatchCandidatesResponse, PendingVerificationItem } from '../src/services/api';

const verifyMocks = vi.hoisted(() => ({
  listPending: vi.fn(),
  verifyTrade: vi.fn(),
  reopenVerification: vi.fn(),
  getMatchCandidates: vi.fn(),
  matchTrade: vi.fn(),
  updateTradeCurrency: vi.fn(),
}));

vi.mock('../src/services/api', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('../src/services/api');
  return {
    ...actual,
    aiAdvisorVerify: {
      ...(actual.aiAdvisorVerify as Record<string, unknown>),
      ...verifyMocks,
    },
  };
});

vi.mock('../src/services/authFetch', () => ({
  authFetch: vi.fn(async () => ({ ok: false, status: 404, json: async () => null })),
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

const TRADE = {
  id: 42,
  asset_id: 'US_STK_ACME',
  asset_name: 'ACME Corp',
  log_date: '2026-05-10',
  action: 'Buy',
  amount: 1000,
  currency: 'USD',
  updated_at: '2026-05-10T10:00:00.000000',
};

const CANDIDATE_OPEN: MatchCandidate = {
  id: 501,
  transaction_date: '2026-05-11',
  transaction_type: 'BUY',
  quantity: 10,
  price_unit: 100,
  amount_gross: 1000,
  amount_net: -1000,
  currency: 'USD',
  source_system: 'Schwab_CSV',
  account: 'SYN-1',
  memo: 'ACME fill',
  direction_matches: true,
  day_diff: 1,
  already_linked_trade_id: null,
};

const CANDIDATE_LINKED: MatchCandidate = {
  ...CANDIDATE_OPEN,
  id: 502,
  transaction_date: '2026-05-09',
  day_diff: -1,
  already_linked_trade_id: 99,
  can_takeover_linked_trade: false,
};

const CANDIDATE_IMPORTED_PLACEHOLDER: MatchCandidate = {
  ...CANDIDATE_OPEN,
  id: 503,
  transaction_date: '2026-05-10',
  day_diff: 0,
  already_linked_trade_id: 88,
  can_takeover_linked_trade: true,
};

function candidatesResponse(candidates: MatchCandidate[], windowDays = 30): MatchCandidatesResponse {
  return {
    trade_id: TRADE.id,
    asset_id: TRADE.asset_id,
    asset_name: TRADE.asset_name,
    log_date: TRADE.log_date,
    action: TRADE.action,
    amount: TRADE.amount,
    currency: TRADE.currency,
    window_days: windowDays,
    candidates,
  };
}

const UNMATCHED_ITEM: PendingVerificationItem = {
  id: 42,
  log_date: '2026-01-15',
  asset_id: 'US_STK_ACME',
  asset_name: 'ACME Corp',
  action: 'Buy',
  price: 100,
  quantity: 10,
  amount: 1000,
  currency: 'USD',
  decision_reason: 'Thesis on ACME',
  suggestion_source: 'manual',
  verification_status: 'unmatched',
  linked_transaction_id: null,
  is_matured: true,
  outcome_pct_preview: 8.5,
  suggested_verdict: 'good_call',
  linked_insight_id: null,
  linked_insight_title: null,
  updated_at: '2026-05-10T10:00:00.000000',
  verdict: null,
  outcome_pct: null,
  verification_result: null,
  verification_date: null,
  outcome_to_date_pct: 9.2,
  outcome_to_date_asof: '2026-05-09',
};

beforeEach(() => {
  Object.values(verifyMocks).forEach((fn) => fn.mockReset());
});

afterEach(() => cleanup());

describe('MatchTransactionModal', () => {
  it('lists candidates, disables already-linked rows, supports window switch, and submits match', async () => {
    const user = userEvent.setup();
    const onMatched = vi.fn();
    verifyMocks.getMatchCandidates.mockResolvedValueOnce(candidatesResponse([CANDIDATE_OPEN, CANDIDATE_LINKED], 30));
    verifyMocks.getMatchCandidates.mockResolvedValueOnce(candidatesResponse([CANDIDATE_OPEN, CANDIDATE_LINKED], 60));
    verifyMocks.matchTrade.mockResolvedValueOnce({
      id: 42,
      asset_id: 'US_STK_ACME',
      linked_transaction_id: 501,
      verification_status: 'pending_window',
      currency: 'USD',
      updated_at: '2026-05-12T00:00:00.000000',
    });

    render(
      <MatchTransactionModal
        trade={TRADE}
        onClose={vi.fn()}
        onMatched={onMatched}
      />,
    );

    expect(await screen.findByText('Linked to #99')).toBeInTheDocument();
    const linkButtons = screen.getAllByRole('button', { name: 'Link' });
    expect(linkButtons).toHaveLength(2);
    expect(linkButtons[0]).toBeEnabled();
    expect(linkButtons[1]).toBeDisabled();

    // Widen search window to ±60d
    await user.click(screen.getByRole('button', { name: '±60d' }));
    await waitFor(() => expect(verifyMocks.getMatchCandidates).toHaveBeenCalledWith(42, 60));

    // Click Link on open candidate
    const freshButtons = screen.getAllByRole('button', { name: 'Link' });
    await user.click(freshButtons[0]);
    await waitFor(() => expect(verifyMocks.matchTrade).toHaveBeenCalledWith(42, 501, TRADE.updated_at));
    expect(onMatched).toHaveBeenCalledWith(expect.objectContaining({ linked_transaction_id: 501 }));
  });

  it('allows replacing a clean auto-imported placeholder while keeping other linked rows disabled', async () => {
    const user = userEvent.setup();
    const onMatched = vi.fn();
    verifyMocks.getMatchCandidates.mockResolvedValueOnce(
      candidatesResponse([CANDIDATE_IMPORTED_PLACEHOLDER, CANDIDATE_LINKED], 30),
    );
    verifyMocks.matchTrade.mockResolvedValueOnce({
      id: 42,
      asset_id: 'US_STK_ACME',
      linked_transaction_id: 503,
      verification_status: 'pending_window',
      currency: 'USD',
      updated_at: '2026-05-12T00:00:00.000000',
      replaced_trade_id: 88,
    });

    render(
      <MatchTransactionModal
        trade={TRADE}
        onClose={vi.fn()}
        onMatched={onMatched}
      />,
    );

    expect(await screen.findByText('Auto-imported #88')).toBeInTheDocument();
    expect(screen.getByText('Linked to #99')).toBeInTheDocument();

    const takeoverBtn = screen.getByRole('button', { name: 'Replace & link' });
    const blockedBtn = screen.getByRole('button', { name: 'Link' });
    expect(takeoverBtn).toBeEnabled();
    expect(blockedBtn).toBeDisabled();

    await user.click(takeoverBtn);
    await waitFor(() => expect(verifyMocks.matchTrade).toHaveBeenCalledWith(42, 503, TRADE.updated_at));
    expect(onMatched).toHaveBeenCalledWith(
      expect.objectContaining({ linked_transaction_id: 503, replaced_trade_id: 88 }),
    );
  });

  it('shows empty state with Judge without match action when no candidates exist', async () => {
    const user = userEvent.setup();
    const onJudge = vi.fn();
    verifyMocks.getMatchCandidates.mockResolvedValueOnce(candidatesResponse([], 30));

    render(
      <MatchTransactionModal
        trade={TRADE}
        onClose={vi.fn()}
        onMatched={vi.fn()}
        onJudgeWithoutMatch={onJudge}
      />,
    );

    const empty = await screen.findByTestId('match-candidates-empty');
    expect(empty).toHaveTextContent('you can still judge this decision without a match');
    await user.click(within(empty).getByRole('button', { name: 'Judge without match' }));
    expect(onJudge).toHaveBeenCalledTimes(1);
  });

  it('shows ActionErrorBanner + Retry without empty-state copy when candidate loading fails, and retries cleanly', async () => {
    const user = userEvent.setup();
    verifyMocks.getMatchCandidates.mockRejectedValueOnce(new Error('HTTP 500 database unavailable'));
    verifyMocks.getMatchCandidates.mockResolvedValueOnce(candidatesResponse([CANDIDATE_OPEN], 30));

    render(
      <MatchTransactionModal
        trade={TRADE}
        onClose={vi.fn()}
        onMatched={vi.fn()}
        onJudgeWithoutMatch={vi.fn()}
      />,
    );

    const banner = await screen.findByTestId('match-modal-error');
    expect(banner).toHaveTextContent('HTTP 500 database unavailable');
    expect(screen.queryByTestId('match-candidates-empty')).toBeNull();
    expect(screen.queryByText(/No matching broker transactions found/i)).toBeNull();

    const retryBtn = within(screen.getByTestId('match-candidates-error')).getByRole('button', { name: /Retry/ });
    await user.click(retryBtn);

    await waitFor(() => expect(verifyMocks.getMatchCandidates).toHaveBeenCalledTimes(2));
    expect(await screen.findByText('Schwab_CSV')).toBeInTheDocument();
    expect(screen.queryByTestId('match-modal-error')).toBeNull();
  });
});

describe('PendingVerificationList unmatched path', () => {
  it('renders unmatched row with badge, Match + Verify buttons, ?trade_id= highlight, and unmatched notice in VerifyModal', async () => {
    const user = userEvent.setup();
    verifyMocks.listPending.mockResolvedValue({ items: [UNMATCHED_ITEM] });
    verifyMocks.getMatchCandidates.mockResolvedValue(candidatesResponse([], 30));

    render(<PendingVerificationList />, {
      initialEntries: ['/advisor/decisions?tab=awaiting-verdict&trade_id=42'],
    });

    expect(await screen.findByText('ACME Corp')).toBeInTheDocument();
    expect(screen.getByText('Unmatched')).toBeInTheDocument();

    const row = screen.getByText('ACME Corp').closest('tr');
    expect(row).toHaveAttribute('data-highlighted', 'true');

    // Match button opens MatchTransactionModal
    await user.click(screen.getByRole('button', { name: 'Match' }));
    expect(await screen.findByTestId('match-candidates-empty')).toBeInTheDocument();

    // Judge without match switches straight to VerifyModal with unmatched notice
    await user.click(within(screen.getByTestId('match-candidates-empty')).getByRole('button', { name: 'Judge without match' }));
    const notice = await screen.findByTestId('unmatched-verify-notice');
    expect(notice).toHaveTextContent('no matched broker transaction');
  });
});
