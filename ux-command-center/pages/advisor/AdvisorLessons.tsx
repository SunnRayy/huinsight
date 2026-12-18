import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  type BehavioralMetric,
  type InsightItem,
  computeBehavioralMetrics,
  getLatestBehavioralMetrics,
  listInsights,
} from '../../src/services/api';
import { BehavioralRadar } from '../../components/ai-advisor/BehavioralRadar';
import { InsightManager } from '../../components/ai-advisor/InsightManager';
import { UnforcedErrors } from '../../components/UnforcedErrors';
import { AdvisorPageShell, useTabParam } from '../../components/advisor/AdvisorPageShell';

// Program RVW / WS-2: the old Insights tab and the mistakes log. WS-6: the Mistakes tab is the
// mistakes log (docs/api-specs/mistakes-log.md); it reads ?from=loss-review&review_id= and
// ?entry= itself. (Strategy Alignment, which also showed it, was retired in WS-8.)
const TAB_IDS = ['insights', 'mistakes'] as const;

export const AdvisorLessons: React.FC = () => {
  const { t } = useTranslation('aiAdvisor');
  const [activeTab, setActiveTab] = useTabParam(TAB_IDS);
  const [metrics, setMetrics] = useState<BehavioralMetric[]>([]);
  const [computingMetrics, setComputingMetrics] = useState(false);
  const [insights, setInsights] = useState<InsightItem[]>([]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const [metricsResult, insightsResult] = await Promise.allSettled([
        getLatestBehavioralMetrics(),
        listInsights(),
      ]);
      if (cancelled) return;
      if (metricsResult.status === 'fulfilled' && Array.isArray(metricsResult.value)) {
        setMetrics(metricsResult.value);
      }
      if (insightsResult.status === 'fulfilled' && Array.isArray(insightsResult.value)) {
        setInsights(insightsResult.value);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const handleComputeMetrics = async () => {
    setComputingMetrics(true);
    try {
      const result = await computeBehavioralMetrics();
      setMetrics(result.metrics);
    } catch {
      // silent fail
    } finally {
      setComputingMetrics(false);
    }
  };

  return (
    <AdvisorPageShell
      title={t('sectionPages.lessons.title')}
      subtitle={t('sectionPages.lessons.subtitle')}
      tabs={[
        { id: 'insights', label: t('page.tabs.insights') },
        { id: 'mistakes', label: t('page.tabs.mistakes') },
      ]}
      activeTab={activeTab}
      onTabChange={setActiveTab}
    >
      {activeTab === 'mistakes' ? (
        <UnforcedErrors />
      ) : (
        <div className="space-y-4">
          <BehavioralRadar metrics={metrics} onCompute={handleComputeMetrics} computing={computingMetrics} />
          <InsightManager insights={insights} onRefresh={() => listInsights().then(setInsights)} />
        </div>
      )}
    </AdvisorPageShell>
  );
};
