import React, { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api, ManagementAPI, OperationsAPI, SyncHistoryDetail, SyncHistoryRun } from '../src/services/api';
import { SinceLastSyncCard } from '../components/sinceLastSync/SinceLastSyncCard';
import { PipelinePanel } from '../components/operations';
import { StoredCnyNote } from '../components/StoredCnyNote';
import { useCurrency } from '../src/context/useCurrency';
import { useStoredCnyMoney } from '../src/utils/useMoney';

interface ReaderPreview {
  reader: string;
  status: string;
  holdings_count: number;
  transactions_count: number;
  warnings: string[];
  new_assets?: string[];
  conflicts?: string[];
}

type Severity = 'success' | 'info' | 'warning' | 'error';

const parseIntegrityScore = (integrityResult: string): number => {
  const ratioMatch = integrityResult.match(/(\d+)\/(\d+)/);
  if (ratioMatch) {
    const passed = Number(ratioMatch[1]);
    const total = Number(ratioMatch[2]);
    return total > 0 ? (passed / total) * 100 : 0;
  }
  const numeric = Number(integrityResult);
  return Number.isFinite(numeric) ? numeric : 0;
};

const classifyLogMessage = (msg: string): Severity => {
  const lower = msg.toLowerCase();
  if (lower.includes('passed') || lower.includes('success') || lower.includes('completed')) return 'success';
  if (lower.includes('failed') || lower.includes('error') || lower.includes('exception')) return 'error';
  if (lower.includes('exceeded') || lower.includes('mismatch') || lower.includes('warning') || lower.includes('threshold')) return 'warning';
  return 'info';
};

const severityTone: Record<Severity, string> = {
  success: 'border-[var(--fill-success-soft)] bg-[var(--fill-success-soft)] text-[var(--zone-green-fg)]',
  info: 'border-[var(--fill-primary-soft)] bg-[var(--fill-primary-soft)] text-[var(--color-primary)]',
  warning: 'border-[var(--fill-warning-soft)] bg-[var(--fill-warning-soft)] text-[var(--zone-yellow-fg)]',
  error: 'border-[var(--fill-danger-soft)] bg-[var(--fill-danger-soft)] text-[var(--zone-red-fg)]',
};

const severityRowTone: Record<Severity, string> = {
  success: 'border-[var(--fill-success-soft)] bg-[var(--fill-success-soft)]',
  info: 'border-[var(--color-primary)] bg-[var(--fill-primary-soft)]',
  warning: 'border-[var(--fill-warning-soft)] bg-[var(--fill-warning-soft)]',
  error: 'border-[var(--fill-danger-soft)] bg-[var(--fill-danger-soft)]',
};

const severityIcon: Record<Severity, string> = {
  success: 'check_circle',
  info: 'info',
  warning: 'warning',
  error: 'cancel',
};

const severityIconTone: Record<Severity, string> = {
  success: 'text-[var(--zone-green-fg)]',
  info: 'text-[var(--color-primary)]',
  warning: 'text-[var(--zone-yellow-fg)]',
  error: 'text-[var(--zone-red-fg)]',
};

const asList = (value: unknown) => (Array.isArray(value) ? value : []);

/** Integrity bar colour per status (design tokens; failed blocks, degraded is advisory). */
const INTEGRITY_BAR: Record<string, string> = {
  failed: 'bg-[var(--color-danger)]',
  degraded: 'bg-[var(--zone-orange)]',
  ok: 'bg-[var(--color-primary)]',
};

