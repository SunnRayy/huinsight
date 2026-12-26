import React from 'react';
import { ActionBtn, IconBtn, StatusPill } from '../../operations';
import type { ColDef } from '../../operations';
import type { ReaderMapping } from '../../../src/services/api/types';
import type { Tx } from './mappingForm';
import type { ReaderMappingsState } from './useReaderMappings';

function fmtDate(iso: string | null): string {
  if (!iso) return '—';
  return iso.replace('T', ' ').slice(0, 16);
}

/** Table columns, per mapping kind. */
export function buildMappingColumns(t: Tx, state: ReaderMappingsState): ColDef<ReaderMapping>[] {
  const { kind, rowStatus, openEdit, handleArchive, handleRestore, handleDelete } = state;
  const dim = (m: ReaderMapping, node: React.ReactNode) => (
    <span style={{ opacity: m.status === 'archived' ? 0.55 : 1 }}>{node}</span>
  );
  const statusCol: ColDef<ReaderMapping> = {
    label: t('readerMappingsPanel.col.status'), width: 90,
    render: (m) => <StatusPill status={m.status === 'active' ? 'ok' : 'missing'}>{m.status}</StatusPill>,
  };
  const updatedCol: ColDef<ReaderMapping> = {
    label: t('readerMappingsPanel.col.updated'), mono: true, size: 11, width: 130,
    render: (m) => fmtDate(m.updated_at),
  };
  const actionsCol: ColDef<ReaderMapping> = {
    label: t('readerMappingsPanel.col.actions'), align: 'right', width: 190,
    render: (m) => {
      const st = rowStatus[m.id];
      return (
        <div style={{ display: 'flex', gap: 6, justifyContent: 'flex-end', alignItems: 'center' }}>
          {st?.message && (
            <span style={{ fontSize: 10, color: st.ok ? 'var(--zone-green-fg)' : 'var(--color-danger)' }}>
              {st.message}
            </span>
          )}
          {kind !== 'known_etf' && <IconBtn icon="edit" title={t('readerMappingsPanel.action.edit')} onClick={() => openEdit(m)} />}
          {m.status === 'active' ? (
            <ActionBtn icon="archive" onClick={() => handleArchive(m)} disabled={st?.loading}>
              {t('readerMappingsPanel.action.archive')}
            </ActionBtn>
          ) : (
            <ActionBtn icon="unarchive" onClick={() => handleRestore(m)} disabled={st?.loading}>
              {t('readerMappingsPanel.action.restore')}
            </ActionBtn>
          )}
          {m.status === 'archived' && (
            <IconBtn icon="delete" title={t('readerMappingsPanel.action.delete')} danger onClick={() => handleDelete(m)} />
          )}
        </div>
      );
    },
  };

  if (kind === 'fs_column') {
    return [
      { label: t('readerMappingsPanel.col.excelColumn'), mono: true, width: 180, render: (m) => dim(m, m.map_key) },
      { label: t('readerMappingsPanel.col.assetId'), mono: true, width: 180, render: (m) => dim(m, m.map_value.asset_id) },
      { label: t('readerMappingsPanel.col.displayName'), width: 200, render: (m) => dim(m, m.map_value.asset_name) },
      statusCol, updatedCol, actionsCol,
    ];
  }
  if (kind === 'id_field_map') {
    return [
      {
        label: t('readerMappingsPanel.col.field'), mono: true, width: 140,
        render: (m) => dim(m, m.map_key.split(':')[0]),
      },
      {
        label: t('readerMappingsPanel.col.sourceLabel'), mono: true, width: 180,
        render: (m) => dim(m, m.map_key.split(':').slice(1).join(':')),
      },
      { label: t('readerMappingsPanel.col.code'), mono: true, width: 120, render: (m) => dim(m, m.map_value.code) },
      statusCol, updatedCol, actionsCol,
    ];
  }
  if (kind === 'known_etf') {
    return [
      { label: t('readerMappingsPanel.col.ticker'), mono: true, width: 160, render: (m) => dim(m, m.map_key) },
      { label: t('readerMappingsPanel.col.etf'), width: 100, render: (m) => dim(m, m.map_value.etf ? t('readerMappingsPanel.yes') : t('readerMappingsPanel.no')) },
      statusCol, updatedCol, actionsCol,
    ];
  }
  if (kind === 'symbol_norm') {
    return [
      { label: t('readerMappingsPanel.col.rawSymbol'), mono: true, width: 160, render: (m) => dim(m, m.map_key) },
      { label: t('readerMappingsPanel.col.normalizesTo'), mono: true, width: 160, render: (m) => dim(m, m.map_value.to) },
      statusCol, updatedCol, actionsCol,
    ];
  }
  // action_map / type_map
  return [
    { label: t('readerMappingsPanel.col.rawLabel'), mono: true, width: 220, render: (m) => dim(m, m.map_key) },
    { label: t('readerMappingsPanel.col.transactionType'), mono: true, width: 160, render: (m) => dim(m, m.map_value.type) },
    statusCol, updatedCol, actionsCol,
  ];
}
