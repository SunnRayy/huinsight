/**
 * A USD session end to end (use-money.md U11.1, session 6-5): real CurrencyProvider, real authFetch and the real
 * API functions over a stubbed `window.fetch`. Every request after the settings GET carries `currency=USD`; a body
 * value is printed as served, to the unit (no division in the frontend). Bodies are synthetic.
 */
import React, { useEffect, useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { CurrencyProvider, useCurrency } from '../src/context/useCurrency';
import { setRequestCurrency } from '../src/services/reportingCurrency';
import { api } from '../src/services/api';
import { servedOf } from '../src/services/servedCurrency';
import { useMoney } from '../src/utils/useMoney';
import type { KPI, PerformanceReturns } from '../src/services/api';

const SETTING = { reporting_currency: 'USD', stored: 'USD', requested_from: 'profile', supported: ['CNY', 'USD'], usd_rate_available: true };
const calls: string[] = [];

function json(body: unknown, currency: 'CNY' | 'USD' = 'USD'): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json', 'X-Reporting-Currency': currency } });
}

const Page: React.FC = () => {
  const { currency } = useCurrency();
  const [kpi, setKpi] = useState<KPI | null>(null);
  const [ret, setRet] = useState<PerformanceReturns | null>(null);
  useEffect(() => {
    if (currency !== 'USD') return; // pages mount before the GET answers; refetch once it has
    api.getKPI().then(setKpi).catch(() => {});
    api.getReturns('all_time').then(setRet).catch(() => {});
  }, [currency]);
  const kpiMoney = useMoney(servedOf(kpi));
  const retMoney = useMoney(servedOf(ret));
  return (
    <div>
      <span data-testid="nw">{kpi ? kpiMoney.str(kpi.net_worth) : ''}</span>
      <span data-testid="gain">{ret ? retMoney.str((ret as unknown as { total_gain: number }).total_gain) : ''}</span>
    </div>
  );
};

beforeEach(() => {
  calls.length = 0;
  window.localStorage.clear();
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    calls.push(String(url));
    if (String(url).includes('/settings/reporting-currency')) return json(SETTING);
    if (String(url).includes('/market/fx-rate')) return json({ pair: 'USD/CNY', rate: 7.2, as_of: '2026-11-20', stale: false });
    if (String(url).includes('/dashboard/kpi')) return json({ net_worth: 1_234_567, pnl_24h: null, market_pulse: null, market_pulse_sentiment: null });
    if (String(url).includes('/performance/returns')) return json({ total_gain: 8_765 });
    return json({});
  }));
});
afterEach(() => { vi.unstubAllGlobals(); setRequestCurrency(null); });

describe('a USD session', () => {
  it('sends currency=USD on every request after the settings GET and prints served figures as served', async () => {
    render(<CurrencyProvider><Page /></CurrencyProvider>);
    await waitFor(() => expect(screen.getByTestId('nw').textContent).toBe('$1,234,567'));
    await waitFor(() => expect(screen.getByTestId('gain').textContent).toBe('$8,765'));
    const data = calls.filter((u) => u.includes('/dashboard/kpi') || u.includes('/performance/returns'));
    expect(data).toHaveLength(2);
    for (const u of data) expect(u).toMatch(/[?&]currency=USD(&|$)/);
    // 1,234,567 / 7.2 would be 171,467: the page never divides
    expect(screen.getByTestId('nw').textContent).not.toContain('171,467');
  });
});
