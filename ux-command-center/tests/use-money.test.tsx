/**
 * useMoney (use-money.md U2): CNY output byte-identical to the formatters it replaces, USD gets `$`,
 * unknown is `—` with a reason, never 0.
 */
import React from 'react';
import { act, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import i18n from '../src/i18n';
import { render } from '../test-utils';
import { CNY_UNKNOWN, STORED_CNY, type Served } from '../src/services/servedCurrency';
import { useMoney, useNativeMoney, type Money } from '../src/utils/useMoney';
import { formatMoneyStr, symbolFor } from '../src/utils/formatMoney';

// CurrencyProvider (in test-utils' render) fetches on mount; keep it pending so no state update lands mid-test.
vi.mock('../src/services/authFetch', () => ({
  authFetch: () => new Promise(() => {}),
  getAuthToken: () => 'test-token',
  createAuthSSE: vi.fn(),
}));

const USD: Served = { ...CNY_UNKNOWN, currency: 'USD', known: true };
const VALUES = [0, 5, 999, 1234, -1234, 9013.37, 10_000, 1_234_567.89, -98_765_432.1, 2_500_000_000];

let captured: Money;
const Probe: React.FC<{ served: Served }> = ({ served }) => {
  captured = useMoney(served);
  return null;
};
const nativeProbe = { fn: null as unknown as ReturnType<typeof useNativeMoney> };
const NativeProbe: React.FC = () => {
  nativeProbe.fn = useNativeMoney();
  return null;
};

async function inLang(lang: 'en' | 'zh-CN', fn: () => void) {
  await act(async () => { await i18n.changeLanguage(lang); });
  fn();
}

describe.each(['en', 'zh-CN'] as const)('CNY output is byte-identical to the old formatters (%s)', (lang) => {
  it('inline style equals the old formatCNY (decimals 0 and 2)', async () => {
    await inLang(lang, () => {
      render(<Probe served={CNY_UNKNOWN} />);
      for (const v of VALUES) {
        for (const d of [0, 2]) {
          // the deleted `formatCNY` body (format.tsx, WS-6 6-5): formatMoneyStr with the default symbol
          expect(captured.str(v, { decimals: d })).toBe(formatMoneyStr(v, lang, { decimals: d }));
        }
      }
    });
  });

  it('prefix + compact style equals the old makeFmtCNY (the Dashboard formatter)', async () => {
    await inLang(lang, () => {
      render(<Probe served={CNY_UNKNOWN} />);
      // the deleted `makeFmtCNY((v) => v, '¥', lang)` body (HeroKpis, WS-6 6-5)
      const old = (n: number, o: { signed?: boolean; compact?: boolean } = {}) =>
        formatMoneyStr(n, lang, { compact: o.compact ?? true, signed: o.signed ?? false, symbol: '¥', signStyle: 'prefix' });
      for (const v of VALUES) {
        for (const signed of [false, true]) {
          expect(captured.str(v, { compact: true, signed, signStyle: 'prefix' })).toBe(old(v, { signed }));
        }
        expect(captured.str(v, { signStyle: 'prefix', compact: false })).toBe(old(v, { compact: false }));
      }
    });
  });

  it('axis equals the old Net Worth Trend axis (symbol + compact, one decimal)', async () => {
    await inLang(lang, () => {
      render(<Probe served={CNY_UNKNOWN} />);
      const fmt = new Intl.NumberFormat(lang === 'zh-CN' ? 'zh-CN' : 'en-US', { notation: 'compact', maximumFractionDigits: 1 });
      for (const v of [300_000, 3_000_000, 12_345_678]) expect(captured.axis(v)).toBe(`¥${fmt.format(v)}`);
    });
  });
});

describe('USD and the served-currency properties', () => {
  it('uses $ for a USD response and the same number system', () => {
    render(<Probe served={USD} />);
    expect(captured.symbol).toBe('$');
    expect(captured.str(1234)).toBe('$1,234');
    expect(captured.str(-1234, { signStyle: 'prefix' })).toBe('−$1,234');
    expect(captured.axis(3_000_000)).toBe('$3M');
    expect(captured.currencyName).toBe('USD');
    expect(captured.inTerms).toBe('in USD terms');
  });

  it('is CNY with no label for stored records and the CNY view', () => {
    render(<Probe served={STORED_CNY} />);
    expect(captured.symbol).toBe('¥');
    expect(captured.inTerms).toBeNull();
  });

  it('names the currency in Chinese', async () => {
    await inLang('zh-CN', () => {
      render(<Probe served={USD} />);
      expect(captured.currencyName).toBe('美元');
      expect(captured.inTerms).toBe('按美元计');
    });
  });
});

describe('unknown is a dash with a reason, never zero', () => {
  it('str gives — for null, undefined and NaN', () => {
    render(<Probe served={USD} />);
    for (const v of [null, undefined, NaN]) expect(captured.str(v)).toBe('—');
  });

  it('node renders — and the reason text as the tooltip (and never $0 / ¥0)', () => {
    const Cell: React.FC = () => {
      const m = useMoney(USD);
      return <div data-testid="cell">{m.node(null, 'missing_rate')}</div>;
    };
    render(<Cell />);
    const cell = screen.getByTestId('cell');
    expect(cell.textContent).toContain('—');
    expect(cell.textContent).not.toMatch(/[$¥]0|NaN/);
    expect(cell.querySelector('[data-reason="missing_rate"]')).not.toBeNull();
    expect(cell.querySelector('button')?.getAttribute('aria-label')).toBe('No exchange rate is stored for this date.');
  });

  it('an unlisted reason falls back to the generic text', () => {
    const Cell: React.FC = () => <div data-testid="cell">{useMoney(USD).node(null, 'something_new')}</div>;
    render(<Cell />);
    expect(screen.getByTestId('cell').querySelector('button')?.getAttribute('aria-label')).toBe('Value unknown.');
  });

  it('a known value is a money-value span', () => {
    const Cell: React.FC = () => <div data-testid="cell">{useMoney(USD).node(1500)}</div>;
    render(<Cell />);
    expect(screen.getByTestId('cell').querySelector('.money-value')?.textContent).toBe('$1,500');
  });
});

describe('useNativeMoney', () => {
  it('uses each row\'s own currency code', () => {
    render(<NativeProbe />);
    expect(nativeProbe.fn(1234, 'USD')).toBe('$1,234');
    expect(nativeProbe.fn(1234, 'CNY')).toBe('¥1,234');
    expect(nativeProbe.fn(1234, 'HKD')).toBe('HK$1,234');
    expect(nativeProbe.fn(1234, 'JPY')).toBe('JPY 1,234');
    expect(nativeProbe.fn(null, 'USD')).toBe('—');
  });

  it('symbolFor handles a missing code', () => {
    expect(symbolFor(null)).toBe('');
  });
});
