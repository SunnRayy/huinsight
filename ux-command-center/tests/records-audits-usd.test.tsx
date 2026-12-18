/**
 * Program DCY WS-6 session 6-4a: records, audits, transactions, mistakes and loss reviews in the served
 * currency (docs/api-specs/use-money.md U4, U5.4, U6.2, U6.4). Synthetic numbers only; no network.
 */
import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import { render } from '../test-utils';
import { StoredCnyNote } from '../components/StoredCnyNote';
import { MistakesTable } from '../components/MistakesTable';
import { FactsStrip } from '../components/value-trap/ContextBlocks';
import { DecisionsLogTable } from '../components/advisor/DecisionsLogTable';
import { TransactionBrowser } from '../pages/TransactionBrowser';
import { sumKnown } from '../src/utils/sumKnown';
import { CNY_UNKNOWN, type Served } from '../src/services/servedCurrency';
import type { UnforcedError, ValueTrapContext } from '../src/services/api/types';

const m = vi.hoisted(() => ({ searchTransactions: vi.fn(), getTransactionFilters: vi.fn() }));
vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<Record<string, any>>();
  return { ...actual, ManagementAPI: { ...actual.ManagementAPI, ...m } };
});
vi.mock('../src/services/authFetch', () => ({
  authFetch: () => new Promise(() => {}),
  getAuthToken: () => 'test-token',
  createAuthSSE: vi.fn(),
}));

const USD: Served = { ...CNY_UNKNOWN, currency: 'USD', known: true };

function mistake(id: number, over: Partial<UnforcedError> = {}): UnforcedError {
  return {
    id, error_date: '2026-10-12', description: `Persona mistake ${id}`, est_cost_cny: 1000,
    root_cause: null, linked_rule: null, created_at: '2026-10-12 09:00:00', cost_edit_history: [],
    source_type: null, source_id: null, source_key: null, deleted_at: null, ...over,
  };
}
const noop = () => {};
const table = (entries: UnforcedError[], served?: Served) => (
  <MistakesTable entries={entries} expandedId={null} selectedId={null} onToggle={noop} onEdit={noop} onDelete={noop} served={served} />
);

describe('StoredCnyNote (U6.2)', () => {
  it('is shown once in the USD view and absent in the CNY view', () => {
    const { rerender } = render(<StoredCnyNote currency="USD" />);
    expect(screen.getByTestId('stored-cny-note')).toHaveTextContent('Stored at sync, in CNY');
    rerender(<StoredCnyNote currency="USD" kind="page" />);
    expect(screen.getByTestId('stored-cny-note')).toHaveTextContent('Audit pages show the stored CNY values');
    rerender(<StoredCnyNote currency="CNY" />);
    expect(screen.queryByTestId('stored-cny-note')).toBeNull();
  });
});

describe('mistakes log cost cell (U6.4)', () => {
  it('CNY view keeps the cost as typed', () => {
    render(table([mistake(1)]));
    expect(screen.getByText('¥1,000')).toBeInTheDocument();
  });

  it('USD view shows est_cost_in_view with the as-typed tooltip', () => {
    render(table([mistake(1, { est_cost_in_view: 140, est_cost_in_view_reason: null })], USD));
    const cell = screen.getByText('$140');
    expect(cell.closest('[title]')).toHaveAttribute('title', 'Cost as typed (CNY) · ¥1,000 at the rate of 2026-10-12');
    expect(screen.queryByText('¥1,000')).toBeNull();
  });

  it('USD view with est_cost_in_view null shows a dash with its reason, never $0', () => {
    const { container } = render(table([mistake(1, { est_cost_in_view: null, est_cost_in_view_reason: 'missing_rate' })], USD));
    expect(container.querySelector('[data-reason="missing_rate"]')).not.toBeNull();
    expect(container.textContent).not.toMatch(/\$0|¥0/);
  });

  it('a mistake with no cost typed stays a plain dash in USD', () => {
    const { container } = render(table([mistake(1, { est_cost_cny: null, est_cost_in_view: null })], USD));
    expect(container.querySelector('[data-reason]')).toBeNull();
    expect(container.textContent).not.toMatch(/[$¥]/);
  });
});