export const ImportWorkbench: React.FC = () => {
  const { t } = useTranslation(['system', 'common']);
  const { currency } = useCurrency();
  const stored = useStoredCnyMoney();
  const warningPreviewCount = 4;
  const [runs, setRuns] = useState<SyncHistoryRun[]>([]);
  const [selectedRun, setSelectedRun] = useState<SyncHistoryDetail | null>(null);
  const [checkTick, setCheckTick] = useState(0);  // reloads the since-last-sync check with the run list
  const [activeFilter, setActiveFilter] = useState<'meaningful' | 'all' | 'no_change' | 'failed'>('meaningful');
  const [loading, setLoading] = useState(true);
  const [previewing, setPreviewing] = useState(false);
  const [syncingNow, setSyncingNow] = useState(false);
  const [previewRows, setPreviewRows] = useState<ReaderPreview[]>([]);
  const [expandedPreviewDetails, setExpandedPreviewDetails] = useState<Record<string, boolean>>({});
  const [syncMessage, setSyncMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showAllWarnings, setShowAllWarnings] = useState(false);
  const [showSyncLog, setShowSyncLog] = useState(false);

  const loadRuns = async (filter: 'meaningful' | 'all' | 'no_change' | 'failed' = 'meaningful') => {
    setLoading(true);
    setError(null);
    try {
      const apiFilter = filter === 'failed' ? 'all' : filter;
      const history = await OperationsAPI.getSyncHistory(20, apiFilter);
      setRuns(history.runs || []);
      if (history.runs?.[0]) {
        const detail = await OperationsAPI.getSyncHistoryDetail(history.runs[0].id);
        setSelectedRun(detail);
        setShowAllWarnings(false);
        setShowSyncLog(false);
      } else {
        setSelectedRun(null);
        setShowAllWarnings(false);
        setShowSyncLog(false);
      }
    } catch (err) {
      console.error(err);
      setError(t('importWorkbench.loadError'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadRuns(activeFilter);
  }, [activeFilter]);

  const openRun = async (runId: string) => {
    try {
      const detail = await OperationsAPI.getSyncHistoryDetail(runId);
      setSelectedRun(detail);
      setError(null);
      setShowAllWarnings(false);
      setShowSyncLog(false);
    } catch (err) {
      console.error(err);
      setError(t('importWorkbench.runDetailError', { message: err instanceof Error ? err.message : '' }));
    }
  };

  const runPreview = async () => {
    setPreviewing(true);
    try {
      const response = await ManagementAPI.previewImports();
      setPreviewRows((response.readers || []) as ReaderPreview[]);
      setError(null);
    } catch (err) {
      console.error(err);
      setError(t('importWorkbench.previewError', { message: err instanceof Error ? err.message : '' }));
    } finally {
      setPreviewing(false);
    }
  };

  const startSyncNow = async () => {
    setSyncingNow(true);
    setSyncMessage(null);
    setError(null);
    try {
      await api.startSync();
      await new Promise((resolve) => setTimeout(resolve, 3500));
      await loadRuns(activeFilter);
      setCheckTick((n) => n + 1);
      setSyncMessage(t('importWorkbench.syncStartedMsg'));
    } catch (err) {
      console.error(err);
      setError(t('importWorkbench.syncStartError'));
    } finally {
      setSyncingNow(false);
    }
  };

  const filteredRuns = useMemo(() => runs.filter((run) => {
    if (activeFilter === 'failed') return run.alert || run.warning_count > 0;
    return true; // meaningful, all, no_change are filtered server-side
  }), [runs, activeFilter]);

  const selectedRunSources = asList(selectedRun?.sources_affected);
  const selectedRunReaderCounts = selectedRun?.reader_counts || {};
  const selectedRunWarnings = selectedRun?.warnings || [];
  const selectedRunInfoMessages = selectedRun?.info_messages || [];
  const selectedRunChecks = asList(selectedRun?.integrity_checks) as Array<{ passed?: boolean }>;
  const checksPassed = selectedRunChecks.filter((item) => !!item.passed).length;
  const detailIntegrityStatus = selectedRun?.integrity_status ?? (checksPassed < (selectedRunChecks.length || 1) ? 'failed' : 'ok');
  const showingAllWarnings = showAllWarnings || selectedRunWarnings.length <= warningPreviewCount;
  const visibleWarnings = showingAllWarnings ? selectedRunWarnings : selectedRunWarnings.slice(0, warningPreviewCount);

  return (
    <div className="min-h-screen bg-[var(--color-bg)] p-6 font-sans md:p-8">
      <div className="mx-auto max-w-[1360px] space-y-6">
        <header className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--color-border)] px-6 py-4">
            <p className="text-sm text-[var(--color-fg-3)]">{t('common:section.operations')} <span className="px-1">›</span> {t('importWorkbench.title')}</p>
          </div>

          <div className="flex flex-wrap items-start justify-between gap-4 px-6 py-5">
            <div>
              <h1 className="text-2xl font-bold text-[var(--color-fg-1)]">{t('importWorkbench.title')}</h1>
              <p className="mt-1 text-sm text-[var(--color-fg-2)]">{t('importWorkbench.subtitle')}</p>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={runPreview}
                disabled={previewing}
                className="rounded-lg bg-[var(--color-primary)] px-4 py-2 text-sm font-semibold text-white hover:bg-[var(--color-primary-hover)] disabled:opacity-60"
              >
                {previewing ? t('importWorkbench.runningEllipsis') : t('importWorkbench.runPreview')}
              </button>
              <button
                onClick={() => { loadRuns(activeFilter); setCheckTick((n) => n + 1); }}
                className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] px-4 py-2 text-sm font-semibold text-[var(--color-fg-2)] hover:bg-[var(--color-surface)]"
              >
                {t('importWorkbench.refreshRuns')}
              </button>
              <button
                onClick={startSyncNow}
                disabled={syncingNow}
                className="rounded-lg border border-[var(--fill-primary-soft)] bg-[var(--fill-primary-soft)] px-4 py-2 text-sm font-semibold text-[var(--color-primary)] hover:bg-[var(--fill-primary-soft)] disabled:opacity-60"
              >
                {syncingNow ? t('importWorkbench.syncInProgressEllipsis') : t('importWorkbench.syncNow')}
              </button>
            </div>
          </div>
        </header>

        {error && <div className="rounded-lg border border-[var(--fill-danger-soft)] bg-[var(--fill-danger-soft)] p-4 text-sm text-[var(--zone-red-fg)]">{error}</div>}
        {syncMessage && <div className="rounded-lg border border-[var(--fill-success-soft)] bg-[var(--fill-success-soft)] p-4 text-sm text-[var(--zone-green-fg)]">{syncMessage}</div>}

        <PipelinePanel />

        <SinceLastSyncCard refreshKey={checkTick} />

        {loading && <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-6 text-sm text-[var(--color-fg-2)] shadow-sm">{t('importWorkbench.loadingSyncHistory')}</div>}

        {!loading && (
          <section className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_560px]">
            <div className="overflow-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--color-border)] px-6 py-4">
                <div className="flex items-center gap-2 rounded-lg bg-[var(--fill-neutral-soft)] p-1 text-sm font-semibold">
                  <button onClick={() => setActiveFilter('meaningful')} className={`rounded-md px-3 py-1.5 ${activeFilter === 'meaningful' ? 'bg-[var(--color-card)] text-[var(--color-primary)] shadow-sm' : 'text-[var(--color-fg-2)]'}`}>{t('importWorkbench.filter.meaningful')}</button>
                  <button onClick={() => setActiveFilter('all')} className={`rounded-md px-3 py-1.5 ${activeFilter === 'all' ? 'bg-[var(--color-card)] text-[var(--color-primary)] shadow-sm' : 'text-[var(--color-fg-2)]'}`}>{t('importWorkbench.filter.allRuns')}</button>
                  <button onClick={() => setActiveFilter('no_change')} className={`rounded-md px-3 py-1.5 ${activeFilter === 'no_change' ? 'bg-[var(--color-card)] text-[var(--color-primary)] shadow-sm' : 'text-[var(--color-fg-2)]'}`}>{t('importWorkbench.filter.noChange')}</button>
                  <button onClick={() => setActiveFilter('failed')} className={`rounded-md px-3 py-1.5 ${activeFilter === 'failed' ? 'bg-[var(--color-card)] text-[var(--color-primary)] shadow-sm' : 'text-[var(--color-fg-2)]'}`}>{t('importWorkbench.filter.failed')}</button>
                </div>
                <span className="text-sm text-[var(--color-fg-3)]">{t('importWorkbench.runsCount', { count: filteredRuns.length })}</span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-left">
                  <thead className="bg-[var(--color-bg)] text-xs font-semibold uppercase tracking-[0.08em] text-[var(--color-fg-3)]">
                    <tr>
                      <th className="w-[32%] px-6 py-3 whitespace-nowrap">{t('importWorkbench.col.dateTime')}</th>
                      <th className="w-[1%] px-6 py-3 whitespace-nowrap">{t('importWorkbench.col.netWorthDelta')}</th>
                      <th className="w-[1%] px-6 py-3 whitespace-nowrap">{t('importWorkbench.col.integrity')}</th>
                      <th className="w-[1%] px-6 py-3 whitespace-nowrap">{t('importWorkbench.col.status')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--color-border-soft)] text-sm text-[var(--color-fg-2)]">
                    {filteredRuns.map((run) => {
                      const integrity = parseIntegrityScore(run.integrity_result);
                      const deltaValue = run.net_worth_delta || 0;
                      const isWarning = run.alert || run.warning_count > 0;
                      const isNoChange = run.is_no_change && !isWarning;
                      // integrity_status may be absent on legacy rows — derive from score as fallback.
                      const integrityStatus = run.integrity_status ?? (integrity < 100 ? 'failed' : 'ok');
                      const integrityBarColor = INTEGRITY_BAR[integrityStatus] ?? INTEGRITY_BAR.ok;
                      return (
                        <tr key={run.id} onClick={() => openRun(run.id)} className={`cursor-pointer hover:bg-[var(--color-surface)] ${isNoChange ? 'opacity-60' : ''}`}>
                          <td className="w-[32%] px-6 py-3">
                            <p className="font-medium text-[var(--color-fg-1)]">{run.timestamp ? run.timestamp.slice(0, 10) : t('importWorkbench.unknown')}</p>
                            <p className="text-sm text-[var(--color-fg-3)]">
                              {run.timestamp ? run.timestamp.slice(11, 16) : t('importWorkbench.notAvailable')}
                              {run.started_by === 'agent' && (
                                <span className="ml-2 inline-flex items-center gap-0.5 rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700" title={t('importWorkbench.startedByAgentTitle')}>
                                  <span className="material-symbols-outlined text-[13px]">smart_toy</span>
                                  {t('importWorkbench.startedByAgent')}
                                </span>
                              )}
                            </p>
                          </td>
                          <td className="w-[1%] px-6 py-3 whitespace-nowrap">
                            <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${deltaValue >= 0 ? 'bg-[var(--fill-success-soft)] text-[var(--zone-green-fg)]' : 'bg-[var(--fill-danger-soft)] text-[var(--zone-red-fg)]'}`}>
                              {deltaValue >= 0 ? '+' : ''}{deltaValue.toFixed(2)}%
                            </span>
                          </td>
                          <td className="w-[1%] px-6 py-3 whitespace-nowrap">
                            <div className="flex items-center gap-2">
                              <div className="h-2 w-20 overflow-hidden rounded-full bg-[var(--fill-neutral-soft)]">
                                <div className={`h-full ${integrityBarColor}`} style={{ width: `${Math.max(0, Math.min(100, integrity))}%` }} />
                              </div>
                              <span className={`font-medium ${integrityStatus === 'failed' ? 'text-[var(--zone-red-fg)]' : integrityStatus === 'degraded' ? 'text-[var(--zone-orange-fg)]' : 'text-[var(--color-fg-2)]'}`}>
                                {run.integrity_result}
                                {integrityStatus === 'degraded' && <span className="ml-1 text-[10px] font-semibold uppercase tracking-wide text-[var(--zone-orange-fg)]">{t('importWorkbench.advisory')}</span>}
                              </span>
                            </div>
                          </td>
                          <td className="w-[1%] px-6 py-3 whitespace-nowrap">
                            {isWarning ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-[var(--fill-danger-soft)] px-2.5 py-0.5 text-xs font-semibold text-[var(--zone-red-fg)]">
                                <span className="material-symbols-outlined text-[15px]">warning</span>
                                {t('importWorkbench.status.warning')}
                              </span>
                            ) : isNoChange ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-[var(--fill-neutral-soft)] px-2.5 py-0.5 text-xs font-semibold text-[var(--color-fg-3)]">
                                <span className="material-symbols-outlined text-[15px]">remove_circle</span>
                                {t('importWorkbench.status.noChange')}
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 rounded-full bg-[var(--fill-success-soft)] px-2.5 py-0.5 text-xs font-semibold text-[var(--zone-green-fg)]">
                                <span className="material-symbols-outlined text-[15px]">check_circle</span>
                                {t('importWorkbench.status.completed')}
                              </span>
                            )}
                          </td>
                        </tr>
                      );
                    })}

                    {filteredRuns.length === 0 && (
                      <tr>
                        <td colSpan={4} className="px-6 py-12 text-center text-sm text-[var(--color-fg-3)]">{t('importWorkbench.noRunsForFilter')}</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            <aside className="space-y-4">
              <article className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-6 shadow-sm">
                <div className="flex items-center justify-between">
                  <h2 className="text-lg font-semibold text-[var(--color-fg-1)]">{t('importWorkbench.runDetails')}</h2>
                </div>

                {!selectedRun && <p className="mt-4 text-sm text-[var(--color-fg-3)]">{t('importWorkbench.selectRunHint')}</p>}

                {selectedRun && (
                  <div className="mt-4 space-y-5">
                    {/* since-last-sync.md D1: the latest run's detail shows what changed since the sync before */}
                    <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] p-4">
                      <div className="flex items-center justify-between text-sm">
                        <span className="text-[var(--color-fg-3)]">{t('importWorkbench.source')}</span>
                        <span className="font-semibold text-[var(--color-fg-1)]">{selectedRun.type || 'sync'}</span>
                      </div>
                      <div className="mt-2 flex items-center justify-between text-sm">
                        <span className="text-[var(--color-fg-3)]">{t('importWorkbench.integrity')}</span>
                        <span className={`font-semibold ${detailIntegrityStatus === 'failed' ? 'text-[var(--zone-red-fg)]' : detailIntegrityStatus === 'degraded' ? 'text-[var(--zone-orange-fg)]' : 'text-[var(--color-fg-1)]'}`}>
                          {t('importWorkbench.checksPassed', { passed: checksPassed, total: selectedRunChecks.length || 0 })}
                          {detailIntegrityStatus === 'degraded' && <span className="ml-1 text-[10px] font-semibold uppercase tracking-wide text-[var(--zone-orange-fg)]">{t('importWorkbench.advisory')}</span>}
                        </span>
                      </div>
                    </div>

                    {selectedRunSources.length > 0 && (
                      <div>
                        <p className="text-sm font-medium text-[var(--color-fg-3)]">{t('importWorkbench.sourcesAffected')}</p>
                        <div className="mt-2 flex flex-wrap gap-2">
                          {selectedRunSources.map((source) => (
                            <span key={String(source)} className="rounded-full bg-[var(--fill-primary-soft)] px-2 py-0.5 text-xs font-semibold text-[var(--color-primary)]">
                              {String(source)}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

                    <StoredCnyNote currency={currency} style={{ margin: 0 }} />
                    <div className="grid grid-cols-2 gap-2">
                      <div className="rounded-lg border border-[var(--color-border)] p-3">
                        <p className="text-sm font-medium text-[var(--color-fg-3)]">{t('importWorkbench.beforeSync')}</p>
                        <p className="mt-1 text-xl font-bold tracking-tight text-[var(--color-fg-1)]">{stored.node(selectedRun.net_worth_before, null, { decimals: 0 })}</p>
                      </div>
                      <div className="rounded-lg border border-[var(--color-border)] p-3">
                        <p className="text-sm font-medium text-[var(--color-fg-3)]">{t('importWorkbench.afterSync')}</p>
                        <p className="mt-1 text-xl font-bold tracking-tight text-[var(--color-primary)]">{stored.node(selectedRun.net_worth_after, null, { decimals: 0 })}</p>
                      </div>
                    </div>

                    {Object.keys(selectedRunReaderCounts).length > 0 && (
                      <div className="rounded-lg border border-[var(--color-border)] p-3">
                        <p className="text-sm font-medium text-[var(--color-fg-3)]">{t('importWorkbench.readerCounts')}</p>
                        <p className="mt-1 text-xs text-[var(--color-fg-3)]">{t('importWorkbench.readersReported', { count: Object.keys(selectedRunReaderCounts).length })}</p>
                        <div className="mt-2 max-h-40 overflow-auto">
                          <table className="w-full text-left text-xs">
                            <thead className="sticky top-0 bg-[var(--color-card)] text-[var(--color-fg-3)]">
                              <tr>
                                <th className="py-1 pr-2">{t('importWorkbench.col.reader')}</th>
                                <th className="py-1 text-right">{t('importWorkbench.col.read')}</th>
                                <th className="py-1 text-right">{t('importWorkbench.col.inserted')}</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[var(--color-border-soft)] text-[var(--color-fg-2)]">
                              {Object.entries(selectedRunReaderCounts).map(([reader, value]) => (
                                <tr key={reader}>
                                  <td className="py-1 pr-2">{reader}</td>
                                  <td className="py-1 text-right">{Number((value as { read?: number }).read || 0)}</td>
                                  <td className="py-1 text-right">{Number((value as { inserted?: number }).inserted || 0)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}

                    <div className="rounded-lg border border-[var(--color-border)] p-3">
                      <div className="flex items-center justify-between gap-3">
                        <p className="text-base font-semibold text-[var(--color-fg-1)]">{t('importWorkbench.warningLog', { count: selectedRunWarnings.length })}</p>
                        {selectedRunWarnings.length > warningPreviewCount && (
                          <button
                            onClick={() => setShowAllWarnings((prev) => !prev)}
                            className="rounded border border-[var(--color-border)] bg-[var(--color-card)] px-2 py-1 text-xs font-semibold text-[var(--color-fg-2)] hover:bg-[var(--color-surface)]"
                          >
                            {showingAllWarnings ? t('importWorkbench.showLess') : t('importWorkbench.showAll', { count: selectedRunWarnings.length })}
                          </button>
                        )}
                      </div>
                      {selectedRunWarnings.length > 0 && (
                        <p className="mt-1 text-sm text-[var(--color-fg-3)]">
                          {showingAllWarnings
                            ? t('importWorkbench.showingAllEntries', { count: selectedRunWarnings.length })
                            : t('importWorkbench.showingSomeEntries', { shown: visibleWarnings.length, total: selectedRunWarnings.length })}
                        </p>
                      )}
                      <div className={`mt-3 space-y-2 ${showingAllWarnings ? 'max-h-72 overflow-y-auto pr-1' : ''}`}>
                        {selectedRunWarnings.length === 0 && (
                          <div className="rounded-lg border border-[var(--fill-success-soft)] bg-[var(--fill-success-soft)] px-3 py-2 text-sm text-[var(--zone-green-fg)]">{t('importWorkbench.noWarnings')}</div>
                        )}
                        {visibleWarnings.map((warning, idx) => {
                          const severity = classifyLogMessage(warning);
                          return (
                            <div key={`${warning}-${idx}`} className={`rounded-md border-l-4 px-3 py-2 ${severityRowTone[severity]}`}>
                              <span className="inline-flex items-start gap-1.5">
                                <span className={`material-symbols-outlined text-[15px] ${severityIconTone[severity]}`}>{severityIcon[severity]}</span>
                                <span className="text-[13px] leading-6 text-[var(--color-fg-1)]">{warning}</span>
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    </div>

                    {selectedRunInfoMessages.length > 0 && (
                      <div className="rounded-lg border border-[var(--color-border)] p-3">
                        <button
                          onClick={() => setShowSyncLog((prev) => !prev)}
                          className="flex w-full items-center justify-between text-left"
                        >
                          <p className="text-base font-semibold text-[var(--color-fg-1)]">{t('importWorkbench.syncLog', { count: selectedRunInfoMessages.length })}</p>
                          <span className="material-symbols-outlined text-sm text-[var(--color-fg-4)]">{showSyncLog ? 'expand_less' : 'expand_more'}</span>
                        </button>
                        {showSyncLog && (
                          <div className="mt-3 max-h-60 space-y-1.5 overflow-y-auto pr-1">
                            {selectedRunInfoMessages.map((msg, idx) => (
                              <div key={idx} className="rounded-md border-l-4 border-[var(--color-primary)] bg-[var(--fill-primary-soft)] px-3 py-1.5">
                                <span className="text-[13px] leading-5 text-[var(--color-primary)]">{msg}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </article>
            </aside>
          </section>
        )}

        {previewRows.length > 0 && (
          <section className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-6 shadow-sm">
            <h2 className="text-lg font-semibold text-[var(--color-fg-1)]">{t('importWorkbench.runPreviewSnapshot')}</h2>
            <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
              {previewRows.map((reader) => {
                const previewWarnings = reader.warnings || [];
                const previewNewAssets = reader.new_assets || [];
                const previewConflicts = reader.conflicts || [];
                const key = reader.reader;
                return (
                  <div key={reader.reader} className="rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] p-4">
                    <p className="text-sm font-semibold text-[var(--color-fg-1)]">{reader.reader}</p>
                    <p className="mt-1 text-sm text-[var(--color-fg-2)]">{t('importWorkbench.holdingsTransactions', { holdings: reader.holdings_count, transactions: reader.transactions_count })}</p>
                    <p className={`mt-2 text-sm font-semibold ${reader.status === 'ok' ? 'text-[var(--zone-green-fg)]' : 'text-[var(--zone-yellow-fg)]'}`}>
                      {reader.status}
                    </p>

                    <div className="mt-3 flex flex-wrap gap-2">
                      <button
                        onClick={() => setExpandedPreviewDetails((prev) => ({ ...prev, [`${key}:warnings`]: !prev[`${key}:warnings`] }))}
                        className="rounded-full bg-[var(--fill-warning-soft)] px-2 py-0.5 text-xs font-semibold text-[var(--zone-yellow-fg)]"
                      >
                        {t('importWorkbench.warningsCount', { count: previewWarnings.length })}
                      </button>
                      <button
                        onClick={() => setExpandedPreviewDetails((prev) => ({ ...prev, [`${key}:new`]: !prev[`${key}:new`] }))}
                        className="rounded-full bg-[var(--fill-primary-soft)] px-2 py-0.5 text-xs font-semibold text-[var(--color-primary)]"
                      >
                        {t('importWorkbench.newAssetsCount', { count: previewNewAssets.length })}
                      </button>
                      <button
                        onClick={() => setExpandedPreviewDetails((prev) => ({ ...prev, [`${key}:conflicts`]: !prev[`${key}:conflicts`] }))}
                        className="rounded-full bg-[var(--fill-danger-soft)] px-2 py-0.5 text-xs font-semibold text-[var(--zone-red-fg)]"
                      >
                        {t('importWorkbench.conflictsCount', { count: previewConflicts.length })}
                      </button>
                    </div>

                    {expandedPreviewDetails[`${key}:warnings`] && previewWarnings.length > 0 && (
                      <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-[var(--zone-yellow-fg)]">
                        {previewWarnings.map((item, idx) => <li key={`${key}-w-${idx}`}>{item}</li>)}
                      </ul>
                    )}
                    {expandedPreviewDetails[`${key}:new`] && previewNewAssets.length > 0 && (
                      <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-[var(--color-primary)]">
                        {previewNewAssets.map((item, idx) => <li key={`${key}-n-${idx}`}>{item}</li>)}
                      </ul>
                    )}
                    {expandedPreviewDetails[`${key}:conflicts`] && previewConflicts.length > 0 && (
                      <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-[var(--zone-red-fg)]">
                        {previewConflicts.map((item, idx) => <li key={`${key}-c-${idx}`}>{item}</li>)}
                      </ul>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        )}
      </div>
    </div>
  );
};
