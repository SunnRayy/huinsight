/**
 * Tests for the CurrencyContext/CurrencyProvider rate state and the request currency (use-money.md U3.1, U4).
 *
 * Strategy:
 *   - Mock the authFetch so no real network calls are made.
 *   - Render a minimal wrapper that provides CurrencyContext.
 *   - Verify that an unknown rate stays unknown (no fallback rate: rate null, reason set), that the provider
 *     sets the request currency, and that no divide-by-rate helper is exported.
 */

import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { CurrencyProvider, useCurrency } from '../src/context/useCurrency';
import { getRequestCurrency, setRequestCurrency } from '../src/services/reportingCurrency';
import * as formatModule from '../src/utils/format';

// ── authFetch mock ─────────────────────────────────────────────────────────
// We mock the module so CurrencyProvider's fetch doesn't hit a real server.
const authFetchMock = vi.fn();
vi.mock('../src/services/authFetch', () => ({
  authFetch: (...args: unknown[]) => authFetchMock(...args),
  getAuthToken: () => 'test-token',
  createAuthSSE: vi.fn(),
}));

// ── Helper components ──────────────────────────────────────────────────────

/** Shows the current currency state for assertion. */
const CurrencyState: React.FC = () => {
  const { currency, usdCnyRate, rateStatus, rateUnavailableReason } = useCurrency();
  return (
    <div>
      <span data-testid="currency">{currency}</span>
      <span data-testid="rate">{usdCnyRate == null ? 'unknown' : usdCnyRate}</span>
      <span data-testid="status">{rateStatus}</span>
      <span data-testid="reason">{rateUnavailableReason ?? ''}</span>
    </div>
  );
};

/** Route by URL: the settings GET answers `setting`, /market/fx-rate answers `rate`. */
const mockServer = (setting: Record<string, unknown>, rate: Record<string, unknown> = { pair: 'USD/CNY', rate: 7.2, as_of: null }) =>
  authFetchMock.mockImplementation(async (url: string) => ({
    ok: true,
    json: async () => (String(url).includes('/settings/reporting-currency') ? setting : rate),
  }));
const USD_PROFILE = { reporting_currency: 'USD', stored: 'USD', requested_from: 'profile', supported: ['CNY', 'USD'], usd_rate_available: true };

const renderInProvider = (ui: React.ReactElement) =>
  render(<CurrencyProvider>{ui}</CurrencyProvider>);

// Note: localStorage is already mocked globally by vitest.setup.ts.
// We just need to clear it and set up authFetch before each test.
beforeEach(() => {
  window.localStorage.clear();
  authFetchMock.mockResolvedValue({
    ok: true,
    json: async () => ({ pair: 'USD/CNY', rate: 7.2, as_of: null }),
  });
});

afterEach(() => {
  vi.clearAllMocks();
});

// ── Tests ──────────────────────────────────────────────────────────────────

describe('CurrencyProvider — defaults', () => {
  it('has no rate before the fetch resolves (no default rate)', () => {
    authFetchMock.mockReturnValue(new Promise(() => {}));
    renderInProvider(<CurrencyState />);
    expect(screen.getByTestId('currency').textContent).toBe('CNY');
    expect(screen.getByTestId('rate').textContent).toBe('unknown');
    expect(screen.getByTestId('status').textContent).toBe('loading');
  });

  it('a stored USD preference is not effective until a rate is known', async () => {
    window.localStorage.setItem('uis-reporting-currency', 'USD');
    authFetchMock.mockReturnValue(new Promise(() => {}));
    renderInProvider(<CurrencyState />);
    expect(screen.getByTestId('currency').textContent).toBe('CNY');
  });

  it('applies the profile\'s stored USD once the settings answer (the choice lives on the server)', async () => {
    mockServer(USD_PROFILE);
    renderInProvider(<CurrencyState />);
    await waitFor(() => expect(screen.getByTestId('currency').textContent).toBe('USD'));
  });

  it('updates rate from API response', async () => {
    renderInProvider(<CurrencyState />);
    await waitFor(() => expect(screen.getByTestId('rate').textContent).toBe('7.2'));
    expect(screen.getByTestId('status').textContent).toBe('ok');
  });

  it('stays unknown with a reason when the fetch fails', async () => {
    authFetchMock.mockRejectedValue(new Error('network error'));
    renderInProvider(<CurrencyState />);
    await waitFor(() => {
      expect(screen.getByTestId('rate').textContent).toBe('unknown');
      expect(screen.getByTestId('status').textContent).toBe('unavailable');
      expect(screen.getByTestId('reason').textContent).toBe('request_failed');
    });
  });

  it('shows the API reason when the stored rate is null', async () => {
    authFetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({ pair: 'USD/CNY', rate: null, as_of: null, reason: 'no_rate_stored' }),
    });
    renderInProvider(<CurrencyState />);
    await waitFor(() => expect(screen.getByTestId('reason').textContent).toBe('no_rate_stored'));
    expect(screen.getByTestId('rate').textContent).toBe('unknown');
  });
});

describe('the divide-by-rate path is gone (U4)', () => {
  it('format.tsx and the context export no converter', () => {
    for (const name of ['useFormatCurrency', 'useFormatCurrencyStr', 'formatCNY']) {
      expect((formatModule as Record<string, unknown>)[name]).toBeUndefined();
    }
    let ctx: Record<string, unknown> = {};
    const Grab: React.FC = () => { ctx = useCurrency() as unknown as Record<string, unknown>; return null; };
    renderInProvider(<Grab />);
    expect(ctx.convertFromCNY).toBeUndefined();
    expect(ctx.currencySymbol).toBeUndefined();
  });
});

describe('the request currency (U3.1)', () => {
  afterEach(() => setRequestCurrency(null));

  it('is set from the settings GET, so requests carry currency=', async () => {
    mockServer(USD_PROFILE);
    renderInProvider(<CurrencyState />);
    await waitFor(() => expect(getRequestCurrency()).toBe('USD'));
  });

  it('stays unset when the settings GET fails', async () => {
    authFetchMock.mockRejectedValue(new Error('no network'));
    renderInProvider(<CurrencyState />);
    await waitFor(() => expect(authFetchMock).toHaveBeenCalled());
    expect(getRequestCurrency()).toBeNull();
  });
});

describe('FxRateAPI — client shape', () => {
  it('calls /api/market/fx-rate and returns the parsed shape', async () => {
    const { FxRateAPI } = await import('../src/services/api/market');
    authFetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({ pair: 'USD/CNY', rate: 7.25, as_of: '2026-06-19T00:00:00Z' }),
    });
    const result = await FxRateAPI.get();
    expect(result.pair).toBe('USD/CNY');
    expect(result.rate).toBe(7.25);
    expect(result.as_of).toBe('2026-06-19T00:00:00Z');
    expect(authFetchMock).toHaveBeenCalledWith('/api/market/fx-rate');
  });

  it('throws when response is not ok', async () => {
    const { FxRateAPI } = await import('../src/services/api/market');
    authFetchMock.mockResolvedValue({ ok: false });
    await expect(FxRateAPI.get()).rejects.toThrow('Failed to fetch FX rate');
  });
});
