import React from 'react';
import { useTranslation } from 'react-i18next';
import { ModalShell } from '../../operations';
import { PreviewTables } from './PreviewTables';
import type { MappingPreview } from './useMappingPreview';

/** Preview against file */
export const PreviewModal: React.FC<{ reader: string; preview: MappingPreview }> = ({ reader, preview }) => {
  const { t } = useTranslation('system');
  const { setPreviewOpen, previewLoading, previewError, previewData } = preview;

  return (
    <ModalShell
      title={t('readerMappingsPanel.previewModal.title')}
      subtitle={previewData?.file_path ?? reader}
      onClose={() => setPreviewOpen(false)}
    >
      {previewLoading && (
        <div style={{ fontSize: 12, color: 'var(--color-fg-4)' }}>{t('readerMappingsPanel.previewModal.running')}</div>
      )}
      {previewError && (
        <div style={{ fontSize: 12, color: 'var(--color-danger)' }}>{previewError}</div>
      )}
      {previewData && !previewLoading && (
        <>
          {previewData.file_path == null && (
            <div style={{ fontSize: 12, color: 'var(--color-fg-4)', marginBottom: 10 }}>
              {t('readerMappingsPanel.previewModal.noFileResolved')}
            </div>
          )}

          <PreviewTables previewData={previewData} />

          {previewData.unmapped_columns.length > 0 && (
            <div className="mt-3 text-[11px] text-slate-400 dark:text-slate-500">
              {t('readerMappingsPanel.previewModal.unmappedPrefix')} {previewData.unmapped_columns.filter(c => c.category === 'candidate').map(c => c.column).join(', ') || t('readerMappingsPanel.previewModal.none')}
            </div>
          )}
        </>
      )}
    </ModalShell>
  );
};
