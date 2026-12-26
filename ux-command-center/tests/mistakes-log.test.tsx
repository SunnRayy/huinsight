import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import { cleanup, fireEvent, render, screen, waitFor, within } from '../test-utils';
import { UnforcedErrors } from '../components/UnforcedErrors';
import { RuledReviewPanel } from '../components/value-trap/RuledReviewPanel';
import type {
  DismissedMistakeProposal, MistakeProposal, MistakeProposalsResponse, UnforcedError, ValueTrapReview,
} from '../src/services/api/types';

// Program RVW WS-6 — Lessons → Mistakes (docs/api-specs/mistakes-log.md Sections C and D).
// Client functions are mocked; i18n is the real EN catalog. Synthetic persona funds and
// invented amounts only.

const m = vi.hoisted(() => ({
  getUnforcedErrors: vi.fn(),
  createUnforcedError: vi.fn(),
  updateUnforcedError: vi.fn(),
  deleteUnforcedError: vi.fn(),
  restoreUnforcedError: vi.fn(),
  getUnforcedErrorProposals: vi.fn(),
  dismissUnforcedErrorProposal: vi.fn(),
  restoreUnforcedErrorProposal: vi.fn(),
  getValueTrapReview: vi.fn(),
}));

vi.mock('../src/services/api', async () => {
  const actual = await vi.importActual<Record<string, any>>('../src/services/api');
  return { ...actual, api: { ...actual.api, ...m } };
});

