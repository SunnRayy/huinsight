import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { readerMappingsApi } from '../../../src/services/api';
import type { AnyPreviewResponse } from '../../../src/services/api/types';

/** "Preview against file": runs the saved mappings against the reader's current file. */
export function useMappingPreview(reader: string, activeKind: string) {
  const { t } = useTranslation('system');
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewData, setPreviewData] = useState<AnyPreviewResponse | null>(null);

  const handlePreview = async () => {
    setPreviewOpen(true);
    setPreviewLoading(true);
    setPreviewError(null);
    try {
      const res = await readerMappingsApi.preview(reader, activeKind);
      setPreviewData(res);
    } catch (e) {
      setPreviewError(e instanceof Error ? e.message : t('readerMappingsPanel.error.previewFailed'));
    } finally {
      setPreviewLoading(false);
    }
  };

  return { previewOpen, setPreviewOpen, previewLoading, previewError, previewData, handlePreview };
}

export type MappingPreview = ReturnType<typeof useMappingPreview>;
