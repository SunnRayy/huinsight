import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ReaderMappingsState } from './useReaderMappings';

/** Columns or labels of the file that have no mapping: the actionable ones, then the by-design ones. */
export const UnmappedColumns: React.FC<{ state: ReaderMappingsState }> = ({ state }) => {
  const { t } = useTranslation('system');
  const {
    data, kind, columnStatus, openAdd, handleIgnoreColumn, handleUnignoreColumn, notMeltedOpen, setNotMeltedOpen,
  } = state;

  const unmappedColumns = data?.unmapped_columns ?? [];
  // ADR-023 A4.1 — only 'candidate' is genuinely actionable; everything else
  // (native/computed/liability/ignored) is "not melted by design". Only
  // fs_column ever produces the non-candidate categories.
  const candidateColumns = unmappedColumns.filter(c => c.category === 'candidate');
  const notMeltedColumns = unmappedColumns.filter(c => c.category !== 'candidate');

  return (
    <>
      {/* Unmapped strip — candidates only. fs_column: Excel columns.
          id_field_map: unmapped "field:label" values, "+ Map" pre-fills field+label. */}
      {candidateColumns.length > 0 && (
        <div className="mb-3 px-3.5 py-2.5 rounded-lg bg-amber-50 dark:bg-amber-900/20 border border-amber-300/60 dark:border-amber-700/50">
          <div className="text-[11px] font-bold text-amber-800 dark:text-amber-400 mb-1.5">
            {kind === 'fs_column'
              ? t('readerMappingsPanel.unmappedColumnsFound', { count: candidateColumns.length })
              : t('readerMappingsPanel.unmappedLabelsFound', { count: candidateColumns.length })}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {candidateColumns.map((c) => {
              const st = columnStatus[c.column];
              const [f, ...rest] = c.column.split(':');
              const prefill = kind === 'id_field_map'
                ? { field: f, label: rest.join(':') }
                : { map_key: c.column };
              return (
                <div key={c.column} className="inline-flex items-center gap-1">
                  <button
                    onClick={() => openAdd(prefill)}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-mono bg-white dark:bg-slate-800 text-amber-700 dark:text-amber-300 border border-amber-300 dark:border-amber-700 hover:bg-amber-100 dark:hover:bg-amber-900/40 transition-colors"
                  >
                    <span className="material-symbols-outlined !text-[12px]">add</span>
                    {c.column}
                  </button>
                  {kind === 'fs_column' && (
                    <button
                      onClick={() => handleIgnoreColumn(c.column)}
                      disabled={st?.loading}
                      title={t('readerMappingsPanel.ignoreColumnTitle')}
                      className="px-1.5 py-0.5 rounded text-[10px] font-mono text-slate-400 dark:text-slate-500 border border-transparent hover:border-slate-300 dark:hover:border-slate-600 hover:text-slate-600 dark:hover:text-slate-300 transition-colors disabled:opacity-50"
                    >
                      {st?.loading ? '…' : t('readerMappingsPanel.action.ignore')}
                    </button>
                  )}
                  {st?.message && (
                    <span className="text-[10px] text-red-600 dark:text-red-400">{st.message}</span>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Collapsible: structural non-asset columns (native/computed/liability/ignored) — fs_column only */}
      {notMeltedColumns.length > 0 && (
        <div className="mb-3">
          <button
            onClick={() => setNotMeltedOpen(o => !o)}
            className="flex items-center gap-1 text-[11px] text-slate-400 dark:text-slate-500 hover:text-slate-600 dark:hover:text-slate-300 transition-colors"
          >
            <span className="material-symbols-outlined !text-[14px]">
              {notMeltedOpen ? 'expand_more' : 'chevron_right'}
            </span>
            {t('readerMappingsPanel.notMeltedByDesign', { count: notMeltedColumns.length })}
          </button>
          {notMeltedOpen && (
            <div className="mt-2 flex flex-wrap gap-1.5 pl-1">
              {notMeltedColumns.map((c) => {
                const st = columnStatus[c.column];
                return (
                  <div
                    key={c.column}
                    className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-mono bg-slate-50 dark:bg-slate-800/60 text-slate-500 dark:text-slate-400 border border-slate-200 dark:border-slate-700"
                  >
                    <span className="text-[9px] uppercase tracking-wider text-slate-400 dark:text-slate-500 font-mono">
                      {c.category}
                    </span>
                    {c.column}
                    {c.category === 'ignored' && c.mapping_id != null && (
                      <button
                        onClick={() => handleUnignoreColumn(c)}
                        disabled={st?.loading}
                        className="text-[10px] text-sky-600 dark:text-sky-400 hover:underline disabled:opacity-50"
                      >
                        {st?.loading ? '…' : t('readerMappingsPanel.action.unignore')}
                      </button>
                    )}
                    {st?.message && (
                      <span className="text-[10px] text-red-600 dark:text-red-400">{st.message}</span>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </>
  );
};
