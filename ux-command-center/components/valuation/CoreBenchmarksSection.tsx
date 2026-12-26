import React from 'react';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import { formatNumber } from '../../src/utils/format';
import type { UiLocale } from '../../src/utils/formatMoney';
import { ActionBtn, Notice, Pill } from '../operations';
import { CalendarCheck, HsiSourceTbody } from './CoreBenchmarksParts';
import { D1NearLines } from './D1NearLines';
import {
  AttemptNote, ExpiredPill, GatePill, MUTED, Missing, RecheckPill, captionStyle, dayText, num2, pct2, shownValue,
  useReadingName, useReason,
} from './d1Parts';
import type { D1CsiRow, D1PanelData, D1Reading, D1RefreshTarget, D1SeriesKey } from './d1Types';
import {
  DataSourceCell, PctText, ROW_BG, SectionCard, SignalPill,
  TD, TD_MONO, TD_R, TD_SM, TH, TH_R, findCompanionCsiSnapshot, isD1CsiBenchmarkSnapshot, signalOrDefault,
} from './valuationShared';
import type { ValuationSnapshot } from './valuationShared';

const GROUP_TH_CLS = 'px-4 py-2 text-left text-[11px] font-bold tracking-wide text-slate-600 dark:text-slate-300 bg-slate-50/90 dark:bg-slate-800/50 border-t border-slate-100 dark:border-slate-800';
const GROUP_HSI_TD_CLS = 'px-4 py-2.5 bg-slate-50/90 dark:bg-slate-800/50 border-t border-slate-100 dark:border-slate-800';
const LINKED_BADGE_CLS = 'text-[11px] font-normal text-slate-400 dark:text-slate-500 mt-0.5';
const STALE_NOTE_CLS = 'mt-0.5 text-[10px] font-semibold text-amber-600 dark:text-amber-400';
const FOOTNOTE_CLS = 'text-[10px] text-slate-400 dark:text-slate-500';
const INLINE_STYLE: React.CSSProperties = { display: 'inline-flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' };
const STACK_STYLE: React.CSSProperties = { display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 4 };
const GATE_LABEL_STYLE: React.CSSProperties = { fontSize: 12, fontWeight: 600, color: 'var(--color-fg-2)' };

function formatBenchmarkPe(snap: ValuationSnapshot, lang: UiLocale): string {
  if (snap.asset_class === 'US_BOND_ETF') {
    return snap.sec_yield != null ? `${num2(snap.sec_yield, lang)}%` : '—';
  }
  if (snap.pe_ttm != null) return num2(snap.pe_ttm, lang);
  if (snap.pe_forward != null) return `Fwd ${num2(snap.pe_forward, lang)}`;
  return '—';
}

interface Props {
  panel: D1PanelData | null;
  panelError: string | null;
  snapshots: ValuationSnapshot[];
  disabled: boolean;
  onRetryD1: () => void;
  onFetchAgain: (target: D1RefreshTarget) => void;
  onManual: (row: D1Reading) => void;
  onClearManual: (key: D1SeriesKey) => void;
}

