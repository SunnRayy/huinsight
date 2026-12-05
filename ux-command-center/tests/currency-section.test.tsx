/**
 * CurrencySection (Program DCY WS-4a, fx-effect.md Section B): values, a null with its reason,
 * a partial total, period chips, the monthly chart's unknown and workbook-rate notes.
 * Synthetic numbers only (the ADR-030 worked example: $10,000 bought at 7.30, now 6.60).
 */
import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '../test-utils';
import { CurrencySection } from '../components/performance/CurrencySection';

const apiMocks = vi.hoisted(() => ({
  getFxEffect: vi.fn(),
  getFxEffectSeries: vi.fn(),
}));

vi.mock('../src/services/api', () => ({ api: apiMocks }));

const rateRef = (rate: number) => ({ pair: 'USDCNY', date: '2026-11-17', rate, source: 'live:yfinance' });

const row = (over: Record<string, unknown>) => ({
  key: 'us_brokers', label: 'US brokerage accounts', label_cn: '美元券商账户', group: 'us_brokers', currency: 'USD',
  currency_effect: -7000, price_effect: 0, total_change: -7000, method: 'exact', reason: null, price_reason: null,
  native_start: 0, native_end: 10000, net_flows_native: 10000, value_end: 66000, is_remainder: false, ...over,
});

/** An estimate row (A9.16): currency effect only, no price split. */
const depositRow = (over: Record<string, unknown> = {}) => row({
  key: 'usd_deposits', label: 'USD deposits', label_cn: '美元存款', group: 'usd_deposits', method: 'estimate',
  currency_effect: -110, price_effect: null, total_change: null, price_reason: 'balance_only',
  native_start: 1000, native_end: 1200, net_flows_native: 0, value_end: 8280, ...over,
});

const effect = (over: Record<string, unknown> = {}) => ({
  period: 'all', from_date: null, to_date: '2026-11-17', reporting_currency: 'CNY',
  rates: { USDCNY: { start: null, end: rateRef(6.6), change_pct: null }, HKDCNY: { start: null, end: null, change_pct: null } },
  exposure_rates: { USD: { start: null, end: 6.6, start_date: null, end_date: '2026-11-17', change_pct: null, legs: ['USDCNY'] } },
  total: { currency_effect: -7000, price_effect: 0, total_change: -7000, method: 'exact', reason: null, price_reason: null, price_scope: ['us_brokers'], complete: true, missing: [] },
  rows: [row({})],
  not_included: { value: 0, asset_count: 0 },
  reconciliation: null,
  problems: [],
  computed_at: '2026-11-17T10:00:00',
  ...over,
});

const month = (m: string, over: Record<string, unknown> = {}) => ({
  month: m, usd_rate_start: null, usd_rate_end: rateRef(6.6), currency_effect: -100, by_group: {}, method: 'exact',
  partial: false, workbook_usd_rate: 6.6, rate_diff_pct: 0.1, rate_diff_flag: false, ...over,
});

const series = (items: unknown[]) => ({ months: items.length, reporting_currency: 'CNY', items, problems: [], computed_at: '2026-11-17T10:00:00' });

beforeEach(() => {
  vi.clearAllMocks();
  apiMocks.getFxEffect.mockResolvedValue(effect());
  apiMocks.getFxEffectSeries.mockResolvedValue(series([month('2026-09'), month('2026-10')]));
});

