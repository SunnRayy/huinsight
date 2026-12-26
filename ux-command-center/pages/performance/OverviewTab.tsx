import React from 'react';
import { CurrencySection } from '../../components/performance/CurrencySection';
import { LifetimeBridge } from '../../components/performance/LifetimeBridge';
import { ServedCnyNote } from '../../components/ServedCnyNote';
import type { DrilldownMetric, GainsResponse, PerformanceByClassResponse, PerformanceSummaryResponse } from '../../src/services/api';
import { servedOf } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { ClassPerformanceTable } from './ClassPerformanceTable';
import { OverviewKpis } from './OverviewKpis';
import { PerformersTable } from './PerformersTable';
import type { SortConfig, TimePeriod } from './performanceShared';
import { WaterfallCard } from './WaterfallCard';

interface OverviewTabProps {
   summary: PerformanceSummaryResponse;
   gains: GainsResponse | null;
   byClass: PerformanceByClassResponse | null;
   timePeriod: TimePeriod;
   includeNonRebalanceable: boolean;
   sortConfig: SortConfig | null;
   setSortConfig: (config: SortConfig) => void;
   showFxColumns: boolean;
   setShowFxColumns: React.Dispatch<React.SetStateAction<boolean>>;
   onDrilldown: (metric: DrilldownMetric) => void;
}

export const OverviewTab: React.FC<OverviewTabProps> = ({
   summary, gains, byClass, timePeriod, includeNonRebalanceable, sortConfig, setSortConfig, showFxColumns, setShowFxColumns,
   onDrilldown,
}) => {
   // Every response is formatted in the currency it was served in (use-money.md U1).
   const summaryMoney = useMoney(servedOf(summary));
   const classMoney = useMoney(servedOf(byClass));
   const gainsMoney = useMoney(servedOf(gains));

   return (
      <div className="space-y-8">
         <ServedCnyNote served={summaryMoney.served} />
         <WaterfallCard summary={summary} byClass={byClass} summaryMoney={summaryMoney} onDrilldown={() => onDrilldown('lifetime_gain')} />
         <OverviewKpis summary={summary} summaryMoney={summaryMoney} onDrilldown={onDrilldown} />

         <div className="mb-4" />
         <CurrencySection />
         {timePeriod === 'all_time' && <LifetimeBridge includeNonRebalanceable={includeNonRebalanceable} />}

         {byClass && (
            <ClassPerformanceTable byClass={byClass} classMoney={classMoney} sortConfig={sortConfig} setSortConfig={setSortConfig} />
         )}
         {gains && (
            <PerformersTable gains={gains} gainsMoney={gainsMoney} showFxColumns={showFxColumns} setShowFxColumns={setShowFxColumns} />
         )}
      </div>
   );
};
