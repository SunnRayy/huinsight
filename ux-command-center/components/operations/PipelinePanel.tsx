import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { OperationsAPI } from '../../src/services/api';
import type {
  PipelinePhase,
  PipelineStatusResponse,
  PipelineStepResult,
  SourceFreshness,
} from '../../src/services/api';
import { useMoney } from '../../src/utils/useMoney';
import { CNY_UNKNOWN, servedOf, type Served } from '../../src/services/servedCurrency';

// Contract: docs/api-specs/operations-pipeline.md (Sections B–E)

const fmtDuration = (ms: number): string =>
  ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`;

const fmtTimestamp = (iso: string): string => {
  // "2026-06-10T14:03:22" → "2026-06-10 14:03" (naive local — never convert as UTC)
  const m = iso.match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/);
  return m ? `${m[1]} ${m[2]}` : iso;
};

const fmtShortDate = (iso: string): string => {
  const m = iso.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return iso;
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return `${months[Number(m[2]) - 1]} ${Number(m[3])}`;
};

const integrityTone: Record<string, string> = {
  ok: 'border-[var(--fill-success-soft)] bg-[var(--fill-success-soft)] text-[var(--zone-green-fg)]',
  degraded: 'border-[var(--fill-warning-soft)] bg-[var(--fill-warning-soft)] text-[var(--zone-yellow-fg)]',
  failed: 'border-[var(--fill-danger-soft)] bg-[var(--fill-danger-soft)] text-[var(--zone-red-fg)]',
};

const stalenessTone: Record<SourceFreshness['staleness'], string> = {
  fresh: 'border-[var(--fill-success-soft)] bg-[var(--fill-success-soft)] text-[var(--zone-green-fg)]',
  aging: 'border-[var(--fill-warning-soft)] bg-[var(--fill-warning-soft)] text-[var(--zone-yellow-fg)]',
  stale: 'border-[var(--fill-danger-soft)] bg-[var(--fill-danger-soft)] text-[var(--zone-red-fg)]',
};

const stepDotTone = (step: PipelineStepResult | undefined): string => {
  if (!step) return 'bg-[var(--color-fg-5)]';
  return step.status === 'ok' ? 'bg-[var(--color-success)]' : 'bg-[var(--color-danger)]';
};

const PhaseNode: React.FC<{
  phase: PipelinePhase;
  step: PipelineStepResult | undefined;
  stepsTracked: boolean;
}> = ({ phase, step, stepsTracked }) => {
  const { t } = useTranslation('operations');
  const writesLine = t('pipelinePanel.tooltip.writes', { tables: phase.tables_written.join(', ') || '—' });
  const tooltip = step?.error
    ? `${phase.description}\n${t('pipelinePanel.tooltip.error', { error: step.error })}`
    : stepsTracked
      ? `${phase.description}\n${writesLine}`
      : `${phase.description}\n${writesLine}\n${t('pipelinePanel.tooltip.notTracked')}`;
  return (
    <div className="flex min-w-0 flex-1 flex-col items-center gap-1" title={tooltip}>
      <span className="text-xs font-semibold text-[var(--color-fg-2)]">{phase.phase_id}</span>
      <span className={`h-2.5 w-2.5 rounded-full ${stepDotTone(step)}`} />
      <span className="font-mono text-[10px] text-[var(--color-fg-3)]">
        {step ? fmtDuration(step.duration_ms) : '—'}
      </span>
      <span className="max-w-full truncate text-[10px] text-[var(--color-fg-4)]">{phase.name}</span>
    </div>
  );
};

export const PipelinePanel: React.FC = () => {
  const { t } = useTranslation('operations');
  const [data, setData] = useState<PipelineStatusResponse | null>(null);
  const [served, setServed] = useState<Served>(CNY_UNKNOWN);
  const money = useMoney(served);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const response = await OperationsAPI.getPipelineStatus();
        if (mounted) { setServed(servedOf(response)); setData(response); }
      } catch (err) {
        console.error(err);
        if (mounted) setError(t('pipelinePanel.loadError'));
      } finally {
        if (mounted) setLoading(false);
      }
    })();
    return () => {
      mounted = false;
    };
  }, [t]);

  if (loading) {
    return (
      <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-6 text-sm text-[var(--color-fg-2)] shadow-sm">
        {t('pipelinePanel.loading')}
      </div>
    );
  }
  if (error || !data) {
    return (
      <div className="rounded-lg border border-[var(--fill-danger-soft)] bg-[var(--fill-danger-soft)] p-4 text-sm text-[var(--zone-red-fg)]">
        {error ?? t('pipelinePanel.loadError')}
      </div>
    );
  }

  const { phases, last_run: lastRun, sources } = data;
  const stepsByPhase = new Map<string, PipelineStepResult>(
    (lastRun?.steps ?? []).map((s) => [s.phase_id, s]),
  );
  const stepsTracked = (lastRun?.steps?.length ?? 0) > 0;
  const nwPct = lastRun?.net_worth_change_pct;

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--color-border)] px-6 py-3">
          <h2 className="text-sm font-bold text-[var(--color-fg-1)]">{t('pipelinePanel.title')}</h2>
          {lastRun ? (
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <span className="text-[var(--color-fg-3)]">{t('pipelinePanel.lastSync', { timestamp: fmtTimestamp(lastRun.timestamp) })}</span>
              <span className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${integrityTone[lastRun.integrity_status]}`}>
                {lastRun.integrity_result} {lastRun.integrity_status}
              </span>
              <span className={`font-mono text-xs ${nwPct == null ? 'text-[var(--color-fg-4)]' : nwPct >= 0 ? 'text-[var(--zone-green-fg)]' : 'text-[var(--zone-red-fg)]'}`}>
                {t('pipelinePanel.nwDelta')} {nwPct == null ? '—' : `${nwPct >= 0 ? '+' : ''}${nwPct.toFixed(2)}%`}
              </span>
              {lastRun.warning_count > 0 && (
                <span className="text-xs font-semibold text-[var(--zone-yellow-fg)]">⚠ {lastRun.warning_count}</span>
              )}
            </div>
          ) : (
            <span className="text-sm text-[var(--color-fg-3)]">{t('pipelinePanel.noSyncRecorded')}</span>
          )}
        </div>
        <div className="px-6 py-4">
          <div className="flex items-start gap-1">
            {phases.map((phase, idx) => (
              <React.Fragment key={phase.phase_id}>
                {idx > 0 && <div className="mt-[22px] h-px w-3 shrink-0 bg-[var(--color-fg-5)] sm:w-5" />}
                <PhaseNode
                  phase={phase}
                  step={stepsByPhase.get(phase.phase_id)}
                  stepsTracked={stepsTracked}
                />
              </React.Fragment>
            ))}
          </div>
          {lastRun && !stepsTracked && (
            <p className="mt-2 text-xs text-[var(--color-fg-4)]">{t('pipelinePanel.stepsNotTracked')}</p>
          )}
        </div>
      </div>

      <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] shadow-sm">
        <div className="border-b border-[var(--color-border)] px-6 py-3">
          <h2 className="text-sm font-bold text-[var(--color-fg-1)]">{t('pipelinePanel.sourceFreshness')}</h2>
        </div>
        <div className="grid grid-cols-1 gap-3 px-6 py-4 sm:grid-cols-2 xl:grid-cols-4">
          {sources.map((source) => (
            <div key={source.source_system} className="rounded-lg border border-[var(--color-border)] p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-sm font-semibold text-[var(--color-fg-1)]">{source.display_name}</span>
                <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${stalenessTone[source.staleness]}`}>
                  {source.staleness}
                </span>
              </div>
              <p className="mt-1 font-mono text-xs text-[var(--color-fg-2)]">
                {source.latest_snapshot} · {source.snapshot_age_days === 0 ? t('pipelinePanel.today') : t('pipelinePanel.daysAgo', { days: source.snapshot_age_days })}
              </p>
              <p className="mt-1 text-xs text-[var(--color-fg-3)]">
                {source.active_assets} {source.active_assets === 1 ? t('pipelinePanel.asset') : t('pipelinePanel.assets')} · {money.node(source.total_value, source.total_value_reason, { signStyle: 'prefix' })}
              </p>
              <p className="mt-1 text-xs text-[var(--color-fg-4)]">
                {source.last_price_refresh
                  ? t('pipelinePanel.pricesRefreshed', { refreshed: source.price_refreshed_assets, active: source.active_assets, date: fmtShortDate(source.last_price_refresh) })
                  : t('pipelinePanel.pricesFileValues')}
              </p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
