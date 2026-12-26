import React from 'react';
import { useTranslation } from 'react-i18next';
import type { FxEffectResponse, FxRateResponse } from '../../src/services/api';
import { CNY_UNKNOWN, servedOf, type Served } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { useLanguage } from '../../src/context/useLanguage';
import { FxAmount } from '../../components/performance/FxAmount';
import { Icon } from '../../components/operations';
import { fxRateBasis, fxReasonKey, formatFxRate, formatRateChange, formatRateDate } from '../../src/utils/fxEffect';

/** undefined = still loading; null = the request failed. */
export type FxLoad<T> = T | null | undefined;

const eyebrowStyle: React.CSSProperties = {
  fontSize: 10, fontWeight: 700, textTransform: 'uppercase' as const,
  letterSpacing: '0.05em', color: 'var(--color-fg-3)',
};
const subLabel: React.CSSProperties = { fontSize: 9, fontWeight: 700, color: 'var(--color-fg-4)', letterSpacing: '0.06em' };

/** Dashboard KPI card: year-to-date currency effect, with the rate and its date (fx-effect.md B, A9.16). */
export const CurrencyEffectCard: React.FC<{ effect: FxLoad<FxEffectResponse>; rate: FxLoad<FxRateResponse>; cardStyle: React.CSSProperties }> = ({ effect, rate, cardStyle }) => {
  const { t } = useTranslation(['portfolio', 'performance']);
  const { lang } = useLanguage();
  const total = effect?.total;
  const money = useMoney(servedOf(effect));
  const reason = effect === null ? 'request_failed' : total?.reason ?? null;
  return (
    <div style={cardStyle} data-testid="hero-currency-effect">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <span style={eyebrowStyle}>{t('portfolio:dashboard.hero.currencyEffect.title')}</span>
        <span style={{ fontSize: 10, fontWeight: 700, padding: '2px 8px', borderRadius: 4, background: 'var(--fill-neutral-soft)', color: 'var(--color-fg-3)' }}>
          {t('portfolio:dashboard.hero.currencyEffect.ytd')}
        </span>
      </div>
      <div style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 24, marginTop: 8, whiteSpace: 'nowrap' }}>
        {effect === undefined
          ? '...'
          : <FxAmount value={total?.currency_effect ?? null} reason={reason} compact symbol={money.symbol} testId="hero-currency-effect-value" />}
      </div>
      {effect !== undefined && total?.currency_effect == null && (
        <div style={{ fontSize: 10, color: 'var(--color-fg-4)', marginTop: 6, lineHeight: 1.35 }} data-testid="hero-currency-effect-reason">
          {t(`performance:fxEffect.reasons.${fxReasonKey(reason)}`)}
        </div>
      )}
      {effect && total && !total.complete && total.currency_effect != null && (
        <div style={{ fontSize: 10, color: 'var(--zone-orange-fg)', marginTop: 6 }} data-testid="hero-currency-effect-partial">
          {t('performance:fxEffect.partial', { groups: total.missing.map((k) => t(`performance:fxEffect.groups.${k}`, { defaultValue: k })).join(lang === 'zh-CN' ? '、' : ', ') })}
        </div>
      )}
      {/* Currency effect and the rate only (fx-effect.md A9.16): no price figure on the card. */}
      <div style={{ marginTop: 8 }}>
        <div style={subLabel}>{t('portfolio:dashboard.hero.currencyEffect.rate')}</div>
        <div style={{ fontFamily: 'var(--font-mono)', fontWeight: 500, fontSize: 12, color: 'var(--color-fg-2)', whiteSpace: 'nowrap' }} data-testid="hero-currency-effect-rate">
          {rate?.rate != null ? `${formatFxRate(rate.rate)} · ${formatRateDate(rate.as_of, lang)}` : '—'}
        </div>
      </div>
    </div>
  );
};

/** Rate strip under the KPI row: `USD/CNY 6.6710 · 13 Nov · official`, change chips, display note. */
export const FxRateStrip: React.FC<{ rate: FxLoad<FxRateResponse>; served?: Served }> = ({ rate, served }) => {
  const { t } = useTranslation('portfolio');
  const { lang } = useLanguage();
  const money = useMoney(served ?? CNY_UNKNOWN);
  if (rate === undefined) return null;
  const basis = rate ? fxRateBasis(rate) : 'unknown';
  const unknown = !rate || rate.rate == null;
  const chipKeys = ['1m', 'ytd', '1y'] as const;
  const reasonText = !rate ? t('dashboard.hero.fxStrip.requestFailed') : t(`dashboard.hero.fxStrip.reasons.${rate.reason ?? 'no_rate_stored'}`, { defaultValue: '' });
  return (
    <div data-testid="fx-rate-strip" style={{
      display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 12,
      marginTop: 8, padding: '6px 12px', borderRadius: 8, background: 'var(--fill-neutral-soft)', fontSize: 11,
    }}>
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
        <Icon name="currency_exchange" size={14} color="var(--color-fg-3)" />
        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--color-fg-2)' }}>
          {unknown
            ? t('dashboard.hero.fxStrip.unavailable')
            : `${t('dashboard.hero.fxStrip.pair')} ${formatFxRate(rate!.rate)} · ${formatRateDate(rate!.as_of, lang)}`}
        </span>
      </span>
      {unknown ? (
        <span style={{ fontSize: 10, color: 'var(--zone-orange-fg)' }} data-testid="fx-strip-reason">{reasonText}</span>
      ) : (
        <span style={{
          fontSize: 9, fontWeight: 700, padding: '1px 6px', borderRadius: 4, textTransform: 'uppercase' as const, letterSpacing: '0.04em',
          // Pill tones from the design system: success for a live/official rate, warning when stale.
          background: basis === 'stale' ? 'var(--fill-warning-soft)' : 'var(--fill-success-soft)',
          color: basis === 'stale' ? 'var(--zone-yellow-fg)' : 'var(--zone-green-fg)',
        }} data-testid="fx-strip-basis">
          {basis === 'stale' ? t('dashboard.hero.fxStrip.asOf', { date: formatRateDate(rate!.as_of, lang) }) : t(`dashboard.hero.fxStrip.${basis}`)}
        </span>
      )}
      {!unknown && chipKeys.map((k) => (
        <span key={k} style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--color-fg-3)' }} data-testid={`fx-chip-${k}`}>
          {t(`dashboard.hero.fxStrip.chips.${k}`)} {formatRateChange(rate!.changes?.[k]?.change_pct)}
        </span>
      ))}
      <span style={{ fontSize: 10, color: 'var(--color-fg-4)', fontFamily: 'var(--font-mono)' }}>
        {t('money.amountsIn', { ns: 'common', currency: money.currencyName })}
        {served?.fxBasis === 'config_fallback' ? ` · ${t('money.configuredRate', { ns: 'common' })}` : ''}
      </span>
    </div>
  );
};
