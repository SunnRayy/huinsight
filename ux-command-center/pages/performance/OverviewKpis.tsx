import React from 'react';
import { useTranslation } from 'react-i18next';
import { InfoTip } from '../../components/operations';
import type { DrilldownMetric, PerformanceSummaryResponse } from '../../src/services/api';
import type { Money } from '../../src/utils/useMoney';
import { formatPercent, getColor } from './performanceShared';

interface OverviewKpisProps {
   summary: PerformanceSummaryResponse;
   summaryMoney: Money;
   onDrilldown: (metric: DrilldownMetric) => void;
}

/** KPI Cards (Replaced per Spec) */
export const OverviewKpis: React.FC<OverviewKpisProps> = ({ summary, summaryMoney, onDrilldown }) => {
   const { t } = useTranslation('performance');
   const formatCurrency = (val: number | null | undefined) => summaryMoney.str(val, { decimals: 2 });
   // Shared compact money: K/M in English, 万/亿 in Chinese (was a local "W" suffix in every language).
   const formatCompactMoney = (num: number | null) => summaryMoney.str(num, { compact: true, signStyle: 'prefix' });
   // The effect hint names the two currencies: the one the assets are measured in and the one shown.
   const fxHint = t('overview.fxEffectHint', {
      foreign: t(`money.currencyName.${summaryMoney.currency === 'USD' ? 'CNY' : 'USD'}`, { ns: 'common' }),
      currency: summaryMoney.currencyName,
   });

   return (
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
         {/* KPI 1: Portfolio Value */}
         <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl">
            <div className="flex items-center gap-1.5 mb-3 min-h-[24px]">
               <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{t('overview.portfolioValue')}</p>
               <InfoTip label={t('overview.assetsTracked', { count: summary.asset_count, date: summary.snapshot_date })}>{t('overview.assetsTracked', { count: summary.asset_count, date: summary.snapshot_date })}</InfoTip>
            </div>
            <div className="flex items-center gap-2">
               <h3 className="text-2xl lg:text-3xl font-mono font-bold text-slate-900 dark:text-white" title={formatCurrency(summary.net_worth)}>
                  <span className="money-value">{formatCompactMoney(summary.net_worth)}</span>
               </h3>
            </div>
            <div className="mt-4 h-1 bg-slate-100 dark:bg-background-dark rounded-full overflow-hidden">
               <div className="h-full rounded-full bg-primary w-full"></div>
            </div>
         </div>

         {/* KPI 2: Unrealized P&L */}
         <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl">
            <div className="flex items-center justify-between gap-1.5 mb-3 min-h-[24px]">
               <div className="flex items-center gap-1.5">
                  <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{t('overview.unrealizedPl')}</p>
                  <InfoTip label={t('overview.fxEffectNote')}><span data-testid="fx-effect-note">{t('overview.fxEffectNote')}</span> {fxHint}</InfoTip>
               </div>
               <button
                  type="button"
                  data-testid="drilldown-trigger-unrealized"
                  onClick={() => onDrilldown('unrealized_pnl')}
                  className="text-xs font-semibold text-primary hover:underline"
               >
                  {t('drilldown.trigger')}
               </button>
            </div>
            <div className="flex items-center gap-2">
               <h3 className={`text-2xl lg:text-3xl font-mono font-bold ${getColor(summary.total_unrealized_pl)}`} title={formatCurrency(summary.total_unrealized_pl)}>
                  <span className="money-value">{formatCompactMoney(summary.total_unrealized_pl)}</span>
               </h3>
               <span className={`text-[11px] font-bold font-mono ${getColor(summary.unrealized_pl_pct)} mt-1`}>{formatPercent(summary.unrealized_pl_pct)}</span>
            </div>
            {summaryMoney.inTerms && <p data-testid="overview-in-terms" className="mt-1 text-[10px] text-slate-400">{summaryMoney.inTerms}</p>}
            <div className="mt-4 h-1 bg-slate-100 dark:bg-background-dark rounded-full overflow-hidden">
               <div className="h-full rounded-full bg-blue-500 w-3/4"></div>
            </div>
         </div>

         {/* KPI 3: Realized P&L */}
         <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl">
            <div className="flex items-center gap-1.5 mb-3 min-h-[24px]">
               <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{t('overview.realizedPlFifo')}</p>
            </div>
            <div className="flex items-center gap-2">
               <h3 className={`text-2xl lg:text-3xl font-mono font-bold ${getColor(summary.total_realized_pl)}`} title={formatCurrency(summary.total_realized_pl)}>
                  <span className="money-value">{formatCompactMoney(summary.total_realized_pl)}</span>
               </h3>
            </div>
            <div className="mt-4 h-1 bg-slate-100 dark:bg-background-dark rounded-full overflow-hidden">
               <div className="h-full rounded-full bg-indigo-500 w-1/2"></div>
            </div>
         </div>

         {/* KPI 4: Lifetime P&L */}
         <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl">
            <div className="flex items-center justify-between gap-1.5 mb-3 min-h-[24px]">
               <div className="flex items-center gap-1.5">
                  <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{t('overview.lifetimePl')}</p>
                  <InfoTip label={t('overview.fxEffectNote')}><span data-testid="fx-effect-note">{t('overview.fxEffectNote')}</span> {fxHint}</InfoTip>
               </div>
               <button
                  type="button"
                  data-testid="drilldown-trigger-lifetime"
                  onClick={() => onDrilldown('lifetime_gain')}
                  className="text-xs font-semibold text-primary hover:underline"
               >
                  {t('drilldown.trigger')}
               </button>
            </div>
            <div className="flex items-center gap-2">
               <h3 className={`text-2xl lg:text-3xl font-mono font-bold ${getColor(summary.total_lifetime_pl)}`} title={formatCurrency(summary.total_lifetime_pl)}>
                  <span className="money-value">{formatCompactMoney(summary.total_lifetime_pl)}</span>
               </h3>
            </div>
            <div className="mt-4 h-1 bg-slate-100 dark:bg-background-dark rounded-full overflow-hidden">
               <div className="h-full rounded-full bg-purple-500 w-full"></div>
            </div>
         </div>
      </div>
   );
};
