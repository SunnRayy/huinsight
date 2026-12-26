/** Shared editor body for denominator settings & ratio groups (used in RatioConfigModal and Settings RatioRulesCard). */
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import { useLanguage } from '../../src/context/useLanguage';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { ActionBtn, Notice, Pill } from '../operations';
import { typedNumber } from '../valuation/typedNumber';
import { RatioDenominatorSection } from './RatioDenominatorSection';
import {
  draftFromGroup,
  emptyDraft,
  RatioGroupForm,
  slugFromName,
  type GroupDraft,
} from './RatioGroupForm';
import type { DenominatorMode, RatioSettingsResponse } from './ratioTypes';

interface Props {
  onChanged?: () => void;
}

const sectionBox: React.CSSProperties = {
  display: 'grid',
  gap: 12,
  padding: 14,
  borderRadius: 10,
  border: '1px solid var(--color-border)',
  background: 'var(--color-bg)',
};

function toggleItem(list: string[], item: string): string[] {
  return list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
}

export function RatioEditorBody({ onChanged }: Props) {
  const { t } = useTranslation('reports');
  const { lang } = useLanguage();
  const [settings, setSettings] = useState<RatioSettingsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [groupError, setGroupError] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Denominator draft
  const [mode, setMode] = useState<DenominatorMode>('unset');
  const [fixedAmount, setFixedAmount] = useState('');
  const [fixedCurrency, setFixedCurrency] = useState<'CNY' | 'USD'>('CNY');
  const [linkedIds, setLinkedIds] = useState<string[]>([]);
  const [denomNotes, setDenomNotes] = useState('');

  // Group editor draft
  const [groupDraft, setGroupDraft] = useState<GroupDraft | null>(null);
  const [confirmDeleteKey, setConfirmDeleteKey] = useState<string | null>(null);

  const loadSettings = async (options: { syncDenominator?: boolean } = {}) => {
    const syncDenominator = options.syncDenominator ?? false;
    setLoading(true);
    setLoadError(null);
    try {
      const data = await api.getRatioSettings();
      setSettings(data);
      if (syncDenominator) {
        setMode(data.denominator.mode);
        setFixedAmount(data.denominator.fixed_amount != null ? String(data.denominator.fixed_amount) : '');
        setFixedCurrency(data.denominator.fixed_currency ?? 'CNY');
        setLinkedIds([...data.denominator.linked_asset_ids]);
        setDenomNotes(data.denominator.notes ?? '');
      }
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : t('ratio.errors.loadSettings'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void loadSettings({ syncDenominator: true }); }, []);

  const handleSaveDenominator = async () => {
    setSaving(true);
    setActionError(null);
    setSavedMsg(null);
    try {
      const body = mode === 'fixed_amount'
        ? {
            mode,
            fixed_amount: typedNumber(fixedAmount),
            fixed_currency: fixedCurrency,
            notes: denomNotes.trim() || null,
          }
        : mode === 'linked_assets'
          ? { mode, linked_asset_ids: linkedIds, notes: denomNotes.trim() || null }
          : { mode, notes: denomNotes.trim() || null };
      await api.updateRatioDenominator(body);
      setSavedMsg(t('ratio.editor.denominatorSaved'));
      await loadSettings({ syncDenominator: true });
      onChanged?.();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : t('ratio.errors.saveDenominator'));
    } finally {
      setSaving(false);
    }
  };

  const handleSaveGroup = async () => {
    if (!groupDraft) return;
    setSaving(true);
    setActionError(null);
    setGroupError(null);
    setSavedMsg(null);
    try {
      const existingKeys = (settings?.groups ?? []).map((g) => g.group_key);
      const key = groupDraft.editingKey ?? (groupDraft.group_key.trim() || slugFromName(groupDraft.name, existingKeys));
      const payload = {
        name: groupDraft.name.trim(),
        name_cn: groupDraft.name_cn.trim() || null,
        match_asset_ids: groupDraft.match_asset_ids,
        match_classes: groupDraft.match_classes,
        target_pct: typedNumber(groupDraft.target_pct),
        buy_below_pct: typedNumber(groupDraft.buy_below_pct),
        sell_above_pct: typedNumber(groupDraft.sell_above_pct),
        exception_low_pct: typedNumber(groupDraft.exception_low_pct),
        exception_high_pct: typedNumber(groupDraft.exception_high_pct),
        rounding_step: typedNumber(groupDraft.rounding_step),
        funding_source_note: groupDraft.funding_source_note.trim() || null,
        notes: groupDraft.notes.trim() || null,
      };
      if (groupDraft.editingKey) {
        await api.updateRatioGroup(groupDraft.editingKey, payload);
      } else {
        await api.createRatioGroup({ ...payload, group_key: key });
      }
      setGroupDraft(null);
      setGroupError(null);
      setSavedMsg(t('ratio.editor.groupSaved'));
      await loadSettings({ syncDenominator: false });
      onChanged?.();
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : t('ratio.errors.saveGroup'));
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteGroup = async (key: string) => {
    setSaving(true);
    setActionError(null);
    setSavedMsg(null);
    try {
      await api.deleteRatioGroup(key);
      setConfirmDeleteKey(null);
      if (groupDraft?.editingKey === key) setGroupDraft(null);
      setSavedMsg(t('ratio.editor.groupDeleted'));
      await loadSettings({ syncDenominator: false });
      onChanged?.();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : t('ratio.errors.deleteGroup'));
    } finally {
      setSaving(false);
    }
  };

  if (loading && !settings) {
    return <div style={{ fontSize: 12, color: 'var(--color-fg-3)', padding: 12 }}>{t('ratio.loading')}</div>;
  }

  if (loadError && !settings) {
    return (
      <Notice tone="danger" action={<ActionBtn onClick={() => void loadSettings({ syncDenominator: true })}>{t('ratio.retry')}</ActionBtn>}>
        <span data-testid="ratio-load-error">{loadError}</span>
      </Notice>
    );
  }

  const assets = settings?.candidate_assets ?? [];
  const classes = settings?.candidate_classes ?? [];
  const groups = settings?.groups ?? [];
  const maxGroups = settings?.max_groups ?? 20;
  const sortedAssets = [...assets].sort((a, b) => Number(b.is_cash_like) - Number(a.is_cash_like) || a.asset_id.localeCompare(b.asset_id));

  return (
    <div data-testid="ratio-editor-body" style={{ display: 'grid', gap: 16 }}>
      {loadError && (
        <Notice tone="danger" action={<ActionBtn onClick={() => void loadSettings({ syncDenominator: false })}>{t('ratio.retry')}</ActionBtn>}>
          <span data-testid="ratio-load-error">{loadError}</span>
        </Notice>
      )}
      <ActionErrorBanner message={actionError} onDismiss={() => setActionError(null)} testId="ratio-editor-error" />
      {savedMsg && <Notice tone="success">{savedMsg}</Notice>}

      <RatioDenominatorSection
        mode={mode}
        fixedAmount={fixedAmount}
        fixedCurrency={fixedCurrency}
        linkedIds={linkedIds}
        denomNotes={denomNotes}
        sortedAssets={sortedAssets}
        saving={saving}
        onModeChange={setMode}
        onFixedAmountChange={setFixedAmount}
        onFixedCurrencyChange={setFixedCurrency}
        onToggleLinkedId={(id) => setLinkedIds((prev) => toggleItem(prev, id))}
        onNotesChange={setDenomNotes}
        onSave={handleSaveDenominator}
      />

      <div style={sectionBox}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <div>
            <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>
              {t('ratio.editor.groupsTitle')} ({groups.length}/{maxGroups})
            </div>
            <div style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>{t('ratio.editor.groupsSub')}</div>
          </div>
          {!groupDraft && (
            <ActionBtn
              icon="add"
              disabled={saving || groups.length >= maxGroups}
              onClick={() => { setActionError(null); setGroupError(null); setGroupDraft(emptyDraft()); }}
            >
              {t('ratio.editor.addGroup')}
            </ActionBtn>
          )}
        </div>

        {groups.length === 0 && !groupDraft && (
          <div style={{ fontSize: 12, color: 'var(--color-fg-4)' }}>{t('ratio.editor.noGroups')}</div>
        )}

        {groups.map((g) => (
          <div
            key={g.group_key}
            data-testid={`ratio-config-group-${g.group_key}`}
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 8,
              padding: '10px 12px',
              borderRadius: 8,
              border: '1px solid var(--color-border)',
              background: 'var(--color-card)',
            }}
          >
            <div style={{ display: 'grid', gap: 2 }}>
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                  {lang === 'zh-CN' && g.name_cn ? g.name_cn : g.name}
                </span>
                <Pill>{g.group_key}</Pill>
              </div>
              <div style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
                {t('ratio.targetBandSummary', {
                  target: g.target_pct.toFixed(2),
                  buy: g.buy_below_pct.toFixed(2),
                  sell: g.sell_above_pct.toFixed(2),
                })}
              </div>
            </div>
            <div style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
              <ActionBtn disabled={saving} onClick={() => { setActionError(null); setGroupError(null); setGroupDraft(draftFromGroup(g)); }}>
                {t('ratio.editor.edit')}
              </ActionBtn>
              {confirmDeleteKey === g.group_key ? (
                <>
                  <ActionBtn danger disabled={saving} onClick={() => handleDeleteGroup(g.group_key)}>
                    {t('ratio.editor.confirmDelete')}
                  </ActionBtn>
                  <ActionBtn disabled={saving} onClick={() => setConfirmDeleteKey(null)}>
                    {t('ratio.editor.cancel')}
                  </ActionBtn>
                </>
              ) : (
                <ActionBtn disabled={saving} onClick={() => setConfirmDeleteKey(g.group_key)}>
                  {t('ratio.editor.delete')}
                </ActionBtn>
              )}
            </div>
          </div>
        ))}

        {groupDraft && (
          <RatioGroupForm
            draft={groupDraft}
            assets={assets}
            classes={classes}
            saving={saving}
            groupError={groupError}
            onDismissError={() => setGroupError(null)}
            onChange={(updater) => setGroupDraft((d) => (d ? updater(d) : d))}
            onCancel={() => { setGroupError(null); setGroupDraft(null); }}
            onSave={handleSaveGroup}
          />
        )}
      </div>
    </div>
  );
}
