import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import { formatNumber } from '../../src/utils/format';
import { ActionBtn, Disclosure, Notice, Pill } from '../operations';
import {
  AttemptNote, ExpiredPill, MUTED, Missing, RecheckPill, captionStyle, dayText, num2, pct2, shownValue,
  useReadingName, useReason,
} from './d1Parts';
import type { D1Calendar, D1CsiRow, D1HsiSource, D1SeriesKey } from './d1Types';
import { TD, TD_MONO, TD_R, TD_SM } from './valuationShared';

const DETAIL_TD_CLS = 'px-4 pb-3 pt-0.5 bg-slate-50/40 dark:bg-slate-900/15';
const INLINE_STYLE: React.CSSProperties = { display: 'inline-flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' };
const STACK_STYLE: React.CSSProperties = { display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 4 };

interface HsiSourceTbodyProps {
  row: D1HsiSource;
  nearPp: number;
  vetoLine: number | null;
  disabled: boolean;
  onManual: (row: D1HsiSource) => void;
  onClearManual: (key: D1SeriesKey) => void;
}

export function HsiSourceTbody({
  row,
  nearPp,
  vetoLine,
  disabled,
  onManual,
  onClearManual,
}: Readonly<HsiSourceTbodyProps>) {
  const { t } = useTranslation('valuation');
  const { lang } = useLanguage();
  const reason = useReason();
  const shown = shownValue(row);
  const { auto, manual } = row;
  const manualIsCurrent = Boolean(manual) && !manual!.is_expired;
  const showManualPill = row.is_manual || (Boolean(shown) && !auto && Boolean(manual));
  const unusable = auto?.unusable_reason
    ?? (row.not_in_use_reason === 'series_gap' || row.not_in_use_reason === 'official_mismatch'
      ? row.not_in_use_reason
      : null);

  const hasAutoCompare = row.in_use === 'manual';
  const hasManualStandby = Boolean(manual && row.in_use !== 'manual' && auto);
  // B73: when the daily feed has been silent too long, source 1 is one official month-end per month.
  const isMonthlySeries = auto?.frequency === 'monthly';
  const hasMonthEnd = isMonthlySeries || auto?.latest_point_source === 'hsi_month_end';
  const hasGap = Boolean(auto && auto.gap_missing_days > 0 && auto.uncertainty_band);
  const hasNoUsable = row.in_use === null && row.not_in_use_reason !== unusable;
  const hasGapRecheck = row.recheck_reasons.includes('gap_band');
  const hasSplitRecheck = row.recheck_reasons.includes('auto_manual_split');
  const hasDetailRow = Boolean(
    hasAutoCompare || hasManualStandby || hasMonthEnd || hasGap || unusable || hasNoUsable || hasGapRecheck || hasSplitRecheck,
  );

  const freqKey = auto
    ? (row.series_key === 'hsi_official' && auto.latest_point_source === 'hsi_month_end'
      ? 'd1.hsi.monthly'
      : `d1.hsi.${auto.frequency}`)
    : null;

  // A monthly series counts months, not days.
  const sampleText = auto && (isMonthlySeries
    ? t('d1.hsi.sampleMonths', { months: formatNumber(auto.sample_count, lang), years: auto.actual_years.toFixed(1) })
    : t('d1.sampleYears', { days: formatNumber(auto.sample_count, lang), years: auto.actual_years.toFixed(1) }));

  const asOfLine = shown
    ? [
        t('d1.hsi.asOf', { date: dayText(shown.value.as_of_date, lang) }),
        row.is_manual && manual ? manual.source_label : null,
        row.is_manual && manual?.notes ? manual.notes : null,
      ].filter(Boolean).join(' · ')
    : null;

  const renderVetoStatus = () => {
    if (row.at_or_above_veto_line === null) return <Missing />;
    if (row.at_or_above_veto_line) {
      return (
        <Pill tone="danger">
          {vetoLine != null ? t('benchmarks.hsiVetoAtOrAboveLine', { line: vetoLine }) : t('benchmarks.hsiVetoAtOrAbove')}
        </Pill>
      );
    }
    return (
      <Pill tone="success">
        {vetoLine != null ? t('benchmarks.hsiVetoBelowLine', { line: vetoLine }) : t('benchmarks.hsiVetoBelow')}
      </Pill>
    );
  };

  return (
    <tbody data-testid={`d1-source-${row.series_key}`} className="border-t border-slate-100 dark:border-slate-800/60">
      <tr>
        <td className={TD_MONO}>
          <div style={INLINE_STYLE}>
            <span>{t(row.series_key === 'hsi_official' ? 'd1.hsi.official' : 'd1.hsi.danjuan')}</span>
            {freqKey && <Pill>{t(freqKey)}</Pill>}
          </div>
        </td>
        <td className={TD_R}>
          {shown ? (
            <span style={shown.inUse ? undefined : { color: MUTED }}>{num2(shown.value.pe_ttm, lang)}</span>
          ) : (
            <Missing />
          )}
        </td>
        <td className={TD_R}>—</td>
        <td className={TD_R}>
          {shown ? (
            <span className="inline-flex items-center justify-end gap-2 flex-wrap">
              <span
                data-testid={`d1-pct-${row.series_key}`}
                data-in-use={shown.inUse}
                style={{ fontWeight: 700, color: shown.inUse ? 'var(--color-fg-1)' : MUTED }}
              >
                {pct2(shown.value.percentile)}
              </span>
              {showManualPill && <Pill tone="primary">{t('d1.badge.manual')}</Pill>}
              <RecheckPill row={row} nearPp={nearPp} />
            </span>
          ) : (
            <Missing />
          )}
        </td>
        <td className={TD_SM}>
          {sampleText ? <span className="font-mono whitespace-nowrap">{sampleText}</span> : <Missing />}
        </td>
        <td className={TD}>{renderVetoStatus()}</td>
        <td className={TD_SM}>
          <div style={STACK_STYLE}>
            {asOfLine ? (
              <span style={INLINE_STYLE}>
                <span>{asOfLine}</span>
                {shown && <ExpiredPill value={shown.value} />}
              </span>
            ) : (
              <span>—</span>
            )}
            <AttemptNote attempt={row.last_attempt} />
          </div>
        </td>
        <td className={TD}>
          <span style={INLINE_STYLE}>
            <ActionBtn icon="edit" disabled={disabled} onClick={() => onManual(row)}>
              {t(manualIsCurrent ? 'd1.manual.edit' : 'd1.manual.enter')}
            </ActionBtn>
            {manual && (
              <ActionBtn disabled={disabled} onClick={() => onClearManual(row.series_key)}>
                {t('d1.manual.clear')}
              </ActionBtn>
            )}
          </span>
        </td>
      </tr>

      {hasDetailRow && (
        <tr>
          <td colSpan={8} className={DETAIL_TD_CLS}>
            <div style={{ display: 'grid', gap: 6 }}>
              {hasAutoCompare && (
                <div data-testid={`d1-auto-${row.series_key}`} style={{ ...captionStyle, ...INLINE_STYLE }}>
                  {auto ? (
                    <>
                      <span>
                        {t('d1.hsi.autoLine', {
                          percentile: pct2(auto.percentile),
                          pe: num2(auto.pe_ttm, lang),
                          date: dayText(auto.as_of_date, lang),
                        })}
                      </span>
                      <ExpiredPill value={auto} />
                    </>
                  ) : (
                    t('d1.hsi.autoNone')
                  )}
                </div>
              )}
              {hasManualStandby && manual && (
                <div data-testid={`d1-manual-${row.series_key}`} style={{ ...captionStyle, ...INLINE_STYLE }}>
                  <span>
                    {t('d1.hsi.manualLine', {
                      percentile: pct2(manual.percentile),
                      pe: num2(manual.pe_ttm, lang),
                      date: dayText(manual.as_of_date, lang),
                    })}
                  </span>
                  <ExpiredPill value={manual} />
                  {row.in_use === 'auto' && manualIsCurrent && <span>{t('d1.manual.standby')}</span>}
                </div>
              )}
              {hasMonthEnd && auto && (
                <div style={captionStyle}>
                  {isMonthlySeries
                    ? t('d1.hsi.monthlySeries', {
                        months: formatNumber(auto.sample_count, lang),
                        years: auto.actual_years.toFixed(1),
                      })
                    : t('d1.hsi.monthEnd')}
                </div>
              )}
              {hasGap && auto && auto.uncertainty_band && (
                <div style={captionStyle}>
                  {t('d1.hsi.gap', {
                    days: auto.gap_missing_days,
                    low: pct2(auto.uncertainty_band[0]),
                    high: pct2(auto.uncertainty_band[1]),
                  })}
                </div>
              )}
              {unusable && <Notice tone="warning">{t('d1.hsi.notUsed', { reason: reason(unusable) })}</Notice>}
              {hasNoUsable && (
                <Notice tone="warning">
                  {t('d1.hsi.noUsable', {
                    days: row.not_in_use_reason === 'auto_expired' ? (auto?.max_age_days ?? row.max_age_days) : row.max_age_days,
                    reason: reason(row.not_in_use_reason),
                  })}
                </Notice>
              )}
              {hasGapRecheck && <Notice tone="warning">{t('d1.hsi.gapRecheck')}</Notice>}
              {hasSplitRecheck && <Notice tone="warning">{t('d1.hsi.splitRecheck')}</Notice>}
            </div>
          </td>
        </tr>
      )}
    </tbody>
  );
}

