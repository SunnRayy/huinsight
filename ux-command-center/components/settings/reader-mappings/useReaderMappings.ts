import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { readerMappingsApi, TaxonomyAPI } from '../../../src/services/api';
import type {
  ReaderMapping, ReaderMappingListResponse, ReaderMappingPatchRequest, UnmappedColumn,
} from '../../../src/services/api/types';
import {
  EMPTY_FORM, FALLBACK_ID_TEMPLATE_FIELDS, buildCreateValue, buildMapKey, getSaveGate,
  type ActionState, type MappingFormState, type ModalMode,
} from './mappingForm';

/** Mapping list of one reader and kind, with its add/edit form, row actions and column actions. */
export function useReaderMappings(reader: string, activeKind: string) {
  const { t } = useTranslation('system');
  const [data, setData] = useState<ReaderMappingListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Add / edit modal
  const [modalMode, setModalMode] = useState<ModalMode>(null);
  const [editTarget, setEditTarget] = useState<ReaderMapping | null>(null);
  const [form, setForm] = useState<MappingFormState>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Per-row action state (archive / restore / delete)
  const [rowStatus, setRowStatus] = useState<Record<number, ActionState>>({});

  // Per-column action state (ignore / unignore, fs_column only; "+ Map"
  // pre-fill status for id_field_map candidates) — keyed by column/map_key.
  const [columnStatus, setColumnStatus] = useState<Record<string, ActionState>>({});
  const [notMeltedOpen, setNotMeltedOpen] = useState(false);

  // Archive -> "also deactivate asset?" chaining (Section B of the api-spec) — fs_column only.
  const [deactivatePrompt, setDeactivatePrompt] = useState<{ mapping: ReaderMapping; assetId: string } | null>(null);
  const [deactivating, setDeactivating] = useState(false);
  const [deactivateError, setDeactivateError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await readerMappingsApi.list(reader, activeKind);
      setData(res);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : t('readerMappingsPanel.error.loadFailed'));
    } finally {
      setLoading(false);
    }
  }, [reader, activeKind]);

  useEffect(() => { load(); }, [load]);

  const kind = data?.mapping_kind ?? activeKind;

  const openAdd = (prefill?: { map_key?: string; field?: string; label?: string }) => {
    setModalMode('add');
    setEditTarget(null);
    // id_field_map: default the Field select to the reader's first documented
    // id_template field so the rendered select value and form state agree
    // (otherwise the save gate would block on an "empty" field the UI appears
    // to have already chosen).
    const defaultField = kind === 'id_field_map'
      ? (FALLBACK_ID_TEMPLATE_FIELDS[reader]?.[0] ?? '')
      : '';
    setForm({
      ...EMPTY_FORM,
      map_key: prefill?.map_key ?? '',
      field: prefill?.field ?? defaultField,
      label: prefill?.label ?? '',
    });
    setFormError(null);
  };

  const openEdit = (m: ReaderMapping) => {
    setModalMode('edit');
    setEditTarget(m);
    if (kind === 'fs_column') {
      setForm({
        ...EMPTY_FORM,
        map_key: m.map_key,
        asset_id: m.map_value.asset_id,
        asset_name: m.map_value.asset_name,
        currency: m.map_value.currency,
      });
    } else if (kind === 'id_field_map') {
      const [f, ...rest] = m.map_key.split(':');
      setForm({ ...EMPTY_FORM, field: f, label: rest.join(':'), code: m.map_value.code });
    } else if (kind === 'symbol_norm') {
      setForm({ ...EMPTY_FORM, map_key: m.map_key, to: m.map_value.to });
    } else if (kind === 'action_map' || kind === 'type_map') {
      setForm({ ...EMPTY_FORM, map_key: m.map_key, type: m.map_value.type });
    } else {
      setForm({ ...EMPTY_FORM, map_key: m.map_key });
    }
    setFormError(null);
  };

  const closeModal = () => {
    setModalMode(null);
    setEditTarget(null);
    setFormError(null);
  };

  const handleSave = async () => {
    const gate = getSaveGate(kind, modalMode, form, t);
    if (gate.blocked) { setFormError(gate.text); return; }
    setSaving(true);
    setFormError(null);
    try {
      if (modalMode === 'add') {
        await readerMappingsApi.create(reader, {
          kind,
          map_key: buildMapKey(kind, form),
          value: buildCreateValue(kind, form),
        });
      } else if (modalMode === 'edit' && editTarget) {
        let value: Record<string, any> = {};
        if (kind === 'fs_column') {
          if (form.asset_name.trim() !== editTarget.map_value.asset_name) value.asset_name = form.asset_name.trim();
          if (form.asset_id.trim() !== editTarget.map_value.asset_id) value.asset_id = form.asset_id.trim();
        } else if (kind === 'id_field_map') {
          if (form.code.trim() !== editTarget.map_value.code) value.code = form.code.trim();
        } else if (kind === 'symbol_norm') {
          if (form.to.trim() !== editTarget.map_value.to) value.to = form.to.trim();
        } else if (kind === 'action_map' || kind === 'type_map') {
          if (form.type.trim() !== editTarget.map_value.type) value.type = form.type.trim();
        }
        const body: ReaderMappingPatchRequest = Object.keys(value).length > 0 ? { value } : {};
        await readerMappingsApi.patch(reader, editTarget.id, body);
      }
      closeModal();
      await load();
    } catch (e) {
      setFormError(e instanceof Error ? e.message : t('readerMappingsPanel.error.saveFailed'));
    } finally {
      setSaving(false);
    }
  };

  const archiveConfirmText = (m: ReaderMapping): string => {
    if (kind === 'fs_column') {
      return t('readerMappingsPanel.confirm.archiveFsColumn', { mapKey: m.map_key, assetId: m.map_value.asset_id });
    }
    return t('readerMappingsPanel.confirm.archiveGeneric', { mapKey: m.map_key });
  };

  const handleArchive = async (m: ReaderMapping) => {
    if (!window.confirm(archiveConfirmText(m))) return;
    setRowStatus(s => ({ ...s, [m.id]: { loading: true, message: '', ok: false } }));
    try {
      const res = await readerMappingsApi.archive(reader, m.id);
      setRowStatus(s => ({ ...s, [m.id]: { loading: false, message: '', ok: true } }));
      if (res.asset_has_holdings && res.deactivate_hint) {
        setDeactivateError(null);
        setDeactivatePrompt({ mapping: res.mapping, assetId: res.deactivate_hint.asset_id });
      }
      await load();
    } catch (e) {
      setRowStatus(s => ({
        ...s,
        [m.id]: { loading: false, message: e instanceof Error ? e.message : t('readerMappingsPanel.error.archiveFailed'), ok: false },
      }));
    }
  };

  const handleRestore = async (m: ReaderMapping) => {
    if (!window.confirm(t('readerMappingsPanel.confirm.restore', { mapKey: m.map_key }))) return;
    setRowStatus(s => ({ ...s, [m.id]: { loading: true, message: '', ok: false } }));
    try {
      await readerMappingsApi.restore(reader, m.id);
      setRowStatus(s => ({ ...s, [m.id]: { loading: false, message: '', ok: true } }));
      await load();
    } catch (e) {
      setRowStatus(s => ({
        ...s,
        [m.id]: { loading: false, message: e instanceof Error ? e.message : t('readerMappingsPanel.error.restoreFailed'), ok: false },
      }));
    }
  };

  const handleDelete = async (m: ReaderMapping) => {
    if (!window.confirm(t('readerMappingsPanel.confirm.delete', { mapKey: m.map_key }))) return;
    setRowStatus(s => ({ ...s, [m.id]: { loading: true, message: '', ok: false } }));
    try {
      await readerMappingsApi.remove(reader, m.id);
      await load();
    } catch (e) {
      setRowStatus(s => ({
        ...s,
        [m.id]: { loading: false, message: e instanceof Error ? e.message : t('readerMappingsPanel.error.deleteFailed'), ok: false },
      }));
    }
  };

  const closeDeactivatePrompt = () => {
    setDeactivatePrompt(null);
    setDeactivateError(null);
  };

  const handleDeactivateConfirm = async () => {
    if (!deactivatePrompt) return;
    setDeactivating(true);
    setDeactivateError(null);
    try {
      await TaxonomyAPI.deactivateAsset(deactivatePrompt.assetId);
      setDeactivatePrompt(null);
    } catch (e) {
      setDeactivateError(e instanceof Error ? e.message : t('readerMappingsPanel.error.deactivateFailed'));
    } finally {
      setDeactivating(false);
    }
  };

  const handleIgnoreColumn = async (column: string) => {
    setColumnStatus(s => ({ ...s, [column]: { loading: true, message: '', ok: false } }));
    try {
      await readerMappingsApi.ignoreColumn(reader, { map_key: column });
      await load();
    } catch (e) {
      setColumnStatus(s => ({
        ...s,
        [column]: { loading: false, message: e instanceof Error ? e.message : t('readerMappingsPanel.error.ignoreFailed'), ok: false },
      }));
    }
  };

  const handleUnignoreColumn = async (c: UnmappedColumn) => {
    if (c.mapping_id == null) return;
    setColumnStatus(s => ({ ...s, [c.column]: { loading: true, message: '', ok: false } }));
    try {
      await readerMappingsApi.unignore(reader, c.mapping_id);
      await load();
    } catch (e) {
      setColumnStatus(s => ({
        ...s,
        [c.column]: { loading: false, message: e instanceof Error ? e.message : t('readerMappingsPanel.error.unignoreFailed'), ok: false },
      }));
    }
  };

  return {
    data, loading, loadError, kind,
    modalMode, form, setForm, formError, saving, openAdd, openEdit, closeModal, handleSave,
    rowStatus, handleArchive, handleRestore, handleDelete,
    columnStatus, handleIgnoreColumn, handleUnignoreColumn, notMeltedOpen, setNotMeltedOpen,
    deactivatePrompt, deactivating, deactivateError, closeDeactivatePrompt, handleDeactivateConfirm,
  };
}

export type ReaderMappingsState = ReturnType<typeof useReaderMappings>;
