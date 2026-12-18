/**
 * format.tsx — re-exports and small helpers over `src/utils/formatMoney.ts`.
 *
 * **All formatting logic lives in `formatMoney.ts`**; money is formatted with `useMoney`
 * (`useMoney.tsx`). If you are about to add a rounding rule, a locale pin or a sign convention here,
 * it belongs in `formatMoney.ts` instead.
 */
import i18n, { normalizeLang } from '../i18n';
import { formatPercent, type UiLocale } from './formatMoney';

export {
  formatNumber,
  formatMoneyStr,
  formatPercent,
  formatDate,
  formatTime,
  formatDateTime,
  intlLocale,
  EMPTY_VALUE,
  type UiLocale,
} from './formatMoney';

/**
 * Current UI locale, read from the i18next singleton rather than a hook (non-React helpers and tests).
 * The money formatters are `useMoney` / `useNativeMoney` (src/utils/useMoney.tsx); nothing here converts.
 */
function currentLang(): UiLocale {
  return normalizeLang(i18n.resolvedLanguage ?? i18n.language);
}

/**
 * formatPercentAlreadyScaled — value is ALREADY a percent (14.1 means 14.1%), NOT a 0-1
 * fraction. Unsigned by default, unlike `formatPercent`.
 *
 * Retained as a distinct name because ~20 call sites rely on the unsigned default; see
 * `formatPercent` in `formatMoney.ts` for the full contract and the "1410.0%" bug history.
 */
export function formatPercentAlreadyScaled(
  value: number | null | undefined,
  decimals = 1,
): string {
  if (value == null) return '—';
  return formatPercent(value, { digits: decimals, signed: false, signStyle: 'inline' });
}

/** Locale of the running i18next instance. Exported for tests and non-React helpers. */
export { currentLang };
