import React from 'react';
import { useTranslation } from 'react-i18next';
import { BarChart, Bar, Cell, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine, LabelList, CartesianGrid } from 'recharts';
import { useLanguage } from '../../src/context/useLanguage';
import type { PerformanceByClassResponse, PerformanceSummaryResponse } from '../../src/services/api';
import { intlLocale } from '../../src/utils/formatMoney';
import type { Money } from '../../src/utils/useMoney';
import { getColor, reasonOf } from './performanceShared';
import { prepareWaterfallData, waterfallAxis } from './waterfall';

interface WaterfallCardProps {
   summary: PerformanceSummaryResponse;
   byClass: PerformanceByClassResponse | null;
   summaryMoney: Money;
   onDrilldown: () => void;
}

/** Main Chart Card: Waterfall */
export const WaterfallCard: React.FC<WaterfallCardProps> = ({ summary, byClass, summaryMoney, onDrilldown }) => {
   const { t } = useTranslation('performance');
   const { lang } = useLanguage();
   const waterfallData = prepareWaterfallData(byClass, summary, lang, t);
   const waterfallScale = waterfallAxis(waterfallData);
   const formatCurrency = (val: number | null | undefined) => summaryMoney.str(val, { decimals: 2 });
   // Axis ticks: round values (450K / 45万), not 450.00K.
   const axisNumber = new Intl.NumberFormat(intlLocale(lang), { notation: 'compact', maximumFractionDigits: 1 });
   const formatAxisMoney = (v: number) => `${v < 0 ? '−' : ''}${summaryMoney.symbol}${axisNumber.format(Math.abs(v))}`;

   return (
      <div className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark p-6 shadow-sm">
         <div className="flex flex-wrap justify-between items-start gap-4 mb-8">
            <div>
               <p className="text-slate-500 text-xs font-bold uppercase tracking-wider mb-1">{t('overview.lifetimePlContribution')}</p>
               <div className="flex items-baseline gap-3">
                  <h2 className={`text-4xl font-mono font-bold ${getColor(summary.total_lifetime_pl)}`}>{summaryMoney.node(summary.total_lifetime_pl, reasonOf(summary, 'total_lifetime_pl'), { decimals: 2 })}</h2>
                  <div className="flex items-center gap-1 text-slate-400 font-mono text-sm font-bold">
                     <span>{t('overview.cumulative')}</span>
                  </div>
                  <button
                     type="button"
                     data-testid="drilldown-trigger-waterfall"
                     onClick={onDrilldown}
                     className="ml-2 text-xs font-semibold text-primary hover:underline"
                  >
                     {t('drilldown.trigger')}
                  </button>
               </div>
            </div>
         </div>
         <div className="h-[350px] w-full">
            <ResponsiveContainer width="100%" height="100%">
               <BarChart data={waterfallData} margin={{ top: 28, right: 16, left: 8, bottom: 5 }}>
                  <CartesianGrid vertical={false} stroke="var(--color-border-soft, #e2e8f0)" />
                  <XAxis dataKey="name" stroke="#94a3b8" fontSize={12} tickLine={false} axisLine={false} interval={0} />
                  <YAxis
                     stroke="#94a3b8" fontSize={11} tickLine={false} axisLine={false} width={72}
                     tickFormatter={formatAxisMoney} domain={waterfallScale.domain} ticks={waterfallScale.ticks}
                  />
                  <Tooltip
                     contentStyle={{ backgroundColor: '#1e293b', border: '1px solid #334155', borderRadius: '8px', color: '#fff' }}
                     labelStyle={{ color: '#f1f5f9', fontWeight: 600 }}
                     itemStyle={{ color: '#e2e8f0' }}
                     cursor={{ fill: 'rgba(255,255,255,0.05)' }}
                     formatter={(value: number | [number, number], name: string, props: any) => {
                        // The only series on this chart is `range`, a
                        // [from, to] pair that draws the floating
                        // waterfall bar. Recharts hands the raw array
                        // to the formatter, and `[a, b].toLocaleString()`
                        // stringifies each element and joins on a comma
                        // — so a bar spanning [x, y] rendered as
                        // "<symbol><x>,<y>", one amount visually running into
                        // the next. The span is not the number a reader
                        // wants anyway; the bar's own P&L is, and it is
                        // on the datum as `value`.
                        if (Array.isArray(value)) {
                           const datum = props?.payload;
                           const pl = typeof datum?.value === 'number' ? datum.value : value[1] - value[0];
                           return [formatCurrency(pl), datum?.isTotal ? t('overview.totalLifetimePl') : t('waterfall.lifetimePl')];
                        }
                        return [formatCurrency(value as number), name];
                     }}
                  />
                  <ReferenceLine y={0} stroke="#475569" strokeDasharray="3 3" />
                  <Bar dataKey="range" radius={[4, 4, 4, 4]} minPointSize={3}>
                     {/* Each bar's own P&L outside it: above a gain, below a loss, so small classes are
                         readable without hovering and a loss's label never sits on its class name. */}
                     <LabelList
                        dataKey="value"
                        content={(props: any) => {
                           const { x, y, width, height, value } = props;
                           if (typeof value !== 'number' || [x, y, width, height].some(n => typeof n !== 'number')) return null;
                           const top = Math.min(y, y + height), bottom = Math.max(y, y + height);
                           const below = value < 0;
                           return (
                              <text x={x + width / 2} y={below ? bottom + 16 : top - 8} textAnchor="middle"
                                 fontSize={12} fontWeight={600} fill="#64748b" strokeWidth={4} paintOrder="stroke"
                                 className="stroke-white dark:stroke-card-dark" data-testid="waterfall-label">
                                 {summaryMoney.str(value, { compact: true, signed: true, signStyle: 'prefix' })}
                              </text>
                           );
                        }}
                     />
                     {waterfallData.map((entry, index) => (
                        <Cell key={`cell-${index}`} fill={entry.isTotal ? '#3b82f6' : entry.isZero ? '#94a3b8' : entry.isPositive ? '#22c55e' : '#ef4444'} />
                     ))}
                  </Bar>
               </BarChart>
            </ResponsiveContainer>
         </div>
      </div>
   );
};
