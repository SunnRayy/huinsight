/** Phase 3B (P4): Active LLM Primary -> Fallbacks chain health check & recent runs card on /ai-models. */
import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import * as apiBarrel from '../../src/services/api';
import {
  MemoImportApiError,
  memoImportApi,
  type ChainModelHealthStep,
  type LLMChainHealthResponse,
} from '../../src/services/api/memoImport';
import { useLanguage } from '../../src/context/useLanguage';
import { formatDate, formatTime } from '../../src/utils/formatMoney';
import { formatRunDuration } from '../advisor/RunRecordStrip';
import { ActionBtn, ChipBtn, Icon, Notice, Pill } from '../operations';

export interface ChainHealthCheckCardProps {
  refreshTrigger?: number;
}

const CARD_STYLE: React.CSSProperties = {
  borderRadius: 12, border: '1px solid var(--color-border)', background: 'var(--color-card)',
  padding: 18, marginBottom: 24, display: 'flex', flexDirection: 'column', gap: 14,
};

const ROW_STYLE: React.CSSProperties = {
  display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between',
  gap: 10, padding: '10px 12px', borderRadius: 8,
  border: '1px solid var(--color-border-soft)', background: 'var(--color-bg)',
};

const RUN_ROW_STYLE: React.CSSProperties = {
  display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between',
  gap: 8, padding: '6px 10px', borderRadius: 6,
  border: '1px solid var(--color-border-soft)', fontSize: 12, color: 'var(--color-fg-2)',
};

const TIME_OPTS: Intl.DateTimeFormatOptions = { hour: '2-digit', minute: '2-digit' };

function resolveHealthApi() {
  const b = apiBarrel as Partial<typeof memoImportApi> & { api?: Partial<typeof memoImportApi> };
  return {
    getLLMHealthCheck: b.getLLMHealthCheck ?? b.api?.getLLMHealthCheck ?? memoImportApi.getLLMHealthCheck,
    runLLMHealthCheck: b.runLLMHealthCheck ?? b.api?.runLLMHealthCheck ?? memoImportApi.runLLMHealthCheck,
  };
}

function overallTone(status: LLMChainHealthResponse['overall_status']) {
  return status === 'healthy' ? ('success' as const) : status === 'degraded' ? ('warning' as const) : ('danger' as const);
}

function configTone(status: ChainModelHealthStep['config_status']) {
  return status === 'ready' ? ('success' as const) : status === 'missing_key' ? ('danger' as const) : ('warning' as const);
}

function renderProbeBadge(step: ChainModelHealthStep, t: TFunction<'system'>): React.ReactNode {
  if (step.probe_status === 'ok') {
    const label = typeof step.probe_latency_ms === 'number'
      ? t('llmHealth.probeStatus.ok', { ms: Math.round(step.probe_latency_ms) })
      : t('llmHealth.probeStatus.okNoMs');
    return <Pill tone="success">{label}</Pill>;
  }
  if (step.probe_status === 'error') {
    const err = step.probe_error_type || 'Error';
    const label = typeof step.probe_latency_ms === 'number'
      ? t('llmHealth.probeStatus.errorWithMs', { err, ms: Math.round(step.probe_latency_ms) })
      : t('llmHealth.probeStatus.error', { err });
    return <Pill tone="danger">{label}</Pill>;
  }
  return <Pill tone="neutral">{t(`llmHealth.probeStatus.${step.probe_status === 'skipped' ? 'skipped' : 'not_run'}`)}</Pill>;
}