vi.mock('../src/services/authFetch', () => ({
  authFetch: vi.fn(async () => ({ ok: false, status: 404, json: async () => null })),
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

function entry(id: number, over: Partial<UnforcedError> = {}): UnforcedError {
  return {
    id, error_date: '2026-10-12', description: `Persona mistake ${id}`, est_cost_cny: null,
    root_cause: null, linked_rule: null, created_at: '2026-10-12 09:00:00', cost_edit_history: [],
    source_type: null, source_id: null, source_key: null, deleted_at: null, ...over,
  };
}

const NO_PROPOSALS: MistakeProposalsResponse = {
  proposals: [],
  dismissed: [],
  sources: {
    loss_review: { rule: 'hold_then_deeper_loss', min_further_drop_pp: 10 },
    ai_review: { rule: 'review_mistake_item', reviews_read: 0 },
  },
};

const PROPOSAL: MistakeProposal = {
  source_type: 'loss_review', source_id: 7, source_key: '7', suggested_date: '2026-09-01',
  rule: 'hold_then_deeper_loss', text: null,
  loss_review: {
    review_id: 7, asset_id: 'CN_FUND_900001', asset_name: 'Persona Fund 7', ruling: 'hold_with_thesis',
    ruled_at: '2026-09-01 10:00:00', return_at_ruling_pct: -30, return_now_pct: -42,
  },
};

const DISMISSED: DismissedMistakeProposal = {
  source_type: 'loss_review', source_id: 7, source_key: '7', dismissed_at: '2026-11-20 10:00:00',
  still_eligible: true, proposal: PROPOSAL,
};

function review(id: number, over: Partial<ValueTrapReview> = {}): ValueTrapReview {
  return {
    id, asset_id: `CN_FUND_9000${id}`, asset_name: `Persona Fund ${id}`, status: 'ruled',
    trigger_threshold_pct: -25, unrealized_return_pct: -31, memo_id: null,
    opened_at: '2026-08-30 08:00:00', refreshed_at: null,
    thesis_restated: 'Index thesis intact.', falsification_check: 'Tracking error above 1%.',
    would_buy_today: 'Yes.', ruling: 'hold_with_thesis', adversarial_ack: false,
    next_review_date: '2026-11-01', last_reviewed_at: '2026-09-01 10:00:00',
    last_ruling: 'hold_with_thesis', next_trigger_threshold_pct: -35, days_open: 70, overdue: false,
    ruled_at: '2026-09-01 10:00:00', recheck_due: false,
    since_ruling: { return_at_ruling_pct: -31, return_now_pct: -44.5, position_change: 'unchanged', trades_since: 0 },
    resolved_at: null, resolved_return_pct: null, escalation_step_pp: 10, ...over,
  };
}

beforeEach(() => {
  Object.values(m).forEach((fn) => fn.mockReset());
  m.getUnforcedErrors.mockResolvedValue([]);
  m.getUnforcedErrorProposals.mockResolvedValue(NO_PROPOSALS);
  m.createUnforcedError.mockImplementation(async (body) => entry(99, body));
});

afterEach(() => cleanup());

const field = (name: RegExp) => screen.getByLabelText(name) as HTMLInputElement;

describe('Mistakes log', () => {
  it('shows the empty state with "Log a mistake", and no Suggested block without proposals', async () => {
    render(<UnforcedErrors />);
    const empty = await screen.findByTestId('mistakes-empty');
    expect(empty).toHaveTextContent('No mistakes logged yet');
    expect(empty).toHaveTextContent(/a broken rule, a skipped check/);
    expect(within(empty).getByRole('button', { name: /Log a mistake/ })).toBeInTheDocument();
    expect(screen.queryByTestId('mistake-suggestions')).toBeNull();
  });

  it('shows the load error with a working Retry', async () => {
    m.getUnforcedErrors.mockRejectedValueOnce(new Error('HTTP 500'));
    render(<UnforcedErrors />);
    expect(await screen.findByText('Could not load the mistakes log.')).toBeInTheDocument();
    m.getUnforcedErrors.mockResolvedValueOnce([entry(1)]);
    await userEvent.click(screen.getByRole('button', { name: /Retry/ }));
    expect(await screen.findByText('Persona mistake 1')).toBeInTheDocument();
  });

  it('shows "—" for an unknown cost and the root cause and linked rule when a row expands', async () => {
    m.getUnforcedErrors.mockResolvedValue([
      entry(1, { root_cause: 'Skipped the valuation check', linked_rule: 'Never sell a LOW-valuation core holding' }),
      entry(2, { est_cost_cny: 1200 }),
    ]);
    render(<UnforcedErrors />);
    const table = await screen.findByTestId('mistakes-table');
    const rows = within(table).getAllByRole('row');
    expect(within(rows[1]).getAllByText('—').length).toBeGreaterThanOrEqual(2); // cost and From
    expect(within(rows[1]).queryByText(/unknown/i)).toBeNull();
    expect(within(rows[2]).getByText('¥1,200')).toBeInTheDocument();
    await userEvent.click(within(rows[1]).getByRole('button', { name: 'Show details of the entry from 2026-10-12' }));
    const details = await screen.findByTestId('mistake-details-1');
    expect(details).toHaveTextContent('Skipped the valuation check');
    expect(details).toHaveTextContent('Never sell a LOW-valuation core holding');
  });

  it('links "From" to the exact loss review or saved AI review (WS-7 deep links)', async () => {
    m.getUnforcedErrors.mockResolvedValue([
      entry(1, { source_type: 'loss_review', source_id: 7, source_key: '7' }),
      entry(2, { source_type: 'ai_review', source_id: 31, source_key: 'k' }),
    ]);
    render(<UnforcedErrors />);
    await screen.findByTestId('mistakes-table');
    expect(screen.getByRole('link', { name: 'Loss review #7' }))
      .toHaveAttribute('href', '/advisor/reviews?tab=loss-reviews&review_id=7');
    expect(screen.getByRole('link', { name: 'AI review #31' }))
      .toHaveAttribute('href', '/advisor/reviews?tab=review&report_id=31');
  });

  it('creates an entry with every field (cost empty → null)', async () => {
    render(<UnforcedErrors />);
    await userEvent.click(await screen.findByRole('button', { name: /Log a mistake/ }));
    fireEvent.change(field(/^Date/), { target: { value: '2026-10-12' } });
    fireEvent.change(field(/^What happened/), { target: { value: 'Sold a core fund on a routine signal' } });
    fireEvent.change(field(/^Root cause/), { target: { value: 'No written exit plan' } });
    fireEvent.change(field(/^Linked rule/), { target: { value: 'Exit only on falsification' } });
    await userEvent.click(screen.getByRole('button', { name: /Save/ }));
    await waitFor(() => expect(m.createUnforcedError).toHaveBeenCalledWith({
      error_date: '2026-10-12', description: 'Sold a core fund on a routine signal', est_cost_cny: null,
      root_cause: 'No written exit plan', linked_rule: 'Exit only on falsification',
    }));
    await waitFor(() => expect(screen.queryByTestId('mistake-form')).toBeNull());

    await userEvent.click(await screen.findByRole('button', { name: /Log a mistake/ }));
    fireEvent.change(field(/^Date/), { target: { value: '2026-10-13' } });
    fireEvent.change(field(/^What happened/), { target: { value: 'Chased a rally' } });
    fireEvent.change(field(/^Estimated cost/), { target: { value: '800' } });
    await userEvent.click(screen.getByRole('button', { name: /Save/ }));
    await waitFor(() => expect(m.createUnforcedError).toHaveBeenLastCalledWith(
      expect.objectContaining({ est_cost_cny: 800, root_cause: null, linked_rule: null })));
  });

  it('edits an entry through the same form with all fields', async () => {
    m.getUnforcedErrors.mockResolvedValue([entry(3, { est_cost_cny: 500, root_cause: 'Haste', linked_rule: 'Rule A' })]);
    m.updateUnforcedError.mockResolvedValue(entry(3));
    render(<UnforcedErrors />);
    await userEvent.click(await screen.findByRole('button', { name: 'Edit the entry from 2026-10-12' }));
    expect(field(/^Root cause/).value).toBe('Haste');
    expect(field(/^Estimated cost/).value).toBe('500');
    fireEvent.change(field(/^Linked rule/), { target: { value: 'Rule B' } });
    await userEvent.click(screen.getByRole('button', { name: /Save/ }));
    await waitFor(() => expect(m.updateUnforcedError).toHaveBeenCalledWith(3, {
      error_date: '2026-10-12', description: 'Persona mistake 3', est_cost_cny: 500,
      root_cause: 'Haste', linked_rule: 'Rule B',
    }));
  });

  it('deletes only after the in-page confirmation, then offers Undo', async () => {
    m.getUnforcedErrors.mockResolvedValue([entry(4)]);
    m.deleteUnforcedError.mockResolvedValue(entry(4, { deleted_at: '2026-11-16 09:00:00' }));
    m.restoreUnforcedError.mockResolvedValue(entry(4));
    const confirmSpy = vi.spyOn(window, 'confirm');
    render(<UnforcedErrors />);
    await userEvent.click(await screen.findByRole('button', { name: 'Delete the entry from 2026-10-12' }));
    expect(m.deleteUnforcedError).not.toHaveBeenCalled();
    expect(screen.getByText('Delete the entry from 2026-10-12? You can undo right after.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /^Cancel$/ }));
    expect(m.deleteUnforcedError).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', { name: 'Delete the entry from 2026-10-12' }));
    m.getUnforcedErrors.mockResolvedValue([]);
    await userEvent.click(screen.getByRole('button', { name: /^(delete )?Delete$/ }));
    await waitFor(() => expect(m.deleteUnforcedError).toHaveBeenCalledWith(4));
    expect(await screen.findByText('Entry deleted.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Undo/ }));
    await waitFor(() => expect(m.restoreUnforcedError).toHaveBeenCalledWith(4));
    expect(confirmSpy).not.toHaveBeenCalled();
    confirmSpy.mockRestore();
  });

  it('opens the create form prefilled from ?from=loss-review&review_id= and saves its origin', async () => {
    m.getValueTrapReview.mockResolvedValue(review(7));
    render(<UnforcedErrors />, { initialEntries: ['/advisor/lessons?tab=mistakes&from=loss-review&review_id=7'] });
    await screen.findByTestId('mistake-form');
    expect(m.getValueTrapReview).toHaveBeenCalledWith(7);
    expect(m.createUnforcedError).not.toHaveBeenCalled(); // nothing saved until Save
    expect(field(/^Date/).value).toBe('2026-09-01');
    expect(field(/^What happened/).value).toBe(
      'Loss review of Persona Fund 7: ruled Hold on 2026-09-01 at -31.0%; now -44.5%.');
    expect(field(/^Root cause/).value).toBe('');
    expect(screen.getByTestId('mistake-form-origin')).toHaveTextContent('From Loss review #7');
    await userEvent.click(screen.getByRole('button', { name: /Save/ }));
    await waitFor(() => expect(m.createUnforcedError).toHaveBeenCalledWith(expect.objectContaining({
      error_date: '2026-09-01', source_type: 'loss_review', source_id: 7,
    })));
  });

  it('refuses to prefill from a review without a ruling', async () => {
    m.getValueTrapReview.mockResolvedValue(review(8, { status: 'open', ruling: null }));
    render(<UnforcedErrors />, { initialEntries: ['/advisor/lessons?tab=mistakes&from=loss-review&review_id=8'] });
    expect(await screen.findByText('Loss review #8 has no ruling yet, so there is nothing to log.')).toBeInTheDocument();
    expect(screen.queryByTestId('mistake-form')).toBeNull();
  });

  it('renders Suggested only with proposals; Accept prefills, Dismiss calls the client', async () => {
    m.getUnforcedErrorProposals.mockResolvedValue({ ...NO_PROPOSALS, proposals: [PROPOSAL] });
    m.dismissUnforcedErrorProposal.mockResolvedValue({ source_type: 'loss_review', source_key: '7', dismissed_at: 'x' });
    render(<UnforcedErrors />);
    const block = await screen.findByTestId('mistake-suggestions');
    expect(block).toHaveTextContent('Persona Fund 7: held on 2026-09-01 at -30.0%, now -42.0%');
    expect(block).toHaveTextContent('10 points');

    await userEvent.click(within(block).getByRole('button', { name: /Accept/ }));
    expect(field(/^What happened/).value).toBe(
      'Loss review of Persona Fund 7: ruled Hold on 2026-09-01 at -30.0%; now -42.0%.');
    await userEvent.click(screen.getByRole('button', { name: /Save/ }));
    await waitFor(() => expect(m.createUnforcedError).toHaveBeenCalledWith(expect.objectContaining({
      source_type: 'loss_review', source_id: 7, source_key: '7', error_date: '2026-09-01',
    })));

    m.getUnforcedErrorProposals.mockResolvedValue({ ...NO_PROPOSALS, dismissed: [DISMISSED] });
    await userEvent.click(within(screen.getByTestId('mistake-suggestions')).getByRole('button', { name: /Dismiss/ }));
    await waitFor(() => expect(m.dismissUnforcedErrorProposal).toHaveBeenCalledWith({ source_type: 'loss_review', source_key: '7' }));
    await waitFor(() => expect(screen.queryByTestId('mistake-suggestions')).toBeNull());
  });
});

describe('Dismissed suggestions', () => {
  const offered = { ...NO_PROPOSALS, proposals: [PROPOSAL] };
  const hidden = { ...NO_PROPOSALS, dismissed: [DISMISSED] };
  const KEY = { source_type: 'loss_review', source_key: '7' };
  const toggle = () => screen.findByTestId('dismissed-suggestions-toggle');

  beforeEach(() => {
    m.dismissUnforcedErrorProposal.mockResolvedValue({ ...KEY, dismissed_at: 'x' });
    m.restoreUnforcedErrorProposal.mockResolvedValue({ ...KEY, restored: true });
  });

  it('shows nothing about dismissals when there are none', async () => {
    m.getUnforcedErrorProposals.mockResolvedValue(offered);
    render(<UnforcedErrors />);
    await screen.findByTestId('mistake-suggestions');
    expect(screen.queryByTestId('dismissed-suggestions')).toBeNull();
  });

  it('offers Undo right after a dismissal, and Undo brings the suggestion back', async () => {
    m.getUnforcedErrorProposals.mockResolvedValueOnce(offered).mockResolvedValueOnce(hidden).mockResolvedValue(offered);
    render(<UnforcedErrors />);
    await userEvent.click(within(await screen.findByTestId('mistake-suggestions')).getByRole('button', { name: /Dismiss/ }));
    expect(await screen.findByText('Suggestion dismissed.')).toBeInTheDocument();
    expect(screen.queryByTestId('mistake-suggestions')).toBeNull();
    expect(await toggle()).toHaveTextContent('Dismissed suggestions (1)');

    await userEvent.click(screen.getByRole('button', { name: /Undo/ }));
    expect(m.restoreUnforcedErrorProposal).toHaveBeenCalledWith(KEY);
    expect(await screen.findByText('Suggestion restored.')).toBeInTheDocument();
    expect(screen.getByTestId('mistake-suggestions')).toHaveTextContent('Persona Fund 7');
    expect(screen.queryByTestId('dismissed-suggestions')).toBeNull();
    expect(screen.queryByRole('button', { name: /Undo/ })).toBeNull();
    expect(m.restoreUnforcedError).not.toHaveBeenCalled(); // the log's own undo is a different call
  });

  it('lists them collapsed, and Restore lists the suggestion again', async () => {
    m.getUnforcedErrorProposals.mockResolvedValueOnce(hidden).mockResolvedValue(offered);
    render(<UnforcedErrors />);
    expect(await toggle()).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByTestId('dismissed-suggestion-loss_review:7')).toBeNull();

    await userEvent.click(await toggle());
    const row = screen.getByTestId('dismissed-suggestion-loss_review:7');
    expect(row).toHaveTextContent('Persona Fund 7: held on 2026-09-01 at -30.0%, now -42.0%');
    expect(row).toHaveTextContent('Dismissed on 2026-11-20.');
    expect(row).not.toHaveTextContent('It would not be suggested now');
    await userEvent.click(within(row).getByRole('button', { name: /Restore/ }));
    expect(m.restoreUnforcedErrorProposal).toHaveBeenCalledWith(KEY);
    expect(await screen.findByTestId('mistake-suggestions')).toHaveTextContent('Persona Fund 7');
    expect(screen.queryByTestId('dismissed-suggestions')).toBeNull();
  });

  it('names the source and says so when the suggestion would not come back', async () => {
    const old: DismissedMistakeProposal = {
      source_type: 'ai_review', source_id: 41, source_key: '41:abc123', dismissed_at: '2026-10-02 08:00:00',
      still_eligible: false, proposal: null,
    };
    m.getUnforcedErrorProposals.mockResolvedValueOnce({ ...NO_PROPOSALS, dismissed: [old] }).mockResolvedValue(NO_PROPOSALS);
    render(<UnforcedErrors />);
    await userEvent.click(await toggle());
    const row = screen.getByTestId('dismissed-suggestion-ai_review:41:abc123');
    expect(within(row).getByRole('link', { name: 'AI review #41' })).toHaveAttribute(
      'href', '/advisor/reviews?tab=review&report_id=41');
    expect(row).toHaveTextContent('It would not be suggested now, so restoring only clears the dismissal.');
    await userEvent.click(within(row).getByRole('button', { name: /Restore/ }));
    expect(m.restoreUnforcedErrorProposal).toHaveBeenCalledWith({ source_type: 'ai_review', source_key: '41:abc123' });
    expect(await screen.findByText(/^Dismissal cleared\./)).toBeInTheDocument();
  });

  it('disables the actions while a restore runs', async () => {
    let finish: (v: unknown) => void = () => {};
    m.restoreUnforcedErrorProposal.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    const second = { ...PROPOSAL, source_id: 8, source_key: '8' };
    m.getUnforcedErrorProposals.mockResolvedValue({ ...NO_PROPOSALS, proposals: [second], dismissed: [DISMISSED] });
    render(<UnforcedErrors />);
    await userEvent.click(await toggle());
    const restore = screen.getByRole('button', { name: /Restore/ });
    await userEvent.click(restore);
    expect(restore).toBeDisabled();
    expect(screen.getByRole('button', { name: /Dismiss$/ })).toBeDisabled();
    finish({ ...KEY, restored: true });
    await waitFor(() => expect(screen.getByRole('button', { name: /Dismiss$/ })).toBeEnabled());
  });

  it('reports a failed restore and keeps the row', async () => {
    m.getUnforcedErrorProposals.mockResolvedValue(hidden);
    m.restoreUnforcedErrorProposal.mockRejectedValue(new Error('HTTP 500'));
    render(<UnforcedErrors />);
    await userEvent.click(await toggle());
    await userEvent.click(screen.getByRole('button', { name: /Restore/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to restore the suggestion. Please try again.');
    expect(screen.getByTestId('dismissed-suggestion-loss_review:7')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Restore/ })).toBeEnabled();
  });

  it('keeps the dismissal when only the refresh after it fails', async () => {
    m.getUnforcedErrorProposals.mockResolvedValueOnce(offered).mockRejectedValue(new Error('HTTP 500'));
    render(<UnforcedErrors />);
    await userEvent.click(within(await screen.findByTestId('mistake-suggestions')).getByRole('button', { name: /Dismiss/ }));
    expect(await screen.findByText('Suggestion dismissed.')).toBeInTheDocument();
    expect(screen.queryByTestId('mistake-suggestions')).toBeNull();
    expect(screen.getByRole('button', { name: /Undo/ })).toBeInTheDocument();
  });
});

describe('restoreUnforcedErrorProposal', () => {
  it('posts the key to the restore route and throws on an error status', async () => {
    const { northStarApi } = await import('../src/services/api/north-star');
    const { authFetch } = await import('../src/services/authFetch');
    const body = { source_type: 'loss_review' as const, source_key: '7' };
    vi.mocked(authFetch).mockResolvedValueOnce({ ok: true, json: async () => ({ ...body, restored: true }) } as Response);
    await expect(northStarApi.restoreUnforcedErrorProposal(body)).resolves.toEqual({ ...body, restored: true });
    expect(authFetch).toHaveBeenLastCalledWith(
      expect.stringMatching(/\/north-star\/unforced-errors\/proposals\/restore$/),
      expect.objectContaining({ method: 'POST', body: JSON.stringify(body) }));
    await expect(northStarApi.restoreUnforcedErrorProposal(body)).rejects.toThrow('Failed to restore the suggestion');
  });
});

describe('Suggested from an AI review', () => {
  it('shows the review text and date, links to the review, and accepts with its key', async () => {
    const fromReview: MistakeProposal = {
      source_type: 'ai_review', source_id: 41, source_key: '41:abc123', suggested_date: '2026-10-14',
      rule: 'review_mistake_item', text: 'Added to Persona Fund 7 above the memo cap', loss_review: null,
      ai_review: { report_id: 41, period_start: '2026-10-01', period_end: '2026-10-31', assets: ['CN_FUND_900001'] },
    };
    m.getUnforcedErrorProposals.mockResolvedValue({ ...NO_PROPOSALS, proposals: [fromReview] });
    render(<UnforcedErrors />);
    const block = await screen.findByTestId('mistake-suggestions');
    expect(block).toHaveTextContent('2026-10-14');
    expect(block).toHaveTextContent('Added to Persona Fund 7 above the memo cap');
    expect(block).toHaveTextContent('An AI review named this as a mistake.');
    expect(block).not.toHaveTextContent('10 points');
    expect(within(block).getByRole('link', { name: 'AI review #41' })).toHaveAttribute(
      'href', '/advisor/reviews?tab=review&report_id=41');

    await userEvent.click(within(block).getByRole('button', { name: /Accept/ }));
    expect(field(/^What happened/).value).toBe('Added to Persona Fund 7 above the memo cap');
    await userEvent.click(screen.getByRole('button', { name: /Save/ }));
    await waitFor(() => expect(m.createUnforcedError).toHaveBeenCalledWith(expect.objectContaining({
      source_type: 'ai_review', source_id: 41, source_key: '41:abc123', error_date: '2026-10-14',
    })));
  });
});

describe('RuledReviewPanel → mistakes log', () => {
  it('shows "Log as a mistake" linking to the prefilled form when nothing is logged', async () => {
    m.getUnforcedErrors.mockResolvedValue([entry(1)]);
    render(<RuledReviewPanel review={review(7)} reruling={false} onRerule={() => {}} />);
    const link = await screen.findByRole('link', { name: 'Log as a mistake' });
    expect(link).toHaveAttribute('href', '/advisor/lessons?tab=mistakes&from=loss-review&review_id=7');
  });

  it('shows "Logged as a mistake" with a link to the entry when one exists', async () => {
    m.getUnforcedErrors.mockResolvedValue([entry(12, { source_type: 'loss_review', source_id: 7, source_key: '7' })]);
    render(<RuledReviewPanel review={review(7)} reruling={false} onRerule={() => {}} />);
    expect(await screen.findByText('Logged as a mistake')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View in the mistakes log' })).toHaveAttribute(
      'href', '/advisor/lessons?tab=mistakes&entry=12');
    expect(screen.queryByRole('link', { name: 'Log as a mistake' })).toBeNull();
  });

  it('offers nothing for a review that is not ruled', async () => {
    render(<RuledReviewPanel review={review(5, { status: 'resolved_sold', ruling: null })} reruling={false} onRerule={() => {}} />);
    await waitFor(() => expect(screen.getByTestId('loss-review-readonly')).toBeInTheDocument());
    expect(screen.queryByTestId('loss-review-mistake-link')).toBeNull();
    expect(m.getUnforcedErrors).not.toHaveBeenCalled();
  });
});
