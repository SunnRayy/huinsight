import type { TFunction } from 'i18next';
import type { GoalCurrency } from '../../src/services/api/types';

/**
 * "in USD terms" for a projection return, from the response's `return_currency` (use-money.md U6.1, O3).
 * A USD-terms return is always labelled; a CNY-terms return is labelled only in the USD view (the CNY view
 * stays the unlabelled home view). null when the response says nothing.
 */
export function returnTermsLabel(
    returnCurrency: GoalCurrency | null | undefined,
    viewCurrency: 'CNY' | 'USD',
    t: TFunction,
): string | null {
    if (!returnCurrency) return null;
    if (returnCurrency === 'CNY' && viewCurrency === 'CNY') return null;
    return t('money.inTerms', { ns: 'common', currency: t(`money.currencyName.${returnCurrency}`, { ns: 'common' }) });
}
