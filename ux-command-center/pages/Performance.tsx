import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ReturnsTab } from '../components/performance/ReturnsTab';
import { HeadlineDrilldownDrawer } from '../components/drilldown/HeadlineDrilldownDrawer';
import { ScenarioPackExportModal } from '../components/export/ScenarioPackExportModal';
import { usePortfolioFilter } from '../src/context/usePortfolioFilter';
import type { DrilldownMetric } from '../src/services/api';
import { AttributionTab } from './performance/AttributionTab';
import { OverviewTab } from './performance/OverviewTab';
import { PerformanceHeader } from './performance/PerformanceHeader';
import { RiskTab } from './performance/RiskTab';
import type { PerformanceTab, SortConfig, TimePeriod } from './performance/performanceShared';
import { usePerformanceData } from './performance/usePerformanceData';

/**
 * Performance page. This file only composes it; the parts are in `pages/performance/`. The sort order
 * and the currency-columns switch are held here because the overview unmounts on a tab change.
 */
export const Performance: React.FC = () => {
   const { t } = useTranslation('performance');
   const [activeTab, setActiveTab] = useState<PerformanceTab>('overview');
   const [sortConfig, setSortConfig] = useState<SortConfig | null>(null);
   // Optional currency-effect columns on the performers table (off by default).
   const [showFxColumns, setShowFxColumns] = useState(false);
   const [timePeriod, setTimePeriod] = useState<TimePeriod>('all_time');
   const [drilldownMetric, setDrilldownMetric] = useState<DrilldownMetric | null>(null);
   const [exportModalOpen, setExportModalOpen] = useState(false);
   const { includeNonRebalanceable } = usePortfolioFilter();
   const { summary, gains, byClass, returns, attribution, riskMetrics, loading, error } = usePerformanceData(
      activeTab, timePeriod, includeNonRebalanceable,
   );

   if (!summary && !error && activeTab === 'overview' && !loading) return <div className="p-8 text-slate-500">{t('errorLoadingData')}</div>;

   return (
      <div data-testid="performance-page" className="p-8 space-y-8 pb-24 max-w-[1400px] mx-auto w-full bg-gray-50 dark:bg-background-dark min-h-screen">
         <PerformanceHeader
            snapshotDate={summary?.snapshot_date}
            loading={loading}
            timePeriod={timePeriod}
            setTimePeriod={setTimePeriod}
            activeTab={activeTab}
            setActiveTab={setActiveTab}
            onExport={() => setExportModalOpen(true)}
         />

         {error && (
            <div className="bg-red-50 border border-red-200 rounded-lg p-4 mb-4">
               <p className="text-red-700 text-sm">{error}</p>
            </div>
         )}
         <div className="animate-in fade-in duration-300">
            {activeTab === 'overview' && summary && (
               <OverviewTab
                  summary={summary}
                  gains={gains}
                  byClass={byClass}
                  timePeriod={timePeriod}
                  includeNonRebalanceable={includeNonRebalanceable}
                  sortConfig={sortConfig}
                  setSortConfig={setSortConfig}
                  showFxColumns={showFxColumns}
                  setShowFxColumns={setShowFxColumns}
                  onDrilldown={setDrilldownMetric}
               />
            )}

            {/* TAB: RETURNS */}
            {activeTab === 'returns' && returns && (
               <ReturnsTab returns={returns} onDrilldown={(m) => setDrilldownMetric(m)} />
            )}

            {/* TAB: ATTRIBUTION */}
            {activeTab === 'attribution' && (
               !attribution ? !error && (
                  <div className="p-8 text-center text-slate-500 bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark">
                     {t('attribution.noData')}
                  </div>
               ) : (
                  <AttributionTab attribution={attribution} />
               )
            )}

            {/* TAB: RISK METRICS */}
            {activeTab === 'risk' && (
               !riskMetrics ? (
                  <div className="p-8 text-center text-slate-500 bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark">
                     {t('risk.noData')}
                  </div>
               ) : (
                  <RiskTab riskMetrics={riskMetrics} />
               )
            )}
         </div>
         <HeadlineDrilldownDrawer
            metric={drilldownMetric}
            period={timePeriod}
            includeNonRebalanceable={includeNonRebalanceable}
            surface="returns"
            onClose={() => setDrilldownMetric(null)}
         />
         <ScenarioPackExportModal open={exportModalOpen} onClose={() => setExportModalOpen(false)} defaultPack="quarterly_north_star" />
      </div>
   );
};
