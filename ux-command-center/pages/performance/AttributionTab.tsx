import React from 'react';
import { useTranslation, Trans } from 'react-i18next';
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine } from 'recharts';
import type { AttributionResult } from '../../src/services/api';
import { formatPercent, getColor } from './performanceShared';

/** TAB: ATTRIBUTION */
export const AttributionTab: React.FC<{ attribution: AttributionResult }> = ({ attribution }) => {
   const { t } = useTranslation('performance');
   return (
      <div className="space-y-6">
         <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl text-center">
               <p className="text-xs font-bold text-slate-500 uppercase tracking-widest mb-2">{t('attribution.portfolioReturn')}</p>
               <h3 className="text-2xl font-mono font-bold">{formatPercent(attribution.portfolio_return)}</h3>
            </div>
            <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl text-center">
               <p className="text-xs font-bold text-slate-500 uppercase tracking-widest mb-2">{t('attribution.benchmarkReturn')}</p>
               <h3 className="text-2xl font-mono font-bold">{formatPercent(attribution.benchmark_return)}</h3>
            </div>
            <div className="bg-white dark:bg-card-dark border border-primary/30 p-5 rounded-xl text-center">
               <p className="text-xs font-bold text-primary uppercase tracking-widest mb-2">{t('attribution.excessReturn')}</p>
               <h3 className={`text-2xl font-mono font-bold ${getColor(attribution.excess_return)}`}>{formatPercent(attribution.excess_return)}</h3>
            </div>
         </div>

         <div className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark p-6 shadow-sm">
            <h3 className="text-sm font-bold flex items-center gap-2 uppercase tracking-wider mb-6">
               {t('attribution.byClass')} <span className="text-slate-400 normal-case">{t('attribution.allTime')}</span>
            </h3>
            <div className="h-[350px]">
               <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={attribution.classes} margin={{ top: 20, right: 30, left: 20, bottom: 5 }}>
                     <XAxis dataKey="class" stroke="#94a3b8" fontSize={12} tickLine={false} axisLine={false} />
                     <YAxis tickLine={false} axisLine={false} tick={{ fontSize: 12, fill: '#94a3b8' }} tickFormatter={(val) => `${val}%`} />
                     <Tooltip
                        contentStyle={{ backgroundColor: '#1e293b', border: '1px solid #334155', borderRadius: '8px', color: '#fff' }}
                     labelStyle={{ color: '#f1f5f9', fontWeight: 600 }}
                     itemStyle={{ color: '#e2e8f0' }}
                        formatter={(value: number, name: string) => [`${value.toFixed(2)}%`, name]}
                     />
                     <ReferenceLine y={0} stroke="#475569" strokeDasharray="3 3" />
                     <Bar dataKey="allocation_effect" stackId="a" fill="#3b82f6" name={t('attribution.allocation')} />
                     <Bar dataKey="selection_effect" stackId="a" fill="#10b981" name={t('attribution.selection')} />
                     <Bar dataKey="interaction_effect" stackId="a" fill="#f59e0b" name={t('attribution.interaction')} />
                  </BarChart>
               </ResponsiveContainer>
            </div>
         </div>

         <div className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark overflow-hidden shadow-sm">
            <table className="w-full text-left border-collapse">
               <thead>
                  <tr className="text-[11px] uppercase tracking-wider text-slate-500 border-b border-slate-200 dark:border-border-dark">
                     <th className="px-6 py-3 font-semibold">{t('overview.columns.class')}</th>
                     <th className="px-6 py-3 font-semibold text-right">{t('attribution.columns.portW')}</th>
                     <th className="px-6 py-3 font-semibold text-right">{t('attribution.columns.benchW')}</th>
                     <th className="px-6 py-3 font-semibold text-right">{t('attribution.columns.portR')}</th>
                     <th className="px-6 py-3 font-semibold text-right">{t('attribution.columns.benchR')}</th>
                     <th className="px-6 py-3 font-semibold text-right">{t('attribution.columns.total')}</th>
                  </tr>
               </thead>
               <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                  {attribution.classes.map((c, i) => (
                     <tr key={i} className="hover:bg-slate-50/80 dark:hover:bg-white/[0.02] transition-colors">
                        <td className="px-6 py-3 text-xs font-bold text-slate-900 dark:text-white">{c.class}</td>
                        <td className="px-6 py-3 text-right font-mono text-[11px]">{(c.portfolio_weight * 100).toFixed(1)}%</td>
                        <td className="px-6 py-3 text-right font-mono text-[11px] text-slate-500">{(c.benchmark_weight * 100).toFixed(1)}%</td>
                        <td className="px-6 py-3 text-right font-mono text-[11px]">{c.portfolio_return.toFixed(2)}%</td>
                        <td className="px-6 py-3 text-right font-mono text-[11px] text-slate-500">{c.benchmark_return.toFixed(2)}%</td>
                        <td className={`px-6 py-3 text-right font-mono text-[11px] font-bold ${getColor(c.total_effect)}`}>{formatPercent(c.total_effect)}</td>
                     </tr>
                  ))}
               </tbody>
            </table>
         </div>

         <div className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark p-5 shadow-sm">
            <h4 className="text-sm font-bold tracking-wide mb-3">{t('attribution.howToRead.title')}</h4>
            <p className="text-xs text-slate-600 dark:text-slate-300 mb-3">
               <Trans
                  t={t}
                  i18nKey="attribution.howToRead.intro"
                  components={{ strong: <span className="font-semibold" /> }}
               />
            </p>
            <p className="text-xs font-mono text-slate-500 dark:text-slate-400 mb-3">
               {t('attribution.howToRead.formula')}
            </p>
            <div className="text-xs text-slate-600 dark:text-slate-300 space-y-1">
               <p>{t('attribution.howToRead.note1')}</p>
               <p>{t('attribution.howToRead.note2')}</p>
               <p>{t('attribution.howToRead.note3')}</p>
            </div>
         </div>
      </div>
   );
};
