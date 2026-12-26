import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionErrorBanner } from '../components/ActionErrorBanner';
import { ActionBtn, Notice } from '../components/operations';
import { AnchorCards } from '../components/valuation/AnchorCards';
import { AnchorModal } from '../components/valuation/AnchorModal';
import { CoreBenchmarksSection } from '../components/valuation/CoreBenchmarksSection';
import { D1ManualModal } from '../components/valuation/D1ManualModal';
import { METRIC_NAME, useReadingName, useReason } from '../components/valuation/d1Parts';
import type {
  D1PanelData, D1Reading, D1RefreshResponse, D1RefreshTarget, D1SeriesKey, ValuationAnchor,
} from '../components/valuation/d1Types';
import { ValuationHoldingsSection } from '../components/valuation/ValuationHoldingsSection';
import { ValuationHeader, ValuationStatusStrip } from '../components/valuation/ValuationStatusStrip';
import { AddWatchlistModal, ValuationWatchlistSection } from '../components/valuation/ValuationWatchlistSection';
import { downloadValuationCsv } from '../components/valuation/valuationCsv';
import { hasExportableRows } from '../components/valuation/valuationShared';
import type { MacroData, ValuationSnapshot, WatchlistEntry } from '../components/valuation/valuationShared';
import { api } from '../src/services/api';
import { ValuationRefreshError } from '../src/services/api/valuation';

type D1RetryMode = 'force' | 'retry';
interface BannerNotice {
  tone: 'success' | 'info' | 'warning';
  text: string;
  d1Retry?: D1RetryMode;
}

const errMsg = (err: unknown): string => (err instanceof Error ? err.message : String(err));

