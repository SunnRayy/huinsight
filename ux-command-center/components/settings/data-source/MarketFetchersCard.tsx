import React from 'react';
import { useTranslation } from 'react-i18next';
import type { MarketDataProvider } from '../../../src/services/api';
import { fetcherDisplay, marketDisplay, relativeTime, stalenessLabelText } from './dataSourceShared';
import type { DataSourceRegistry } from './useDataSourceRegistry';

/** TABLE 2: Market data fetchers */
export const MarketFetchersCard: React.FC<{ registry: DataSourceRegistry }> = ({ registry }) => {
  const { t } = useTranslation('system');
  const {
    marketData, autoRefreshEnabled, autoRefreshInterval, handleToggleAutoRefresh, marketRefreshing, handleRefreshMarketData,
  } = registry;

  // Providers from the real API — what's actively fetching prices
  const providers: MarketDataProvider[] = marketData?.providers ?? [];
  const stalenessLabel = marketData?.staleness ?? 'never';
  const stalenessCls =
    stalenessLabel === 'fresh' ? 'text-emerald-600 dark:text-emerald-400' :
    stalenessLabel === 'aging' ? 'text-amber-600 dark:text-amber-400' :
    stalenessLabel === 'stale' ? 'text-red-600 dark:text-red-400' :
    'text-slate-400';

  return (
    <div className="mb-6 rounded-xl border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark overflow-hidden shadow-sm">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-border-dark bg-slate-50/50 dark:bg-surface-dark/30">
        <div className="flex items-center gap-2.5">
          <span className="material-symbols-outlined !text-[18px] text-primary">show_chart</span>
          <div>
            <h2 className="text-[13px] font-bold text-slate-900 dark:text-white leading-tight">{t('dataSourceManager.marketPriceFetchers')}</h2>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 font-mono">
              {t('dataSourceManager.builtInFetchers')}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          {/* Auto-refresh toggle */}
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark text-[12px]">
            <span className="text-slate-500 dark:text-slate-400 font-medium">{t('dataSourceManager.autoRefresh')}</span>
            <button
              onClick={() => handleToggleAutoRefresh(!autoRefreshEnabled)}
              className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors focus:outline-none ${autoRefreshEnabled ? 'bg-primary' : 'bg-slate-300 dark:bg-slate-600'}`}
            >
              <span className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow-sm transition-transform ${autoRefreshEnabled ? 'translate-x-[18px]' : 'translate-x-[2px]'}`} />
            </button>
            {autoRefreshEnabled && (
              <span className="text-slate-400 font-mono">{t('dataSourceManager.everyNMinutes', { count: autoRefreshInterval })}</span>
            )}
          </div>
          <button
            onClick={handleRefreshMarketData}
            disabled={marketRefreshing}
            className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-primary text-white text-[12px] font-semibold hover:bg-primary-hover transition-colors disabled:opacity-50 shadow-sm"
          >
            <span className={`material-symbols-outlined !text-[15px] ${marketRefreshing ? 'animate-spin' : ''}`}>
              {marketRefreshing ? 'progress_activity' : 'cloud_sync'}
            </span>
            {t('dataSourceManager.refreshNow')}
          </button>
        </div>
      </div>

      {/* Stats bar */}
      <div className="flex items-center gap-5 px-5 py-2 bg-slate-50/30 dark:bg-surface-dark/10 border-b border-slate-200 dark:border-border-dark text-[11px] font-mono tracking-wider text-slate-500 uppercase">
        <span className="flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
          <span className="material-symbols-outlined !text-[14px] text-slate-400">schedule</span>
          {t('dataSourceManager.lastPriceRefresh')}
          <span className="text-slate-900 dark:text-white font-semibold ml-1">
            {marketData?.last_refresh
              ? relativeTime(t, marketData.last_refresh.timestamp ?? null).rel
              : t('dataSourceManager.never')}
          </span>
        </span>
        <span className="border-l border-slate-200 dark:border-slate-700 pl-5">
          {t('dataSourceManager.symbolsUpdated')}{' '}
          <span className="text-slate-900 dark:text-white font-semibold ml-1">
            {marketData?.last_refresh?.refreshed ?? 0}
          </span>
        </span>
        <span className="border-l border-slate-200 dark:border-slate-700 pl-5">
          {t('dataSourceManager.quoteAge')}{' '}
          <span className={`font-semibold ml-1 ${stalenessCls}`}>
            {stalenessLabelText(t, stalenessLabel)}
          </span>
        </span>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse table-fixed">
          <colgroup>
            <col className="w-[22%]" />
            <col className="w-[38%]" />
            <col className="w-[16%]" />
            <col className="w-[12%]" />
            <col className="w-[12%]" />
          </colgroup>
          <thead>
            <tr className="text-[10px] font-bold text-slate-400 dark:text-slate-500 uppercase tracking-wider border-b border-slate-100 dark:border-slate-800/50">
              <th className="pl-5 pr-2 py-2.5">{t('dataSourceManager.col.fetcher')}</th>
              <th className="px-2 py-2.5">{t('dataSourceManager.col.coverage')}</th>
              <th className="px-2 py-2.5">{t('dataSourceManager.col.status')}</th>
              <th className="px-2 py-2.5 text-center">{t('dataSourceManager.col.market')}</th>
              <th className="px-2 py-2.5 text-right">{t('dataSourceManager.col.assetsTracked')}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800/50">
            {providers.length === 0 ? (
              <tr>
                <td colSpan={5} className="pl-5 pr-2 py-4 text-[12px] text-slate-400 italic">
                  {t('dataSourceManager.noActiveFetchers')}
                </td>
              </tr>
            ) : (
              providers.map((p) => {
                const display = fetcherDisplay(t)[p.fetcher] ?? { name: p.fetcher, coverage: p.market };
                return (
                  <tr key={p.fetcher} className="hover:bg-slate-50/60 dark:hover:bg-slate-800/20 transition-colors">
                    <td className="pl-5 pr-2 py-3">
                      <span className="text-[13px] font-bold text-slate-800 dark:text-slate-100">{display.name}</span>
                    </td>
                    <td className="px-2 py-3">
                      <span className="text-[12px] text-slate-500 dark:text-slate-400">{display.coverage}</span>
                    </td>
                    <td className="px-2 py-3">
                      <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[10px] font-bold tracking-wide uppercase text-emerald-700 bg-emerald-50 dark:bg-emerald-900/20 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-700/40">
                        <span className="w-1.5 h-1.5 rounded-full bg-emerald-500"></span>
                        {t('dataSourceManager.active')}
                      </span>
                    </td>
                    <td className="px-2 py-3 text-center">
                      <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400">
                        {marketDisplay(t)[p.market] ?? p.market}
                      </span>
                    </td>
                    <td className="px-2 py-3 text-right">
                      <span className="text-[13px] font-semibold text-slate-700 dark:text-slate-200 tabular-nums">{p.asset_count}</span>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Footer note */}
      <div className="px-5 py-2.5 border-t border-slate-100 dark:border-slate-800/50 bg-slate-50/30 dark:bg-surface-dark/10">
        <p className="text-[11px] text-slate-400 dark:text-slate-500">
          {t('dataSourceManager.fetchersFooterNote')}
        </p>
      </div>
    </div>
  );
};
