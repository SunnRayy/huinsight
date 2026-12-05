/**
 * The reporting-currency switch (use-money.md U3): the choice lives on the server, the carry-over writes once,
 * a switch bumps `switchEpoch` (App remounts the pages), a failure leaves the state alone.
 */
import React from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CurrencyProvider, useCurrency } from '../src/context/useCurrency';
import { getRequestCurrency, setRequestCurrency } from '../src/services/reportingCurrency';

const authFetchMock = vi.fn();
vi.mock('../src/services/authFetch', () => ({
  authFetch: (...args: unknown[]) => authFetchMock(...args),
  getAuthToken: () => 'test-token',
  createAuthSSE: vi.fn(),
}));

type Setting = { reporting_currency: 'CNY' | 'USD'; stored: 'CNY' | 'USD' | null; usd_rate_available: boolean };
const setting = (over: Partial<Setting> = {}): Setting => ({ reporting_currency: 'CNY', stored: null, usd_rate_available: true, ...over });

/** Settings GET/PUT answer from `state`; /market/fx-rate answers a rate. PUT: ok unless `putFails`. */
function mockServer(state: { setting: Setting; putFails?: boolean }) {
  authFetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
    if (String(url).includes('/settings/reporting-currency')) {
      if (init?.method === 'PUT') {
        if (state.putFails) return { ok: false, status: 500, json: async () => ({}) };
        const code = JSON.parse(String(init.body)).reporting_currency;
        state.setting = { ...state.setting, reporting_currency: code, stored: code };
      }
      return { ok: true, json: async () => state.setting };
    }
    return { ok: true, json: async () => ({ rate: 7.2, as_of: '2026-11-20', stale: false }) };
  });
}
const puts = () => authFetchMock.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === 'PUT');

let ctx: ReturnType<typeof useCurrency>;
const Probe: React.FC = () => {
  ctx = useCurrency();
  return (
    <div>
      <span data-testid="currency">{ctx.currency}</span>
      <span data-testid="epoch">{ctx.switchEpoch}</span>
      <span data-testid="error">{ctx.switchError ?? ''}</span>
      <span data-testid="usd">{String(ctx.usdAvailable)}</span>
    </div>
  );
};
const mount = () => render(<CurrencyProvider><Probe /></CurrencyProvider>);

beforeEach(() => { window.localStorage.clear(); authFetchMock.mockReset(); });
afterEach(() => { vi.clearAllMocks(); setRequestCurrency(null); });