export function CoreBenchmarksSection({
  panel,
  panelError,
  snapshots,
  disabled,
  onRetryD1,
  onFetchAgain,
  onManual,
  onClearManual,
}: Readonly<Props>) {
  const { t } = useTranslation('valuation');
  const { lang } = useLanguage();
  const nameOf = useReadingName();
  const reason = useReason();

  const hasD1Csi = Boolean(panel && panel.csi.length > 0);
  const etfBenchmarkRows = snapshots.filter((s) => s.row_kind === 'holding' && s.asset_class === 'US_ETF');
  const allBenchmarks = [
    ...snapshots.filter((s) => s.row_kind === 'tracked_index'),
    ...etfBenchmarkRows,
  ];
  const otherBenchmarks = hasD1Csi
    ? allBenchmarks.filter((s) => !isD1CsiBenchmarkSnapshot(s))
    : allBenchmarks;

  const readings: D1Reading[] = panel ? [...panel.csi, ...panel.hsi.sources] : [];
  const neverFetched = readings.length > 0
    && readings.every((row) => !row.auto && !row.manual && row.last_attempt.status === 'never');

  const d1Count = panel ? panel.csi.length + panel.hsi.sources.length : 0;
  const totalCount = d1Count + otherBenchmarks.length;
  const nearPp = panel?.method.near_pp ?? 0.1;
  const hsiVetoLine = panel?.method.veto_rules?.hsi.line ?? null;
  const hasNearCsi = Boolean(panel?.csi.some((r) => r.recheck_reasons.includes('near_line')));
  const hasNearHsi = Boolean(panel?.hsi.sources.some((r) => r.recheck_reasons.includes('near_line')));

  const renderDca = (row: D1CsiRow) => {
    if (row.dca_multiplier === 0) return <span className="font-mono text-xs">{t('d1.dca.pause')}</span>;
    if (row.dca_multiplier !== null) return <span className="font-mono text-xs">{t('d1.dca.value', { value: row.dca_multiplier })}</span>;
    if (row.dca_reason === 'short_history') return <span style={captionStyle}>{t('d1.dca.vetoOnly')}</span>;
    return <Missing why={reason('no_usable_value')} />;
  };

  const pausePill = panel
    ? (panel.hsi.dca_pause === null
      ? <Pill tone="warning">{t('d1.hsi.pauseUnknown')}</Pill>
      : panel.hsi.dca_pause
        ? <Pill tone="danger">{t('d1.hsi.pauseYes')}</Pill>
        : <Pill tone="success">{t('d1.hsi.pauseNo')}</Pill>)
    : null;

  return (
    <div data-testid="d1-panel">
      <SectionCard
        title={t('sections.coreBenchmarksTitle')}
        count={totalCount > 0 ? totalCount : undefined}
        hint={t('sections.coreBenchmarksHint')}
      >
        {panelError && (
          <div className="px-5 pt-4 pb-2">
            <Notice tone="danger" action={<ActionBtn disabled={disabled} onClick={onRetryD1}>{t('d1.retry')}</ActionBtn>}>
              {panelError}
            </Notice>
          </div>
        )}

        {panel && neverFetched && (
          <div className="px-5 pt-4 pb-2">
            <Notice tone="info">{t('d1.empty')}</Notice>
          </div>
        )}

        {panel && (hasNearCsi || hasNearHsi) && (
          <div className="pt-4 pb-2 space-y-2">
            <D1NearLines rows={panel.csi} target="csindex" pp={nearPp} disabled={disabled} onFetchAgain={onFetchAgain} />
            <D1NearLines rows={panel.hsi.sources} target="hsi" pp={nearPp} disabled={disabled} onFetchAgain={onFetchAgain} />
          </div>
        )}

        {totalCount > 0 && (
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead>
                <tr className="border-b border-slate-100 dark:border-slate-800">
                  <th className={TH}>{t('benchmarks.cols.index')}</th>
                  <th className={TH_R}>{t('benchmarks.cols.peTtm')}</th>
                  <th className={TH_R}>{t('benchmarks.cols.pb')}</th>
                  <th className={TH_R}>{t('benchmarks.cols.percentile')}</th>
                  <th className={TH}>{t('benchmarks.cols.sample')}</th>
                  <th className={TH}>{t('benchmarks.cols.governance')}</th>
                  <th className={TH}>{t('benchmarks.cols.sourceAsOf')}</th>
                  <th className={TH}>{t('benchmarks.cols.manual')}</th>
                </tr>
              </thead>

              {panel && panel.csi.length > 0 && (
                <tbody data-testid="benchmarks-group-csi">
                  <tr>
                    <th colSpan={8} scope="colgroup" className={GROUP_TH_CLS}>
                      {t('benchmarks.groups.csi')}
                    </th>
                  </tr>
                  {panel.csi.map((row) => {
                    const shown = shownValue(row);
                    const companion = findCompanionCsiSnapshot(row, snapshots);
                    const showManualCell = row.in_use !== 'auto' || Boolean(row.manual);
                    const sourceText = row.is_manual && row.manual ? row.manual.source_label : row.auto?.data_source;
                    return (
                      <tr key={row.series_key} data-testid={`d1-row-${row.series_key}`} className="border-t border-slate-50 dark:border-slate-800/50">
                        <td className={TD}>
                          <div className="font-semibold text-slate-800 dark:text-slate-100">{nameOf(row)}</div>
                          <div className="font-mono text-xs text-slate-400 dark:text-slate-500">{row.code}</div>
                          {companion?.linked_ticker && (
                            <div className={LINKED_BADGE_CLS}>{t('benchmarks.linkedFund', { ticker: companion.linked_ticker })}</div>
                          )}
                        </td>
                        <td className={TD_R}>
                          {shown ? <span style={shown.inUse ? undefined : { color: MUTED }}>{num2(shown.value.pe_ttm, lang)}</span> : <Missing />}
                        </td>
                        <td className={TD_R}>
                          {companion?.pb_ratio != null ? num2(companion.pb_ratio, lang) : '—'}
                        </td>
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
                              {row.is_manual && <Pill tone="primary">{t('d1.badge.manual')}</Pill>}
                              <RecheckPill row={row} nearPp={nearPp} />
                            </span>
                          ) : (
                            <Missing why={reason(row.not_in_use_reason)} />
                          )}
                        </td>
                        <td className={TD_SM}>
                          {row.auto ? (
                            <span style={INLINE_STYLE}>
                              <span className="font-mono whitespace-nowrap">
                                {t('d1.sampleYears', { days: formatNumber(row.auto.sample_count, lang), years: row.auto.actual_years.toFixed(1) })}
                              </span>
                              {row.auto.history_status === 'short_history' && <Pill>{t('d1.badge.shortHistory')}</Pill>}
                            </span>
                          ) : (
                            <Missing />
                          )}
                        </td>
                        <td className={TD}>
                          <span style={INLINE_STYLE}>
                            <GatePill gate={row.veto_gate} />
                            {renderDca(row)}
                          </span>
                        </td>
                        <td className={TD_SM}>
                          <div style={STACK_STYLE}>
                            <span style={INLINE_STYLE}>
                              <span className="font-mono whitespace-nowrap">{dayText(shown?.value.as_of_date, lang)}</span>
                              {shown && <ExpiredPill value={shown.value} />}
                            </span>
                            {sourceText && <span style={captionStyle}>{sourceText}</span>}
                            <AttemptNote attempt={row.last_attempt} />
                          </div>
                        </td>
                        <td className={TD}>
                          {showManualCell ? (
                            <div style={STACK_STYLE}>
                              {row.manual && !row.is_manual && (
                                <span style={captionStyle}>
                                  {t('d1.hsi.manualLine', {
                                    percentile: pct2(row.manual.percentile),
                                    pe: num2(row.manual.pe_ttm, lang),
                                    date: dayText(row.manual.as_of_date, lang),
                                  })}
                                </span>
                              )}
                              {row.manual && !row.is_manual && <ExpiredPill value={row.manual} />}
                              {row.in_use === 'auto' && row.manual && !row.manual.is_expired && (
                                <span style={captionStyle}>{t('d1.manual.standby')}</span>
                              )}
                              <span style={INLINE_STYLE}>
                                {row.in_use !== 'auto' && (
                                  <ActionBtn disabled={disabled} onClick={() => onManual(row)}>
                                    {t(row.manual && !row.manual.is_expired ? 'd1.manual.edit' : 'd1.manual.enter')}
                                  </ActionBtn>
                                )}
                                {row.manual && (
                                  <ActionBtn disabled={disabled} onClick={() => onClearManual(row.series_key)}>
                                    {t('d1.manual.clear')}
                                  </ActionBtn>
                                )}
                              </span>
                            </div>
                          ) : (
                            '—'
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              )}

              {panel && panel.hsi.sources.length > 0 && (
                <>
                  <tbody data-testid="benchmarks-group-hsi-header">
                    <tr>
                      <td colSpan={8} className={GROUP_HSI_TD_CLS}>
                        <div className="flex flex-wrap items-center justify-between gap-3">
                          <span className="text-[11px] font-bold tracking-wide text-slate-600 dark:text-slate-300">
                            {t('benchmarks.groups.hsi')}
                          </span>
                          <div style={{ ...INLINE_STYLE, gap: 16 }}>
                            <span data-testid="d1-hsi-gate" style={INLINE_STYLE}>
                              <span style={GATE_LABEL_STYLE}>{t('d1.cols.gate')}</span>
                              <GatePill gate={panel.hsi.veto_gate} />
                              {panel.hsi.uses_manual && <Pill tone="primary">{t('d1.hsi.usesManual')}</Pill>}
                            </span>
                            <span data-testid="d1-hsi-pause" style={INLINE_STYLE}>
                              <span style={GATE_LABEL_STYLE}>{t('d1.hsi.dcaPause')}</span>
                              {pausePill}
                            </span>
                          </div>
                        </div>
                      </td>
                    </tr>
                  </tbody>
                  {panel.hsi.sources.map((row) => (
                    <React.Fragment key={row.series_key}>
                      <HsiSourceTbody
                        row={row}
                        nearPp={nearPp}
                        vetoLine={hsiVetoLine}
                        disabled={disabled}
                        onManual={onManual}
                        onClearManual={onClearManual}
                      />
                    </React.Fragment>
                  ))}
                </>
              )}

              {otherBenchmarks.length > 0 && (
                <tbody data-testid="benchmarks-group-other">
                  <tr>
                    <th colSpan={8} scope="colgroup" className={GROUP_TH_CLS}>
                      {t('benchmarks.groups.other')}
                    </th>
                  </tr>
                  {otherBenchmarks.map((snap) => {
                    const sig = signalOrDefault(snap.valuation_signal);
                    const rowCls = `border-t border-slate-50 dark:border-slate-800/50 ${ROW_BG[sig] ?? ''}`;
                    return (
                      <tr key={snap.ticker} data-testid={`benchmark-row-${snap.ticker}`} className={rowCls}>
                        <td className={TD_MONO}>
                          <div>{snap.display_name || snap.ticker}</div>
                          {snap.linked_ticker && (
                            <div className={LINKED_BADGE_CLS}>{t('benchmarks.linkedFund', { ticker: snap.linked_ticker })}</div>
                          )}
                        </td>
                        <td className={TD_R}>{formatBenchmarkPe(snap, lang)}</td>
                        <td className={TD_R}>{snap.pb_ratio != null ? num2(snap.pb_ratio, lang) : '—'}</td>
                        <td className={TD_R}><PctText snap={snap} /></td>
                        <td className={TD_SM}>—</td>
                        <td className={TD}><SignalPill signal={snap.valuation_signal} signalBasis={snap.signal_basis} /></td>
                        <td className={TD_SM}>
                          <DataSourceCell source={snap.data_source} />
                          {snap.is_stale && (
                            <div className={STALE_NOTE_CLS}>
                              {t('benchmarks.staleAsOf', { date: snap.snapshot_date.slice(0, 10) })}
                            </div>
                          )}
                        </td>
                        <td className={TD_SM}>—</td>
                      </tr>
                    );
                  })}
                </tbody>
              )}
            </table>
          </div>
        )}

        {panel && <CalendarCheck rows={panel.csi} />}

        <div className="border-t border-slate-100 dark:border-slate-800 px-5 py-2.5 bg-slate-50/60 dark:bg-slate-900/20">
          <p className={FOOTNOTE_CLS}>{t('benchmarks.footnote')}</p>
        </div>
      </SectionCard>
    </div>
  );
}
