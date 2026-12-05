import { describe, it, expect } from 'vitest';
import { render, screen } from '../../test-utils';
import { HeroKpis } from './HeroKpis';
import type { KPI, PriceFreshness } from '../../src/services/api';

const kpi = (price_freshness: PriceFreshness | null): KPI => ({
  net_worth: 1_372_805,
  pnl_24h: null,
  market_pulse: null,
  market_pulse_sentiment: null,
  price_freshness,
});

const renderHero = (freshness: PriceFreshness | null) =>
  render(
    <HeroKpis
      kpi={kpi(freshness)} perfReturns={null} marketStatus={null} cashFlow={null}
      sparkData={[]} delta30d={-1_004_598} pct30d={-42.3} sinceLabel="Jun 2026"
    />,
  );

describe('HeroKpis price freshness', () => {
  it('marks the headline degraded when the price refresh failed', () => {
    renderHero({ status: 'unpriced', unpriced_share: 1, unpriced_count: 15, holding_count: 15, last_price_at: null });
    expect(screen.getByTestId('net-worth-prices-degraded').textContent).toMatch(/Prices not refreshed — 100%/);
  });

  it('says nothing extra when prices are live', () => {
    renderHero({ status: 'fresh', unpriced_share: 0.06, unpriced_count: 1, holding_count: 15, last_price_at: '2026-09-24T00:00:00' });
    expect(screen.queryByTestId('net-worth-prices-degraded')).toBeNull();
  });

  it('names the real comparison baseline instead of "last month"', () => {
    renderHero(null);
    expect(screen.getByText('VS Jun 2026')).toBeTruthy();
  });
});

describe('HeroKpis currency effect and rate strip', () => {
  const rate = (over: Record<string, unknown> = {}) => ({
    pair: 'USD/CNY', pair_code: 'USDCNY', rate: 6.671, as_of: '2026-11-13', source: 'FRED:DEXCHUS', is_live: false,
    age_days: 1, stale: false, reason: null,
    changes: { '1m': { from_date: '2026-10-13', from_rate: 6.72, change: -0.049, change_pct: -0.73 }, ytd: null, '1y': null },
    ...over,
  });
  const effect = (total: Record<string, unknown>) => ({
    period: 'ytd', from_date: '2025-12-31', to_date: '2026-11-13', reporting_currency: 'CNY',
    rates: {}, total: { method: 'mixed', complete: true, missing: [], reason: null, price_effect: 1000, total_change: 0, currency_effect: -1000, ...total },
    rows: [], not_included: { value: 0, asset_count: 0 }, reconciliation: null, problems: [], computed_at: '',
  });
  const renderFx = (fxRate: unknown, fxEffect: unknown) =>
    render(
      <HeroKpis
        kpi={kpi(null)} perfReturns={null} marketStatus={null} cashFlow={null}
        sparkData={[]} delta30d={null} pct30d={null} sinceLabel="Jun 2026"
        fxRate={fxRate as never} fxEffect={fxEffect as never}
      />,
    );

  it('shows the YTD currency effect and the dated, sourced rate strip', () => {
    renderFx(rate(), effect({}));
    expect(screen.getByTestId('hero-currency-effect-value').textContent).toBe('−¥1.00K');
    expect(screen.getByTestId('fx-rate-strip').textContent).toMatch(/USD\/CNY 6\.6710 · Nov 13/);
    expect(screen.getByTestId('fx-strip-basis').textContent).toBe('official');
    expect(screen.getByTestId('fx-chip-1m').textContent).toMatch(/1M −0\.73%/);
    expect(screen.getByTestId('fx-chip-ytd').textContent).toMatch(/YTD —/);
  });

  it('shows the currency effect and the rate only, no price figure (A9.16)', () => {
    renderFx(rate(), effect({}));
    const card = screen.getByTestId('hero-currency-effect');
    expect(screen.getByTestId('hero-currency-effect-rate').textContent).toMatch(/6\.6710 · Nov 13/);
    expect(card.textContent).not.toMatch(/PRICE|Price/);
    expect(card.textContent?.match(/¥/g)).toHaveLength(1); // the currency effect; price_effect is not shown
  });

  it('shows a null effect as a dash with its reason, and an unknown rate as USD/CNY —', () => {
    renderFx(
      rate({ rate: null, as_of: null, is_live: null, stale: true, reason: 'no_rate_stored', changes: { '1m': null, ytd: null, '1y': null } }),
      effect({ currency_effect: null, price_effect: null, total_change: null, reason: 'missing_rate', complete: false, missing: ['us_brokers'] }),
    );
    expect(screen.getByTestId('hero-currency-effect-value').textContent).toBe('—');
    expect(screen.getByTestId('hero-currency-effect-reason').textContent).toMatch(/No exchange rate/);
    expect(screen.getByTestId('fx-rate-strip').textContent).toMatch(/USD\/CNY —/);
    expect(screen.getByTestId('fx-strip-reason').textContent).toMatch(/No USD\/CNY rate is stored/);
  });

  it('says the request failed when the effect call returns null', () => {
    renderFx(null, null);
    expect(screen.getByTestId('hero-currency-effect-reason').textContent).toMatch(/request failed/i);
    expect(screen.getByTestId('fx-strip-reason').textContent).toMatch(/request failed/i);
  });
});
