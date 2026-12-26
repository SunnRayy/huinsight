import React from 'react';
import { useTranslation } from 'react-i18next';
import type { PerformanceRiskMetrics } from '../../src/services/api';
import { servedOf } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { formatPercent } from './performanceShared';
import { getRiskBarWidth, getRiskColor, riskBarClass, riskBorderClass, riskTextClass, type RiskMetricKey } from './riskTones';

/** TAB: RISK METRICS */
export const RiskTab: React.FC<{ riskMetrics: PerformanceRiskMetrics }> = ({ riskMetrics }) => {
   const { t } = useTranslation('performance');
   const riskMoney = useMoney(servedOf(riskMetrics));

   const renderMetric = (val: number | null | undefined, formatter: (v: number) => React.ReactNode, nullMsg = t('insufficientData')) => {
      if (val === null || val === undefined || !Number.isFinite(val)) return <span className="text-slate-400 dark:text-slate-500 font-normal text-sm">{nullMsg}</span>;
      return formatter(val);
   };

   return (
      <div className="space-y-6">
         <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
            {[
               {
                  key: 'sharpe' as RiskMetricKey,
                  title: t('risk.metrics.sharpe.title'),
                  value: riskMetrics.sharpe_ratio,
                  formatter: (v: number) => v.toFixed(2),
                  description: t('risk.metrics.sharpe.description'),
                  barTestId: 'risk-bar-sharpe',
               },
               {
                  key: 'sortino' as RiskMetricKey,
                  title: t('risk.metrics.sortino.title'),
                  value: riskMetrics.sortino_ratio,
                  formatter: (v: number) => v.toFixed(2),
                  description: t('risk.metrics.sortino.description'),
                  barTestId: 'risk-bar-sortino',
               },
               {
                  key: 'drawdown' as RiskMetricKey,
                  title: t('risk.metrics.drawdown.title'),
                  value: riskMetrics.max_drawdown,
                  // Stored as a positive decline size; show it as a loss.
                  formatter: (v: number) => `-${Math.abs(v).toFixed(2)}%`,
                  description: t('risk.metrics.drawdown.description'),
                  barTestId: 'risk-bar-drawdown',
               },
               {
                  key: 'calmar' as RiskMetricKey,
                  title: t('risk.metrics.calmar.title'),
                  value: riskMetrics.calmar_ratio,
                  formatter: (v: number) => v.toFixed(2),
                  description: t('risk.metrics.calmar.description'),
                  barTestId: 'risk-bar-calmar',
               },
               {
                  key: 'volatility' as RiskMetricKey,
                  title: t('risk.metrics.volatility.title'),
                  value: riskMetrics.volatility_annual,
                  formatter: (v: number) => `${v.toFixed(2)}%`,
                  description: t('risk.metrics.volatility.description'),
                  barTestId: 'risk-bar-volatility',
               },
               {
                  key: 'return' as RiskMetricKey,
                  title: t('risk.metrics.return.title'),
                  value: riskMetrics.total_return,
                  formatter: formatPercent,
                  description: t('risk.metrics.return.description'),
               },
            ].map((metric) => {
               const tone = getRiskColor(metric.key, metric.value);
               const barWidth = getRiskBarWidth(metric.key, metric.value);
               const showBar = metric.key !== 'return' && metric.value !== null;
               const showDrawdownWarning = metric.key === 'drawdown' && (metric.value ?? 0) > 0 && riskMetrics.data_points < 24;
               const showVolatilityWarning = metric.key === 'volatility' && (metric.value ?? 0) > 50 && riskMetrics.data_points < 24;

               let statusText = "";
               if (metric.value !== null && metric.key !== 'return') {
                  if (tone === 'green') statusText = t('risk.status.excellent');
                  else if (tone === 'amber') statusText = t('risk.status.monitor');
                  else if (tone === 'red') statusText = t('risk.status.warning');
               }

               return (
                  <div key={metric.key} className={`bg-white dark:bg-card-dark border ${riskBorderClass[tone]} p-5 rounded-xl`}>
                     <div className="flex justify-between items-start mb-3">
                        <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{metric.title}</p>
                        {statusText && (
                           <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${tone === 'green' ? 'bg-green-100 text-green-700 dark:bg-green-900/30' : tone === 'amber' ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30' : 'bg-red-100 text-red-700 dark:bg-red-900/30'}`}>
                              {statusText}
                           </span>
                        )}
                     </div>
                     <h3 className={`text-2xl font-mono font-bold ${riskTextClass[tone]}`}>
                        {renderMetric(metric.value, metric.formatter)}
                     </h3>

                     {showBar && (
                        <div className="mt-3 h-1.5 bg-slate-100 dark:bg-background-dark rounded-full overflow-hidden">
                           <div
                              data-testid={metric.barTestId}
                              className={`h-full rounded-full ${riskBarClass[tone]} ${metric.key === 'drawdown' ? 'ml-auto' : ''}`}
                              style={{ width: `${barWidth}%` }}
                           />
                        </div>
                     )}

                     <p className="mt-2 text-[10px] text-slate-400 dark:text-slate-500">{metric.description}{riskMoney.inTerms && <span data-testid="risk-in-terms"> · {riskMoney.inTerms}</span>}</p>
                     {showDrawdownWarning && (
                        <p className="mt-1 text-[10px] text-amber-600 dark:text-amber-400">{t('risk.limitedDataDrawdown')}</p>
                     )}
                     {showVolatilityWarning && (
                        <p className="mt-1 text-[10px] text-amber-600 dark:text-amber-400">{t('risk.limitedDataVolatility')}</p>
                     )}
                  </div>
               );
            })}
         </div>
         <div className="text-right text-xs text-slate-400">
            {t('risk.basedOnDataPoints', { count: riskMetrics.data_points })}
            {riskMetrics.data_points < 12 && t('risk.insufficientDataNote')}
         </div>
      </div>
   );
};
