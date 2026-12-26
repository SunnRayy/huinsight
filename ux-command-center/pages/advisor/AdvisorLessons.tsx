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
import { ChipBtn, Notice } from '../../components/operations';
import { ActionErrorBanner } from '../../components/ActionErrorBanner';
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
  const [metricsLoadError, setMetricsLoadError] = useState<string | null>(null);
  const [metricsError, setMetricsError] = useState<string | null>(null);
  const [insightsError, setInsightsError] = useState<string | null>(null);
  // The library never loaded: an empty list would read as "no insights yet".
  const [insightsUnknown, setInsightsUnknown] = useState(false);

  const reasonOf = (e: unknown) => (e instanceof Error ? e.message : '');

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
      } else {
        setMetricsLoadError(t('behavioralRadar.errors.load', {
          message: metricsResult.status === 'rejected' ? reasonOf(metricsResult.reason) : '',
        }));
      }
      if (insightsResult.status === 'fulfilled' && Array.isArray(insightsResult.value)) {
        setInsights(insightsResult.value);
      } else {
        setInsightsUnknown(true);
        setInsightsError(t('insightManager.errors.load', {
          message: insightsResult.status === 'rejected' ? reasonOf(insightsResult.reason) : '',
        }));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const handleComputeMetrics = async () => {
    setComputingMetrics(true);
    setMetricsError(null);
    try {
      const result = await computeBehavioralMetrics();
      setMetrics(result.metrics);
    } catch (e) {
      setMetricsError(t('behavioralRadar.errors.compute', { message: reasonOf(e) }));
    } finally {
      setComputingMetrics(false);
    }
  };

  const refreshInsights = async () => {
    try {
      setInsights(await listInsights());
      setInsightsError(null);
      setInsightsUnknown(false);
    } catch (e) {
      setInsightsError(t('insightManager.errors.load', { message: reasonOf(e) }));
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
          <ActionErrorBanner message={metricsError} onDismiss={() => setMetricsError(null)} testId="behavior-metrics-error" />
          <BehavioralRadar metrics={metrics} onCompute={handleComputeMetrics} computing={computingMetrics} loadError={metricsLoadError} />
          {insightsUnknown ? (
            <div data-testid="insights-load-error">
              <Notice tone="danger" action={<ChipBtn icon="refresh" onClick={() => void refreshInsights()}>{t('insightManager.errors.retry')}</ChipBtn>}>
                {insightsError}
              </Notice>
            </div>
          ) : (
            <>
              <ActionErrorBanner message={insightsError} onDismiss={() => setInsightsError(null)} testId="insights-error" />
              <InsightManager insights={insights} onRefresh={refreshInsights} />
            </>
          )}
        </div>
      )}
    </AdvisorPageShell>
  );
};
