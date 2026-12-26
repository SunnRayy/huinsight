/** Create/Edit modal for Planned Drift Exemptions with collapsible secondary options. */
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, FieldLabel, FormInput, FormSelect, FormTextarea, ModalShell } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { useLanguage } from '../../src/context/useLanguage';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { MORE_PANEL_STYLE, MoreOptionsToggle } from './WatchDeskParts';
import type {
  DeviationExemptionItem,
  ExemptionCandidateClass,
  ExemptionDirection,
  ExemptionReasonCode,
} from './watcherTypes';

const DIRECTIONS: ExemptionDirection[] = ['overweight', 'underweight', 'any'];
const REASON_CODES: ExemptionReasonCode[] = [
  'dry_powder_deployment', 'emergency_fund_scope', 'compliance_exit_gap',
  'earmarked_staging_pool', 'strategic_transition', 'other',
];
const GRID_2: React.CSSProperties = { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 };

export interface ExemptionFormState {
  asset_class: string;
  direction: ExemptionDirection;
  max_exempt_drift_pp: string;
  reason_code: ExemptionReasonCode;
  reason_note: string;
  expires_on: string;
  earmark_id: string;
  obligation_id: string;
  is_active: boolean;
}

export const emptyExemptionForm = (defaultClass = ''): ExemptionFormState => ({
  asset_class: defaultClass,
  direction: 'overweight',
  max_exempt_drift_pp: '15',
  reason_code: 'other',
  reason_note: '',
  expires_on: '',
  earmark_id: '',
  obligation_id: '',
  is_active: true,
});

export const exemptionToForm = (item: DeviationExemptionItem): ExemptionFormState => ({
  asset_class: item.asset_class,
  direction: item.direction,
  max_exempt_drift_pp: item.max_exempt_drift_pp != null ? String(item.max_exempt_drift_pp) : '',
  reason_code: item.reason_code,
  reason_note: item.reason_note,
  expires_on: item.expires_on ?? '',
  earmark_id: item.earmark_id != null ? String(item.earmark_id) : '',
  obligation_id: item.obligation_id != null ? String(item.obligation_id) : '',
  is_active: item.is_active,
});

function countSecondary(f: ExemptionFormState): number {
  let n = 0;
  if (f.reason_code !== 'other') n += 1;
  if (f.earmark_id.trim() !== '') n += 1;
  if (f.obligation_id.trim() !== '') n += 1;
  if (!f.is_active) n += 1;
  return n;
}