export const Valuation: React.FC = () => {
  const { t } = useTranslation('valuation');
  const nameOf = useReadingName();
  const reason = useReason();

  const [panel, setPanel] = useState<D1PanelData | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);
  const [anchors, setAnchors] = useState<ValuationAnchor[] | null>(null);
  const [anchorsError, setAnchorsError] = useState<string | null>(null);
  const [snapshots, setSnapshots] = useState<ValuationSnapshot[]>([]);
  const [snapshotsFailed, setSnapshotsFailed] = useState(false);
  const [groupNameCn, setGroupNameCn] = useState<Record<string, string>>({});
  const [watchlistEntries, setWatchlistEntries] = useState<WatchlistEntry[]>([]);
  const [macro, setMacro] = useState<MacroData | null>(null);
  const [initialLoading, setInitialLoading] = useState(true);
  const [busy, setBusy] = useState<'refresh' | 'd1' | 'other' | null>(null);
  const [refreshPhase, setRefreshPhase] = useState<'d1' | 'd1Only' | 'snapshots' | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<BannerNotice | null>(null);
  const [d1ErrorRetryMode, setD1ErrorRetryMode] = useState<D1RetryMode | null>(null);
  const [manualFor, setManualFor] = useState<D1Reading | null>(null);
  const [anchorForm, setAnchorForm] = useState<{ anchor: ValuationAnchor | null } | null>(null);
  const [showAddModal, setShowAddModal] = useState(false);

  const runningRef = useRef(false);
  const lastLoadRef = useRef(0);
  const queuedFollowUpRef = useRef<{ fetchAnchors: boolean; reload: boolean }>({ fetchAnchors: false, reload: false });

  const loadAll = useCallback(async () => {
    const id = ++lastLoadRef.current;
    const [d1Res, anchorsRes, snapsRes, macroRes, wlRes] = await Promise.allSettled([
      api.getValuationD1(),
      api.getValuationAnchors(),
      api.getValuationSnapshots(),
      api.getValuationMacro(),
      api.getValuationWatchlist(),
    ]);
    if (id !== lastLoadRef.current) return;

    setPanel(d1Res.status === 'fulfilled' ? d1Res.value : null);
    setPanelError(d1Res.status === 'rejected' ? errMsg(d1Res.reason) : null);
    setAnchors(anchorsRes.status === 'fulfilled' ? anchorsRes.value : null);
    setAnchorsError(anchorsRes.status === 'rejected' ? errMsg(anchorsRes.reason) : null);

    setSnapshotsFailed(snapsRes.status === 'rejected');
    const loadedSnaps: ValuationSnapshot[] = snapsRes.status === 'fulfilled' ? snapsRes.value : [];
    setSnapshots(loadedSnaps);
    if (
      typeof api.getRatioManagementStatus === 'function' &&
      loadedSnaps.some((s) => s.display_mode === 'band_position' && s.band_position?.group_key && !s.band_position?.group_name_cn)
    ) {
      api.getRatioManagementStatus().then((st) => {
        const map: Record<string, string> = {};
        for (const g of st?.groups ?? []) if (g.group_key && g.name_cn) map[g.group_key] = g.name_cn;
        setGroupNameCn(map);
      }).catch(() => {});
    }

    setMacro(macroRes.status === 'fulfilled' ? macroRes.value : null);
    if (wlRes.status === 'fulfilled') setWatchlistEntries(wlRes.value);

    const pageFailed = [snapsRes, macroRes, wlRes].filter((r): r is PromiseRejectedResult => r.status === 'rejected');
    pageFailed.forEach((r) => console.error('Valuation request failed:', r.reason));
    setLoadError(pageFailed.length > 0 ? `${t('errors.loadFailed')}: ${pageFailed.map((r) => errMsg(r.reason)).filter(Boolean).join(' · ')}` : null);
    setInitialLoading(false);
  }, [t]);

  useEffect(() => { void loadAll(); }, [loadAll]);

  const readings: D1Reading[] = panel ? [...panel.csi, ...panel.hsi.sources] : [];
  const resultNames = (rows: D1RefreshResponse['results']) =>
    rows.map((row) => {
      const reading = readings.find((r) => r.series_key === row.key);
      return reading ? nameOf(reading) : row.key.replace('/pb_ratio', ` ${METRIC_NAME.pb_ratio}`);
    }).join(t('d1.listSeparator'));

  const describeD1 = (res: D1RefreshResponse): BannerNotice => {
    if (res.status === 'skipped') return { tone: 'info', text: t('d1.alreadyToday'), d1Retry: 'force' };
    const updated = res.results.filter((r) => r.outcome === 'refreshed');
    const failed = res.results.filter((r) => r.outcome === 'failed');
    const incomplete = updated.filter((r) => Boolean(r.error_code));
    const parts = [
      failed.length > 0
        ? t('d1.refreshPartial', { ok: updated.length, failed: failed.length, names: resultNames(failed) })
        : t('d1.refreshDone', { count: updated.length }),
    ];
    if (incomplete.length > 0) parts.push(t('d1.refreshIncomplete', { names: resultNames(incomplete) }));
    const hasIssues = failed.length + incomplete.length > 0 || res.status === 'partial';
    return { tone: hasIssues ? 'warning' : 'success', text: parts.join(' · '), d1Retry: hasIssues ? 'retry' : undefined };
  };

  const fetchAnchorsPrice = async () => {
    try {
      const { results } = await api.refreshValuationD1({ targets: ['anchors'] });
      const failed = results.find((r) => r.outcome === 'failed');
      if (failed) setActionError(t('d1.anchors.fetchFailed', { reason: `${resultNames([failed])}, ${reason(failed.error_code)}` }));
    } catch (err) {
      setActionError(t('d1.anchors.fetchFailed', { reason: errMsg(err) }));
    }
  };

  const drainQueuedFollowUp = async () => {
    while (queuedFollowUpRef.current.fetchAnchors || queuedFollowUpRef.current.reload) {
      const pending = queuedFollowUpRef.current;
      queuedFollowUpRef.current = { fetchAnchors: false, reload: false };
      if (pending.fetchAnchors) await fetchAnchorsPrice();
      if (pending.reload || pending.fetchAnchors) await loadAll();
    }
  };

  const runExclusive = async (kind: 'refresh' | 'd1' | 'other', work: () => Promise<void>) => {
    if (runningRef.current) return;
    runningRef.current = true;
    setBusy(kind);
    try {
      await work();
    } finally {
      setRefreshPhase(null);
      await loadAll();
      await drainQueuedFollowUp();
      runningRef.current = false;
      setBusy(null);
    }
  };

  const handleRefresh = () => runExclusive('refresh', async () => {
    setActionError(null);
    setNotice(null);
    setD1ErrorRetryMode(null);

    setRefreshPhase('d1');
    let d1Desc: BannerNotice | null = null;
    let d1Err: string | null = null;
    let d1Retry: D1RetryMode | undefined;
    try {
      d1Desc = describeD1(await api.refreshValuationD1({ force_refresh: false }));
      d1Retry = d1Desc.d1Retry;
    } catch (err) {
      d1Err = errMsg(err);
      const st = err instanceof ValuationRefreshError ? err.status : null;
      if (st !== 409) d1Retry = 'retry';
    }

    setRefreshPhase('snapshots');
    let snapSummary: string | null = null;
    let snapTone: 'success' | 'warning' = 'success';
    let snapErr: string | null = null;
    try {
      const res = await api.triggerValuationRefresh();
      if (res.status === 'error') {
        const msg = (res.failed ?? []).map((f: { error?: string; ticker?: string } | string) =>
          typeof f === 'string' ? f : (f.error || f.ticker || '')).filter(Boolean).join(', ') || 'error';
        snapErr = t('refresh.errorPrefix', { message: msg });
      } else {
        const failCount = res.failed?.length ?? 0;
        const failNote = failCount > 0
          ? t('refresh.failNote', { count: failCount, tickers: res.failed.map((f: { ticker?: string } | string) => (typeof f === 'string' ? f : (f.ticker ?? ''))).join(', ') })
          : '';
        snapSummary = t('refresh.resultSummary', { count: res.refreshed_count ?? 0, status: res.status, failNote });
        if (failCount > 0) snapTone = 'warning';
      }
    } catch (err) {
      if (err instanceof ValuationRefreshError && err.status === 409) snapErr = t('refresh.inProgress');
      else if (err instanceof ValuationRefreshError && err.status === 429) snapErr = t('refresh.dailyLimitReached');
      else snapErr = t('refresh.errorPrefix', { message: errMsg(err) });
    }

    const combinedErr = [d1Err, snapErr].filter(Boolean).join(' · ');
    if (combinedErr) setActionError(combinedErr);

    if (d1Desc && snapSummary) {
      const tone = d1Desc.tone === 'warning' || snapTone === 'warning' ? 'warning' : (d1Desc.tone === 'info' ? 'info' : 'success');
      setNotice({ tone, text: t('refresh.combinedSummary', { d1: d1Desc.text, snapshots: snapSummary }), d1Retry });
    } else if (d1Desc) {
      setNotice({ tone: d1Desc.tone, text: d1Desc.text, d1Retry });
    } else if (snapSummary) {
      setNotice({ tone: snapTone, text: snapSummary, d1Retry });
    } else if (d1Retry) {
      setD1ErrorRetryMode(d1Retry);
    }
  });

  const handleD1OnlyRefresh = (force: boolean, targets?: D1RefreshTarget[]) => runExclusive('d1', async () => {
    setActionError(null);
    setNotice(null);
    setD1ErrorRetryMode(null);
    setRefreshPhase('d1Only');
    try {
      const desc = describeD1(await api.refreshValuationD1({ force_refresh: force, targets }));
      setNotice({ tone: desc.tone, text: desc.text, d1Retry: targets ? undefined : desc.d1Retry });
    } catch (err) {
      setActionError(errMsg(err));
      const st = err instanceof ValuationRefreshError ? err.status : null;
      if (!targets && st !== 409) setD1ErrorRetryMode(force ? 'force' : 'retry');
    }
  });

  const queueOrRun = (fetchAnchors: boolean, confirmNotice?: BannerNotice) => {
    if (confirmNotice) setNotice(confirmNotice);
    if (runningRef.current) {
      queuedFollowUpRef.current = { fetchAnchors: queuedFollowUpRef.current.fetchAnchors || fetchAnchors, reload: true };
      return;
    }
    void runExclusive('other', async () => {
      setActionError(null);
      if (fetchAnchors) {
        setNotice({ tone: 'info', text: t('d1.anchors.fetching') });
        await fetchAnchorsPrice();
        if (confirmNotice) setNotice(confirmNotice);
      }
    });
  };

  const handleClearManual = (key: D1SeriesKey) => runExclusive('other', async () => {
    setActionError(null);
    try {
      const { remaining } = await api.deleteD1ManualOverride(key);
      setNotice(remaining > 0
        ? { tone: 'info', text: t('d1.manual.clearedOlder', { count: remaining }) }
        : { tone: 'success', text: t('d1.manual.cleared') });
    } catch (err) {
      setActionError(errMsg(err));
    }
  });

  const handleDeleteWatchlist = async (ticker: string) => {
    setLoadError(null);
    try {
      await api.deleteValuationWatchlist(ticker);
      if (runningRef.current) queuedFollowUpRef.current.reload = true;
      else await loadAll();
    } catch (err) {
      setLoadError(t('errors.deleteFailed', { message: errMsg(err) }));
    }
  };

  const holdingRows = snapshots.filter((s) => s.row_kind === 'holding' && s.asset_class !== 'US_ETF');
  const lastRefresh = snapshots.reduce<string | null>((l, s) => (s.created_at && s.created_at > (l ?? '') ? s.created_at : l), null);
  const canExport = !initialLoading && hasExportableRows(panel, snapshots, watchlistEntries);

  const handleExportCsv = () => {
    if (canExport) downloadValuationCsv({ panel, snapshots, watchlistEntries, nameOf });
  };

  const controlsDisabled = busy !== null || initialLoading;
  const isRefreshing = busy === 'refresh' || busy === 'd1';
  const refreshLabel = refreshPhase === 'd1'
    ? t('refresh.phaseD1')
    : refreshPhase === 'd1Only'
      ? t('refresh.phaseD1Only')
      : refreshPhase === 'snapshots'
        ? t('refresh.phaseSnapshots')
        : isRefreshing ? t('refreshingLabel') : t('refreshData');

  const renderD1RetryBtn = (mode: D1RetryMode) => (
    <ActionBtn disabled={controlsDisabled} onClick={() => handleD1OnlyRefresh(mode === 'force')}>
      {t(mode === 'force' ? 'refresh.forceD1Action' : 'refresh.retryD1Action')}
    </ActionBtn>
  );

  return (
    <div className="p-6 space-y-6 bg-gray-50 dark:bg-background-dark min-h-screen">
      <ValuationHeader
        lastRefresh={lastRefresh}
        canExport={canExport}
        controlsDisabled={controlsDisabled}
        isRefreshing={isRefreshing}
        refreshLabel={refreshLabel}
        onExport={handleExportCsv}
        onRefresh={() => void handleRefresh()}
      />
      <ActionErrorBanner message={actionError} onDismiss={() => { setActionError(null); setD1ErrorRetryMode(null); }} testId="d1-action-error" />
      {!notice && d1ErrorRetryMode && <div className="flex justify-end -mt-2">{renderD1RetryBtn(d1ErrorRetryMode)}</div>}
      {notice && <Notice tone={notice.tone} action={notice.d1Retry && renderD1RetryBtn(notice.d1Retry)}>{notice.text}</Notice>}
      {loadError && (
        <div className="px-4 py-3 rounded-lg bg-rose-50 dark:bg-rose-900/20 border border-rose-200 dark:border-rose-700 text-sm text-rose-700 dark:text-rose-400">
          {loadError}
        </div>
      )}
      {initialLoading ? (
        <div className="flex items-center justify-center py-24 text-slate-400 dark:text-slate-500">
          <div className="text-center"><div className="text-sm">{t('loadingData')}</div></div>
        </div>
      ) : (
        <>
          <ValuationStatusStrip snapshots={snapshots} snapshotsFailed={snapshotsFailed} macro={macro} lastRefresh={lastRefresh} />
          <CoreBenchmarksSection panel={panel} panelError={panelError} snapshots={snapshots} disabled={controlsDisabled}
            onRetryD1={() => void loadAll()} onFetchAgain={(target) => void handleD1OnlyRefresh(true, [target])}
            onManual={setManualFor} onClearManual={(key) => void handleClearManual(key)} />
          {(anchors !== null || anchorsError !== null) && (
            <AnchorCards anchors={anchors} error={anchorsError} disabled={controlsDisabled} onOpen={(anchor) => setAnchorForm({ anchor })} onRetry={() => void loadAll()} />
          )}
          <ValuationHoldingsSection rows={holdingRows} groupNameCn={groupNameCn} />
          <ValuationWatchlistSection entries={watchlistEntries} snapshots={snapshots} disabled={controlsDisabled} onAddOpen={() => setShowAddModal(true)} onDelete={(ticker) => void handleDeleteWatchlist(ticker)} />
        </>
      )}
      {manualFor && (
        <D1ManualModal row={manualFor} onClose={() => setManualFor(null)} onSaved={() => { setManualFor(null); queueOrRun(false, { tone: 'success', text: t('d1.manual.saved') }); }} />
      )}
      {anchorForm && (
        <AnchorModal
          anchor={anchorForm.anchor}
          existing={(anchors ?? []).map((a) => a.ticker)}
          onClose={() => setAnchorForm(null)}
          onSaved={() => { setAnchorForm(null); queueOrRun(true, { tone: 'success', text: t('d1.anchors.saved') }); }}
          onDeleted={() => { setAnchorForm(null); queueOrRun(false, { tone: 'success', text: t('d1.anchors.deleted') }); }}
        />
      )}
      {showAddModal && <AddWatchlistModal onClose={() => setShowAddModal(false)} onAdded={() => queueOrRun(false)} />}
    </div>
  );
};
