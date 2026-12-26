import React from 'react';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import type { RatioBandStatus } from '../ratio/ratioTypes';
import {
  DataSourceCell, PEHist, PctText, ROW_BG, SectionCard, SignalPill,
  TD, TD_MONO, TD_R, TD_SM, TH, TH_R, signalOrDefault,
} from './valuationShared';
import type { ValuationSnapshot } from './valuationShared';

const RATIO_STATUS_PILL: Record<RatioBandStatus, string> = {
  exception_low: 'bg-rose-100 text-rose-700 dark:bg-rose-900/40 dark:text-rose-300',
  exception_high: 'bg-rose-100 text-rose-700 dark:bg-rose-900/40 dark:text-rose-300',
  buy: 'bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300',
  reduce: 'bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300',
  hold: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300',
  unknown: 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400',
};

const DISTORTED_BADGE_CLS = 'ml-1.5 text-[9px] font-bold text-amber-600 dark:text-amber-400 bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-700 px-1 py-0.5 rounded';
const VOO_FWD_CLS = 'mt-0.5 text-[9px] text-slate-400 dark:text-slate-500';
const FOOTNOTE_CLS = 'text-[10px] text-slate-400 dark:text-slate-500';
const SUBSECTION_TITLE_CLS = 'text-[11px] font-bold text-slate-700 dark:text-slate-300';
const SUBSECTION_COUNT_CLS = 'text-[10px] font-medium bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300 px-1.5 py-0.5 rounded';
const SUBSECTION_HINT_CLS = 'text-[10px] text-slate-400 dark:text-slate-500 ml-1';
const RATIO_PILL_BASE = 'inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold';
const UNTRACKED_CHIP_CLS = 'text-[10px] font-mono bg-white dark:bg-card-dark border border-slate-200 dark:border-slate-700 px-2 py-0.5 rounded text-slate-500 dark:text-slate-400 whitespace-nowrap';

interface Props {
  rows: ValuationSnapshot[];
  groupNameCn?: Record<string, string>;
}

