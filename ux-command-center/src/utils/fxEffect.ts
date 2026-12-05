/**
 * Display helpers for the currency effect (Program DCY, docs/api-specs/fx-effect.md Section B).
 *
 * The effect is an amount in the served currency of its response; the caller passes that
 * currency's symbol (`useMoney(served).symbol`, ¥ when omitted). Positive = gain in that
 * currency. An unknown value is `null` and renders as the em dash; the caller shows the
 * reason next to it (never 0).
 */
import type { FxPriceReason, FxRateResponse } from '../services/api';
import { EMPTY_VALUE, formatDate, formatMoneyStr, formatPercent, type UiLocale } from './formatMoney';

export type FxTone = 'gain' | 'loss' | 'zero' | 'unknown';

export function fxTone(value: number | null | undefined): FxTone {
  if (value == null || Number.isNaN(value)) return 'unknown';
  if (value > 0) return 'gain';
  if (value < 0) return 'loss';
  return 'zero';
}

/** Theme colour for a tone (a loss uses the loss colour; unknown is muted). */
export const FX_TONE_COLOR: Record<FxTone, string> = {
  gain: 'var(--color-success)',
  loss: 'var(--color-danger)',
  zero: 'var(--color-fg-2)',
  unknown: 'var(--color-fg-4)',
};

/** `−¥1,234` / `+¥1,234` / `—` (U+2212 minus; ¥ unless the served currency's `symbol` is given). */
export function formatFxAmount(
  value: number | null | undefined,
  lang: UiLocale,
  opts: { compact?: boolean; decimals?: number; signed?: boolean; symbol?: string } = {},
): string {
  const { compact = false, decimals = 0, signed = true, symbol = '¥' } = opts;
  return formatMoneyStr(value, lang, { symbol, compact, decimals, signed, signStyle: 'prefix' });
}

/** Known reasons with a catalog entry; anything else falls back to `unknown`. */
const KNOWN_REASONS: ReadonlySet<string> = new Set<FxPriceReason | 'request_failed'>([
  'missing_rate', 'missing_native', 'no_previous_sync_snapshot', 'not_configured',
  'period_not_supported', 'not_included', 'balance_only', 'request_failed',
  'start_before_history', 'not_included_unseparable', 'constant_value',
]);

/** i18n key suffix under `fxEffect.reasons.` for a reason (never empty, so a null always explains itself). */
export function fxReasonKey(reason: string | null | undefined): string {
  return reason && KNOWN_REASONS.has(reason) ? reason : 'unknown';
}

export type FxRateBasis = 'live' | 'official' | 'stale' | 'unknown';

/** live / official, or stale (older than the API's staleness limit), or unknown (no rate). */
export function fxRateBasis(rate: Pick<FxRateResponse, 'rate' | 'is_live' | 'stale'>): FxRateBasis {
  if (rate.rate == null) return 'unknown';
  if (rate.stale) return 'stale';
  return rate.is_live ? 'live' : 'official';
}

/** `6.6710` — four decimals, or the em dash when the rate is unknown. */
export function formatFxRate(rate: number | null | undefined): string {
  return rate == null || Number.isNaN(rate) ? EMPTY_VALUE : rate.toFixed(4);
}

/** `13 Nov` / `11月13日` for a YYYY-MM-DD rate date; the em dash when unknown. */
export function formatRateDate(asOf: string | null | undefined, lang: UiLocale): string {
  if (!asOf) return EMPTY_VALUE;
  return formatDate(asOf, lang, { month: 'short', day: 'numeric' });
}

/** `−0.73%`; the em dash for a null change. */
export function formatRateChange(changePct: number | null | undefined): string {
  return formatPercent(changePct, { digits: 2 });
}
