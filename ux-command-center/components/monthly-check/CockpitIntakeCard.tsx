/** Section 1 of Monthly-Check Cockpit: Data Freshness & Month-End Intake. */
import React from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import type { MonthEndInput } from '../../src/services/api';
import { formatDate } from '../../src/utils/formatMoney';
import { Card, CardHeader, Notice, Pill } from '../operations';
import { monthEndInputText, monthLabel } from '../performance/monthEndLabels';
import type { MonthlyCheckChecklistSummary, MonthlyCheckIntakeSection } from './monthlyCheckTypes';

type PillTone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger';

const MONTH_STATE_TONE: Record<string, PillTone> = {
  reviewed: 'success',
  included: 'success',
  in_progress: 'primary',
  waiting: 'warning',
  queued: 'warning',
};

const LINK_STYLE: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 600,
  color: 'var(--color-primary)',
  textDecoration: 'none',
  whiteSpace: 'nowrap',
};

const STAT_BOX: React.CSSProperties = {
  padding: '10px 12px',
  borderRadius: 8,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
};

const STAT_LABEL: React.CSSProperties = {
  fontSize: 10,
  fontWeight: 700,
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  color: 'var(--color-fg-4)',
};

const STAT_VAL: React.CSSProperties = {
  fontFamily: 'var(--font-mono)',
  fontSize: 14,
  fontWeight: 700,
  color: 'var(--color-fg-1)',
  marginTop: 4,
};

const CHIP_ROW: React.CSSProperties = {
  display: 'flex',
  flexWrap: 'wrap',
  gap: 6,
  alignItems: 'center',
};

const SOURCE_CHIP: React.CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
  padding: '4px 8px',
  borderRadius: 6,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
  fontSize: 11,
  fontFamily: 'var(--font-mono)',
  color: 'var(--color-fg-2)',
};

interface Props {
  data: MonthlyCheckIntakeSection | null;
  summary: MonthlyCheckChecklistSummary;
}