describe('CurrencySection', () => {
  it('shows two headline figures: currency effect and the brokers-and-RSU price effect', async () => {
    render(<CurrencySection />);
    expect(await screen.findByTestId('fx-total-currency')).toHaveTextContent('−¥7,000');
    expect(screen.getByTestId('fx-total-price')).toHaveTextContent('¥0');
    expect(screen.queryByTestId('fx-total-change')).toBeNull();
    const headline = screen.getByTestId('fx-headline');
    expect(headline.children).toHaveLength(2);
    expect(headline).toHaveTextContent('Price effect (brokers and RSU)');
    expect(headline).not.toHaveTextContent('Total incl. currency');
    expect(screen.getByTestId('fx-method')).toHaveTextContent('Exact');
    expect(apiMocks.getFxEffect).toHaveBeenCalledWith('all', 'account');
    // By account and Monthly start collapsed (the owner, 2026-11-20).
    expect(screen.queryByTestId('fx-account-table')).toBeNull();
    expect(screen.queryByTestId('fx-monthly-chart')).toBeNull();
    expect(screen.getByTestId('fx-toggle-accounts')).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(screen.getByTestId('fx-toggle-accounts'));
    const accountRow = screen.getByTestId('fx-row-us_brokers');
    expect(within(accountRow).getByText('US brokerage accounts')).toBeInTheDocument();
  });

  it('shows the rate line with the start shown as unknown when the period has no start rate', async () => {
    render(<CurrencySection />);
    expect(await screen.findByTestId('fx-rate-line')).toHaveTextContent('USD/CNY — → 6.6000 (—)');
  });

  it('shows an estimate row with dashes and the balance-only reason under price and change in CNY', async () => {
    apiMocks.getFxEffect.mockResolvedValue(effect({
      total: { currency_effect: -7110, price_effect: 0, total_change: -7000, method: 'mixed', reason: null, price_reason: null, price_scope: ['us_brokers'], complete: true, missing: [] },
      rows: [row({}), depositRow()],
    }));
    render(<CurrencySection />);
    expect(await screen.findByTestId('fx-total-currency')).toHaveTextContent('−¥7,110');
    fireEvent.click(screen.getByTestId('fx-toggle-accounts'));
    expect(screen.getByTestId('fx-account-table')).toHaveTextContent('Change in CNY');
    const deposit = screen.getByTestId('fx-row-usd_deposits');
    expect(within(deposit).getByText('−¥110')).toBeInTheDocument();
    for (const id of ['fx-row-price-usd_deposits', 'fx-row-change-usd_deposits']) {
      const cell = screen.getByTestId(id);
      expect(cell).toHaveTextContent('—');
      expect(cell).toHaveAttribute('data-reason', 'balance_only');
      expect(cell.getAttribute('title')).toMatch(/Monthly balances only/);
    }
    expect(screen.getByTestId('fx-row-change-us_brokers')).toHaveTextContent('−¥7,000');
    // No visible footnote: the reason sits behind an info button on both column headers.
    expect(screen.queryByTestId('fx-balance-only-note')).toBeNull();
    const tips = screen.getAllByRole('button', { name: /Monthly balances only/ });
    expect(tips).toHaveLength(2);
    fireEvent.click(tips[0]);
    expect(screen.getByRole('tooltip')).toHaveTextContent('Monthly balances only');
  });

  it('shows the scoped price effect as a dash with its reason when an exact group is unknown', async () => {
    apiMocks.getFxEffect.mockResolvedValue(effect({
      total: { currency_effect: -110, price_effect: null, total_change: null, method: 'estimate', reason: null, price_reason: 'missing_rate', price_scope: ['us_brokers'], complete: false, missing: ['us_brokers'] },
      rows: [row({ currency_effect: null, price_effect: null, total_change: null, reason: 'missing_rate' }), depositRow()],
    }));
    render(<CurrencySection />);
    const price = await screen.findByTestId('fx-total-price');
    expect(price).toHaveTextContent('—');
    expect(price).toHaveAttribute('data-reason', 'missing_rate');
    expect(screen.getByTestId('fx-total-currency')).toHaveTextContent('−¥110');
  });

  it('renders a null as a dash with its reason, never 0', async () => {
    apiMocks.getFxEffect.mockResolvedValue(effect({
      period: 'since_last_sync',
      total: { currency_effect: null, price_effect: null, total_change: null, method: null, reason: 'no_previous_sync_snapshot', complete: false, missing: [] },
      rows: [],
    }));
    render(<CurrencySection />);
    const cell = await screen.findByTestId('fx-total-currency');
    expect(cell).toHaveTextContent('—');
    expect(cell).not.toHaveTextContent('¥0');
    expect(cell).toHaveAttribute('title', 'No earlier sync with a saved rate snapshot yet');
    expect(screen.getByTestId('fx-total-reason')).toHaveTextContent('No earlier sync with a saved rate snapshot yet');
  });

  it('names the unknown accounts when the total is partial', async () => {
    apiMocks.getFxEffect.mockResolvedValue(effect({
      total: { currency_effect: null, price_effect: null, total_change: null, method: 'mixed', reason: 'missing_rate', complete: false, missing: ['us_brokers', 'usd_bonds'] },
      rows: [
        row({ currency_effect: null, price_effect: null, total_change: null, reason: 'missing_rate' }),
        row({ key: 'rsu', group: 'rsu', label: 'RSU', label_cn: 'RSU' }),
      ],
    }));
    render(<CurrencySection />);
    expect(await screen.findByTestId('fx-partial')).toHaveTextContent('Partial: US brokerage accounts, USD bonds');
    fireEvent.click(screen.getByTestId('fx-toggle-accounts'));
    const nullRow = screen.getByTestId('fx-row-us_brokers');
    expect(within(nullRow).getAllByText('—').length).toBeGreaterThan(0);
    expect(within(nullRow).getAllByTitle('No exchange rate for a date this needs').length).toBeGreaterThan(0);
  });

  it('switches period and refetches', async () => {
    render(<CurrencySection />);
    await screen.findByTestId('fx-total-currency');
    fireEvent.click(screen.getByTestId('fx-period-ytd'));
    await waitFor(() => expect(apiMocks.getFxEffect).toHaveBeenCalledWith('ytd', 'account'));
    expect(screen.getByTestId('fx-period-ytd')).toHaveAttribute('aria-selected', 'true');
  });

  it('states the QDII exclusion and a reconciliation gap above 1 yuan', async () => {
    apiMocks.getFxEffect.mockResolvedValue(effect({
      not_included: { value: 50000, asset_count: 3 },
      reconciliation: { bridge_fx: 100, exact_groups_currency_effect: -100, rate_source_difference: 0, difference: 5 },
      problems: ['mixed_valuation_rates'],
    }));
    render(<CurrencySection />);
    // The gap above ¥1 stays a visible warning; the QDII exclusion and the rate problem are tips.
    expect(await screen.findByTestId('fx-reconciliation')).toHaveTextContent('more than ¥1');
    expect(screen.queryByTestId('fx-not-included')).toBeNull();
    expect(screen.queryByTestId('fx-problem')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Not included/ }));
    expect(screen.getByTestId('fx-not-included')).toHaveTextContent('3 funds');
    fireEvent.click(screen.getByRole('button', { name: /different rates/ }));
    expect(screen.getByTestId('fx-problem')).toHaveTextContent('different rates');
  });

  it('keeps a passing reconciliation check out of sight, inside the rate tip', async () => {
    apiMocks.getFxEffect.mockResolvedValue(effect({
      reconciliation: { bridge_fx: 100, exact_groups_currency_effect: -100, rate_source_difference: 0, difference: 0.08 },
    }));
    render(<CurrencySection />);
    await screen.findByTestId('fx-total-currency');
    expect(screen.queryByTestId('fx-reconciliation')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Check against the lifetime FX line/ }));
    expect(screen.getByTestId('fx-reconciliation')).toHaveTextContent('gap');
  });

  it('puts unknown months behind a tip and keeps workbook-rate flags visible', async () => {
    apiMocks.getFxEffectSeries.mockResolvedValue(series([
      month('2026-08', { currency_effect: null }),
      month('2026-09', { rate_diff_pct: 0.6, rate_diff_flag: true }),
      month('2026-10', { partial: true }),
    ]));
    render(<CurrencySection />);
    // Unknown months are an ⓘ beside the chart title (the owner, 2026-11-20); the workbook flag stays a warning.
    expect(await screen.findByRole('button', { name: /2026-08/ })).toBeInTheDocument();
    expect(screen.getByTestId('fx-unknown-months')).toBeInTheDocument();
    expect(screen.getByTestId('fx-workbook-flag')).toHaveTextContent('2026-09 (+0.60%)');
  });

  it('shows the error when the request fails', async () => {
    apiMocks.getFxEffect.mockRejectedValue(new Error('Failed to fetch the currency effect'));
    render(<CurrencySection />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to fetch the currency effect');
  });
});
