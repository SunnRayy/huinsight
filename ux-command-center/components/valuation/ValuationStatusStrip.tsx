import React from 'react';
import { Trans, useTranslation } from 'react-i18next';
import type { MacroData, ValuationSnapshot } from './valuationShared';

const BREADCRUMB_CLS = 'text-[10px] uppercase tracking-widest text-slate-500 dark:text-slate-400 mb-1';
const REFRESH_BTN_CLS = 'px-4 py-2 bg-primary text-white rounded-lg text-sm font-medium hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors flex items-center gap-2 shadow-[0_4px_12px_-4px_rgba(59,130,246,0.5)]';
const EXPORT_BTN_CLS = 'px-4 py-2 bg-white dark:bg-card-dark border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 rounded-lg text-sm font-medium hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 disabled:cursor-not-allowed transition-colors flex items-center gap-2';
const STATUS_DOT_OK = 'mt-1.5 w-2 h-2 rounded-full bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.6)]';
const STATUS_DOT_FAILED = 'mt-1.5 w-2 h-2 rounded-full bg-rose-500';
const FRESHNESS_COL_CLS = 'p-5 flex items-start gap-4 md:w-[30%] border-b md:border-b-0 md:border-r border-slate-100 dark:border-slate-800/50';
const FRESHNESS_TEXT_CLS = 'text-[13px] text-slate-700 dark:text-slate-300';
const SUB_META_CLS = 'text-[11px] text-slate-500 dark:text-slate-400';
const KPI_LABEL_CLS = 'text-[10px] uppercase tracking-wider font-bold text-slate-400 dark:text-slate-500 mb-0.5';
const KPI_SUB_CLS = 'text-[11px] text-slate-400 dark:text-slate-500 mt-0.5';
const FOOTER_STRIP_CLS = 'px-5 py-2.5 bg-slate-50/50 dark:bg-slate-900/20 flex flex-wrap items-center gap-3 text-[10px] font-mono text-slate-400 dark:text-slate-500';

export function ValuationHeader({
  lastRefresh,
  canExport,
  controlsDisabled,
  isRefreshing,
  refreshLabel,
  onExport,
  onRefresh,
}: Readonly<{
  lastRefresh: string | null;
  canExport: boolean;
  controlsDisabled: boolean;
  isRefreshing: boolean;
  refreshLabel: string;
  onExport: () => void;
  onRefresh: () => void;
}>) {
  const { t } = useTranslation('valuation');
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
      <div>
        <div className={BREADCRUMB_CLS}>{t('breadcrumb')}</div>
        <h1 className="text-2xl font-bold text-slate-900 dark:text-white">{t('title')}</h1>
        <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">{t('subtitle')}</p>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {lastRefresh && (
          <span className="text-xs font-mono text-slate-400 dark:text-slate-500">
            {lastRefresh.slice(0, 10)} · {lastRefresh.slice(11, 16)}
          </span>
        )}
        <button type="button" onClick={onExport} disabled={!canExport} className={EXPORT_BTN_CLS}>
          <span className="material-symbols-outlined text-[18px]">download</span>
          {t('export')}
        </button>
        <button type="button" onClick={onRefresh} disabled={controlsDisabled} className={REFRESH_BTN_CLS}>
          <span className="material-symbols-outlined text-[18px]">{isRefreshing ? 'hourglass_empty' : 'sync'}</span>
          {refreshLabel}
        </button>
      </div>
    </div>
  );
}

interface Props {
  snapshots: ValuationSnapshot[];
  snapshotsFailed: boolean;
  macro: MacroData | null;
  lastRefresh: string | null;
}

