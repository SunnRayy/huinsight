import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import { cleanup, render, screen, waitFor, within } from '../test-utils';
import { StrategyAlignmentCards } from '../components/advisor/StrategyAlignmentCards';
import { MemoDecisionCount } from '../components/advisor/MemoDecisionCount';
import type { StrategyAlignmentResponse } from '../src/services/api/advisor';

// Program RVW WS-6b — the Strategy page's Alignment tab and the per-memo decision count
// (spec docs/api-specs/advisor-strategy.md, Section C items 10-12). The client function is
// mocked; i18n is the real EN catalog. Synthetic values only.

const apiMocks = vi.hoisted(() => ({ getStrategyAlignment: vi.fn() }));

vi.mock('../src/services/api', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('../src/services/api');
  return { ...actual, getStrategyAlignment: apiMocks.getStrategyAlignment };
});

// The providers in the test wrapper fetch on mount; answer every call with a 404.
vi.mock('../src/services/authFetch', () => ({
  authFetch: vi.fn(async () => ({ ok: false, status: 404, json: async () => null })),
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

function payload(overrides: Partial<StrategyAlignmentResponse> = {}): StrategyAlignmentResponse {
  return {
    as_of: '2026-06-15',
    allocation: {
      risk_profile: { id: 1, name: '示例均衡', name_en: 'Persona Balanced', is_default: true },
      classes: [
        { class_name: 'Equity', class_name_cn: '股票', actual_pct: 52, target_pct: 70, drift_pct: -18,
          tolerance_pct: 5, status: 'under' },
        { class_name: 'Fixed Income', class_name_cn: '固定收益', actual_pct: 38, target_pct: 30, drift_pct: 8,
          tolerance_pct: 5, status: 'over' },
        { class_name: 'Cash', class_name_cn: '现金', actual_pct: 10, target_pct: null, drift_pct: null,
          tolerance_pct: 5, status: 'no_target' },
      ],
      largest_drift: { class_name: 'Equity', class_name_cn: '股票', drift_pct: -18 },
      drifting_count: 2,
      report_path: '/compass',
    },
    memo_share: { days: 90, from: '2026-03-17', to: '2026-06-15', decisions: 3, memo_linked: 2, pct: 66.7 },
    trading_frequency: {
      max_decisions_per_30_days: 4,
      threshold_source: 'config/verification.yaml: trading_frequency.max_decisions_per_30_days',
      windows: [
        { days: 30, decisions: 5, limit: 4, status: 'above' },
        { days: 60, decisions: 5, limit: 8, status: 'within' },
        { days: 90, decisions: 6, limit: 12, status: 'within' },
      ],
    },
    errors: {},
    ...overrides,
  };
}

const card = (id: string) => screen.getByTestId(id);

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => {
  cleanup();
});

describe('Strategy → Alignment cards', () => {
  it('renders exactly three cards from the response', async () => {
    apiMocks.getStrategyAlignment.mockResolvedValue(payload());
    render(<StrategyAlignmentCards />);

    const allocation = await screen.findByTestId('alignment-allocation');
    expect(within(allocation).getByText('Allocation vs risk profile')).toBeInTheDocument();
    expect(within(allocation).getByText(/Against risk profile: Persona Balanced \(default/)).toBeInTheDocument();
    expect(within(allocation).getByText('Equity')).toBeInTheDocument();
    expect(within(allocation).getByText('Under')).toBeInTheDocument();
    expect(within(allocation).getByText('No target')).toBeInTheDocument();
    expect(within(allocation).getByTestId('allocation-largest')).toHaveTextContent(
      'Largest drift: Equity −18.0% · 2 of 2 classes outside the ±5% band',
    );
    expect(within(allocation).getByRole('link', { name: 'Open Allocation Report' })).toHaveAttribute('href', '/compass');

    const share = card('alignment-memo-share');
    expect(within(share).getByText('66.7%')).toBeInTheDocument();
    expect(within(share).getByText('2 of 3 decisions were made under a strategy memo')).toBeInTheDocument();
    expect(within(share).getByRole('link', { name: 'Open the decisions log' })).toHaveAttribute('href', '/advisor/decisions');

    const freq = card('alignment-frequency');
    expect(within(freq).getByText('Threshold: at most 4 decisions per 30 days (from settings)')).toBeInTheDocument();
    expect(within(freq).getByTestId('frequency-30')).toHaveTextContent('5');
    expect(within(freq).getByTestId('frequency-30')).toHaveTextContent('Above');
    expect(within(freq).getByTestId('frequency-90')).toHaveTextContent('Within');
    expect(within(freq).getByTestId('frequency-90')).toHaveTextContent('limit 12');

    expect(screen.queryByText(/Contrarian/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Strategic Targets/i)).not.toBeInTheDocument();
  });

  it('shows "—" for unknown values, never 0', async () => {
    const base = payload();
    apiMocks.getStrategyAlignment.mockResolvedValue(payload({
      memo_share: { ...base.memo_share!, decisions: 0, memo_linked: 0, pct: null },
      trading_frequency: {
        max_decisions_per_30_days: null,
        threshold_source: base.trading_frequency!.threshold_source,
        windows: base.trading_frequency!.windows.map((w) => ({ ...w, limit: null, status: null })),
      },
    }));
    render(<StrategyAlignmentCards />);

    const share = await screen.findByTestId('memo-share-value');
    expect(share).toHaveTextContent('—');
    expect(share).toHaveTextContent('No decisions in this period.');
    expect(share).not.toHaveTextContent('0%');
    // The Cash row has no target: target and drift cells are "—".
    const cashRow = within(card('alignment-allocation')).getByText('Cash').closest('tr')!;
    expect(within(cashRow).getAllByText('—')).toHaveLength(2);
    const freq = card('alignment-frequency');
    expect(within(freq).getByText('No threshold set: counts only')).toBeInTheDocument();
    expect(within(freq).queryByText('Within')).not.toBeInTheDocument();
  });

  it('a section that failed on the server shows its error; the other two still render', async () => {
    const user = userEvent.setup();
    apiMocks.getStrategyAlignment.mockResolvedValue(payload({ allocation: null, errors: { allocation: 'RuntimeError' } }));
    render(<StrategyAlignmentCards />);

    const allocation = await screen.findByTestId('alignment-allocation');
    expect(await within(allocation).findByRole('alert')).toHaveTextContent('This card could not be loaded.');
    expect(within(allocation).getByRole('alert')).toHaveTextContent('RuntimeError');
    expect(within(card('alignment-memo-share')).getByText('66.7%')).toBeInTheDocument();
    expect(within(card('alignment-frequency')).getByTestId('frequency-30')).toHaveTextContent('5');

    apiMocks.getStrategyAlignment.mockResolvedValue(payload());
    await user.click(within(allocation).getByRole('button', { name: /Retry/ }));
    expect(await within(card('alignment-allocation')).findByText('Equity')).toBeInTheDocument();
  });

  it('a failed request shows an error with retry in each card', async () => {
    apiMocks.getStrategyAlignment.mockRejectedValue(new Error('HTTP 500'));
    render(<StrategyAlignmentCards />);

    await waitFor(() => expect(screen.getAllByRole('alert')).toHaveLength(3));
    expect(screen.getAllByRole('button', { name: /Retry/ })).toHaveLength(3);
  });

  it('the period selector refetches with the new number of days', async () => {
    const user = userEvent.setup();
    apiMocks.getStrategyAlignment.mockResolvedValue(payload());
    render(<StrategyAlignmentCards />);
    await screen.findByText('66.7%');
    expect(apiMocks.getStrategyAlignment).toHaveBeenLastCalledWith(90);

    const base = payload();
    apiMocks.getStrategyAlignment.mockResolvedValue(payload({
      memo_share: { ...base.memo_share!, days: 30, from: '2026-05-16', decisions: 2, memo_linked: 1, pct: 50 },
    }));
    await user.selectOptions(within(card('alignment-memo-share')).getByRole('combobox'), '30');

    expect(apiMocks.getStrategyAlignment).toHaveBeenLastCalledWith(30);
    expect(await screen.findByText('50.0%')).toBeInTheDocument();
    expect(screen.getByText('1 of 2 decisions were made under a strategy memo')).toBeInTheDocument();
  });
});

describe('Strategy → Memos: decisions made under a memo', () => {
  it('links the count to the decisions log filtered to the memo', () => {
    render(<MemoDecisionCount memoId={7} counts={{ '7': 3, '9': 1 }} />);
    expect(screen.getByRole('link', { name: '3 decisions made under this memo' }))
      .toHaveAttribute('href', '/advisor/decisions?memo_id=7');
  });

  it('says none (no link) for a memo with no decisions, and nothing when counts are unknown', () => {
    const { unmount } = render(<MemoDecisionCount memoId={8} counts={{ '7': 3 }} />);
    expect(screen.getByText('No decisions made under this memo yet')).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    unmount();
    render(<MemoDecisionCount memoId={8} counts={null} />);
    expect(screen.queryByTestId('memo-decisions-8')).not.toBeInTheDocument();
  });

  it('uses the singular for one decision', () => {
    render(<MemoDecisionCount memoId={9} counts={{ '9': 1 }} />);
    expect(screen.getByRole('link', { name: '1 decision made under this memo' })).toBeInTheDocument();
  });
});
