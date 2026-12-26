import React from 'react';
import { useTranslation } from 'react-i18next';
import type { SourceConfig } from '../../../src/services/api';
import type { SourceConfigEditor } from './useSourceConfigEditor';

interface SourceConfigRowProps {
  source: SourceConfig;
  fallbackDir: string | null | undefined;
  editor: SourceConfigEditor;
  /** Reload the page data after a save. */
  reload: () => void;
}

/** C5.4 — Expandable Config editor row */
export const SourceConfigRow: React.FC<SourceConfigRowProps> = ({ source, fallbackDir, editor, reload }) => {
  const { t } = useTranslation('system');
  const {
    draftDataDir, setDraftDataDir, draftFilePatterns, configSaveStatus, newPatternDraft, setNewPatternDraft,
    handleSaveConfig, handleRevertConfig, handlePatternChange, handleAddPattern,
  } = editor;
  const cfgDir = draftDataDir[source.key] ?? source.data_dir ?? '';
  const cfgPatterns = draftFilePatterns[source.key] ?? source.file_patterns;
  const cfgStatus = configSaveStatus[source.key];
  const isDirDirty = cfgDir !== (source.data_dir ?? '');
  const isPatternsDirty = JSON.stringify(cfgPatterns) !== JSON.stringify(source.file_patterns);
  const isDirty = isDirDirty || isPatternsDirty;
  const draft = newPatternDraft[source.key] ?? { key: '', value: '' };
  return (
    <tr className="bg-slate-50/50 dark:bg-slate-800/10">
      <td colSpan={9} className="px-5 py-4">
        <div className="max-w-xl space-y-4">
          <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">{t('dataSourceManager.sourceConfig')}</div>

          {/* Identity fields (read-only) — raw API field names, shown verbatim */}
          <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[11px]">
            <div>
              <span className="font-mono text-slate-400 dark:text-slate-500 mr-1.5">{t('dataSourceManager.field.key')}</span>
              <span className="font-mono text-slate-600 dark:text-slate-300">{source.key}</span>
            </div>
            <div>
              <span className="font-mono text-slate-400 dark:text-slate-500 mr-1.5">{t('dataSourceManager.field.reader')}</span>
              <span className="font-mono text-slate-600 dark:text-slate-300">{source.reader}</span>
            </div>
            <div>
              <span className="font-mono text-slate-400 dark:text-slate-500 mr-1.5">{t('dataSourceManager.field.format')}</span>
              <span className="font-mono text-slate-600 dark:text-slate-300">{source.format}</span>
            </div>
            {source.asset_prefixes.length > 0 && (
              <div className="col-span-2">
                <span className="font-mono text-slate-400 dark:text-slate-500 mr-1.5">{t('dataSourceManager.field.assetPrefixes')}</span>
                <span className="font-mono text-slate-600 dark:text-slate-300">{source.asset_prefixes.join(', ')}</span>
              </div>
            )}
          </div>

          {/* data_dir editable input */}
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1">
              {t('dataSourceManager.dataDirectory')}
            </label>
            <input
              type="text"
              value={cfgDir}
              onChange={e => setDraftDataDir(prev => ({ ...prev, [source.key]: e.target.value }))}
              placeholder={fallbackDir ?? t('dataSourceManager.leaveEmptyDefault')}
              className="w-full px-2.5 py-1.5 text-[12px] font-mono rounded-lg border border-slate-200 dark:border-border-dark bg-white dark:bg-surface-dark text-slate-800 dark:text-slate-100 placeholder-slate-400 dark:placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary"
            />
            {source.resolved_dir && (
              <p className="mt-1 text-[11px] text-slate-400 dark:text-slate-500 font-mono truncate">
                {t('dataSourceManager.resolvedPrefix')} {source.resolved_dir}
                {source.fallback_active && <span className="ml-1.5 text-amber-500">{t('dataSourceManager.fallbackParen')}</span>}
              </p>
            )}
          </div>

          {/* file_patterns editable rows */}
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1">
              {t('dataSourceManager.filePatterns')}
            </label>
            <div className="space-y-1.5">
              {Object.keys(cfgPatterns).map(patKey => (
                <div key={patKey} className="flex items-center gap-2">
                  <span className="text-[11px] font-mono text-slate-500 dark:text-slate-400 w-20 shrink-0 truncate" title={patKey}>
                    {patKey}
                  </span>
                  <input
                    type="text"
                    value={cfgPatterns[patKey] ?? ''}
                    onChange={e => handlePatternChange(source.key, patKey, e.target.value)}
                    className="flex-1 px-2 py-1 text-[12px] font-mono rounded border border-slate-200 dark:border-border-dark bg-white dark:bg-surface-dark text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary"
                  />
                </div>
              ))}
              {/* Add new pattern row */}
              <div className="flex items-center gap-2 pt-0.5">
                <input
                  type="text"
                  value={draft.key}
                  onChange={e => setNewPatternDraft(prev => ({ ...prev, [source.key]: { ...draft, key: e.target.value } }))}
                  placeholder={t('dataSourceManager.keyPlaceholder')}
                  className="w-20 shrink-0 px-2 py-1 text-[11px] font-mono rounded border border-dashed border-slate-300 dark:border-slate-600 bg-white dark:bg-surface-dark text-slate-800 dark:text-slate-100 placeholder-slate-400 dark:placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary"
                />
                <input
                  type="text"
                  value={draft.value}
                  onChange={e => setNewPatternDraft(prev => ({ ...prev, [source.key]: { ...draft, value: e.target.value } }))}
                  placeholder={t('dataSourceManager.globPatternPlaceholder')}
                  className="flex-1 px-2 py-1 text-[12px] font-mono rounded border border-dashed border-slate-300 dark:border-slate-600 bg-white dark:bg-surface-dark text-slate-800 dark:text-slate-100 placeholder-slate-400 dark:placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary"
                />
                <button
                  onClick={() => handleAddPattern(source.key, draft.key, draft.value)}
                  title={t('dataSourceManager.addPattern')}
                  className="inline-flex items-center gap-0.5 px-2 py-1 rounded-lg bg-primary text-white text-[12px] font-semibold hover:bg-primary-hover disabled:opacity-40 transition-colors shadow-sm"
                >
                  <span className="material-symbols-outlined !text-[14px]">add</span>
                </button>
              </div>
            </div>
          </div>

          {/* Save / Revert */}
          <div className="flex items-center gap-2.5 pt-1">
            <button
              onClick={() => handleSaveConfig(source.key, reload)}
              disabled={cfgStatus?.saving}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-primary text-white text-[12px] font-semibold hover:bg-primary-hover disabled:opacity-50 transition-colors shadow-sm"
            >
              {cfgStatus?.saving
                ? <span className="material-symbols-outlined !text-[14px] animate-spin">progress_activity</span>
                : <span className="material-symbols-outlined !text-[14px]">save</span>}
              {t('dataSourceManager.save')}
            </button>
            {isDirty && (
              <button
                onClick={() => handleRevertConfig(source)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-border-dark text-slate-600 dark:text-slate-300 text-[12px] font-medium hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors"
              >
                <span className="material-symbols-outlined !text-[14px]">undo</span>
                {t('dataSourceManager.revert')}
              </button>
            )}
            {cfgStatus && !cfgStatus.saving && cfgStatus.message && (
              <span className={`text-[12px] font-medium ${cfgStatus.ok ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-500 dark:text-red-400'}`}>
                {cfgStatus.message}
              </span>
            )}
          </div>
        </div>
      </td>
    </tr>
  );
};
