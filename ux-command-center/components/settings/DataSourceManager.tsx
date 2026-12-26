import React, { useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { useTranslation } from 'react-i18next';
import { SourceFreshnessEditor } from '../intake/SourceFreshnessEditor';
import { ImportAdaptersPanel } from './ImportAdaptersPanel';
import { MarketFetchersCard } from './data-source/MarketFetchersCard';
import { SourcesTableCard } from './data-source/SourcesTableCard';
import { useDataSourceRegistry } from './data-source/useDataSourceRegistry';
import { useSourceActivity } from './data-source/useSourceActivity';
import { useSourceConfigEditor } from './data-source/useSourceConfigEditor';

/**
 * Settings → Data Sources. This file only composes the page; the parts are in `data-source/`.
 * All state is held here (through the hooks): the tables unmount while the page reloads, and an
 * open row or a half-typed config must still be there afterwards.
 */
export const DataSourceManager: React.FC<{ refreshTrigger?: number }> = ({ refreshTrigger = 0 }) => {
  const { t } = useTranslation('system');
  const { hash } = useLocation();
  const editor = useSourceConfigEditor();
  const registry = useDataSourceRegistry(refreshTrigger, editor.seedDrafts);
  const activity = useSourceActivity(registry.load);
  const { data, loading, actionError, setActionError, editingFreshness, setEditingFreshness, handleFreshnessSaved } = registry;
  const scrolledHashRef = useRef<string | null>(null);

  // ADR-023 / WS-A — Reader mappings panel expander (per source key)
  const [mappingsExpanded, setMappingsExpanded] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (hash !== '#sources-table') {
      scrolledHashRef.current = null;
      return;
    }
    if (!loading && scrolledHashRef.current !== '#sources-table') {
      scrolledHashRef.current = '#sources-table';
      document.getElementById('sources-table')?.scrollIntoView?.();
    }
  }, [hash, loading]);

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-slate-500 text-sm">
        <span className="material-symbols-outlined !text-[18px] animate-spin">progress_activity</span>
        {t('dataSourceManager.loadingDataSources')}
      </div>
    );
  }

  return (
    <div className="w-full text-slate-800 dark:text-slate-200">
      <ActionErrorBanner message={actionError} onDismiss={() => setActionError(null)} testId="data-source-error" />
      {/* Default directory — read-only info, no edit button (requires settings.yaml) */}
      <div className="flex items-center gap-2 px-4 py-3 mb-6 bg-slate-50 dark:bg-slate-800/40 border border-slate-200 dark:border-border-dark rounded-xl text-[13px]">
        <span className="material-symbols-outlined !text-[18px] text-slate-400 shrink-0">folder_open</span>
        <span className="text-slate-500 shrink-0">{t('dataSourceManager.defaultDirectory')}</span>
        <span className="font-mono text-slate-700 dark:text-slate-300 bg-white dark:bg-slate-900 px-2 py-0.5 rounded border border-slate-200 dark:border-border-dark shadow-sm truncate max-w-sm">
          {data?.fallback_dir ?? t('dataSourceManager.defaultFallbackPath')}
        </span>
        <span className="text-slate-400 shrink-0">{t('dataSourceManager.usedByDefaultPath')}</span>
      </div>

      <SourcesTableCard
        registry={registry}
        activity={activity}
        editor={editor}
        mappingsExpanded={mappingsExpanded}
        setMappingsExpanded={setMappingsExpanded}
      />

      <ImportAdaptersPanel />

      {editingFreshness && (
        <SourceFreshnessEditor
          source={editingFreshness}
          onClose={() => setEditingFreshness(null)}
          onSaved={handleFreshnessSaved}
        />
      )}

      <MarketFetchersCard registry={registry} />
    </div>
  );
};