export function CalendarCheck({ rows }: Readonly<{ rows: D1CsiRow[] }>) {
  const { t } = useTranslation('valuation');
  const { lang } = useLanguage();
  const name = useReadingName();
  const [open, setOpen] = useState(false);
  const checked = rows.flatMap((row) => (row.auto?.calendar ? [{ row, calendar: row.auto.calendar }] : []));
  if (checked.length === 0) return null;

  const dates = (days: string[]) => days.map((day) => dayText(day, lang)).join(t('d1.listSeparator'));
  const findings = (calendar: D1Calendar) => {
    const lines = [];
    if (calendar.dropped_dates.length > 0) lines.push(t('d1.calendar.dropped', { dates: dates(calendar.dropped_dates) }));
    if (calendar.missing_dates.length > 0) lines.push(t('d1.calendar.missing', { dates: dates(calendar.missing_dates) }));
    if (lines.length === 0) lines.push(t('d1.calendar.none'));
    if (calendar.calendar_source === 'csi300_stored') lines.push(t('d1.calendar.stored'));
    if (calendar.calendar_source === 'majority') lines.push(t('d1.calendar.majority'));
    return lines;
  };

  return (
    <div className="border-t border-slate-100 dark:border-slate-800 pb-3">
      <Disclosure open={open} onToggle={() => setOpen((o) => !o)} label={t('d1.calendar.title')} style={{ padding: '12px 20px 0' }} />
      {open && (
        <dl data-testid="d1-calendar" style={{ margin: 0, padding: '8px 20px 0 40px', display: 'grid', gap: 6 }}>
          {checked.map(({ row, calendar }) => (
            <div key={row.series_key} style={{ display: 'flex', flexWrap: 'wrap', gap: '0 12px' }}>
              <dt style={{ ...captionStyle, fontWeight: 600, minWidth: 110 }}>{name(row)}</dt>
              <dd style={{ ...captionStyle, margin: 0, flex: '1 1 240px' }}>
                {findings(calendar).map((line) => <div key={line}>{line}</div>)}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
