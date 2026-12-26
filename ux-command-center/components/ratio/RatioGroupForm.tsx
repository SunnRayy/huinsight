/** Create/Edit form for a single ratio-managed asset group inside RatioEditorBody. */
import React, { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { ActionBtn, FieldLabel, FormInput, FormTextarea, Icon, Pill } from '../operations';
import type { CandidateAsset, CandidateClass, RatioGroupConfig } from './ratioTypes';

export interface GroupDraft {
  editingKey: string | null;
  group_key: string;
  name: string;
  name_cn: string;
  match_asset_ids: string[];
  match_classes: string[];
  target_pct: string;
  buy_below_pct: string;
  sell_above_pct: string;
  exception_low_pct: string;
  exception_high_pct: string;
  rounding_step: string;
  funding_source_note: string;
  notes: string;
}

export function slugFromName(name: string, existingKeys?: Iterable<string>): string {
  const ascii = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 32);
  const base = ascii && /^[a-z0-9]/.test(ascii) ? ascii : `group_${Math.random().toString(16).slice(2, 10)}`;
  if (!existingKeys) return base;
  const taken = new Set(existingKeys);
  if (!taken.has(base)) return base;
  for (let i = 2; i < 1000; i += 1) {
    const suffix = `_${i}`;
    const stem = base.slice(0, 40 - suffix.length).replace(/_+$/, '') || 'group';
    const candidate = `${stem}${suffix}`;
    if (!taken.has(candidate)) return candidate;
  }
  return `group_${Math.random().toString(16).slice(2, 10)}`;
}

export function emptyDraft(): GroupDraft {
  return {
    editingKey: null,
    group_key: '',
    name: '',
    name_cn: '',
    match_asset_ids: [],
    match_classes: [],
    target_pct: '',
    buy_below_pct: '',
    sell_above_pct: '',
    exception_low_pct: '',
    exception_high_pct: '',
    rounding_step: '100',
    funding_source_note: '',
    notes: '',
  };
}

export function draftFromGroup(g: RatioGroupConfig): GroupDraft {
  return {
    editingKey: g.group_key,
    group_key: g.group_key,
    name: g.name,
    name_cn: g.name_cn ?? '',
    match_asset_ids: [...g.match_asset_ids],
    match_classes: [...g.match_classes],
    target_pct: String(g.target_pct),
    buy_below_pct: String(g.buy_below_pct),
    sell_above_pct: String(g.sell_above_pct),
    exception_low_pct: g.exception_low_pct != null ? String(g.exception_low_pct) : '',
    exception_high_pct: g.exception_high_pct != null ? String(g.exception_high_pct) : '',
    rounding_step: String(g.rounding_step),
    funding_source_note: g.funding_source_note ?? '',
    notes: g.notes ?? '',
  };
}

function countAdvancedValues(d: GroupDraft): number {
  let count = 0;
  if (!d.editingKey && d.group_key.trim() !== '') count += 1;
  if (d.name_cn.trim() !== '') count += 1;
  if (d.exception_low_pct.trim() !== '') count += 1;
  if (d.exception_high_pct.trim() !== '') count += 1;
  if (d.rounding_step.trim() !== '' && d.rounding_step.trim() !== '100') count += 1;
  if (d.funding_source_note.trim() !== '') count += 1;
  if (d.notes.trim() !== '') count += 1;
  return count;
}

const chipList: React.CSSProperties = {
  display: 'flex', flexWrap: 'wrap', gap: 6, maxHeight: 132, overflowY: 'auto',
  padding: 8, borderRadius: 8, border: '1px solid var(--color-border)', background: 'var(--color-card)',
};
const advancedToggleStyle: React.CSSProperties = {
  display: 'inline-flex', alignItems: 'center', gap: 6, background: 'none', border: 'none',
  padding: '4px 0', cursor: 'pointer', fontSize: 12, fontWeight: 600,
  color: 'var(--color-fg-2)', justifySelf: 'start',
};
const advancedPanelStyle: React.CSSProperties = {
  display: 'grid', gap: 10, padding: 10, borderRadius: 8,
  border: '1px solid var(--color-border-soft)', background: 'var(--color-bg)',
};

function chipStyle(selected: boolean, mono: boolean, missing = false): React.CSSProperties {
  const border = missing ? 'var(--color-warning)' : selected ? 'var(--color-primary)' : 'var(--color-border)';
  const bg = missing
    ? 'color-mix(in srgb, var(--color-warning) 14%, transparent)'
    : selected ? 'color-mix(in srgb, var(--color-primary) 12%, transparent)' : 'transparent';
  const color = missing ? 'var(--color-warning)' : selected ? 'var(--color-primary)' : 'var(--color-fg-2)';
  return {
    fontSize: 11, padding: '3px 8px', borderRadius: 6, cursor: 'pointer',
    border: `1px solid ${border}`, background: bg, color,
    fontFamily: mono ? 'var(--font-mono)' : 'var(--font-sans)',
  };
}

function assetLabel(a: CandidateAsset): string {
  return a.asset_name && a.asset_name !== a.asset_id ? `${a.asset_name} (${a.asset_id})` : a.asset_id;
}

