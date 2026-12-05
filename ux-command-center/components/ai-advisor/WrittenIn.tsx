import React from 'react';
import { useTranslation } from 'react-i18next';
import type { GoalCurrency, WrittenSource } from '../../src/services/api';
import type { Served } from '../../src/services/servedCurrency';
import { ServedCnyNote } from '../ServedCnyNote';

const asCode = (v: unknown): GoalCurrency | null => (v === 'CNY' || v === 'USD' ? v : null);

/**
 * The currency a stored (or just generated) brief, review or analysis was written in, read from the row
 * itself, never from the view currency (use-money.md U6.4, text-outputs-currency.md T11):
 * `written_currency`, else the keys a generation stores beside its config. A row without any is CNY.
 */
export function statedCurrencyOf(row: WrittenSource | null | undefined): GoalCurrency | null {
  return asCode(row?.written_currency)
    ?? asCode(row?.context_config?.reporting_currency)
    ?? asCode(row?.portfolio_context?.reporting_currency);
}

export function writtenCurrencyOf(row: WrittenSource | null | undefined): GoalCurrency {
  return statedCurrencyOf(row) ?? 'CNY';
}

/** "Written in USD" / "以美元撰写" beside a date. The text it labels is shown as written, never converted.
 *  `strict` is for a row that has not been read back from storage (a fresh generation whose response may not
 *  carry the keys yet): it shows nothing rather than guess CNY. A stored row without the keys reads CNY (T11). */
export const WrittenIn: React.FC<{ row: WrittenSource | null | undefined; strict?: boolean; className?: string }> = ({ row, strict, className }) => {
  const { t } = useTranslation('common');
  if (strict && !statedCurrencyOf(row)) return null;
  const currency = writtenCurrencyOf(row);
  return (
    <span data-testid="written-in" data-currency={currency} className={className}>
      {t('money.writtenIn', { currency: t(`money.currencyName.${currency}`) })}
    </span>
  );
};

/**
 * Under a rendered context draft: the amounts in it are in the currency the render response states
 * (`served`, read right after the await). Silent in the CNY view (O3: no "in ... terms" label there);
 * "Shown in CNY" when USD was asked and the server answered CNY (U6.3).
 */
export const ContextCurrencyNote: React.FC<{ served: Served | null }> = ({ served }) => {
  const { t } = useTranslation('common');
  if (!served) return null;
  if (served.requested === 'USD' && served.currency === 'CNY') return <ServedCnyNote served={served} style={{ marginTop: 6 }} />;
  if (served.currency !== 'USD') return null;
  return (
    <p data-testid="context-amounts-in" className="mt-1 text-[11px] text-slate-400">
      {t('money.amountsIn', { currency: t('money.currencyName.USD') })}
    </p>
  );
};
