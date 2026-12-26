/** Phase 3B (P17): Diff review card, inline quick-edit form, and single-item discard for a proposal item. */
import React, { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ProposalCandidateAsset, ProposalItemDetail } from '../../src/services/api/memoImport';
import { ActionBtn, ChipBtn, FieldLabel, FormInput, FormSelect, FormTextarea, Pill } from '../operations';
import {
  ENTITY_EDIT_FIELDS,
  buildAssetSelectOptions,
  buildEditedPayload,
  buildInitialEditValues,
  collectItemWarnings,
  computeFieldDiffs,
  formatDiffValue,
  formatImportWarning,
  localizeValidationError,
  summarizeProposalPayload,
} from './memoImportTypes';

export interface ProposalItemCardProps {
  item: ProposalItemDetail;
  candidateAssets?: readonly ProposalCandidateAsset[];
  isBatchPending: boolean;
  busy: boolean;
  onToggleSelect: (item: ProposalItemDetail, selected: boolean) => Promise<void>;
  onSavePayload: (item: ProposalItemDetail, payload: Record<string, unknown>) => Promise<void>;
  onDiscardItem: (item: ProposalItemDetail) => Promise<void>;
}

const CARD_BASE: React.CSSProperties = {
  borderRadius: 8,
  padding: '10px 12px',
  display: 'flex',
  flexDirection: 'column',
  gap: 8,
};

const DIFF_BOX_STYLE: React.CSSProperties = {
  padding: '8px 10px',
  borderRadius: 6,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
  display: 'flex',
  flexDirection: 'column',
  gap: 4,
};

const EDIT_GRID_STYLE: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))',
  gap: 10,
  padding: 10,
  borderRadius: 8,
  border: '1px solid var(--color-border)',
  background: 'var(--color-bg)',
};

