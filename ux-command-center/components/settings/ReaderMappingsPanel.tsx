import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, ChipBtn, OpsTable } from '../operations';
import type { ReaderMapping } from '../../src/services/api/types';
import { DeactivateAssetModal } from './reader-mappings/DeactivateAssetModal';
import { MappingModal } from './reader-mappings/MappingModal';
import { PreviewModal } from './reader-mappings/PreviewModal';
import { UnmappedColumns } from './reader-mappings/UnmappedColumns';
import { buildMappingColumns } from './reader-mappings/mappingColumns';
import { readerKinds } from './reader-mappings/mappingForm';
import { useMappingPreview } from './reader-mappings/useMappingPreview';
import { useReaderMappings } from './reader-mappings/useReaderMappings';

// ADR-023/ADR-023 (docs/plans/2026-07-18-reader-mapping-management.md,
// docs/api-specs/reader-mappings.md). Renders inside DataSourceManager's
// "Manage assets" expander. Generalized across every mapping_kind shipped so
// far:
//   fs_column      — financial_summary (WS-A)
//   id_field_map   — gold / insurance / rsu (WS-B)
//   known_etf / symbol_norm / action_map — schwab (WS-C)
//   type_map       — cn_fund (WS-C)
// A reader with more than one kind (schwab) renders a segmented kind switcher
// (mirrors CashFlowClassification's ChipBtn tab bar) above the table.
// This file only composes the panel; the parts are in `reader-mappings/`.

interface ReaderMappingsPanelProps {
  reader: string;
}

export const ReaderMappingsPanel: React.FC<ReaderMappingsPanelProps> = ({ reader }) => {
  const { t } = useTranslation('system');
  const kinds = readerKinds(t)[reader] ?? [{ value: 'fs_column', label: t('readerMappingsPanel.kindLabel.mappings') }];
  const [activeKind, setActiveKind] = useState<string>(kinds[0].value);
  const state = useReaderMappings(reader, activeKind);
  const preview = useMappingPreview(reader, activeKind);
  const { data, loading, loadError, kind, modalMode, openAdd, deactivatePrompt } = state;
  const { previewOpen, previewLoading, handlePreview } = preview;
  const cols = buildMappingColumns(t, state);

  return (
    <div className="px-1 py-1">
      {/* Kind switcher — only rendered when a reader has more than one kind (schwab) */}
      {kinds.length > 1 && (
        <div className="flex items-center gap-1.5 mb-3">
          {kinds.map(k => (
            <React.Fragment key={k.value}>
              <ChipBtn primary={activeKind === k.value} onClick={() => setActiveKind(k.value)}>
                {k.label}
              </ChipBtn>
            </React.Fragment>
          ))}
        </div>
      )}

      {/* Panel header */}
      <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
        <div>
          <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 dark:text-slate-500">
            {kinds.length > 1 ? (kinds.find(k => k.value === activeKind)?.label ?? t('readerMappingsPanel.kindLabel.mappings')) : t('readerMappingsPanel.assetMappings')}
          </div>
          <div className="text-[11px] text-slate-500 dark:text-slate-400 font-mono mt-0.5">
            {kind} · {t('readerMappingsPanel.mappingCount', { count: data?.mappings.length ?? 0 })}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <ActionBtn icon="visibility" onClick={handlePreview} disabled={previewLoading}>
            {previewLoading ? t('readerMappingsPanel.action.previewing') : t('readerMappingsPanel.action.previewAgainstFile')}
          </ActionBtn>
          <ActionBtn variant="primary" icon="add" onClick={() => openAdd()}>
            {t('readerMappingsPanel.action.addMapping')}
          </ActionBtn>
        </div>
      </div>

      {loadError && (
        <div className="mb-3 text-[12px] text-red-600 dark:text-red-400">{loadError}</div>
      )}

      <UnmappedColumns state={state} />

      {/* Mappings table */}
      <div className="rounded-lg border border-slate-200 dark:border-border-dark overflow-x-auto bg-white dark:bg-card-dark">
        <OpsTable<ReaderMapping> cols={cols} rows={data?.mappings ?? []} rowKey={(m) => m.id} density="dense" />
      </div>
      {!loading && (data?.mappings.length ?? 0) === 0 && (
        <div className="px-4 py-6 text-center text-[12px] text-slate-400 dark:text-slate-500 italic">
          {data?.defaults_only ? t('readerMappingsPanel.noMappingsYetDefaultsOnly') : t('readerMappingsPanel.noMappingsYet')}
        </div>
      )}

      {modalMode && <MappingModal reader={reader} state={state} />}
      {deactivatePrompt && <DeactivateAssetModal state={state} />}
      {previewOpen && <PreviewModal reader={reader} preview={preview} />}
    </div>
  );
};
