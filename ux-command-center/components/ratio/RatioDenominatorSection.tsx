/** Emergency fund denominator section inside RatioEditorBody. */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, FieldLabel, FormInput, FormSelect } from '../operations';
import type { CandidateAsset, DenominatorMode } from './ratioTypes';

interface Props {
  mode: DenominatorMode;
  fixedAmount: string;
  fixedCurrency: 'CNY' | 'USD';
  linkedIds: string[];
  denomNotes: string;
  sortedAssets: CandidateAsset[];
  saving: boolean;
  onModeChange: (mode: DenominatorMode) => void;
  onFixedAmountChange: (v: string) => void;
  onFixedCurrencyChange: (v: 'CNY' | 'USD') => void;
  onToggleLinkedId: (assetId: string) => void;
  onNotesChange: (v: string) => void;
  onSave: () => void;
}

const sectionBox: React.CSSProperties = {
  display: 'grid',
  gap: 12,
  padding: 14,
  borderRadius: 10,
  border: '1px solid var(--color-border)',
  background: 'var(--color-bg)',
};

const chipList: React.CSSProperties = {
  display: 'flex',
  flexWrap: 'wrap',
  gap: 6,
  maxHeight: 132,
  overflowY: 'auto',
  padding: 8,
  borderRadius: 8,
  border: '1px solid var(--color-border)',
  background: 'var(--color-card)',
};

function chipStyle(selected: boolean, missing = false): React.CSSProperties {
  if (missing) {
    return {
      fontSize: 11,
      padding: '4px 8px',
      borderRadius: 6,
      cursor: 'pointer',
      border: '1px solid var(--color-warning)',
      background: 'color-mix(in srgb, var(--color-warning) 14%, transparent)',
      color: 'var(--color-warning)',
      fontFamily: 'var(--font-mono)',
    };
  }
  return {
    fontSize: 11,
    padding: '4px 8px',
    borderRadius: 6,
    cursor: 'pointer',
    border: `1px solid ${selected ? 'var(--color-primary)' : 'var(--color-border)'}`,
    background: selected ? 'color-mix(in srgb, var(--color-primary) 12%, transparent)' : 'transparent',
    color: selected ? 'var(--color-primary)' : 'var(--color-fg-2)',
    fontFamily: 'var(--font-mono)',
  };
}

function formatAssetChipLabel(asset: CandidateAsset, showCashStar: boolean): string {
  const base = asset.asset_name && asset.asset_name !== asset.asset_id
    ? `${asset.asset_name} (${asset.asset_id})`
    : asset.asset_id;
  return showCashStar && asset.is_cash_like ? `${base} · ★` : base;
}

export function RatioDenominatorSection({
  mode,
  fixedAmount,
  fixedCurrency,
  linkedIds,
  denomNotes,
  sortedAssets,
  saving,
  onModeChange,
  onFixedAmountChange,
  onFixedCurrencyChange,
  onToggleLinkedId,
  onNotesChange,
  onSave,
}: Props) {
  const { t } = useTranslation('reports');
  const candidateIds = new Set(sortedAssets.map((a) => a.asset_id));
  const missingLinkedIds = linkedIds.filter((id) => !candidateIds.has(id));
  const notHeldLabel = t('ratio.editor.notHeld');

  return (
    <div style={sectionBox}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
        <div>
          <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>{t('ratio.editor.denominatorTitle')}</div>
          <div style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>{t('ratio.editor.denominatorSub')}</div>
        </div>
        <ActionBtn variant="primary" disabled={saving} onClick={onSave}>
          {saving ? t('ratio.editor.saving') : t('ratio.editor.saveDenominator')}
        </ActionBtn>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 10 }}>
        <div>
          <FieldLabel htmlFor="ratio-ef-mode">{t('ratio.editor.mode')}</FieldLabel>
          <FormSelect
            id="ratio-ef-mode"
            value={mode}
            onChange={(v) => onModeChange(v as DenominatorMode)}
            options={[
              { value: 'unset', label: t('ratio.editor.modeUnset') },
              { value: 'fixed_amount', label: t('ratio.editor.modeFixed') },
              { value: 'linked_assets', label: t('ratio.editor.modeLinked') },
            ]}
          />
        </div>
        {mode === 'fixed_amount' && (
          <>
            <div>
              <FieldLabel htmlFor="ratio-ef-amount">{t('ratio.editor.fixedAmount')}</FieldLabel>
              <FormInput
                id="ratio-ef-amount"
                className="money-value"
                mono
                value={fixedAmount}
                onChange={onFixedAmountChange}
                placeholder="100000"
              />
            </div>
            <div>
              <FieldLabel htmlFor="ratio-ef-currency">{t('ratio.editor.fixedCurrency')}</FieldLabel>
              <FormSelect
                id="ratio-ef-currency"
                value={fixedCurrency}
                onChange={(v) => onFixedCurrencyChange(v as 'CNY' | 'USD')}
                options={[
                  { value: 'CNY', label: 'CNY' },
                  { value: 'USD', label: 'USD' },
                ]}
              />
            </div>
          </>
        )}
      </div>

      {mode === 'linked_assets' && (
        <div>
          <FieldLabel>{t('ratio.editor.linkedAssets')}</FieldLabel>
          <div style={chipList} data-testid="ratio-ef-linked-picker">
            {missingLinkedIds.map((id) => (
              <button
                key={id}
                type="button"
                aria-pressed={true}
                data-testid={`ratio-ef-missing-${id}`}
                onClick={() => onToggleLinkedId(id)}
                style={chipStyle(true, true)}
              >
                {id} · {notHeldLabel} ×
              </button>
            ))}
            {sortedAssets.map((a) => {
              const selected = linkedIds.includes(a.asset_id);
              return (
                <button
                  key={a.asset_id}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => onToggleLinkedId(a.asset_id)}
                  style={chipStyle(selected)}
                >
                  {formatAssetChipLabel(a, true)}
                </button>
              );
            })}
          </div>
        </div>
      )}

      <div>
        <FieldLabel htmlFor="ratio-ef-notes">{t('ratio.editor.notes')}</FieldLabel>
        <FormInput id="ratio-ef-notes" value={denomNotes} onChange={onNotesChange} placeholder={t('ratio.editor.notesPlaceholder')} />
      </div>
    </div>
  );
}