export const ProposalItemCard: React.FC<ProposalItemCardProps> = ({
  item,
  candidateAssets = [],
  isBatchPending,
  busy,
  onToggleSelect,
  onSavePayload,
  onDiscardItem,
}) => {
  const { t } = useTranslation('aiAdvisor');
  const formPrefix = useId();
  const [editing, setEditing] = useState(false);
  const [savingEdit, setSavingEdit] = useState(false);
  const [editValues, setEditValues] = useState<Record<string, string | boolean>>({});

  const hasErrors = item.validation_errors.length > 0 || item.diff_action === 'conflict';
  const checkboxDisabled = !isBatchPending || busy || hasErrors;
  const fieldDiffs = computeFieldDiffs(item);
  const itemWarnings = collectItemWarnings(item);

  const badgeInfo = (() => {
    if (item.validation_errors.length > 0) {
      return { tone: 'danger' as const, label: t('memoImport.diffBadge.invalid') };
    }
    if (item.diff_action === 'conflict') {
      return { tone: 'danger' as const, label: t('memoImport.diffBadge.conflict') };
    }
    if (item.diff_action === 'create') {
      return { tone: 'success' as const, label: t('memoImport.diffBadge.create') };
    }
    if (item.diff_action === 'update') {
      return { tone: 'warning' as const, label: t('memoImport.diffBadge.update') };
    }
    return { tone: 'neutral' as const, label: t('memoImport.diffBadge.duplicate_skip') };
  })();

  const startEditing = () => {
    setEditValues(buildInitialEditValues(item.entity_type, item.payload));
    setEditing(true);
  };

  const handleSaveEdit = async () => {
    setSavingEdit(true);
    try {
      const nextPayload = buildEditedPayload(item.entity_type, item.payload, editValues);
      await onSavePayload(item, nextPayload);
      setEditing(false);
    } catch {
      // Error banner is surfaced by StrategyImportDeskModal; keep inline form open cleanly.
    } finally {
      setSavingEdit(false);
    }
  };

  return (
    <div
      data-testid={`proposal-item-card-${item.id}`}
      style={{
        ...CARD_BASE,
        border: hasErrors
          ? '1px solid var(--zone-red-fg)'
          : item.selected && isBatchPending
            ? '1px solid var(--color-primary)'
            : '1px solid var(--color-border)',
        background: 'var(--color-card)',
      }}
    >
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'flex-start', justifyContent: 'space-between', gap: 8 }}>
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, flex: '1 1 280px' }}>
          <input
            type="checkbox"
            data-testid={`proposal-item-checkbox-${item.id}`}
            aria-label={t('memoImport.item.selectAria', { index: item.item_index + 1 })}
            checked={Boolean(item.selected)}
            disabled={checkboxDisabled}
            onChange={(e) => void onToggleSelect(item, e.target.checked)}
            style={{ marginTop: 3 }}
          />
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6 }}>
              <Pill tone={badgeInfo.tone}>{badgeInfo.label}</Pill>
              <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                {summarizeProposalPayload(item.entity_type, item.payload)}
              </span>
              {item.target_key && (
                <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
                  {t('memoImport.item.targetKeyLabel', { key: item.target_key })}
                </span>
              )}
            </div>

            {itemWarnings.length > 0 && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                {itemWarnings.map((warnCode) => (
                  <span
                    key={warnCode}
                    data-testid={warnCode.startsWith('clears_live_value:') ? 'clears-live-value-pill' : 'proposal-item-warning-pill'}
                  >
                    <Pill tone="warning">{formatImportWarning(warnCode, t)}</Pill>
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>

        {isBatchPending && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <ChipBtn
              data-testid={`proposal-item-edit-${item.id}`}
              onClick={() => (editing ? setEditing(false) : startEditing())}
              disabled={busy || savingEdit}
            >
              {editing ? t('memoImport.item.cancelEditCta') : t('memoImport.item.editCta')}
            </ChipBtn>
            <ChipBtn
              data-testid={`proposal-item-discard-${item.id}`}
              aria-label={t('memoImport.item.discardItemAria', { index: item.item_index + 1 })}
              onClick={() => void onDiscardItem(item)}
              disabled={busy || savingEdit}
            >
              {t('memoImport.item.discardItemCta')}
            </ChipBtn>
          </div>
        )}
      </div>

      {item.validation_errors.length > 0 && (
        <div
          data-testid={`proposal-item-errors-${item.id}`}
          style={{
            padding: '6px 10px',
            borderRadius: 6,
            background: 'var(--fill-danger-soft)',
            color: 'var(--zone-red-fg)',
            fontSize: 11,
            display: 'flex',
            flexDirection: 'column',
            gap: 2,
          }}
        >
          {item.validation_errors.map((errCode) => (
            <span key={errCode}>{localizeValidationError(errCode)}</span>
          ))}
        </div>
      )}

      {fieldDiffs.length > 0 && (
        <div data-testid={`proposal-item-diffs-${item.id}`} style={DIFF_BOX_STYLE}>
          <span style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', color: 'var(--color-fg-3)' }}>
            {t('memoImport.item.fieldDiffHeader')}
          </span>
          {fieldDiffs.map((d) => (
            <div
              key={d.field}
              style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6, fontSize: 12 }}
            >
              <span style={{ fontWeight: 600, color: 'var(--color-fg-2)' }}>
                {t(`memoImport.fields.${d.field}`, { defaultValue: d.field })}
              </span>
              <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)', textDecoration: 'line-through' }}>
                {formatDiffValue(d.before)}
              </span>
              <span style={{ color: 'var(--color-fg-3)' }}>→</span>
              <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, color: 'var(--color-fg-1)' }}>
                {formatDiffValue(d.after)}
              </span>
            </div>
          ))}
        </div>
      )}

      {(item.source_excerpt || item.source_file) && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2, fontSize: 11, color: 'var(--color-fg-3)' }}>
          {item.source_excerpt && (
            <span style={{ fontStyle: 'italic' }}>{`“${item.source_excerpt}”`}</span>
          )}
          {item.source_file && (
            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10 }}>
              {t('memoImport.item.sourceFile', { file: item.source_file })}
            </span>
          )}
        </div>
      )}

      {editing && isBatchPending && (
        <div data-testid={`proposal-item-editor-${item.id}`} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div style={EDIT_GRID_STYLE}>
            {ENTITY_EDIT_FIELDS[item.entity_type].map((spec) => {
              const fieldId = `${formPrefix}-${spec.key}`;
              const label = t(`memoImport.fields.${spec.key}`, { defaultValue: spec.key });
              const rawVal = editValues[spec.key];

              if (spec.kind === 'boolean') {
                return (
                  <label
                    key={spec.key}
                    htmlFor={fieldId}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--color-fg-1)', marginTop: 18 }}
                  >
                    <input
                      id={fieldId}
                      type="checkbox"
                      checked={Boolean(rawVal)}
                      onChange={(e) => setEditValues((prev) => ({ ...prev, [spec.key]: e.target.checked }))}
                    />
                    <span>{label}</span>
                  </label>
                );
              }

              if (spec.kind === 'asset_select') {
                const current = typeof rawVal === 'string' ? rawVal : '';
                return (
                  <div key={spec.key}>
                    <FieldLabel htmlFor={fieldId}>{label}</FieldLabel>
                    <FormSelect
                      id={fieldId}
                      value={current}
                      onChange={(v) => setEditValues((prev) => ({ ...prev, [spec.key]: v }))}
                      options={buildAssetSelectOptions(candidateAssets, current, t)}
                    />
                  </div>
                );
              }

              if (spec.kind === 'select' && spec.options) {
                return (
                  <div key={spec.key}>
                    <FieldLabel htmlFor={fieldId}>{label}</FieldLabel>
                    <FormSelect
                      id={fieldId}
                      value={typeof rawVal === 'string' ? rawVal : ''}
                      onChange={(v) => setEditValues((prev) => ({ ...prev, [spec.key]: v }))}
                      options={spec.options.map((opt) => ({ value: opt, label: opt || '—' }))}
                    />
                  </div>
                );
              }

              if (spec.kind === 'textarea') {
                return (
                  <div key={spec.key} style={{ gridColumn: '1 / -1' }}>
                    <FieldLabel htmlFor={fieldId}>{label}</FieldLabel>
                    <FormTextarea
                      id={fieldId}
                      rows={2}
                      value={typeof rawVal === 'string' ? rawVal : ''}
                      onChange={(v) => setEditValues((prev) => ({ ...prev, [spec.key]: v }))}
                    />
                  </div>
                );
              }

              return (
                <div key={spec.key}>
                  <FieldLabel htmlFor={fieldId}>{label}</FieldLabel>
                  <FormInput
                    id={fieldId}
                    type={spec.kind === 'date' ? 'date' : spec.kind === 'number' || spec.kind === 'int' ? 'number' : 'text'}
                    value={typeof rawVal === 'string' ? rawVal : ''}
                    onChange={(v) => setEditValues((prev) => ({ ...prev, [spec.key]: v }))}
                  />
                </div>
              );
            })}
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <ChipBtn type="button" onClick={() => setEditing(false)} disabled={savingEdit}>
              {t('memoImport.item.cancelEditCta')}
            </ChipBtn>
            <ChipBtn
              type="button"
              primary
              data-testid={`proposal-item-save-${item.id}`}
              onClick={() => void handleSaveEdit()}
              disabled={savingEdit}
            >
              {savingEdit ? t('memoImport.item.savingEdit') : t('memoImport.item.saveEditCta')}
            </ChipBtn>
          </div>
        </div>
      )}
    </div>
  );
};
