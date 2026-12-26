/** Pieces the D1 table, the Hang Seng cards and the anchor cards share (valuation-d1-engine.md Sections B, E). */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import { formatDate, formatDateTime, formatNumber, formatPercentAlreadyScaled } from '../../src/utils/format';
import type { UiLocale } from '../../src/utils/formatMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { Pill } from '../operations';
import type { AnchorMetric, D1AutoValue, D1LastAttempt, D1ManualValue, D1Reading, D1VetoGate } from './d1Types';

/** Metric names stay in English in both languages. */
export const METRIC_NAME: Record<AnchorMetric, string> = { pb_ratio: 'PB' };
export const MUTED = 'var(--color-fg-4)';
export const captionStyle: React.CSSProperties = { fontSize: 11, lineHeight: 1.5, color: 'var(--color-fg-3)' };
const warningStyle: React.CSSProperties = { ...captionStyle, color: 'var(--zone-yellow-fg)' };

export const pct2 = (value: number | null | undefined) => formatPercentAlreadyScaled(value, 2);
export const num2 = (value: number | null | undefined, lang: UiLocale) => formatNumber(value, lang, { decimals: 2 });
export const dayText = (value: string | null | undefined, lang: UiLocale) => formatDate(value, lang, { dateStyle: 'medium' });
export const timeText = (value: string | null | undefined, lang: UiLocale) => formatDateTime(value, lang);

/** The figure to show: the value in use, else the last one known, which feeds no gate and is shown muted. */
export function shownValue(row: D1Reading): { value: D1AutoValue | D1ManualValue; inUse: boolean } | null {
  const inUse = row.in_use ? row[row.in_use] : null;
  if (inUse) return { value: inUse, inUse: true };
  const last = row.auto ?? row.manual;
  return last ? { value: last, inUse: false } : null;
}

/** Text of a reason or error code. A code this page does not know reads as "internal error", never as the code. */
export function useReason(): (code: string | null | undefined) => string {
  const { t } = useTranslation('valuation');
  return (code) => t(`d1.reason.${code ?? 'internal_error'}`, { defaultValue: t('d1.reason.internal_error') });
}

/** "CSI 500" / "中证500"; the two Hang Seng sources share one index name, so they are told apart by number. */
export function useReadingName(): (row: D1Reading) => string {
  const { t } = useTranslation('valuation');
  const { lang } = useLanguage();
  return (row) => {
    if (row.series_key === 'hsi_official') return t('d1.hsi.shortOfficial');
    if (row.series_key === 'hsi_danjuan') return t('d1.hsi.shortDanjuan');
    return localizedClassName(row.name, row.name_cn, lang);
  };
}

const GATE_TONE = { pass: 'success', vetoed: 'danger', incomplete: 'warning' } as const;

export function GatePill({ gate }: { gate: D1VetoGate }) {
  const { t } = useTranslation('valuation');
  return <Pill tone={GATE_TONE[gate]}>{t(`d1.gate.${gate}`)}</Pill>;
}

export function ExpiredPill({ value }: { value: { is_expired: boolean; age_days: number } }) {
  const { t } = useTranslation('valuation');
  return value.is_expired ? <Pill tone="warning">{t('d1.badge.expired', { days: value.age_days })}</Pill> : null;
}

/** "Re-check", with every reason in the tooltip. The reasons are also spelled out elsewhere in the panel. */
export function RecheckPill({ row, nearPp }: { row: D1Reading; nearPp: number }) {
  const { t } = useTranslation('valuation');
  if (!row.needs_recheck) return null;
  const lines = (shownValue(row)?.value.near_decision_lines ?? []).map((line) => `${line}%`).join(t('d1.listSeparator'));
  const text = {
    near_line: t('d1.nearLineTip', { pp: nearPp, lines }),
    gap_band: t('d1.hsi.gapRecheck'),
    auto_manual_split: t('d1.hsi.splitRecheck'),
  };
  return (
    <span title={row.recheck_reasons.map((reason) => text[reason]).join(' ')} style={{ cursor: 'help', whiteSpace: 'nowrap' }}>
      <Pill tone="warning">{t('d1.badge.recheck')}</Pill>
    </span>
  );
}

/** What went wrong in the last fetch. The values shown are then older than the attempt. */
export function AttemptNote({ attempt }: { attempt: Pick<D1LastAttempt, 'error_code' | 'attempted_at'> & { status: string } }) {
  const { t } = useTranslation('valuation');
  const { lang } = useLanguage();
  const reason = useReason();
  if (attempt.status !== 'failed' && attempt.status !== 'partial') return null;
  const key = attempt.status === 'failed' ? 'd1.lastAttemptFailed' : 'd1.lastAttemptPartial';
  return (
    <div style={warningStyle} title={timeText(attempt.attempted_at, lang)}>{t(key, { reason: reason(attempt.error_code) })}</div>
  );
}

/** A missing figure and why it is missing. */
export function Missing({ why }: { why?: string }) {
  return (
    <span style={{ color: MUTED }}>
      —{why && <span style={{ marginLeft: 6, fontFamily: 'var(--font-sans)', fontSize: 11 }}>{why}</span>}
    </span>
  );
}
