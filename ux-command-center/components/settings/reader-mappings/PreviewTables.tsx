import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AnyPreviewResponse } from '../../../src/services/api/types';

/** Preview result tables — the response shape depends on mapping_kind. */
export const PreviewTables: React.FC<{ previewData: AnyPreviewResponse }> = ({ previewData }) => {
  const { t } = useTranslation('system');
  return (
    <>
      {/* fs_column: per-mapping match stats against the melt output */}
      {previewData.mapping_kind === 'fs_column' && 'results' in previewData && (
        <div className="overflow-x-auto" style={{ maxHeight: 360, overflowY: 'auto' }}>
          <table className="w-full text-left border-collapse text-[11px]">
            <thead>
              <tr className="text-[10px] font-bold text-slate-400 dark:text-slate-500 uppercase tracking-wider border-b border-slate-100 dark:border-slate-800/50">
                <th className="px-2 py-2">{t('readerMappingsPanel.previewModal.col.column')}</th>
                <th className="px-2 py-2 text-center">{t('readerMappingsPanel.previewModal.col.found')}</th>
                <th className="px-2 py-2 text-right">{t('readerMappingsPanel.previewModal.col.rows')}</th>
                <th className="px-2 py-2 text-right">{t('readerMappingsPanel.previewModal.col.latestValue')}</th>
                <th className="px-2 py-2">{t('readerMappingsPanel.previewModal.col.latestDate')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/50">
              {previewData.results.map((r) => (
                <tr
                  key={r.map_key}
                  className={r.column_found ? '' : 'bg-rose-50 dark:bg-rose-900/20'}
                >
                  <td className="px-2 py-1.5 font-mono text-slate-700 dark:text-slate-300">{r.map_key}</td>
                  <td className="px-2 py-1.5 text-center">
                    {r.column_found
                      ? <span className="text-emerald-600 dark:text-emerald-400">✓</span>
                      : <span className="text-rose-600 dark:text-rose-400">✗</span>}
                  </td>
                  <td className="px-2 py-1.5 text-right font-mono text-slate-600 dark:text-slate-300">{r.nonzero_rows}</td>
                  <td className="px-2 py-1.5 text-right font-mono text-slate-600 dark:text-slate-300">
                    {r.latest_value != null ? r.latest_value.toLocaleString() : '—'}
                  </td>
                  <td className="px-2 py-1.5 font-mono text-slate-500 dark:text-slate-400">{r.latest_date ?? '—'}</td>
                </tr>
              ))}
              {previewData.results.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-2 py-4 text-center text-slate-400 dark:text-slate-500 italic">
                    {t('readerMappingsPanel.previewModal.noMappingsToPreview')}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* id_field_map: label-scan results (mapped ✓ / unmapped candidate) */}
      {previewData.mapping_kind === 'id_field_map' && 'items' in previewData && (
        <div className="overflow-x-auto" style={{ maxHeight: 360, overflowY: 'auto' }}>
          <table className="w-full text-left border-collapse text-[11px]">
            <thead>
              <tr className="text-[10px] font-bold text-slate-400 dark:text-slate-500 uppercase tracking-wider border-b border-slate-100 dark:border-slate-800/50">
                <th className="px-2 py-2">{t('readerMappingsPanel.col.field')}</th>
                <th className="px-2 py-2">{t('readerMappingsPanel.previewModal.col.label')}</th>
                <th className="px-2 py-2 text-center">{t('readerMappingsPanel.previewModal.col.mapped')}</th>
                <th className="px-2 py-2">{t('readerMappingsPanel.col.code')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/50">
              {previewData.items.map((it: any) => (
                <tr key={it.map_key} className={it.mapped ? '' : 'bg-amber-50 dark:bg-amber-900/10'}>
                  <td className="px-2 py-1.5 font-mono text-slate-700 dark:text-slate-300">{it.field}</td>
                  <td className="px-2 py-1.5 font-mono text-slate-700 dark:text-slate-300">{it.label}</td>
                  <td className="px-2 py-1.5 text-center">
                    {it.mapped
                      ? <span className="text-emerald-600 dark:text-emerald-400">{t('readerMappingsPanel.previewModal.mapped')}</span>
                      : <span className="text-amber-600 dark:text-amber-400">{t('readerMappingsPanel.previewModal.unmapped')}</span>}
                  </td>
                  <td className="px-2 py-1.5 font-mono text-slate-500 dark:text-slate-400">{it.code ?? '—'}</td>
                </tr>
              ))}
              {previewData.items.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-2 py-4 text-center text-slate-400 dark:text-slate-500 italic">
                    {t('readerMappingsPanel.previewModal.noLabelsFound')}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* known_etf / symbol_norm / action_map / type_map: generic value scan */}
      {previewData.mapping_kind !== 'fs_column' && previewData.mapping_kind !== 'id_field_map' && 'items' in previewData && (
        <div className="overflow-x-auto" style={{ maxHeight: 360, overflowY: 'auto' }}>
          <table className="w-full text-left border-collapse text-[11px]">
            <thead>
              <tr className="text-[10px] font-bold text-slate-400 dark:text-slate-500 uppercase tracking-wider border-b border-slate-100 dark:border-slate-800/50">
                <th className="px-2 py-2">{t('readerMappingsPanel.previewModal.col.value')}</th>
                <th className="px-2 py-2 text-center">{t('readerMappingsPanel.previewModal.col.mapped')}</th>
                <th className="px-2 py-2">{t('readerMappingsPanel.previewModal.col.mappedValue')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/50">
              {(previewData as any).items.map((it: any) => (
                <tr key={it.value} className={it.mapped ? '' : 'bg-amber-50 dark:bg-amber-900/10'}>
                  <td className="px-2 py-1.5 font-mono text-slate-700 dark:text-slate-300">{it.value}</td>
                  <td className="px-2 py-1.5 text-center">
                    {it.mapped
                      ? <span className="text-emerald-600 dark:text-emerald-400">{t('readerMappingsPanel.previewModal.mapped')}</span>
                      : <span className="text-amber-600 dark:text-amber-400">{t('readerMappingsPanel.previewModal.unmapped')}</span>}
                  </td>
                  <td className="px-2 py-1.5 font-mono text-slate-500 dark:text-slate-400">
                    {it.mapped_value ? JSON.stringify(it.mapped_value) : '—'}
                  </td>
                </tr>
              ))}
              {(previewData as any).items.length === 0 && (
                <tr>
                  <td colSpan={3} className="px-2 py-4 text-center text-slate-400 dark:text-slate-500 italic">
                    {t('readerMappingsPanel.previewModal.noValuesFound')}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
};
