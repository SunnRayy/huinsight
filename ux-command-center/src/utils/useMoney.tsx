/**
 * useMoney — the one money formatter bound to a response's served currency
 * (docs/api-specs/use-money.md U2). It formats; it never converts: the figure it is given is
 * already in `served.currency`. The symbol follows the served currency, grouping and compact
 * suffixes follow the UI language (the two axes stay independent, see formatMoney.ts).
 */
import React, { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../context/useLanguage';
import { MoneyValue } from '../../components/MoneyValue';
import { STORED_CNY, type Served } from '../services/servedCurrency';
import { EMPTY_VALUE, formatMoneyStr, intlLocale, symbolFor, type SignStyle } from './formatMoney';

export type UnknownReason = 'missing_rate' | 'missing_native' | 'missing_value' | 'rate_unavailable' | 'computation_failed'
  | 'not_computed' | 'foreign_column_unpaired' | 'ledger_sibling_unpaired' | 'no_snapshot_date'
  | 'column_not_converted' | 'currency_mismatch' | string;

export interface FmtOpts {
  decimals?: number;
  compact?: boolean;
  signed?: boolean;
  /** `'inline'` (default, as `formatCNY`: `¥-1,234`) or `'prefix'` (as the Dashboard: `−¥1,234`). */
  signStyle?: SignStyle;
}

export interface Money {
  served: Served;
  currency: 'CNY' | 'USD';
  symbol: '¥' | '$';
  /** `common:money.currencyName.CNY|USD` ("CNY" / "人民币"). */
  currencyName: string;
  /** null, undefined and NaN are `—`, never 0. */
  str(v: number | null | undefined, o?: FmtOpts): string;
  /** JSX: a `.money-value` span, or `—` with a reason tooltip when unknown. */
  node(v: number | null | undefined, reason?: UnknownReason | null, o?: FmtOpts): React.ReactElement;
  /** Compact chart-axis tick: symbol + locale-compact number, one decimal at most (`$3M`, `¥300万`). */
  axis(v: number): string;
  /** "in USD terms" for currency-dependent percentages; null in the CNY view (owner question O3). */
  inTerms: string | null;
}

export function useMoney(served: Served): Money {
  const { lang } = useLanguage();
  const { t } = useTranslation('common');
  const currency = served.currency;
  return useMemo<Money>(() => {
    const symbol = currency === 'USD' ? '$' : '¥';
    const currencyName = t(`money.currencyName.${currency}`);
    const str = (v: number | null | undefined, o: FmtOpts = {}) => formatMoneyStr(v, lang, { ...o, symbol });
    const axisFmt = new Intl.NumberFormat(intlLocale(lang), { notation: 'compact', maximumFractionDigits: 1 });
    const m: Money = {
      served, currency, symbol, currencyName, str,
      node: (v, reason, o) => (v == null || Number.isNaN(v)
        ? <MoneyValue value={null} reason={reason} money={m} />
        : <MoneyValue value={v} money={m} opts={o} />),
      axis: (v) => `${symbol}${axisFmt.format(v)}`,
      inTerms: currency === 'CNY' ? null : t('money.inTerms', { currency: currencyName }),
    };
    return m;
  }, [served, currency, lang, t]);
}

/** Per-row native amounts: each row's own currency code decides the symbol (`HK$`, `$`, `¥`, `CODE `). */
export function useNativeMoney(): (v: number | null | undefined, code: string | null, o?: FmtOpts) => string {
  const { lang } = useLanguage();
  return (v, code, o = {}) => (v == null || Number.isNaN(v) ? EMPTY_VALUE : formatMoneyStr(v, lang, { ...o, symbol: symbolFor(code) }));
}

/** Formatter for stored CNY records ("CNY by design", U6.2). */
export const useStoredCnyMoney = (): Money => useMoney(STORED_CNY);
