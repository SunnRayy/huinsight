/** Phase 2B Monthly-Check Cockpit orchestrator (docs/api-specs/monthly-check-cockpit.md Section C). */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import { useCurrency } from '../../src/context/useCurrency';
import { useLanguage } from '../../src/context/useLanguage';
import { CNY_UNKNOWN, servedOf, type Served } from '../../src/services/servedCurrency';
import { formatDate } from '../../src/utils/formatMoney';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { ScenarioPackExportModal } from '../export/ScenarioPackExportModal';
import { ServedCnyNote } from '../ServedCnyNote';
import { ActionBtn, Card, Notice, Pill } from '../operations';
import { CockpitIntakeCard } from './CockpitIntakeCard';
import { CockpitRatioCard } from './CockpitRatioCard';
import { CockpitValuationCard } from './CockpitValuationCard';
import { CockpitWatchersDecisionsCards } from './CockpitWatchersDecisionsCards';
import type { MonthlyCheckOverallStatus, MonthlyCheckResponse } from './monthlyCheckTypes';

type PillTone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger';

const OVERALL_STATUS_TONE: Record<MonthlyCheckOverallStatus, PillTone> = {
  ready: 'success',
  attention_needed: 'warning',
  blocked_data: 'danger',
  partial_error: 'danger',
};

const KPI_STRIP_STYLE: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))',
  gap: 10,
  marginTop: 12,
};

const KPI_TILE_STYLE: React.CSSProperties = {
  padding: '10px 12px',
  borderRadius: 8,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
};

const KPI_TITLE_STYLE: React.CSSProperties = {
  fontSize: 10,
  fontWeight: 700,
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  color: 'var(--color-fg-4)',
};

const KPI_DETAIL_STYLE: React.CSSProperties = {
  fontSize: 12,
  fontWeight: 600,
  color: 'var(--color-fg-1)',
  marginTop: 4,
};

const STEPS_GUIDE_STYLE: React.CSSProperties = {
  display: 'flex',
  flexWrap: 'wrap',
  alignItems: 'center',
  gap: '8px 16px',
  padding: '10px 14px',
  borderRadius: 10,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-card)',
  fontSize: 12,
  color: 'var(--color-fg-2)',
};

const STEP_CHIP_STYLE: React.CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  padding: '3px 9px',
  borderRadius: 99,
  background: 'var(--color-bg)',
  border: '1px solid var(--color-border-soft)',
  fontSize: 11,
  fontWeight: 600,
  color: 'var(--color-fg-1)',
};

