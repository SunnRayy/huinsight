import React from 'react';
import { useTranslation } from 'react-i18next';
import { useCurrency } from '../../../src/context/useCurrency';
import { useStoredCnyMoney } from '../../../src/utils/useMoney';
import { StoredCnyNote } from '../../StoredCnyNote';
import { relativeTime } from './dataSourceShared';
import { SourceRow } from './SourceRow';
import type { DataSourceRegistry } from './useDataSourceRegistry';
import type { SourceActivity } from './useSourceActivity';
import type { SourceConfigEditor } from './useSourceConfigEditor';

interface SourcesTableCardProps {
  registry: DataSourceRegistry;
  activity: SourceActivity;
  editor: SourceConfigEditor;
  mappingsExpanded: Record<string, boolean>;
  setMappingsExpanded: React.Dispatch<React.SetStateAction<Record<string, boolean>>>;
}

/** TABLE 1: Local data files */
export const SourcesTableCard: React.FC<SourcesTableCardProps> = ({
  registry, activity, editor, mappingsExpanded, setMappingsExpanded,
}) => {
  const { t } = useTranslation('system');
  const { currency } = useCurrency();
  const stored = useStoredCnyMoney();
  const { data, health, draft, syncRunning, syncLog, handleSyncAll, handleToggleSource, setEditingFreshness, load } = registry;

  const handleToggleMappings = (key: string) => {
    setMappingsExpanded(prev => ({ ...prev, [key]: !prev[key] }));
  };

  const healthByKey = Object.fromEntries(health.map(h => [h.reader, h]));
  const staleCount = draft
    ? draft.filter(s => (s.stale_status ? s.stale_status === 'stale' : (s.file_stale ?? healthByKey[s.key]?.file_stale ?? false))).length
    : health.filter(h => h.file_stale).length;
  const totalRows = health.reduce((s, h) => s + (h.row_count ?? 0), 0);
  // Stored CNY by design: a null here means "this reader has no sync record yet", not an unknown conversion,
  // so the total adds the readers that have a value and is unknown only when none does.
  const recordedValues = health.map(h => h.net_value_cny).filter((v): v is number => v != null && !Number.isNaN(v));
  const totalValue = { total: recordedValues.length ? recordedValues.reduce((a, b) => a + b, 0) : null };
  const lastSyncAt = health[0]?.last_sync_at ?? null;
  const { rel: lastSyncRel } = relativeTime(t, lastSyncAt);
  const lastSyncAbsFormatted = lastSyncAt
    ? new Date(lastSyncAt).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
    : null;

  return (
    <div id="sources-table" data-testid="sources-table" className="mb-6 rounded-xl border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark overflow-hidden shadow-sm scroll-mt-6">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-border-dark bg-slate-50/50 dark:bg-surface-dark/30">
        <div className="flex items-center gap-2.5">
          <span className="material-symbols-outlined !text-[18px] text-primary">folder_copy</span>
          <div>
            <h2 className="text-[13px] font-bold text-slate-900 dark:text-white leading-tight">{t('dataSourceManager.localDataFiles')}</h2>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 font-mono">
              {t('dataSourceManager.readersCsvXlsx', { count: draft?.length ?? 0 })}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2.5">
          {staleCount > 0 && (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-400 text-[11px] font-bold tracking-wide">
              <span className="w-1.5 h-1.5 rounded-full bg-amber-500"></span>
              {t('dataSourceManager.staleCount', { count: staleCount })}
            </span>
          )}
          <button
            onClick={handleSyncAll}
            disabled={syncRunning}
            className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-primary text-white text-[12px] font-semibold hover:bg-primary-hover transition-colors disabled:opacity-50 shadow-sm"
          >
            <span className={`material-symbols-outlined !text-[15px] ${syncRunning ? 'animate-spin' : ''}`}>
              {syncRunning ? 'progress_activity' : 'sync'}
            </span>
            {t('dataSourceManager.syncAllFiles')}
          </button>
        </div>
      </div>

      {/* Sync log (visible while sync is running) */}
      {syncRunning && syncLog.length > 0 && (
        <div className="px-5 py-2 bg-slate-950 dark:bg-black border-b border-slate-800 font-mono text-[11px] text-emerald-400 max-h-28 overflow-y-auto">
          {syncLog.map((line, i) => <div key={i}>{line}</div>)}
        </div>
      )}

      {/* Stats bar */}
      <div className="flex items-center gap-5 px-5 py-2 bg-blue-50/30 dark:bg-blue-900/10 border-b border-slate-200 dark:border-border-dark text-[11px] font-mono tracking-wider text-slate-500 uppercase">
        <span className="flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
          <span className="material-symbols-outlined !text-[14px] text-emerald-500">history_toggle_off</span>
          {t('dataSourceManager.lastFullSync')}
          <span className="text-slate-900 dark:text-white font-semibold ml-1">
            {lastSyncAbsFormatted ?? t('dataSourceManager.never')}
          </span>
          {lastSyncAt && <span className="text-slate-400 font-normal">· {lastSyncRel}</span>}
        </span>
        <span className="border-l border-slate-200 dark:border-slate-700 pl-5">
          {t('dataSourceManager.rowsImported')} <span className="text-slate-900 dark:text-white font-semibold ml-1">{totalRows}</span>
        </span>
        <span className="border-l border-slate-200 dark:border-slate-700 pl-5">
          {t('dataSourceManager.netValue')} <span className="text-slate-900 dark:text-white font-semibold ml-1">
            {stored.node(totalValue.total, null, { decimals: 2 })}
            <StoredCnyNote currency={currency} inline />
          </span>
        </span>
      </div>

      {/* Files table */}
      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="text-[10px] font-bold text-slate-400 dark:text-slate-500 uppercase tracking-wider border-b border-slate-100 dark:border-slate-800/50">
              <th className="pl-5 pr-2 py-2.5 w-44">{t('dataSourceManager.col.file')}</th>
              <th className="px-2 py-2.5">{t('dataSourceManager.col.path')}</th>
              <th className="px-2 py-2.5 w-28">{t('dataSourceManager.col.status')}</th>
              <th className="px-2 py-2.5 w-24" title={t('dataSourceManager.dataThroughTitle')}>{t('dataSourceManager.col.dataThrough')}</th>
              <th className="px-2 py-2.5 w-16 text-right">{t('dataSourceManager.col.rows')}</th>
              <th className="px-4 py-2.5 w-28">{t('dataSourceManager.col.lastSync')}</th>
              <th className="px-4 py-2.5 w-32">{t('dataSourceManager.col.fileModified')}</th>
              <th className="px-2 py-2.5 w-14 text-center">{t('dataSourceManager.col.on')}</th>
              <th className="px-4 py-2.5 w-20"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800/50">
            {draft?.map((source) => (
              <SourceRow
                key={source.key}
                source={source}
                h={healthByKey[source.key]}
                fallbackDir={data?.fallback_dir}
                activity={activity}
                editor={editor}
                reload={load}
                mappingsExpanded={mappingsExpanded[source.key] ?? false}
                onOpenMappings={() => setMappingsExpanded(prev => ({ ...prev, [source.key]: true }))}
                onToggleMappings={() => handleToggleMappings(source.key)}
                onEditFreshness={setEditingFreshness}
                onToggleSource={handleToggleSource}
              />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};
