import React from 'react';
import { useTranslation } from 'react-i18next';
import type { PerformanceTab, TimePeriod } from './performanceShared';

interface PerformanceHeaderProps {
   snapshotDate: string | undefined;
   loading: boolean;
   timePeriod: TimePeriod;
   setTimePeriod: (period: TimePeriod) => void;
   activeTab: PerformanceTab;
   setActiveTab: (tab: PerformanceTab) => void;
   onExport: () => void;
}

/** Page title, period switch, AI-context export button, and the tab bar. */
export const PerformanceHeader: React.FC<PerformanceHeaderProps> = ({
   snapshotDate, loading, timePeriod, setTimePeriod, activeTab, setActiveTab, onExport,
}) => {
   const { t } = useTranslation('performance');
   return (
      <>
         <div className="flex flex-col md:flex-row justify-between items-start md:items-end gap-4">
            <div>
               <h1 className="text-3xl font-black tracking-tight">{t('title')}</h1>
               <div className="flex items-center gap-2 mt-1">
                  <span className={`size-2 rounded-full ${loading ? 'bg-amber-500' : 'bg-green-500'} animate-pulse`}></span>
                  <p className="text-slate-500 text-[11px] font-mono uppercase tracking-tight">{t('liveFeed', { date: snapshotDate || (loading ? t('loadingEllipsis') : '—') })}</p>
               </div>
            </div>
            <div className="flex items-center gap-3">
               <div className="relative border border-slate-200 dark:border-border-dark rounded-lg bg-white dark:bg-card-dark mr-2 hidden sm:flex items-center p-1">
                  <button onClick={() => setTimePeriod('all_time')} className={`px-3 py-1.5 text-[11px] font-bold uppercase rounded-md transition-all ${timePeriod === 'all_time' ? 'bg-primary/10 text-primary dark:bg-primary/20 hover:bg-primary/20' : 'text-slate-500 hover:bg-slate-50 dark:hover:bg-surface-dark'}`}>{t('periods.allTime')}</button>
                  <button onClick={() => setTimePeriod('last_36m')} className={`px-3 py-1.5 text-[11px] font-bold uppercase rounded-md transition-all ${timePeriod === 'last_36m' ? 'bg-primary/10 text-primary dark:bg-primary/20 hover:bg-primary/20' : 'text-slate-500 hover:bg-slate-50 dark:hover:bg-surface-dark'}`}>{t('periods.last36m')}</button>
                  <button onClick={() => setTimePeriod('last_12m')} className={`px-3 py-1.5 text-[11px] font-bold uppercase rounded-md transition-all ${timePeriod === 'last_12m' ? 'bg-primary/10 text-primary dark:bg-primary/20 hover:bg-primary/20' : 'text-slate-500 hover:bg-slate-50 dark:hover:bg-surface-dark'}`}>{t('periods.last12m')}</button>
               </div>
               <button data-testid="performance-export-ai-context" onClick={onExport} className="px-4 py-2 bg-white dark:bg-surface-dark border border-slate-200 dark:border-border-dark rounded-lg text-sm font-bold hover:bg-slate-50 dark:hover:bg-card-dark transition-colors flex items-center gap-2 text-slate-700 dark:text-slate-300">
                  <span className="material-symbols-outlined text-sm">download</span>
                  {t('exportAiContext')}
               </button>
            </div>
         </div>

         <div className="border-b border-slate-200 dark:border-border-dark mb-6">
            <nav className="-mb-px flex space-x-6">
               <button onClick={() => setActiveTab('overview')} className={`whitespace-nowrap pb-3 px-1 border-b-2 font-medium text-sm transition-colors ${activeTab === 'overview' ? 'border-primary text-primary dark:text-blue-400 relative z-10' : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300 dark:text-slate-400 dark:hover:text-slate-300'}`}>{t('tabs.overview')}</button>
               <button onClick={() => setActiveTab('returns')} className={`whitespace-nowrap pb-3 px-1 border-b-2 font-medium text-sm transition-colors ${activeTab === 'returns' ? 'border-primary text-primary dark:text-blue-400 relative z-10' : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300 dark:text-slate-400 dark:hover:text-slate-300'}`}>{t('tabs.returns')}</button>
               <button onClick={() => setActiveTab('attribution')} className={`whitespace-nowrap pb-3 px-1 border-b-2 font-medium text-sm transition-colors ${activeTab === 'attribution' ? 'border-primary text-primary dark:text-blue-400 relative z-10' : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300 dark:text-slate-400 dark:hover:text-slate-300'}`}>{t('tabs.attribution')}</button>
               <button onClick={() => setActiveTab('risk')} className={`whitespace-nowrap pb-3 px-1 border-b-2 font-medium text-sm transition-colors ${activeTab === 'risk' ? 'border-primary text-primary dark:text-blue-400 relative z-10' : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300 dark:text-slate-400 dark:hover:text-slate-300'}`}>{t('tabs.risk')}</button>
            </nav>
         </div>
      </>
   );
};
