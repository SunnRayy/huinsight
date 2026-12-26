import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  SettingsAPI,
  SourceConfig,
  SourceRegistryResponse,
  SourceHealthEntry,
  MarketDataStatusResponse,
} from '../../../src/services/api';
import type { SourceFreshnessResult } from '../../intake/intakeTypes';

/**
 * Server state of the Data Sources page: the source registry, its health, market data and the
 * refresh schedule, plus the actions that change them. `seedDrafts` fills the per-source config
 * editors each time the registry loads; it must be a stable callback.
 */
export function useDataSourceRegistry(refreshTrigger: number, seedDrafts: (sources: SourceConfig[]) => void) {
  const { t } = useTranslation('system');
  const [data, setData] = useState<SourceRegistryResponse | null>(null);
  const [health, setHealth] = useState<SourceHealthEntry[]>([]);
  const [draft, setDraft] = useState<SourceConfig[] | null>(null);
  const [editingFreshness, setEditingFreshness] = useState<SourceConfig | null>(null);
  const [marketData, setMarketData] = useState<MarketDataStatusResponse | null>(null);
  const [autoRefreshEnabled, setAutoRefreshEnabled] = useState(false);
  const [autoRefreshInterval, setAutoRefreshInterval] = useState(30);
  const [loading, setLoading] = useState(true);
  const [syncRunning, setSyncRunning] = useState(false);
  const [syncLog, setSyncLog] = useState<string[]>([]);
  const [marketRefreshing, setMarketRefreshing] = useState(false);
  // B60: a failed load or action is shown here, not only logged.
  const [actionError, setActionError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [resR, healthR, mdR, schedR] = await Promise.allSettled([
        SettingsAPI.getSources(),
        SettingsAPI.getSourceHealth(),
        SettingsAPI.getMarketDataStatus(),
        SettingsAPI.getRefreshSchedule(),
      ]);
      if (resR.status === 'fulfilled') {
        setData(resR.value);
        setDraft(resR.value.sources.map((s: SourceConfig) => ({ ...s })));
        seedDrafts(resR.value.sources);
      }
      if (healthR.status === 'fulfilled') setHealth(healthR.value.sources);
      if (mdR.status === 'fulfilled') setMarketData(mdR.value);
      if (schedR.status === 'fulfilled') {
        setAutoRefreshEnabled(schedR.value.enabled);
        setAutoRefreshInterval(schedR.value.interval_minutes);
      }
      if ([resR, healthR, mdR, schedR].some(r => r.status === 'rejected')) {
        setActionError(t('dataSourceManager.loadPartialError'));
      } else {
        setActionError(prev => (prev === t('dataSourceManager.loadPartialError') ? null : prev));
      }
    } catch (e) {
      console.error(e);
      setActionError(t('dataSourceManager.loadPartialError'));
    } finally {
      setLoading(false);
    }
  }, [t, seedDrafts]);

  useEffect(() => { load(); }, [load, refreshTrigger]);

  const handleFreshnessSaved = (updated: SourceFreshnessResult) => {
    const mergeFreshness = (s: SourceConfig): SourceConfig => (s.key === updated.reader_key ? {
      ...s,
      data_through: updated.data_through,
      age_days: updated.age_days,
      threshold_days: updated.threshold_days,
      default_threshold_days: updated.default_threshold_days,
      custom_threshold_days: updated.custom_threshold_days,
      freshness_exempt: updated.freshness_exempt,
      stale_status: updated.stale_status,
      file_stale: updated.file_stale,
    } : s);
    setDraft(prev => prev?.map(mergeFreshness) ?? prev);
    setData(prev => (prev ? { ...prev, sources: prev.sources.map(mergeFreshness) } : prev));
    setHealth(prev => prev.map(h => (h.reader === updated.reader_key ? {
      ...h,
      data_through: updated.data_through,
      age_days: updated.age_days,
      threshold_days: updated.threshold_days,
      stale_status: updated.stale_status,
      file_stale: updated.file_stale,
    } : h)));
    setEditingFreshness(null);
  };

  const handleToggleSource = async (key: string, enabled: boolean) => {
    if (!draft) return;
    const updated = draft.map(s => s.key === key ? { ...s, enabled } : s);
    setDraft(updated);
    try {
      const res = await SettingsAPI.updateSources({ sources: updated.map(s => ({ key: s.key, enabled: s.enabled })) });
      if (res?.sources) {
        setData(res);
        setDraft(res.sources.map((s: SourceConfig) => ({ ...s })));
      }
      setActionError(null);
    } catch (e) {
      console.error('Failed to update source toggle', e);
      // Only this switch goes back (a later toggle may have succeeded meanwhile).
      setDraft(d => d?.map(s => s.key === key ? { ...s, enabled: !enabled } : s) ?? d);
      setActionError(t('dataSourceManager.toggleFailed', { message: e instanceof Error ? e.message : '' }));
    }
  };

  const handleSyncAll = async () => {
    if (syncRunning) return;
    setActionError(null);
    setSyncRunning(true);
    setSyncLog([]);
    try {
      await SettingsAPI.startSync();
      // Open SSE stream — keeps Cloud Run container alive during sync (~30s)
      SettingsAPI.streamSyncLogs(
        (msg) => setSyncLog(prev => [...prev.slice(-49), msg]),
        (_success) => {
          setSyncRunning(false);
          load();
        }
      );
    } catch (e) {
      console.error(e);
      setSyncRunning(false);
      setActionError(t('dataSourceManager.syncStartFailed', { message: e instanceof Error ? e.message : '' }));
    }
  };

  const handleRefreshMarketData = async () => {
    if (marketRefreshing) return;
    setActionError(null);
    setMarketRefreshing(true);
    try {
      await SettingsAPI.refreshMarketData();
      const mdRes = await SettingsAPI.getMarketDataStatus();
      setMarketData(mdRes);
    } catch (e) {
      console.error(e);
      setActionError(t('dataSourceManager.marketRefreshFailed', { message: e instanceof Error ? e.message : '' }));
    } finally {
      setMarketRefreshing(false);
    }
  };

  const handleToggleAutoRefresh = async (enabled: boolean) => {
    setAutoRefreshEnabled(enabled);
    try {
      await SettingsAPI.updateRefreshSchedule(enabled, autoRefreshInterval);
    } catch (e) {
      console.error('Failed to update auto-refresh', e);
      setAutoRefreshEnabled(!enabled);
      setActionError(t('dataSourceManager.autoRefreshFailed', { message: e instanceof Error ? e.message : '' }));
    }
  };

  return {
    data, health, draft, marketData, loading, load,
    editingFreshness, setEditingFreshness, handleFreshnessSaved,
    autoRefreshEnabled, autoRefreshInterval, handleToggleAutoRefresh,
    syncRunning, syncLog, handleSyncAll,
    marketRefreshing, handleRefreshMarketData,
    actionError, setActionError, handleToggleSource,
  };
}

export type DataSourceRegistry = ReturnType<typeof useDataSourceRegistry>;