describe('loss-review facts strip (U6.4)', () => {
  const ctx = (position: Partial<NonNullable<ValueTrapContext['position']>>) => ({
    review_id: 1, asset_id: 'US_STK_TEST',
    position: {
      qty: 10, cost_price_unit: 12, market_price_unit: 9, price: 9, market_value: 1200, value_currency: 'USD',
      snapshot_date: '2026-11-01', currency: 'USD', price_date: '2026-11-01',
      freshness: { fresh: true } as any, ...position,
    },
    loss: { unrealized_return_pct: -20, trigger_threshold_pct: -15, days_open: 30 },
  } as unknown as ValueTrapContext);

  it('prints position.market_value in its value_currency', () => {
    render(<FactsStrip context={ctx({})} />);
    expect(screen.getByText('$1,200')).toBeInTheDocument();
  });

  it('a null market_value is a dash with the served reason', () => {
    const { container } = render(<FactsStrip context={ctx({ market_value: null, market_value_reason: 'missing_native' })} />);
    expect(container.querySelector('[data-reason="missing_native"]')).not.toBeNull();
    expect(container.textContent).not.toMatch(/\$0|¥0/);
  });
});

describe('native listings use the row currency (U2.1)', () => {
  it('decisions log: USD, HKD and CNY rows each use their own symbol', () => {
    const row = (id: number, currency: string | null) => ({
      id, date: '2026-10-01', asset_id: `A${id}`, asset_name: null, action: 'Buy', amount: 500, currency,
      why: { reason: null, memo: null, source: null },
      verdict: { label: null, by: null, narrative: null, outcome_pct: null, verified_on: null, status: 'awaiting' },
      links: { verify: false, transaction_id: null, review_ids: [] },
    }) as any;
    render(<DecisionsLogTable rows={[row(1, 'USD'), row(2, 'HKD'), row(3, 'CNY')]} expandedId={null} onToggle={noop} />);
    expect(screen.getByText('$500')).toBeInTheDocument();
    expect(screen.getByText('HK$500')).toBeInTheDocument();
    expect(screen.getByText('¥500')).toBeInTheDocument();
  });

  it('transaction browser: a USD transaction shows $, never the CNY symbol', async () => {
    m.searchTransactions.mockResolvedValue({
      transactions: [{ id: 1, transaction_date: '2026-10-01', asset_id: 'US_STK_TEST', quantity: 10, amount_net: -1234.5, price_unit: 123.45, commission_fee: 0, currency: 'USD', account: 'ACC', memo: '', transaction_type: 'buy', source_system: 'schwab', verified: true }],
      total: 1,
    });
    m.getTransactionFilters.mockResolvedValue({ sources: [], raw_types: [], normalized_types: [], accounts: [] });
    const { container } = render(<TransactionBrowser />);
    const cells = await screen.findAllByText('$-1,234.50');
    expect(cells.length).toBeGreaterThan(0);
    expect(within(container).queryByText(/¥/)).toBeNull();
  });
});

describe('sumKnown (U5.4: no fabricated zero in a sum)', () => {
  it('sums known values', () => {
    expect(sumKnown([{ v: 1 }, { v: 2.5 }], (x) => x.v).total).toBe(3.5);
  });
  it('is unknown, with the first unknown reason, when any value is null', () => {
    const r = sumKnown([{ v: 1, why: undefined }, { v: null, why: 'missing_native' }, { v: 5, why: undefined }], (x) => x.v, (x) => x.why);
    expect(r).toEqual({ total: null, reason: 'missing_native' });
  });
  it('an empty list is a known zero', () => {
    expect(sumKnown([] as number[], (x) => x).total).toBe(0);
  });
});