export function ValuationHoldingsSection({ rows, groupNameCn = {} }: Readonly<Props>) {
  const { t } = useTranslation(['valuation', 'reports']);
  const { lang } = useLanguage();
  const ratioManaged = rows.filter((r) => r.display_mode === 'band_position');
  const estimable = rows.filter((r) => r.is_estimable && r.display_mode !== 'band_position');
  const nonEstimable = rows.filter((r) => !r.is_estimable && r.display_mode !== 'band_position');

  return (
    <SectionCard
      title={t('sections.holdingsTitle')}
      count={rows.length}
      hint={t('sections.holdingsHint')}
    >
      {rows.length === 0 ? (
        <div className="px-5 py-10 text-center text-sm text-slate-400 dark:text-slate-500">
          {t('holdings.empty')}
        </div>
      ) : (
        <div>
          {estimable.length > 0 && (
            <>
              <div className="overflow-x-auto">
                <table className="min-w-full">
                  <thead>
                    <tr className="border-b border-slate-100 dark:border-slate-800">
                      <th className={TH}>{t('holdings.cols.tickerName')}</th>
                      <th className={TH}>{t('holdings.cols.type')}</th>
                      <th className={TH_R}>{t('holdings.cols.currentValuation')}</th>
                      <th className={TH_R}>{t('holdings.cols.percentile')}</th>
                      <th className={TH}>{t('holdings.cols.signal')}</th>
                      <th className={TH}>{t('holdings.cols.source')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {estimable.map((snap) => {
                      const sig = signalOrDefault(snap.valuation_signal);
                      const isAmznDistorted = snap.ticker === 'AMZN';
                      const isVoo = snap.ticker === 'VOO';
                      const vooFwdNote = isVoo && snap.pe_forward != null
                        ? t('holdings.vooFwdNote', { value: snap.pe_forward.toFixed(1) })
                        : null;
                      const rowCls = `border-t border-slate-50 dark:border-slate-800/50 ${ROW_BG[sig] ?? ''}`;
                      return (
                        <tr key={snap.ticker} className={rowCls}>
                          <td className={TD_MONO}>
                            <span>{snap.display_name || snap.ticker}</span>
                            {isAmznDistorted && (
                              <span className={DISTORTED_BADGE_CLS} title={t('holdings.peTtmDistortedTitle')}>
                                {t('holdings.peTtmDistorted')}
                              </span>
                            )}
                          </td>
                          <td className={TD_SM}>{snap.asset_class}</td>
                          <td className={TD_R}><PEHist snap={snap} /></td>
                          <td className={TD_R}><PctText snap={snap} /></td>
                          <td className={TD}>
                            <SignalPill signal={snap.valuation_signal} signalBasis={snap.signal_basis} />
                            {vooFwdNote && (
                              <div className={VOO_FWD_CLS} title={t('holdings.vooFwdNoteTitle')}>
                                {vooFwdNote}
                              </div>
                            )}
                          </td>
                          <td className={TD_SM}><DataSourceCell source={snap.data_source} /></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div className="border-t border-slate-100 dark:border-slate-800 px-5 py-2.5 bg-slate-50/60 dark:bg-slate-900/20">
                <p className={FOOTNOTE_CLS}>{t('holdings.footnote')}</p>
              </div>
            </>
          )}

          {ratioManaged.length > 0 && (
            <div data-testid="valuation-ratio-managed" className="border-t border-slate-100 dark:border-slate-800 bg-slate-50/40 dark:bg-slate-900/15 px-5 pt-3.5 pb-4">
              <div className="flex items-center gap-2 mb-2.5">
                <span className={SUBSECTION_TITLE_CLS}>{t('ratioManaged.title')}</span>
                <span className={SUBSECTION_COUNT_CLS}>{ratioManaged.length}</span>
                <span className={SUBSECTION_HINT_CLS}>{t('ratioManaged.hint')}</span>
              </div>
              <div className="overflow-x-auto">
                <table className="min-w-full">
                  <thead>
                    <tr className="border-b border-slate-100 dark:border-slate-800">
                      <th className={TH}>{t('holdings.cols.tickerName')}</th>
                      <th className={TH}>{t('ratioManaged.cols.group')}</th>
                      <th className={TH_R}>{t('ratioManaged.cols.groupShare')}</th>
                      <th className={TH_R}>{t('ratioManaged.cols.targetBand')}</th>
                      <th className={TH}>{t('ratioManaged.cols.status')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ratioManaged.map((snap) => {
                      const bp = snap.band_position;
                      const band = bp?.target_band;
                      const st = bp?.status;
                      const stClass = `${RATIO_PILL_BASE} ${st ? RATIO_STATUS_PILL[st] : RATIO_STATUS_PILL.unknown}`;
                      const groupLabel = bp
                        ? (lang === 'zh-CN'
                          ? (bp.group_name_cn || (bp.group_key ? groupNameCn[bp.group_key] : undefined) || bp.group_name)
                          : bp.group_name)
                        : null;
                      return (
                        <tr key={snap.ticker} className="border-t border-slate-50 dark:border-slate-800/50">
                          <td className={TD_MONO}>{snap.display_name || snap.ticker}</td>
                          <td className={TD_SM}>{groupLabel ?? '—'}</td>
                          <td className={TD_R}>
                            {bp?.current_pct != null ? `${bp.current_pct.toFixed(2)}%` : '—'}
                          </td>
                          <td className={TD_R}>
                            {band ? `${band.buy_below_pct.toFixed(2)}–${band.sell_above_pct.toFixed(2)}%` : '—'}
                          </td>
                          <td className={TD}>
                            {st ? (
                              <span className={stClass}>{t(`reports:ratio.status.${st}`)}</span>
                            ) : (
                              <span className="text-xs text-slate-400 dark:text-slate-500">
                                {bp?.status_reason
                                  ? t(`reports:ratio.reason.${bp.status_reason}`, { defaultValue: bp.status_reason })
                                  : t('ratioManaged.ungrouped')}
                              </span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {nonEstimable.length > 0 && (
            <div className="border-t border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/20 px-5 pt-3.5 pb-4">
              <div className="flex items-center gap-2 mb-3">
                <span className={SUBSECTION_TITLE_CLS}>{t('holdings.untracked')}</span>
                <span className={SUBSECTION_COUNT_CLS}>{nonEstimable.length}</span>
                <span className={SUBSECTION_HINT_CLS}>{t('holdings.noValuationSource')}</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {nonEstimable.map((s) => (
                  <span key={s.ticker} className={UNTRACKED_CHIP_CLS}>{s.ticker}</span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </SectionCard>
  );
}