export const DeviationExemptionModal: React.FC<{
  editing: DeviationExemptionItem | null;
  form: ExemptionFormState;
  candidateClasses: ExemptionCandidateClass[];
  saving: boolean;
  error: string | null;
  onChange: (next: ExemptionFormState) => void;
  onDismissError: () => void;
  onClose: () => void;
  onSave: () => void;
}> = ({ editing, form, candidateClasses, saving, error, onChange, onDismissError, onClose, onSave }) => {
  const { t } = useTranslation('aiAdvisor');
  const { lang } = useLanguage();
  const secondaryCount = countSecondary(form);
  const [moreOpen, setMoreOpen] = useState<boolean>(() => Boolean(editing) && secondaryCount > 0);

  useEffect(() => {
    if (error && secondaryCount > 0) setMoreOpen(true);
  }, [error, secondaryCount]);

  const hasGuard = form.max_exempt_drift_pp.trim() !== '' || form.expires_on.trim() !== '';

  return (
    <ModalShell
      title={editing ? t('watchDesk.exemptions.editTitle') : t('watchDesk.exemptions.addTitle')}
      width={560}
      closeLabel={t('watchDesk.close')}
      onClose={() => !saving && onClose()}
      footer={
        <>
          <ActionBtn onClick={onClose} disabled={saving}>{t('watchDesk.cancel')}</ActionBtn>
          <ActionBtn
            variant="primary"
            onClick={onSave}
            disabled={saving || !form.asset_class || !form.reason_note.trim() || !hasGuard}
          >
            {saving ? t('watchDesk.saving') : t('watchDesk.save')}
          </ActionBtn>
        </>
      }
    >
      <ActionErrorBanner message={error} onDismiss={onDismissError} testId="exemption-form-error" />
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={GRID_2}>
          <div>
            <FieldLabel htmlFor="ex-class">{t('watchDesk.exemptions.fields.assetClass')}</FieldLabel>
            <FormSelect
              id="ex-class"
              value={form.asset_class}
              onChange={(v) => onChange({ ...form, asset_class: v })}
              options={[
                { value: '', label: t('watchDesk.exemptions.selectClass') },
                ...candidateClasses.map((c) => ({
                  value: c.name,
                  label: localizedClassName(c.name, c.name_cn, lang),
                })),
              ]}
            />
          </div>
          <div>
            <FieldLabel htmlFor="ex-dir">{t('watchDesk.exemptions.fields.direction')}</FieldLabel>
            <FormSelect
              id="ex-dir"
              value={form.direction}
              onChange={(v) => onChange({ ...form, direction: v as ExemptionDirection })}
              options={DIRECTIONS.map((d) => ({ value: d, label: t(`watchDesk.exemptions.direction.${d}`) }))}
            />
          </div>
        </div>
        <div style={GRID_2}>
          <div>
            <FieldLabel htmlFor="ex-cap">{t('watchDesk.exemptions.fields.maxDriftPp')}</FieldLabel>
            <FormInput id="ex-cap" type="number" mono value={form.max_exempt_drift_pp} onChange={(v) => onChange({ ...form, max_exempt_drift_pp: v })} placeholder={t('watchDesk.optional')} />
          </div>
          <div>
            <FieldLabel htmlFor="ex-expires">{t('watchDesk.exemptions.fields.expiresOn')}</FieldLabel>
            <FormInput id="ex-expires" type="date" mono value={form.expires_on} onChange={(v) => onChange({ ...form, expires_on: v })} />
          </div>
        </div>
        <div style={{ fontSize: 11, color: hasGuard ? 'var(--color-fg-3)' : 'var(--color-danger)' }}>
          {t('watchDesk.exemptions.guardHint')}
        </div>
        <div>
          <FieldLabel htmlFor="ex-note">{t('watchDesk.exemptions.fields.reasonNote')}</FieldLabel>
          <FormTextarea id="ex-note" maxLength={300} rows={3} value={form.reason_note} onChange={(v) => onChange({ ...form, reason_note: v })} />
        </div>

        <MoreOptionsToggle
          open={moreOpen}
          count={secondaryCount}
          testId="exemption-more-toggle"
          onToggle={() => setMoreOpen((v) => !v)}
        />

        {moreOpen && (
          <div data-testid="exemption-more-fields" style={MORE_PANEL_STYLE}>
            <div>
              <FieldLabel htmlFor="ex-reason">{t('watchDesk.exemptions.fields.reasonCode')}</FieldLabel>
              <FormSelect
                id="ex-reason"
                value={form.reason_code}
                onChange={(v) => onChange({ ...form, reason_code: v as ExemptionReasonCode })}
                options={REASON_CODES.map((r) => ({ value: r, label: t(`watchDesk.exemptions.reason.${r}`) }))}
              />
            </div>
            <div style={GRID_2}>
              <div>
                <FieldLabel htmlFor="ex-earmark">{t('watchDesk.exemptions.fields.earmarkId')}</FieldLabel>
                <FormInput id="ex-earmark" type="number" mono value={form.earmark_id} onChange={(v) => onChange({ ...form, earmark_id: v })} placeholder={t('watchDesk.optional')} />
              </div>
              <div>
                <FieldLabel htmlFor="ex-obligation">{t('watchDesk.exemptions.fields.obligationId')}</FieldLabel>
                <FormInput id="ex-obligation" type="number" mono value={form.obligation_id} onChange={(v) => onChange({ ...form, obligation_id: v })} placeholder={t('watchDesk.optional')} />
              </div>
            </div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--color-fg-1)', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={form.is_active}
                onChange={(e) => onChange({ ...form, is_active: e.target.checked })}
              />
              <span>{t('watchDesk.exemptions.fields.isActive')}</span>
            </label>
          </div>
        )}
      </div>
    </ModalShell>
  );
};