export function ValuationStatusStrip({
  snapshots,
  snapshotsFailed,
  macro,
  lastRefresh,
}: Readonly<Props>) {
  const { t } = useTranslation('valuation');
  const flaggedHigh = snapshots.filter((s) => s.valuation_signal === 'HIGH');
  // A fallback yield is an assumption, not a reading: the page shows it as unknown (B66).
  const yieldKnown = macro !== null && !macro.fallback_used;
  const highTickers = snapshotsFailed
    ? '—'
    : flaggedHigh.length > 0
      ? flaggedHigh.map((s) => s.ticker).slice(0, 2).join(', ')
      : t('statusBlock.none');
  const runIdVal = lastRefresh ? `${lastRefresh.replace(' ', 'T')}Z` : 'N/A';

  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-card-dark shadow-sm overflow-hidden">
      <div className="flex flex-col md:flex-row md:items-stretch border-b border-slate-100 dark:border-slate-800/50">
        <div className={FRESHNESS_COL_CLS}>
          <div className={snapshotsFailed ? STATUS_DOT_FAILED : STATUS_DOT_OK} />
          <div className="flex flex-col gap-0.5">
            <div className={FRESHNESS_TEXT_CLS}>
              {snapshotsFailed ? t('statusBlock.notLoaded') : (
                <Trans
                  t={t}
                  i18nKey="statusBlock.refreshedItems"
                  values={{ count: snapshots.length }}
                  components={{
                    strong: <strong className="font-semibold text-slate-900 dark:text-white" />,
                    sep: <span className="text-slate-400 mx-1" />,
                    ok: <span className="text-emerald-600 dark:text-emerald-400 font-medium" />,
                  }}
                />
              )}
            </div>
            <div className={SUB_META_CLS}>
              {macro?.fallback_used ? t('statusBlock.oneFallback') : null}
            </div>
          </div>
        </div>

        <div className="flex-1 grid grid-cols-2 divide-x divide-slate-100 dark:divide-slate-800/50">
          <div className="p-4 flex flex-col justify-center">
            <span className={KPI_LABEL_CLS}>{t('statusBlock.us10y')}</span>
            <span className="font-mono text-xl font-bold text-primary">
              {yieldKnown ? `${macro.us10y.toFixed(2)}%` : '—'}
            </span>
            <span className={KPI_SUB_CLS}>
              {yieldKnown
                ? t('statusBlock.rateAdjust', { factor: macro.rate_adjustment_factor.toFixed(3) })
                : t('statusBlock.noYield')}
            </span>
          </div>
          <div className="p-4 flex flex-col justify-center">
            <span className={KPI_LABEL_CLS}>{t('statusBlock.signalsFlagged')}</span>
            <span className="font-mono text-xl font-bold text-amber-600 dark:text-amber-500">
              {snapshotsFailed ? '—' : (
                <>{flaggedHigh.length} <span className="text-slate-400 font-normal text-sm">/ {snapshots.length}</span></>
              )}
            </span>
            <span className={`${KPI_SUB_CLS} truncate`}>
              {t('statusBlock.highTickers', { tickers: highTickers })}
            </span>
          </div>
        </div>
      </div>

      <div className={FOOTER_STRIP_CLS}>
        <span>
          <Trans
            t={t}
            i18nKey="statusBlock.runId"
            values={{ value: runIdVal }}
            components={{ strong: <strong className="font-medium text-slate-500 dark:text-slate-400" /> }}
          />
        </span>
        <div className="w-1 h-1 rounded-full bg-slate-300 dark:bg-slate-700 hidden sm:block" />
        <span>
          <Trans
            t={t}
            i18nKey="statusBlock.cacheAsOf"
            values={{ value: lastRefresh ?? 'N/A' }}
            components={{ strong: <strong className="font-medium text-slate-500 dark:text-slate-400" /> }}
          />
        </span>
        <span className="ml-auto">
          {macro?.usd_cny ? t('statusBlock.usdCny', { rate: macro.usd_cny.toFixed(4) }) : t('statusBlock.usdCnyUnknown')}
        </span>
        <div className="w-1 h-1 rounded-full bg-slate-300 dark:bg-slate-700 hidden sm:block" />
        <span>{t('statusBlock.tzShanghai')}</span>
      </div>
    </div>
  );
}