function toggleItem(list: string[], item: string): string[] {
  return list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
}

interface Props {
  draft: GroupDraft;
  assets: CandidateAsset[];
  classes: CandidateClass[];
  saving: boolean;
  groupError?: string | null;
  onDismissError?: () => void;
  onChange: (updater: (d: GroupDraft) => GroupDraft) => void;
  onCancel: () => void;
  onSave: () => void;
}

export function RatioGroupForm({ draft, assets, classes, saving, groupError = null, onDismissError, onChange, onCancel, onSave }: Props) {
  const { t } = useTranslation('reports');
  const { lang } = useLanguage();

  const dedupedClasses = useMemo(() => {
    const byName = new Map<string, { exact: boolean; item: CandidateClass }>();
    for (const raw of classes) {
      const name = raw.name.trim();
      if (!name) continue;
      const exact = raw.name === name;
      const normalized: CandidateClass = {
        name,
        name_cn: raw.name_cn?.trim() || null,
        parent_name: raw.parent_name?.trim() || null,
      };
      const prev = byName.get(name);
      if (!prev) {
        byName.set(name, { exact, item: normalized });
      } else if (exact && !prev.exact) {
        byName.set(name, {
          exact: true,
          item: {
            name,
            name_cn: normalized.name_cn ?? prev.item.name_cn,
            parent_name: normalized.parent_name ?? prev.item.parent_name,
          },
        });
      }
    }
    return Array.from(byName.values(), (entry) => entry.item);
  }, [classes]);

  const advancedCount = countAdvancedValues(draft);
  const [advancedOpen, setAdvancedOpen] = useState<boolean>(
    () => Boolean(draft.editingKey) && advancedCount > 0,
  );

  useEffect(() => {
    setAdvancedOpen(Boolean(draft.editingKey) && countAdvancedValues(draft) > 0);
    // Reset disclosure only when switching between create and edit targets.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft.editingKey]);

  useEffect(() => {
    if (groupError && (!draft.editingKey || advancedCount > 0)) setAdvancedOpen(true);
  }, [groupError, draft.editingKey, advancedCount]);

  const candidateAssetIds = new Set(assets.map((a) => a.asset_id));
  const candidateClassNames = new Set(dedupedClasses.map((c) => c.name));
  const missingAssets = draft.match_asset_ids.filter((id) => !candidateAssetIds.has(id));
  const missingClasses = draft.match_classes.filter((name) => !candidateClassNames.has(name));
  const notHeldLabel = t('ratio.editor.notHeld');
  const notFoundLabel = t('ratio.editor.notFound');

  return (
    <div
      data-testid="ratio-group-form"
      style={{
        display: 'grid',
        gap: 10,
        padding: 12,
        borderRadius: 8,
        border: '1px solid var(--color-primary)',
        background: 'var(--color-card)',
      }}
    >
      <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>
        {draft.editingKey
          ? t('ratio.editor.editGroupTitle', { key: draft.editingKey })
          : t('ratio.editor.newGroupTitle')}
      </div>

      {/* Core fields: Name + Target / Buy below / Reduce above */}
      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(180px, 2fr) repeat(3, minmax(95px, 1fr))', gap: 8 }}>
        <div>
          <FieldLabel htmlFor="rg-name">{t('ratio.editor.groupName')}</FieldLabel>
          <FormInput id="rg-name" value={draft.name} onChange={(v) => onChange((d) => ({ ...d, name: v }))} />
        </div>
        <div>
          <FieldLabel htmlFor="rg-target">{t('ratio.editor.targetPct')}</FieldLabel>
          <FormInput id="rg-target" mono value={draft.target_pct} onChange={(v) => onChange((d) => ({ ...d, target_pct: v }))} />
        </div>
        <div>
          <FieldLabel htmlFor="rg-buy">{t('ratio.editor.buyBelowPct')}</FieldLabel>
          <FormInput id="rg-buy" mono value={draft.buy_below_pct} onChange={(v) => onChange((d) => ({ ...d, buy_below_pct: v }))} />
        </div>
        <div>
          <FieldLabel htmlFor="rg-sell">{t('ratio.editor.sellAbovePct')}</FieldLabel>
          <FormInput id="rg-sell" mono value={draft.sell_above_pct} onChange={(v) => onChange((d) => ({ ...d, sell_above_pct: v }))} />
        </div>
      </div>

      <div>
        <FieldLabel>{t('ratio.editor.matchClasses')}</FieldLabel>
        <div style={chipList} data-testid="ratio-group-classes-picker">
          {missingClasses.map((cls) => (
            <button
              key={cls}
              type="button"
              aria-pressed={true}
              data-testid={`ratio-group-missing-class-${cls}`}
              onClick={() => onChange((d) => ({ ...d, match_classes: toggleItem(d.match_classes, cls) }))}
              style={chipStyle(true, false, true)}
            >
              {cls} · {notFoundLabel} ×
            </button>
          ))}
          {dedupedClasses.map((c) => {
            const selected = draft.match_classes.includes(c.name);
            const label = lang === 'zh-CN' && c.name_cn ? `${c.name_cn} (${c.name})` : c.name;
            return (
              <button
                key={c.name}
                type="button"
                aria-pressed={selected}
                onClick={() => onChange((d) => ({ ...d, match_classes: toggleItem(d.match_classes, c.name) }))}
                style={chipStyle(selected, false)}
              >
                {label}
              </button>
            );
          })}
        </div>
      </div>

      <div>
        <FieldLabel>{t('ratio.editor.matchAssets')}</FieldLabel>
        <div style={chipList} data-testid="ratio-group-assets-picker">
          {missingAssets.map((id) => (
            <button
              key={id}
              type="button"
              aria-pressed={true}
              data-testid={`ratio-group-missing-asset-${id}`}
              onClick={() => onChange((d) => ({ ...d, match_asset_ids: toggleItem(d.match_asset_ids, id) }))}
              style={chipStyle(true, true, true)}
            >
              {id} · {notHeldLabel} ×
            </button>
          ))}
          {assets.map((a) => {
            const selected = draft.match_asset_ids.includes(a.asset_id);
            return (
              <button
                key={a.asset_id}
                type="button"
                aria-pressed={selected}
                onClick={() => onChange((d) => ({ ...d, match_asset_ids: toggleItem(d.match_asset_ids, a.asset_id) }))}
                style={chipStyle(selected, true)}
              >
                {assetLabel(a)}
              </button>
            );
          })}
        </div>
      </div>

      {/* Collapsible Advanced settings */}
      <button
        type="button"
        data-testid="ratio-advanced-toggle"
        aria-expanded={advancedOpen}
        onClick={() => setAdvancedOpen((v) => !v)}
        style={advancedToggleStyle}
      >
        <Icon name={advancedOpen ? 'expand_more' : 'chevron_right'} size={16} color="var(--color-fg-3)" />
        <span>{t('ratio.editor.advancedToggle')}</span>
        {!advancedOpen && advancedCount > 0 && (
          <Pill tone="primary">{t('ratio.editor.advancedSetCount', { count: advancedCount })}</Pill>
        )}
      </button>

      {advancedOpen && (
        <div data-testid="ratio-advanced-fields" style={advancedPanelStyle}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 8 }}>
            {!draft.editingKey && (
              <div>
                <FieldLabel htmlFor="rg-key">{t('ratio.editor.groupKey')}</FieldLabel>
                <FormInput
                  id="rg-key"
                  value={draft.group_key}
                  onChange={(v) => onChange((d) => ({ ...d, group_key: v }))}
                  placeholder={t('ratio.editor.groupKeyPlaceholder')}
                />
              </div>
            )}
            <div>
              <FieldLabel htmlFor="rg-name-cn">{t('ratio.editor.groupNameCn')}</FieldLabel>
              <FormInput id="rg-name-cn" value={draft.name_cn} onChange={(v) => onChange((d) => ({ ...d, name_cn: v }))} />
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 8 }}>
            <div>
              <FieldLabel htmlFor="rg-exc-low">{t('ratio.editor.exceptionLowPct')}</FieldLabel>
              <FormInput id="rg-exc-low" mono value={draft.exception_low_pct} onChange={(v) => onChange((d) => ({ ...d, exception_low_pct: v }))} />
            </div>
            <div>
              <FieldLabel htmlFor="rg-exc-high">{t('ratio.editor.exceptionHighPct')}</FieldLabel>
              <FormInput id="rg-exc-high" mono value={draft.exception_high_pct} onChange={(v) => onChange((d) => ({ ...d, exception_high_pct: v }))} />
            </div>
            <div>
              <FieldLabel htmlFor="rg-step">{t('ratio.editor.roundingStep')}</FieldLabel>
              <FormInput id="rg-step" mono value={draft.rounding_step} onChange={(v) => onChange((d) => ({ ...d, rounding_step: v }))} />
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 8 }}>
            <div>
              <FieldLabel htmlFor="rg-funding">{t('ratio.editor.fundingSource')}</FieldLabel>
              <FormInput
                id="rg-funding"
                value={draft.funding_source_note}
                onChange={(v) => onChange((d) => ({ ...d, funding_source_note: v }))}
              />
            </div>
            <div>
              <FieldLabel htmlFor="rg-notes">{t('ratio.editor.notes')}</FieldLabel>
              <FormTextarea
                id="rg-notes"
                rows={1}
                value={draft.notes}
                onChange={(v) => onChange((d) => ({ ...d, notes: v }))}
              />
            </div>
          </div>
        </div>
      )}

      <ActionErrorBanner
        message={groupError}
        onDismiss={() => onDismissError?.()}
        testId="ratio-group-save-error"
      />

      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
        <ActionBtn disabled={saving} onClick={onCancel}>{t('ratio.editor.cancel')}</ActionBtn>
        <ActionBtn variant="primary" disabled={saving} onClick={onSave}>
          {saving ? t('ratio.editor.saving') : t('ratio.editor.saveGroup')}
        </ActionBtn>
      </div>
    </div>
  );
}