export const CockpitIntakeCard: React.FC<Props> = ({ data, summary }) => {
  const { t } = useTranslation('reports');
  const { t: tPerf } = useTranslation('performance');
  const { lang } = useLanguage();

  const intakeHref = data?.links.intake || '/import';
  const headerRight = data ? (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
      <Link to={intakeHref} data-testid="cockpit-link-intake" style={LINK_STYLE}>
        {t('monthlyCheck.intake.openIntake')}
      </Link>
      <Link to={data.links.data_sources} data-testid="cockpit-link-data-sources" style={LINK_STYLE}>
        {t('monthlyCheck.intake.openDataSources')}
      </Link>
    </div>
  ) : undefined;

  return (
    <div data-testid="cockpit-section-intake">
      <Card padding={0}>
        <CardHeader
          icon="inventory_2"
          title={t('monthlyCheck.intake.title')}
          sub={t('monthlyCheck.intake.subtitle')}
          right={headerRight}
        />
        <div style={{ padding: '14px 20px 18px', display: 'grid', gap: 12 }}>
          {!data ? (
            <Notice tone="warning">{t('monthlyCheck.sectionUnavailable')}</Notice>
          ) : (
            <>
              {data.coverage.current_month_item == null && data.coverage.coverage_end == null && (
                <Notice
                  tone="danger"
                  action={
                    <Link to={intakeHref} data-testid="cockpit-no-coverage-cta" style={LINK_STYLE}>
                      {t('monthlyCheck.intake.goToIntake')}
                    </Link>
                  }
                >
                  {t('monthlyCheck.intake.noCoverageData')}
                </Notice>
              )}

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 10 }}>
                {/* Month-End Progress */}
                <div style={STAT_BOX}>
                  <div style={STAT_LABEL}>{t('monthlyCheck.intake.monthEndLabel')}</div>
                  {data.coverage.current_month_item ? (
                    <div style={{ display: 'grid', gap: 6, marginTop: 4 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 14, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                          {data.coverage.current_month_item.month}
                        </span>
                        <Pill tone={MONTH_STATE_TONE[data.coverage.current_month_item.state] ?? 'neutral'}>
                          {t(`monthlyCheck.intake.monthState.${data.coverage.current_month_item.state}`, {
                            defaultValue: data.coverage.current_month_item.state,
                          })}
                        </Pill>
                        {summary.month_end_overdue && (
                          <Pill tone="danger">{t('monthlyCheck.intake.overdue')}</Pill>
                        )}
                      </div>
                      {data.coverage.current_month_item.done != null && data.coverage.current_month_item.total != null && (
                        <div style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
                          {t('monthlyCheck.intake.inputsProgress', {
                            done: data.coverage.current_month_item.done,
                            total: data.coverage.current_month_item.total,
                          })}
                        </div>
                      )}
                    </div>
                  ) : (
                    <div style={STAT_VAL}>—</div>
                  )}
                  {(data.coverage.coverage_end || data.coverage.frozen_end) && (
                    <div style={{ fontSize: 11, color: 'var(--color-fg-3)', marginTop: 4 }}>
                      {t('monthlyCheck.intake.coverageDates', {
                        coverage: data.coverage.coverage_end ?? '—',
                        frozen: data.coverage.frozen_end ?? '—',
                      })}
                    </div>
                  )}
                  {data.coverage.queued_open_count > 0 && (
                    <div style={{ fontSize: 11, color: 'var(--zone-yellow-fg)', marginTop: 4 }}>
                      {t('monthlyCheck.intake.queuedOpenCount', { count: data.coverage.queued_open_count })}
                    </div>
                  )}
                </div>

                {/* Source Freshness */}
                <div style={STAT_BOX}>
                  <div style={STAT_LABEL}>{t('monthlyCheck.intake.sourcesLabel')}</div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6 }}>
                    <Pill tone="success">{t('monthlyCheck.intake.freshCount', { count: data.sources_summary.fresh })}</Pill>
                    {data.sources_summary.aging > 0 && (
                      <Pill tone="primary">{t('monthlyCheck.intake.agingCount', { count: data.sources_summary.aging })}</Pill>
                    )}
                    <Pill tone={data.sources_summary.stale > 0 ? 'danger' : 'neutral'}>
                      {t('monthlyCheck.intake.staleCount', { count: data.sources_summary.stale })}
                    </Pill>
                    {data.sources_summary.unknown > 0 && (
                      <Pill tone="danger">{t('monthlyCheck.intake.unknownCount', { count: data.sources_summary.unknown })}</Pill>
                    )}
                    {data.sources_summary.exempt > 0 && (
                      <Pill tone="neutral">{t('monthlyCheck.intake.exemptCount', { count: data.sources_summary.exempt })}</Pill>
                    )}
                  </div>
                  <div style={{ fontSize: 11, color: 'var(--color-fg-3)', marginTop: 6 }}>
                    {t('monthlyCheck.intake.enabledTotal', { count: data.sources_summary.total_enabled })}
                  </div>
                </div>

                {/* Latest Intake Run */}
                <div style={STAT_BOX}>
                  <div style={STAT_LABEL}>{t('monthlyCheck.intake.latestBatchLabel')}</div>
                  {data.latest_intake_run ? (
                    <div style={{ display: 'grid', gap: 4, marginTop: 4 }}>
                      <div style={{ fontFamily: 'var(--font-mono)', fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                        {t('monthlyCheck.intake.batchSummary', {
                          month: data.latest_intake_run.target_month,
                          files: data.latest_intake_run.file_count,
                        })}
                      </div>
                      <div style={{ fontSize: 11, color: 'var(--color-fg-3)', fontFamily: 'var(--font-mono)' }}>
                        {t('monthlyCheck.intake.batchCounts', {
                          passed: data.latest_intake_run.pass_count,
                          warned: data.latest_intake_run.warn_count,
                          failed: data.latest_intake_run.fail_count,
                        })}
                      </div>
                      {data.latest_intake_run.committed_at && (
                        <div style={{ fontSize: 11, color: 'var(--color-fg-4)' }}>
                          {formatDate(data.latest_intake_run.committed_at, lang)}
                        </div>
                      )}
                    </div>
                  ) : (
                    <div style={{ display: 'grid', gap: 6, marginTop: 6 }}>
                      <div style={{ fontSize: 12, color: 'var(--color-fg-4)' }}>
                        {t('monthlyCheck.intake.noLatestBatch')}
                      </div>
                      <Link to={intakeHref} data-testid="cockpit-no-batch-cta" style={LINK_STYLE}>
                        {t('monthlyCheck.intake.goToIntake')}
                      </Link>
                    </div>
                  )}
                </div>
              </div>

              {/* Pending month-end inputs */}
              {data.coverage.current_month_item?.inputs && data.coverage.current_month_item.inputs.some((i) => !i.done) && (
                <div style={CHIP_ROW} data-testid="cockpit-missing-inputs">
                  <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-fg-3)' }}>
                    {t('monthlyCheck.intake.missingInputsLabel')}
                  </span>
                  {data.coverage.current_month_item.inputs
                    .filter((inp) => !inp.done)
                    .map((inp, idx) => (
                      <span
                        key={`${inp.code}:${inp.source ?? inp.source_system ?? idx}`}
                        style={SOURCE_CHIP}
                      >
                        {monthEndInputText(tPerf, inp as MonthEndInput, {
                          month: monthLabel(`${data.coverage.current_month_item!.month}-01`, lang),
                        })}
                      </span>
                    ))}
                </div>
              )}

              {/* Stale sources list */}
              {data.sources_summary.stale_sources.length > 0 && (
                <div style={CHIP_ROW} data-testid="cockpit-stale-sources">
                  <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--zone-red-fg)' }}>
                    {t('monthlyCheck.intake.staleSourcesLabel')}
                  </span>
                  {data.sources_summary.stale_sources.map((src) => (
                    <span key={src.reader_key} style={SOURCE_CHIP}>
                      <strong>{src.reader_key}</strong>
                      <span>
                        {src.age_days != null
                          ? t('monthlyCheck.intake.ageDays', { days: src.age_days, limit: src.threshold_days })
                          : t('monthlyCheck.intake.throughDate', { date: src.data_through ?? '—' })}
                      </span>
                      {src.web_managed && <Pill tone="primary">{t('monthlyCheck.intake.webManaged')}</Pill>}
                    </span>
                  ))}
                </div>
              )}

              {/* Unknown sources list */}
              {data.sources_summary.unknown_sources.length > 0 && (
                <div style={CHIP_ROW} data-testid="cockpit-unknown-sources">
                  <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--zone-red-fg)' }}>
                    {t('monthlyCheck.intake.unknownSourcesLabel')}
                  </span>
                  {data.sources_summary.unknown_sources.map((src) => (
                    <span key={src.reader_key} style={SOURCE_CHIP}>
                      <strong>{src.reader_key}</strong>
                      <span style={{ color: 'var(--color-fg-4)' }}>
                        {t('monthlyCheck.intake.thresholdDays', { limit: src.threshold_days })}
                      </span>
                      {src.web_managed && <Pill tone="primary">{t('monthlyCheck.intake.webManaged')}</Pill>}
                    </span>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </Card>
    </div>
  );
};
