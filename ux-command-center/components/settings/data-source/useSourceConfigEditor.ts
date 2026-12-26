import { useCallback, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { SettingsAPI, SourceConfig } from '../../../src/services/api';

/** C5.4 — per-source config editor state: data directory and file patterns, with save and revert. */
export function useSourceConfigEditor() {
  const { t } = useTranslation('system');
  const [configExpanded, setConfigExpanded] = useState<Record<string, boolean>>({});
  const [draftDataDir, setDraftDataDir] = useState<Record<string, string>>({});
  const [draftFilePatterns, setDraftFilePatterns] = useState<Record<string, Record<string, string>>>({});
  const [configSaveStatus, setConfigSaveStatus] = useState<Record<string, { saving: boolean; message: string; ok: boolean }>>({});
  // Per-source draft for a new pattern key+value before it is added
  const [newPatternDraft, setNewPatternDraft] = useState<Record<string, { key: string; value: string }>>({});

  // Initialize C5.4 draft editors from live data (only if not currently being edited)
  const seedDrafts = useCallback((sources: SourceConfig[]) => {
    setDraftDataDir(prev => {
      const next: Record<string, string> = {};
      for (const s of sources) {
        // preserve in-progress edits; initialize missing keys only
        next[s.key] = s.key in prev ? prev[s.key] : (s.data_dir ?? '');
      }
      return next;
    });
    setDraftFilePatterns(prev => {
      const next: Record<string, Record<string, string>> = {};
      for (const s of sources) {
        next[s.key] = s.key in prev ? prev[s.key] : { ...s.file_patterns };
      }
      return next;
    });
  }, []);

  const handleSaveConfig = async (key: string, reload: () => void) => {
    setConfigSaveStatus(s => ({ ...s, [key]: { saving: true, message: '', ok: false } }));
    try {
      await SettingsAPI.updateSources({
        sources: [{
          key,
          data_dir: draftDataDir[key] ?? '',
          file_patterns: draftFilePatterns[key] ?? {},
        }],
      });
      setConfigSaveStatus(s => ({ ...s, [key]: { saving: false, message: t('dataSourceManager.saved'), ok: true } }));
      // Reload so resolved_dir, file_found, etc. reflect the updated config.
      // Re-init draft state ONLY for this key once the fresh data lands (handled in seedDrafts()).
      // Clear draft for this key so the reload re-reads from backend.
      setDraftDataDir(prev => { const n = { ...prev }; delete n[key]; return n; });
      setDraftFilePatterns(prev => { const n = { ...prev }; delete n[key]; return n; });
      setTimeout(() => reload(), 600);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : t('dataSourceManager.saveFailed');
      setConfigSaveStatus(s => ({ ...s, [key]: { saving: false, message: msg, ok: false } }));
    }
  };

  const handleRevertConfig = (source: SourceConfig) => {
    setDraftDataDir(prev => ({ ...prev, [source.key]: source.data_dir ?? '' }));
    setDraftFilePatterns(prev => ({ ...prev, [source.key]: { ...source.file_patterns } }));
    setConfigSaveStatus(s => ({ ...s, [source.key]: { saving: false, message: '', ok: false } }));
  };

  const handleToggleConfig = (key: string) => {
    setConfigExpanded(prev => ({ ...prev, [key]: !prev[key] }));
  };

  const handlePatternChange = (key: string, patKey: string, value: string) => {
    setDraftFilePatterns(prev => ({
      ...prev,
      [key]: { ...(prev[key] ?? {}), [patKey]: value },
    }));
  };

  const handleAddPattern = (sourceKey: string, patKey: string, value: string) => {
    const trimmedKey = patKey.trim();
    const trimmedValue = value.trim();
    if (!trimmedKey || !trimmedValue) return;
    const existing = draftFilePatterns[sourceKey] ?? {};
    if (trimmedKey in existing) return; // guard: skip if already exists
    setDraftFilePatterns(prev => ({
      ...prev,
      [sourceKey]: { ...(prev[sourceKey] ?? {}), [trimmedKey]: trimmedValue },
    }));
    // Clear the draft inputs for this source
    setNewPatternDraft(prev => ({ ...prev, [sourceKey]: { key: '', value: '' } }));
  };

  return {
    configExpanded, draftDataDir, setDraftDataDir, draftFilePatterns, configSaveStatus,
    newPatternDraft, setNewPatternDraft, seedDrafts,
    handleSaveConfig, handleRevertConfig, handleToggleConfig, handlePatternChange, handleAddPattern,
  };
}

export type SourceConfigEditor = ReturnType<typeof useSourceConfigEditor>;
