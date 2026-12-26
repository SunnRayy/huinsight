/** Per-source freshness threshold & exempt editor modal (A4). */
import React, { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import type { SourceConfig } from '../../src/services/api';
import { ActionBtn, ChipBtn, FieldLabel, FormInput, ModalShell, Notice } from '../operations';
import { typedNumber } from '../valuation/typedNumber';
import type { SourceFreshnessResult } from './intakeTypes';

interface Props {
  source: SourceConfig;
  onClose: () => void;
  onSaved: (updated: SourceFreshnessResult) => void;
}

export function SourceFreshnessEditor({ source, onClose, onSaved }: Props) {
  const { t } = useTranslation('system');
  const daysInputId = useId();
  const exemptCheckboxId = useId();

  const defaultDays = source.default_threshold_days ?? 46;
  const [daysText, setDaysText] = useState<string>(
    source.custom_threshold_days != null ? String(source.custom_threshold_days) : '',
  );
  const [exempt, setExempt] = useState<boolean>(Boolean(source.freshness_exempt));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSave = async () => {
    setError(null);
    const parsed = typedNumber(daysText);
    if (typeof parsed === 'string') {
      setError(t('freshness.invalidDays', { value: parsed }));
      return;
    }
    if (parsed !== null && (!Number.isInteger(parsed) || parsed < 1 || parsed > 3650)) {
      setError(t('freshness.daysRangeError'));
      return;
    }
    setSaving(true);
    try {
      const updated = await api.updateSourceFreshness(source.key, {
        threshold_days: parsed,
        exempt,
      });
      onSaved(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : t('freshness.saveFailed'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <ModalShell
      title={t('freshness.editorTitle', { source: source.label || source.key })}
      subtitle={t('freshness.editorSubtitle', { defaultDays })}
      closeLabel={t('freshness.cancel')}
      onClose={() => { if (!saving) onClose(); }}
      footer={
        <>
          <ChipBtn disabled={saving} onClick={onClose}>{t('freshness.cancel')}</ChipBtn>
          <ActionBtn
            variant="primary"
            icon={saving ? 'progress_activity' : 'save'}
            disabled={saving}
            onClick={() => void handleSave()}
          >
            {saving ? t('freshness.saving') : t('freshness.save')}
          </ActionBtn>
        </>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div>
          <FieldLabel htmlFor={daysInputId}>{t('freshness.thresholdLabel')}</FieldLabel>
          <FormInput
            id={daysInputId}
            mono
            value={daysText}
            onChange={v => { setDaysText(v); setError(null); }}
            placeholder={t('freshness.thresholdPlaceholder', { defaultDays })}
          />
          <p className="uis-body" style={{ margin: '6px 0 0', fontSize: 11, color: 'var(--color-fg-3)' }}>
            {t('freshness.thresholdHint', { defaultDays })}
          </p>
        </div>

        <label
          htmlFor={exemptCheckboxId}
          style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--color-fg-1)', cursor: 'pointer' }}
        >
          <input
            id={exemptCheckboxId}
            type="checkbox"
            checked={exempt}
            onChange={e => { setExempt(e.target.checked); setError(null); }}
            data-testid="freshness-exempt-checkbox"
          />
          <span>{t('freshness.exemptLabel')}</span>
        </label>

        {error && (
          <div data-testid="freshness-inline-error">
            <Notice tone="danger">{error}</Notice>
          </div>
        )}
      </div>
    </ModalShell>
  );
}
