import React, { useRef } from 'react';
import { useTranslation } from 'react-i18next';
import type { SourceConfig } from '../../../src/services/api';
import { FORMAT_ACCEPT, MAPPING_MANAGED_SOURCE_KEYS } from './dataSourceShared';
import type { SourceActivity } from './useSourceActivity';

interface SourceRowActionsProps {
  source: SourceConfig;
  activity: SourceActivity;
  configExpanded: boolean;
  onToggleConfig: () => void;
  mappingsExpanded: boolean;
  onToggleMappings: () => void;
}

/** Last cell of a source row: upload, live fetch, and the toggles of the three expandable rows. */
export const SourceRowActions: React.FC<SourceRowActionsProps> = ({
  source, activity, configExpanded, onToggleConfig, mappingsExpanded, onToggleMappings,
}) => {
  const { t } = useTranslation('system');
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const { uploadStatus, fetchStatus, eventsExpanded, handleUpload, handleFetchSource, handleToggleEvents } = activity;
  // Accept extensions are derived from the format field — registry-driven
  const accept = FORMAT_ACCEPT[source.format] ?? t('dataSourceManager.defaultAcceptTypes');
  const patternCount = Object.keys(source.file_patterns ?? {}).length;
  const multiFile = patternCount >= 2;
  const us = uploadStatus[source.key];
  const fetchSt = fetchStatus[source.key];
  const isEventsExpanded = eventsExpanded[source.key] ?? false;
  return (
    <div className="flex flex-col items-end gap-1.5">
      {/* Status messages */}
      {us && !us.loading && us.message && (
        <span className={`text-[11px] font-medium ${us.ok ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-500 dark:text-red-400'}`}>
          {us.message}
        </span>
      )}
      {fetchSt && !fetchSt.loading && fetchSt.message && (
        <span className={`text-[11px] font-medium ${fetchSt.ok ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-500 dark:text-red-400'}`}>
          {fetchSt.message}
        </span>
      )}
      <div className="flex items-center gap-1.5">
        <input
          ref={fileInputRef}
          type="file"
          accept={accept}
          multiple
          className="hidden"
          onChange={async e => {
            const files: File[] = e.target.files ? Array.from(e.target.files) : [];
            for (const f of files) await handleUpload(source.key, f);
            e.target.value = '';
          }}
        />
        <button
          onClick={() => fileInputRef.current?.click()}
          disabled={us?.loading}
          title={multiFile ? t('dataSourceManager.uploadNFiles', { count: patternCount }) : t('dataSourceManager.uploadNewFile')}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-primary/40 bg-primary/5 dark:bg-primary/10 text-primary text-[12px] font-semibold hover:bg-primary/15 disabled:opacity-40 transition-colors shadow-sm whitespace-nowrap shrink-0"
        >
          {us?.loading
            ? <span className="material-symbols-outlined !text-[14px] animate-spin">progress_activity</span>
            : <span className="material-symbols-outlined !text-[14px]">upload_file</span>}
          {multiFile ? t('dataSourceManager.uploadNFilesParen', { count: patternCount }) : t('dataSourceManager.upload')}
        </button>
        {source.can_fetch && (
          <button
            onClick={() => handleFetchSource(source.key)}
            disabled={fetchSt?.loading}
            title={t('dataSourceManager.triggerLiveFetch')}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-emerald-400/50 bg-emerald-50 dark:bg-emerald-900/20 text-emerald-700 dark:text-emerald-400 text-[12px] font-semibold hover:bg-emerald-100 dark:hover:bg-emerald-900/30 disabled:opacity-40 transition-colors shadow-sm whitespace-nowrap shrink-0"
          >
            {fetchSt?.loading
              ? <span className="material-symbols-outlined !text-[14px] animate-spin">progress_activity</span>
              : <span className="material-symbols-outlined !text-[14px]">cloud_download</span>}
            {t('dataSourceManager.fetchNow')}
          </button>
        )}
      </div>
      {/* Update history toggle */}
      <button
        onClick={() => handleToggleEvents(source.key)}
        className="text-[11px] text-slate-400 dark:text-slate-500 hover:text-slate-600 dark:hover:text-slate-300 flex items-center gap-0.5 transition-colors"
      >
        <span className="material-symbols-outlined !text-[13px]">
          {isEventsExpanded ? 'expand_less' : 'expand_more'}
        </span>
        {t('dataSourceManager.updateHistory')}
      </button>
      {/* Config editor toggle (C5.4) */}
      <button
        onClick={onToggleConfig}
        className="text-[11px] text-slate-400 dark:text-slate-500 hover:text-slate-600 dark:hover:text-slate-300 flex items-center gap-0.5 transition-colors"
      >
        <span className="material-symbols-outlined !text-[13px]">
          {configExpanded ? 'expand_less' : 'expand_more'}
        </span>
        {t('dataSourceManager.config')}
      </button>
      {/* Reader mappings toggle (ADR-023/ADR-023) */}
      {MAPPING_MANAGED_SOURCE_KEYS.has(source.key) && (
        <button
          onClick={onToggleMappings}
          className="text-[11px] text-slate-400 dark:text-slate-500 hover:text-slate-600 dark:hover:text-slate-300 flex items-center gap-0.5 transition-colors"
        >
          <span className="material-symbols-outlined !text-[13px]">
            {mappingsExpanded ? 'expand_less' : 'expand_more'}
          </span>
          {t('dataSourceManager.manageAssets')}
        </button>
      )}
      {/* ADR-023 WS-C — ibkr shares schwab's symbol-normalization
          vocabulary (co-authority) rather than owning its own panel. */}
      {source.key === 'ibkr' && (
        <span
          className="text-[11px] text-slate-400 dark:text-slate-500 italic"
          title={t('dataSourceManager.ibkrReuseTitle')}
        >
          {t('dataSourceManager.ibkrManagedUnderSchwab')}
        </span>
      )}
    </div>
  );
};
