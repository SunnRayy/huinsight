import React from 'react';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import type { PerformanceByClassResponse } from '../../src/services/api';
import { localizedClassName } from '../../src/utils/localizedClassName';
import type { Money } from '../../src/utils/useMoney';
import { DEFAULT_CLASS_SORT_KEY, formatPercent, getColor, reasonOf, type SortConfig } from './performanceShared';

interface ClassPerformanceTableProps {
   byClass: PerformanceByClassResponse;
   classMoney: Money;
   sortConfig: SortConfig | null;
   setSortConfig: (config: SortConfig) => void;
}

/** Performance By Class */
export const ClassPerformanceTable: React.FC<ClassPerformanceTableProps> = ({ byClass, classMoney, sortConfig, setSortConfig }) => {
   const { t } = useTranslation('performance');
   const { lang } = useLanguage();

   const sortData = (data: any[], key: string) => {
      if (!sortConfig) return data;

      const sorted = [...data].sort((a, b) => {
         if (a[key] < b[key]) return sortConfig.direction === 'asc' ? -1 : 1;
         if (a[key] > b[key]) return sortConfig.direction === 'asc' ? 1 : -1;
         return 0;
      });
      return sorted;
   };

   const requestSort = (key: string) => {
      let direction: 'asc' | 'desc' = 'desc';
      if (sortConfig && sortConfig.key === key && sortConfig.direction === 'desc') {
         direction = 'asc';
      }
      setSortConfig({ key, direction });
   };

   return (
      <section className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark overflow-hidden mb-8 shadow-sm">
         <div className="p-4 border-b border-slate-200 dark:border-border-dark flex justify-between items-center bg-slate-50/50 dark:bg-surface-dark/30">
            <h2 className="text-sm font-bold flex items-center gap-2 uppercase tracking-wider">
               <span className="material-symbols-outlined text-primary text-lg">pie_chart</span> {t('overview.performanceByClass')}
               {classMoney.inTerms && <span className="normal-case tracking-normal font-normal text-[10px] text-slate-400" data-testid="class-in-terms">· {classMoney.inTerms}</span>}
            </h2>

         </div>
         <table className="w-full text-left border-collapse">
            <thead>
               <tr className="text-[11px] uppercase tracking-wider text-slate-500 border-b border-slate-200 dark:border-border-dark select-none">
                  <th className="px-6 py-3 font-semibold cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('class_name')}>{t('overview.columns.class')} {sortConfig?.key === 'class_name' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                  <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('market_value')}>{t('overview.columns.value')} {sortConfig?.key === 'market_value' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                  <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('cost_basis')}>{t('overview.columns.costBasis')} {sortConfig?.key === 'cost_basis' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                  <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('unrealized_pl')}>{t('overview.unrealizedPl')} {sortConfig?.key === 'unrealized_pl' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                  <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('realized_pl')}>{t('overview.realizedPl')} {sortConfig?.key === 'realized_pl' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                  <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" title={t('overview.unrealizedPctHint')} onClick={() => requestSort('unrealized_pct')}>{t('overview.columns.unrealizedPct')} {sortConfig?.key === 'unrealized_pct' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                  <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" title={t('overview.lifetimePctHint')} onClick={() => requestSort('lifetime_return_pct')}>{t('overview.columns.lifetimePct')} {sortConfig?.key === 'lifetime_return_pct' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                  <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('weight_pct')}>{t('overview.columns.weightPct')} {sortConfig?.key === 'weight_pct' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
               </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
               {sortData(byClass.top_classes, sortConfig?.key || DEFAULT_CLASS_SORT_KEY).map((cls: any, i: number) => {
                  // Value and cost on one row cover the same positions; no-cost
                  // value gets its own row below (audit 2026-11-08 issue 2).
                  const uncosted = cls.uncosted_market_value ?? 0;
                  const costedValue = cls.costed_market_value ?? cls.market_value;
                  const totalMv = byClass.total_market_value || 0;
                  return (
                  <React.Fragment key={i}>
                  <tr className="hover:bg-slate-50/80 dark:hover:bg-white/[0.02] transition-colors">
                     <td className="px-6 py-3 text-xs font-bold text-slate-900 dark:text-white">{localizedClassName(cls.class_name, cls.class_name_cn, lang)}</td>
                     <td className="px-6 py-3 text-right font-mono text-[11px]" title={uncosted >= 1 ? t('overview.classTotalValue', { value: classMoney.str(cls.market_value) }) : undefined}>{classMoney.node(costedValue, reasonOf(cls, 'market_value'), { decimals: 2 })}</td>
                     <td className="px-6 py-3 text-right font-mono text-[11px] text-slate-400">{classMoney.node(cls.cost_basis, reasonOf(cls, 'cost_basis'), { decimals: 2 })}</td>
                     <td className={`px-6 py-3 text-right font-mono text-[11px] font-bold ${getColor(cls.unrealized_pl)}`}>{classMoney.node(cls.unrealized_pl, reasonOf(cls, 'unrealized_pl'), { decimals: 2 })}</td>
                     <td className={`px-6 py-3 text-right font-mono text-[11px] ${getColor(cls.realized_pl)}`}>{classMoney.node(cls.realized_pl, reasonOf(cls, 'realized_pl'), { decimals: 2 })}</td>
                     <td className={`px-6 py-3 text-right font-mono text-[11px] ${getColor(cls.unrealized_pct ?? 0)}`}>{formatPercent(cls.unrealized_pct)}</td>
                     <td className={`px-6 py-3 text-right font-mono text-[11px] font-bold ${getColor(cls.lifetime_return_pct ?? 0)}`}>{formatPercent(cls.lifetime_return_pct)}</td>
                     <td className="px-6 py-3 text-right font-mono text-[11px]">{(uncosted >= 1 && totalMv ? costedValue / totalMv * 100 : cls.weight_pct).toFixed(1)}%</td>
                  </tr>
                  {uncosted >= 1 && (
                     <tr data-testid="no-cost-basis-row" className="bg-amber-50/40 dark:bg-amber-900/10 text-slate-500">
                        <td className="px-6 py-2 pl-10 text-[11px] italic" title={(cls.uncosted_assets || []).map((u: any) => `${u.name || u.asset_id}: ${classMoney.str(u.market_value)}`).join('\n')}>
                           {t('overview.noCostBasisRow', { count: cls.uncosted_count ?? 0 })}
                        </td>
                        <td className="px-6 py-2 text-right font-mono text-[11px]">{classMoney.node(uncosted, null, { decimals: 2 })}</td>
                        <td className="px-6 py-2 text-right font-mono text-[11px]">—</td>
                        <td className="px-6 py-2 text-right font-mono text-[11px]">—</td>
                        <td className="px-6 py-2 text-right font-mono text-[11px]">—</td>
                        <td className="px-6 py-2 text-right font-mono text-[11px]">—</td>
                        <td className="px-6 py-2 text-right font-mono text-[11px]">—</td>
                        <td className="px-6 py-2 text-right font-mono text-[11px]">{(totalMv ? uncosted / totalMv * 100 : 0).toFixed(1)}%</td>
                     </tr>
                  )}
                  </React.Fragment>
                  );
               })}
            </tbody>
         </table>
      </section>
   );
};
