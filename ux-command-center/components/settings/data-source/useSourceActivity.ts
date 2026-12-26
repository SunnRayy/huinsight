import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { SettingsAPI, FetchResult, SourceEvent } from '../../../src/services/api';
import type { ActionStatus } from './dataSourceShared';

/** Per-source upload, live fetch and update-history feed. `load` reloads the page after a change. */
export function useSourceActivity(load: () => void) {
  const { t } = useTranslation('system');
  const [uploadStatus, setUploadStatus] = useState<Record<string, ActionStatus>>({});
  const [fetchStatus, setFetchStatus] = useState<Record<string, ActionStatus>>({});
  const [eventsExpanded, setEventsExpanded] = useState<Record<string, boolean>>({});
  const [eventsData, setEventsData] = useState<Record<string, { loading: boolean; events: SourceEvent[]; error: string | null }>>({});

  const handleUpload = async (sourceKey: string, file: File) => {
    // source.key IS the reader key — no mapping needed
    setUploadStatus(s => ({ ...s, [sourceKey]: { loading: true, message: '', ok: false } }));
    try {
      const result = await SettingsAPI.uploadSourceFile(sourceKey, file);
      const msg = result.warnings.length > 0
        ? t('dataSourceManager.uploadedWithWarnings', { count: result.warnings.length })
        : t('dataSourceManager.uploaded');
      setUploadStatus(s => ({ ...s, [sourceKey]: { loading: false, message: msg, ok: result.is_valid } }));
      refreshEventsFeed(sourceKey);
      setTimeout(() => load(), 800);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : t('dataSourceManager.uploadFailed');
      setUploadStatus(s => ({ ...s, [sourceKey]: { loading: false, message: msg, ok: false } }));
    }
  };

  const handleFetchSource = async (sourceKey: string) => {
    setFetchStatus(s => ({ ...s, [sourceKey]: { loading: true, message: '', ok: false } }));
    try {
      const result: FetchResult = await SettingsAPI.fetchSource(sourceKey);
      const msg = result.pruned.length > 0
        ? t('dataSourceManager.fetchedLinesPruned', { count: result.line_count, pruned: result.pruned.length })
        : t('dataSourceManager.fetchedLines', { count: result.line_count });
      setFetchStatus(s => ({ ...s, [sourceKey]: { loading: false, message: msg, ok: true } }));
      refreshEventsFeed(sourceKey);
      setTimeout(() => load(), 800);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : t('dataSourceManager.fetchFailed');
      setFetchStatus(s => ({ ...s, [sourceKey]: { loading: false, message: msg, ok: false } }));
    }
  };

  const loadEvents = async (sourceKey: string) => {
    setEventsData(s => ({ ...s, [sourceKey]: { loading: true, events: s[sourceKey]?.events ?? [], error: null } }));
    try {
      const res = await SettingsAPI.getSourceEvents(sourceKey);
      setEventsData(s => ({ ...s, [sourceKey]: { loading: false, events: res.events, error: null } }));
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : t('dataSourceManager.failedToLoadEvents');
      setEventsData(s => ({ ...s, [sourceKey]: { loading: false, events: [], error: msg } }));
    }
  };

  // A new upload/fetch records an event: refresh the feed if it's open, else drop
  // the cache so the next expand re-fetches (fixes stale "No update history yet").
  const refreshEventsFeed = (sourceKey: string) => {
    if (eventsExpanded[sourceKey]) {
      void loadEvents(sourceKey);
    } else {
      setEventsData(s => { const n = { ...s }; delete n[sourceKey]; return n; });
    }
  };

  const handleToggleEvents = async (sourceKey: string) => {
    const nowExpanded = !eventsExpanded[sourceKey];
    setEventsExpanded(s => ({ ...s, [sourceKey]: nowExpanded }));
    if (nowExpanded && (!eventsData[sourceKey] || eventsData[sourceKey].error)) { // a failed load is retried
      await loadEvents(sourceKey);
    }
  };

  return {
    uploadStatus, fetchStatus, eventsExpanded, eventsData,
    handleUpload, handleFetchSource, handleToggleEvents,
  };
}

export type SourceActivity = ReturnType<typeof useSourceActivity>;