export const MonthlyCheckCockpit: React.FC = () => {
  const { t } = useTranslation('reports');
  const { lang } = useLanguage();
  const { currency } = useCurrency();

  const [data, setData] = useState<MonthlyCheckResponse | null>(null);
  const [served, setServed] = useState<Served>(CNY_UNKNOWN);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const reqIdRef = useRef(0);

  const load = useCallback(async (isRefresh = false) => {
    const reqId = ++reqIdRef.current;
    if (isRefresh) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const res = await api.getMonthlyCheckSnapshot();
      if (reqId !== reqIdRef.current) return;
      setData(res);
      setServed(servedOf(res));
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      setError(err instanceof Error ? err.message : t('monthlyCheck.loadFailed'));
    } finally {
      if (reqId === reqIdRef.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [t]);

  useEffect(() => {
    void load(false);
  }, [load, currency]);

  const summary = data?.checklist_summary ?? null;

  const formatDataKpi = () => {
    if (!summary || summary.stale_sources_count == null) return '—';
    if (summary.data_ready) {
      return t('monthlyCheck.kpi.dataReady', { stale: summary.stale_sources_count });
    }
    return t('monthlyCheck.kpi.dataBlocked', {
      stale: summary.stale_sources_count,
      unknown: summary.unknown_sources_count ?? 0,
    });
  };

  const formatRatioKpi = () => {
    if (!summary || summary.ratio_actions_count == null) return '—';
    if (summary.unexempted_drifting_count == null) {
      return t('monthlyCheck.kpi.ratioActionsNoTargets', { actions: summary.ratio_actions_count });
    }
    return t('monthlyCheck.kpi.ratioActions', {
      actions: summary.ratio_actions_count,
      drifting: summary.unexempted_drifting_count,
    });
  };

  const formatValuationKpi = () => {
    if (!summary || summary.valuation_recheck_count == null) return '—';
    return t('monthlyCheck.kpi.valuationCounts', {
      recheck: summary.valuation_recheck_count,
      vetoed: summary.valuation_vetoed_count ?? 0,
      incomplete: summary.valuation_incomplete_count ?? 0,
    });
  };

  const formatWatchKpi = () => {
    if (!summary || summary.deadlines_overdue_count == null) return '—';
    return t('monthlyCheck.kpi.watchCounts', {
      overdue: summary.deadlines_overdue_count,
      dueSoon: summary.deadlines_due_soon_count ?? 0,
      theses: summary.theses_due_count ?? 0,
    });
  };

  const formatDecisionsKpi = () => {
    if (!summary || summary.decisions_required_count == null) return '—';
    return t('monthlyCheck.kpi.decisionsCounts', {
      required: summary.decisions_required_count,
      unassessed: summary.valuation_not_assessed_count ?? 0,
    });
  };

  return (
    <div
      data-testid="monthly-check-cockpit"
      style={{ padding: '20px 24px 48px', display: 'grid', gap: 16, maxWidth: 1440, margin: '0 auto' }}
    >
      {/* Top action bar */}
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18, fontWeight: 700, color: 'var(--color-fg-1)' }}>
            {t('monthlyCheck.title')}
          </h2>
          <p style={{ margin: '2px 0 0', fontSize: 12, color: 'var(--color-fg-3)' }}>
            {t('monthlyCheck.subtitle')}
          </p>
        </div>
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <ActionBtn
            icon="ios_share"
            variant="secondary"
            onClick={() => setExportModalOpen(true)}
          >
            {t('monthlyCheck.exportPack')}
          </ActionBtn>
          <ActionBtn
            icon="refresh"
            variant="secondary"
            disabled={loading || refreshing}
            onClick={() => void load(true)}
          >
            {refreshing ? t('monthlyCheck.refreshing') : t('monthlyCheck.refresh')}
          </ActionBtn>
        </div>
      </div>

      {/* Compact 3-Step Monthly Check Guide */}
      <div data-testid="monthly-check-steps-guide" style={STEPS_GUIDE_STYLE}>
        <strong style={{ fontSize: 12, color: 'var(--color-fg-1)' }}>{t('monthlyCheck.stepsGuide.title')}</strong>
        <span style={STEP_CHIP_STYLE}>{t('monthlyCheck.stepsGuide.step1')}</span>
        <span style={STEP_CHIP_STYLE}>{t('monthlyCheck.stepsGuide.step2')}</span>
        <span style={STEP_CHIP_STYLE}>{t('monthlyCheck.stepsGuide.step3')}</span>
      </div>

      <ServedCnyNote served={served} />

      {/* Initial loading */}
      {loading && !data && (
        <div data-testid="monthly-check-loading" style={{ padding: 24, fontSize: 13, color: 'var(--color-fg-3)' }}>
          {t('monthlyCheck.loading')}
        </div>
      )}

      {/* Error state: full banner with Retry when no data; dismissible banner + retry when refresh fails */}
      {error && !data && (
        <div data-testid="monthly-check-error">
          <Notice
            tone="danger"
            action={(
              <ActionBtn variant="secondary" onClick={() => void load(false)}>
                {t('monthlyCheck.retry')}
              </ActionBtn>
            )}
          >
            {error}
          </Notice>
        </div>
      )}
      {error && data && (
        <ActionErrorBanner message={error} onDismiss={() => setError(null)} testId="monthly-check-refresh-error" />
      )}

      {data && summary && (
        <>
          {/* Readiness Strip */}
          <div data-testid="monthly-check-readiness-strip">
            <Card padding={16}>
              <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                    {t('monthlyCheck.readinessTitle')}
                  </span>
                  <span data-testid="monthly-check-overall-status">
                    <Pill tone={OVERALL_STATUS_TONE[summary.overall_status]}>
                      {t(`monthlyCheck.overallStatus.${summary.overall_status}`)}
                    </Pill>
                  </span>
                </div>
                <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
                  {t('monthlyCheck.asOf', { date: formatDate(data.as_of, lang) })}
                </span>
              </div>

              <div style={KPI_STRIP_STYLE}>
                <div style={KPI_TILE_STYLE}>
                  <div style={KPI_TITLE_STYLE}>{t('monthlyCheck.kpi.dataLabel')}</div>
                  <div style={KPI_DETAIL_STYLE}>{formatDataKpi()}</div>
                </div>
                <div style={KPI_TILE_STYLE}>
                  <div style={KPI_TITLE_STYLE}>{t('monthlyCheck.kpi.ratioLabel')}</div>
                  <div style={KPI_DETAIL_STYLE}>{formatRatioKpi()}</div>
                </div>
                <div style={KPI_TILE_STYLE}>
                  <div style={KPI_TITLE_STYLE}>{t('monthlyCheck.kpi.valuationLabel')}</div>
                  <div style={KPI_DETAIL_STYLE}>{formatValuationKpi()}</div>
                </div>
                <div style={KPI_TILE_STYLE}>
                  <div style={KPI_TITLE_STYLE}>{t('monthlyCheck.kpi.watchLabel')}</div>
                  <div style={KPI_DETAIL_STYLE}>{formatWatchKpi()}</div>
                </div>
                <div style={KPI_TILE_STYLE}>
                  <div style={KPI_TITLE_STYLE}>{t('monthlyCheck.kpi.decisionsLabel')}</div>
                  <div style={KPI_DETAIL_STYLE}>{formatDecisionsKpi()}</div>
                </div>
              </div>
            </Card>
          </div>

          {/* Partial failure notice (never hides blocker notices below) */}
          {(summary.partial || data.failed_sections.length > 0) && (
            <div data-testid="monthly-check-partial-notice">
              <Notice tone="warning">
                {t('monthlyCheck.partialErrorBanner', {
                  sections: data.failed_sections
                    .map((f) => t(`monthlyCheck.sections.${f.section}`, { defaultValue: f.section }))
                    .join(t('monthlyCheck.listSeparator')),
                })}
              </Notice>
            </div>
          )}

          {/* Blocker reasons notices — ALWAYS shown whenever blocker_reasons is non-empty, even when partial === true */}
          {summary.blocker_reasons.length > 0 && (
            <div data-testid="monthly-check-blockers" style={{ display: 'grid', gap: 8 }}>
              {summary.blocker_reasons.map((reason) => (
                <React.Fragment key={reason}>
                  <Notice tone="danger">
                    {t(`monthlyCheck.blockers.${reason}`, { defaultValue: reason })}
                  </Notice>
                </React.Fragment>
              ))}
            </div>
          )}

          {/* Section 1: Data Freshness & Month-End Intake */}
          <CockpitIntakeCard data={data.intake_and_freshness} summary={summary} />

          {/* Section 2: Ratio Lights & Investable Denominator */}
          <CockpitRatioCard ratio={data.ratio_management} served={served} />

          {/* Section 3: Core Index Valuation & Anchors */}
          <CockpitValuationCard valuation={data.valuation} />

          {/* Sections 4 & 5: Watch Desk + Bidirectional Required Decisions */}
          <CockpitWatchersDecisionsCards
            watchers={data.watchers}
            decisions={data.decisions_queue}
            served={served}
          />
        </>
      )}
      <ScenarioPackExportModal
        open={exportModalOpen}
        onClose={() => setExportModalOpen(false)}
        defaultPack="monthly_check"
      />
    </div>
  );
};