describe('start-up', () => {
  it('reads GET /settings/reporting-currency and takes the stored currency', async () => {
    mockServer({ setting: setting({ reporting_currency: 'USD', stored: 'USD' }) });
    mount();
    await waitFor(() => expect(screen.getByTestId('currency').textContent).toBe('USD'));
    expect(authFetchMock.mock.calls.some(([u]) => String(u).endsWith('/settings/reporting-currency'))).toBe(true);
    expect(puts()).toHaveLength(0);
    expect(screen.getByTestId('epoch').textContent).toBe('0'); // the start-up read does not remount anything
  });

  it('carries a legacy localStorage USD over once when the profile is empty, then removes the key', async () => {
    window.localStorage.setItem('uis-reporting-currency', 'USD');
    mockServer({ setting: setting() });
    mount();
    await waitFor(() => expect(screen.getByTestId('currency').textContent).toBe('USD'));
    expect(puts()).toHaveLength(1);
    expect(JSON.parse(String((puts()[0][1] as RequestInit).body))).toEqual({ reporting_currency: 'USD' });
    expect(window.localStorage.getItem('uis-reporting-currency')).toBeNull();
    // Pages that fetched before the carry-over PUT were served the empty profile (CNY): they remount once.
    await waitFor(() => expect(screen.getByTestId('epoch').textContent).toBe('1'));
  });

  it('a failed carry-over PUT changes nothing and does not remount', async () => {
    window.localStorage.setItem('uis-reporting-currency', 'USD');
    mockServer({ setting: setting(), putFails: true });
    mount();
    await waitFor(() => expect(window.localStorage.getItem('uis-reporting-currency')).toBeNull());
    expect(screen.getByTestId('currency').textContent).toBe('CNY');
    expect(screen.getByTestId('epoch').textContent).toBe('0');
  });

  it('does not overwrite a stored choice with the legacy key, but still removes it', async () => {
    window.localStorage.setItem('uis-reporting-currency', 'USD');
    mockServer({ setting: setting({ reporting_currency: 'CNY', stored: 'CNY' }) });
    mount();
    await waitFor(() => expect(window.localStorage.getItem('uis-reporting-currency')).toBeNull());
    expect(puts()).toHaveLength(0);
    expect(screen.getByTestId('currency').textContent).toBe('CNY');
  });

  it('removes the key even when the settings call fails, and never writes it again', async () => {
    window.localStorage.setItem('uis-reporting-currency', 'USD');
    authFetchMock.mockRejectedValue(new Error('offline'));
    mount();
    await waitFor(() => expect(window.localStorage.getItem('uis-reporting-currency')).toBeNull());
    await waitFor(() => expect(screen.getByTestId('usd').textContent).toBe('false'));
    await act(async () => { await ctx.setCurrency('CNY'); });
    expect(window.localStorage.getItem('uis-reporting-currency')).toBeNull();
  });
});

describe('switching', () => {
  it('PUTs the choice, then updates the currency and bumps the epoch', async () => {
    mockServer({ setting: setting({ reporting_currency: 'CNY', stored: 'CNY' }) });
    mount();
    await waitFor(() => expect(screen.getByTestId('usd').textContent).toBe('true'));
    await act(async () => { await ctx.setCurrency('USD'); });
    expect(puts()).toHaveLength(1);
    expect(screen.getByTestId('currency').textContent).toBe('USD');
    expect(screen.getByTestId('epoch').textContent).toBe('1');
    await act(async () => { await ctx.setCurrency('CNY'); });
    expect(screen.getByTestId('epoch').textContent).toBe('2');
    expect(window.localStorage.getItem('uis-reporting-currency')).toBeNull();
  });

  it('sets the request currency after the GET and after each PUT; a failed PUT leaves it alone', async () => {
    const state = { setting: setting({ reporting_currency: 'CNY', stored: 'CNY' }), putFails: false };
    mockServer(state);
    mount();
    await waitFor(() => expect(getRequestCurrency()).toBe('CNY'));
    await act(async () => { await ctx.setCurrency('USD'); });
    expect(getRequestCurrency()).toBe('USD');
    state.putFails = true;
    await act(async () => { await ctx.setCurrency('CNY'); });
    expect(getRequestCurrency()).toBe('USD');
  });

  it('a failed PUT leaves the state alone and sets switchError', async () => {
    const state = { setting: setting({ reporting_currency: 'CNY', stored: 'CNY' }), putFails: true };
    mockServer(state);
    mount();
    await waitFor(() => expect(screen.getByTestId('usd').textContent).toBe('true'));
    await act(async () => { await ctx.setCurrency('USD'); });
    expect(screen.getByTestId('currency').textContent).toBe('CNY');
    expect(screen.getByTestId('epoch').textContent).toBe('0');
    expect(screen.getByTestId('error').textContent).toMatch(/Could not change the currency/);
  });

  it('USD is disabled while no rate is stored: no PUT is sent', async () => {
    mockServer({ setting: setting({ usd_rate_available: false }) });
    mount();
    await waitFor(() => expect(screen.getByTestId('usd').textContent).toBe('false'));
    await act(async () => { await ctx.setCurrency('USD'); });
    expect(puts()).toHaveLength(0);
    expect(screen.getByTestId('currency').textContent).toBe('CNY');
  });
});