export const ChainHealthCheckCard: React.FC<ChainHealthCheckCardProps> = ({ refreshTrigger = 0 }) => {
  const { t } = useTranslation('system');
  const { lang } = useLanguage();
  const [data, setData] = useState<LLMChainHealthResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [probing, setProbing] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);

  const loadStatic = useCallback(async (isActive?: () => boolean) => {
    const { getLLMHealthCheck } = resolveHealthApi();
    if (typeof getLLMHealthCheck !== 'function') return;
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await getLLMHealthCheck();
      if (isActive && !isActive()) return;
      if (res && Array.isArray(res.chain)) setData(res);
    } catch (err) {
      if (isActive && !isActive()) return;
      if (err instanceof MemoImportApiError && err.status === 0) return;
      setLoadFailed(true);
    } finally {
      if (!isActive || isActive()) setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    void loadStatic(() => active);
    return () => { active = false; };
  }, [loadStatic, refreshTrigger]);

  const handleLiveProbe = async () => {
    const { runLLMHealthCheck } = resolveHealthApi();
    if (typeof runLLMHealthCheck !== 'function') return;
    setProbing(true);
    setLoadFailed(false);
    try {
      const res = await runLLMHealthCheck(true);
      if (res && Array.isArray(res.chain)) setData(res);
    } catch {
      setLoadFailed(true);
    } finally {
      setProbing(false);
    }
  };

  return (
    <div data-testid="chain-health-check-card" style={CARD_STYLE}>
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Icon name="monitoring" size={18} color="var(--color-primary)" />
            <h2 style={{ margin: 0, fontSize: 14, fontWeight: 700, color: 'var(--color-fg-1)' }}>{t('llmHealth.title')}</h2>
            {data && (
              <span data-testid="chain-health-overall-pill">
                <Pill tone={overallTone(data.overall_status)}>{t(`llmHealth.overall.${data.overall_status}`)}</Pill>
              </span>
            )}
            {data && (
              <Pill tone="neutral">{t('llmHealth.readySummary', { ready: data.ready_count, total: data.total_chain_count })}</Pill>
            )}
          </div>
          <p style={{ margin: '4px 0 0', fontSize: 12, color: 'var(--color-fg-3)' }}>
            {t('llmHealth.subtitle')}
            {data?.checked_at
              ? ` · ${t('llmHealth.checkedAt', { time: `${formatDate(data.checked_at, lang)} ${formatTime(data.checked_at, lang, TIME_OPTS)}` })}`
              : ''}
          </p>
        </div>

        <ChipBtn type="button" primary data-testid="test-active-chain-btn" icon="network_check" onClick={handleLiveProbe} disabled={probing || loading}>
          {probing ? t('llmHealth.testingChain') : t('llmHealth.testActiveChain')}
        </ChipBtn>
      </div>

      {loading && !data && <div style={{ fontSize: 12, color: 'var(--color-fg-3)' }}>{t('llmHealth.loading')}</div>}

      {loadFailed && (
        <Notice tone="danger" action={<ChipBtn onClick={() => void loadStatic()}>{t('llmHealth.retry')}</ChipBtn>}>
          {t('llmHealth.loadError')}
        </Notice>
      )}

      {data && data.warnings.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {data.warnings.map((w) => (
            <React.Fragment key={w}>
              <Notice tone="warning">{t(`llmHealth.warnings.${w}`, { defaultValue: '' }) || w}</Notice>
            </React.Fragment>
          ))}
        </div>
      )}

      {data && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {data.chain.length === 0 ? (
            <div style={{ fontSize: 12, color: 'var(--color-fg-3)' }}>{t('llmHealth.emptyChain')}</div>
          ) : (
            data.chain.map((step) => (
              <div key={`${step.index}-${step.model}`} data-testid={`chain-step-${step.index}`} style={ROW_STYLE}>
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--color-fg-3)' }}>{`#${step.index + 1}`}</span>
                  <Pill tone={step.role === 'primary' ? 'primary' : 'neutral'}>{t(`llmHealth.role.${step.role}`)}</Pill>
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, fontWeight: 600, color: 'var(--color-fg-1)' }}>{step.model}</span>
                  {step.channel_name && <span style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>{step.channel_name}</span>}
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6 }}>
                  <Pill tone={step.key_configured ? 'success' : 'neutral'}>
                    {step.key_configured ? t('llmHealth.keyStatus.configured') : t('llmHealth.keyStatus.missing')}
                    {step.api_key_env ? ` (${step.api_key_env})` : ''}
                  </Pill>
                  <Pill tone={configTone(step.config_status)}>{t(`llmHealth.configStatus.${step.config_status}`)}</Pill>
                  {renderProbeBadge(step, t)}
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {data && (
        <div style={{ borderTop: '1px solid var(--color-border-soft)', paddingTop: 12 }}>
          <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', marginBottom: 8 }}>
            <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>{t('llmHealth.recentRuns.title')}</span>
            <span style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>{t('llmHealth.recentRuns.subtitle')}</span>
          </div>
          {data.recent_runs.length === 0 ? (
            <div style={{ fontSize: 12, color: 'var(--color-fg-3)' }}>{t('llmHealth.recentRuns.empty')}</div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {data.recent_runs.map((run) => {
                const dur = formatRunDuration(run.duration_ms, run.primary_model != null || run.fallback_used != null);
                return (
                  <div key={run.id} data-testid={`recent-llm-run-${run.id}`} style={RUN_ROW_STYLE}>
                    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
                      <span style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
                        {`${formatDate(run.created_at, lang)} ${formatTime(run.created_at, lang, TIME_OPTS)}`}
                      </span>
                      {run.report_type && <Pill tone="neutral">{run.report_type}</Pill>}
                      <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--color-fg-1)' }}>{run.model_used}</span>
                      {run.fallback_used === true && <Pill tone="warning">{t('llmHealth.recentRuns.fallbackBadge')}</Pill>}
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      {dur && <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11 }}>{dur}</span>}
                      {run.total_tokens > 0 && (
                        <span style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
                          {t('llmHealth.recentRuns.tokens', { count: run.total_tokens.toLocaleString() })}
                        </span>
                      )}
                      <Pill tone={run.success ? 'success' : 'danger'}>
                        {run.success ? t('llmHealth.recentRuns.ok') : t('llmHealth.recentRuns.failed')}
                      </Pill>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
