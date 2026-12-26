import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
   api, PerformanceSummaryResponse, GainsResponse, PerformanceByClassResponse, PerformanceReturns, AttributionResult,
   PerformanceRiskMetrics,
} from '../../src/services/api';
import type { PerformanceTab, TimePeriod } from './performanceShared';

/**
 * Loads the data of the open tab, again on each period or scope change. The responses are kept as
 * returned, so their served-currency tag survives in state (use-money.md U1).
 */
export function usePerformanceData(activeTab: PerformanceTab, timePeriod: TimePeriod, includeNonRebalanceable: boolean) {
   const { t } = useTranslation('performance');
   const [summary, setSummary] = useState<PerformanceSummaryResponse | null>(null);
   const [gains, setGains] = useState<GainsResponse | null>(null);
   const [byClass, setByClass] = useState<PerformanceByClassResponse | null>(null);
   const [loading, setLoading] = useState(true);
   const [returns, setReturns] = useState<PerformanceReturns | null>(null);
   const [attribution, setAttribution] = useState<AttributionResult | null>(null);
   const [riskMetrics, setRiskMetrics] = useState<PerformanceRiskMetrics | null>(null);
   const [error, setError] = useState<string | null>(null);

   useEffect(() => {
      const fetchOverview = async () => {
         setLoading(true);
         setError(null);
         try {
            const [s, g, c] = await Promise.all([
               api.getPerformanceSummary(timePeriod, false, includeNonRebalanceable),
               api.getGainsAnalysis(timePeriod, false, includeNonRebalanceable),
               api.getPerformanceByClass(timePeriod, false, includeNonRebalanceable),
            ]);
            setSummary(s);
            setGains(g);
            setByClass(c);
         } catch (error) {
            console.error("Failed to fetch performance data", error);
            // Never the previous period's or scope's figures under the new one (all four tabs).
            setSummary(null); setGains(null); setByClass(null);
            setError(t('errors.overview'));
         } finally {
            setLoading(false);
         }
      };

      const fetchReturns = async () => {
         setLoading(true);
         setError(null);
         try {
            setReturns(await api.getReturns(timePeriod, false, includeNonRebalanceable));
         } catch (error) {
            console.error("Failed to fetch returns data", error);
            setReturns(null);
            setError(t('errors.returns'));
         } finally {
            setLoading(false);
         }
      };

      const fetchAttribution = async () => {
         setLoading(true);
         setError(null);
         try {
            setAttribution(await api.getAttribution(timePeriod, includeNonRebalanceable));
         } catch (error) {
            console.error("Failed to fetch attribution data", error);
            setAttribution(null);
            setError(t('errors.attribution'));
         } finally {
            setLoading(false);
         }
      };

      const fetchRisk = async () => {
         setLoading(true);
         setError(null);
         try {
            const data = await api.getPerformanceRiskMetrics(timePeriod, includeNonRebalanceable) as any;
            setRiskMetrics('error' in data || data.data_points === 0 ? null : data);
         } catch (error) {
            console.error("Failed to fetch risk data", error);
            setRiskMetrics(null);
            setError(t('errors.risk'));
         } finally {
            setLoading(false);
         }
      };

      if (activeTab === 'overview') fetchOverview();
      else if (activeTab === 'returns') fetchReturns();
      else if (activeTab === 'attribution') fetchAttribution();
      else if (activeTab === 'risk') fetchRisk();
   }, [activeTab, timePeriod, includeNonRebalanceable]);

   return { summary, gains, byClass, returns, attribution, riskMetrics, loading, error };
}
