import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, FieldLabel, FormInput, FormSelect, FormTextarea, ModalShell } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { useLanguage } from '../../src/context/useLanguage';
import { formatDate } from '../../src/utils/formatMoney';
import { MORE_PANEL_STYLE, MoreOptionsToggle } from './WatchDeskParts';
import type { ObligationCategory, ObligationItem, RuleBucket } from './watcherTypes';

const CATEGORIES: ObligationCategory[] = [
  'hard_deadline', 'review_calendar', 'standing_order', 'compliance_window', 'system_task',
];
const BUCKETS: RuleBucket[] = ['compliance', 'value', 'ratio', 'liquidity'];
const GRID_2: React.CSSProperties = { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 };

export interface ObligationFormState {
  title: string;
  category: ObligationCategory;
  due_date: string;
  remind_days_before: string;
  recurrence_months: string;
  asset_id: string;
  group_key: string;
  rule_bucket: string;
  target_quantity: string;
  notes: string;
}

export const emptyObligationForm = (today: string): ObligationFormState => ({
  title: '',
  category: 'hard_deadline',
  due_date: today,
  remind_days_before: '14',
  recurrence_months: '',
  asset_id: '',
  group_key: '',
  rule_bucket: '',
  target_quantity: '',
  notes: '',
});

export const obligationToForm = (item: ObligationItem): ObligationFormState => ({
  title: item.title,
  category: item.category,
  due_date: item.due_date,
  remind_days_before: String(item.remind_days_before),
  recurrence_months: item.recurrence_months != null ? String(item.recurrence_months) : '',
  asset_id: item.asset_id ?? '',
  group_key: item.group_key ?? '',
  rule_bucket: item.rule_bucket ?? '',
  target_quantity: item.target_quantity != null ? String(item.target_quantity) : '',
  notes: item.notes ?? '',
});

export function addDaysIso(baseIso: string, days: number): string {
  const [y, m, d] = baseIso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

function countSecondary(f: ObligationFormState): number {
  let n = 0;
  if (f.remind_days_before.trim() !== '' && f.remind_days_before.trim() !== '14') n += 1;
  if (f.recurrence_months.trim() !== '') n += 1;
  if (f.asset_id.trim() !== '') n += 1;
  if (f.rule_bucket !== '') n += 1;
  if (f.group_key.trim() !== '') n += 1;
  if (f.target_quantity.trim() !== '') n += 1;
  if (f.notes.trim() !== '') n += 1;
  return n;
}

export const ObligationFormModal: React.FC<{
  editing: ObligationItem | null;
  form: ObligationFormState;
  saving: boolean;
  error: string | null;
  onChange: (next: ObligationFormState) => void;
  onDismissError: () => void;
  onClose: () => void;
  onSave: () => void;
}> = ({ editing, form, saving, error, onChange, onDismissError, onClose, onSave }) => {
  const { t } = useTranslation('aiAdvisor');
  const secondaryCount = countSecondary(form);
  const [moreOpen, setMoreOpen] = useState<boolean>(() => Boolean(editing) && secondaryCount > 0);

  useEffect(() => {
    if (error && secondaryCount > 0) setMoreOpen(true);
  }, [error, secondaryCount]);

  return (
    <ModalShell
      title={editing ? t('watchDesk.obligations.editTitle') : t('watchDesk.obligations.addTitle')}
      width={560}
      closeLabel={t('watchDesk.close')}
      onClose={() => !saving && onClose()}
      footer={
        <>
          <ActionBtn onClick={onClose} disabled={saving}>{t('watchDesk.cancel')}</ActionBtn>
          <ActionBtn variant="primary" onClick={onSave} disabled={saving || !form.title.trim() || !form.due_date}>
            {saving ? t('watchDesk.saving') : t('watchDesk.save')}
          </ActionBtn>
        </>
      }
    >
      <ActionErrorBanner message={error} onDismiss={onDismissError} testId="obligation-form-error" />
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div>
          <FieldLabel htmlFor="ob-title">{t('watchDesk.obligations.fields.title')}</FieldLabel>
          <FormInput id="ob-title" maxLength={120} value={form.title} onChange={(v) => onChange({ ...form, title: v })} placeholder={t('watchDesk.obligations.placeholders.title')} />
        </div>
        <div style={GRID_2}>
          <div>
            <FieldLabel htmlFor="ob-category">{t('watchDesk.obligations.fields.category')}</FieldLabel>
            <FormSelect id="ob-category" value={form.category} onChange={(v) => onChange({ ...form, category: v as ObligationCategory })} options={CATEGORIES.map((c) => ({ value: c, label: t(`watchDesk.obligations.category.${c}`) }))} />
          </div>
          <div>
            <FieldLabel htmlFor="ob-due">{t('watchDesk.obligations.fields.dueDate')}</FieldLabel>
            <FormInput id="ob-due" type="date" mono value={form.due_date} onChange={(v) => onChange({ ...form, due_date: v })} />
          </div>
        </div>

        <MoreOptionsToggle
          open={moreOpen}
          count={secondaryCount}
          testId="obligation-more-toggle"
          onToggle={() => setMoreOpen((v) => !v)}
        />

        {moreOpen && (
          <div data-testid="obligation-more-fields" style={MORE_PANEL_STYLE}>
            <div style={GRID_2}>
              <div>
                <FieldLabel htmlFor="ob-remind">{t('watchDesk.obligations.fields.remindDays')}</FieldLabel>
                <FormInput id="ob-remind" type="number" mono value={form.remind_days_before} onChange={(v) => onChange({ ...form, remind_days_before: v })} />
              </div>
              <div>
                <FieldLabel htmlFor="ob-recur">{t('watchDesk.obligations.fields.recurrenceMonths')}</FieldLabel>
                <FormInput id="ob-recur" type="number" mono value={form.recurrence_months} onChange={(v) => onChange({ ...form, recurrence_months: v })} placeholder={t('watchDesk.optional')} />
              </div>
            </div>
            <div style={GRID_2}>
              <div>
                <FieldLabel htmlFor="ob-asset">{t('watchDesk.obligations.fields.assetId')}</FieldLabel>
                <FormInput id="ob-asset" maxLength={80} mono value={form.asset_id} onChange={(v) => onChange({ ...form, asset_id: v })} placeholder={t('watchDesk.optional')} />
              </div>
              <div>
                <FieldLabel htmlFor="ob-bucket">{t('watchDesk.obligations.fields.ruleBucket')}</FieldLabel>
                <FormSelect id="ob-bucket" value={form.rule_bucket} onChange={(v) => onChange({ ...form, rule_bucket: v })} options={[{ value: '', label: t('watchDesk.none') }, ...BUCKETS.map((b) => ({ value: b, label: t(`watchDesk.buckets.${b}`) }))]} />
              </div>
            </div>
            <div style={GRID_2}>
              <div>
                <FieldLabel htmlFor="ob-group">{t('watchDesk.obligations.fields.groupKey')}</FieldLabel>
                <FormInput id="ob-group" maxLength={60} mono value={form.group_key} onChange={(v) => onChange({ ...form, group_key: v })} placeholder={t('watchDesk.optional')} />
              </div>
              <div>
                <FieldLabel htmlFor="ob-qty">{t('watchDesk.obligations.fields.targetQty')}</FieldLabel>
                <FormInput id="ob-qty" type="number" mono value={form.target_quantity} onChange={(v) => onChange({ ...form, target_quantity: v })} placeholder={t('watchDesk.optional')} />
              </div>
            </div>
            <div>
              <FieldLabel htmlFor="ob-notes">{t('watchDesk.notes')}</FieldLabel>
              <FormTextarea id="ob-notes" maxLength={1000} rows={3} value={form.notes} onChange={(v) => onChange({ ...form, notes: v })} placeholder={t('watchDesk.optional')} />
            </div>
          </div>
        )}
      </div>
    </ModalShell>
  );
};

export const ObligationSnoozeModal: React.FC<{
  target: ObligationItem;
  snoozeDate: string;
  busy: boolean;
  error: string | null;
  onChangeDate: (v: string) => void;
  onDismissError: () => void;
  onClose: () => void;
  onConfirm: () => void;
}> = ({ target, snoozeDate, busy, error, onChangeDate, onDismissError, onClose, onConfirm }) => {
  const { t } = useTranslation('aiAdvisor');
  const { lang } = useLanguage();
  return (
    <ModalShell
      title={t('watchDesk.obligations.snoozeTitle')}
      subtitle={target.title}
      width={420}
      closeLabel={t('watchDesk.close')}
      onClose={() => !busy && onClose()}
      footer={
        <>
          <ActionBtn onClick={onClose} disabled={busy}>{t('watchDesk.cancel')}</ActionBtn>
          <ActionBtn variant="primary" onClick={onConfirm} disabled={busy || !snoozeDate}>
            {t('watchDesk.obligations.snooze')}
          </ActionBtn>
        </>
      }
    >
      <ActionErrorBanner message={error} onDismiss={onDismissError} testId="obligation-snooze-error" />
      <FieldLabel htmlFor="ob-snooze-date">{t('watchDesk.obligations.fields.snoozedUntil')}</FieldLabel>
      <FormInput id="ob-snooze-date" type="date" mono value={snoozeDate} onChange={onChangeDate} />
      {(target.category === 'hard_deadline' || target.category === 'compliance_window') && (
        <p style={{ fontSize: 11, color: 'var(--color-fg-3)', marginTop: 8 }}>
          {t('watchDesk.obligations.hardDeadlineSnoozeHint', { date: formatDate(target.due_date, lang) })}
        </p>
      )}
    </ModalShell>
  );
};

export const ObligationCompleteModal: React.FC<{
  target: ObligationItem;
  advanceNext: boolean;
  busy: boolean;
  error: string | null;
  onChangeAdvance: (v: boolean) => void;
  onDismissError: () => void;
  onClose: () => void;
  onConfirm: () => void;
}> = ({ target, advanceNext, busy, error, onChangeAdvance, onDismissError, onClose, onConfirm }) => {
  const { t } = useTranslation('aiAdvisor');
  return (
    <ModalShell
      title={t('watchDesk.obligations.completeTitle')}
      subtitle={target.title}
      width={420}
      closeLabel={t('watchDesk.close')}
      onClose={() => !busy && onClose()}
      footer={
        <>
          <ActionBtn onClick={onClose} disabled={busy}>{t('watchDesk.cancel')}</ActionBtn>
          <ActionBtn variant="primary" onClick={onConfirm} disabled={busy}>
            {t('watchDesk.obligations.confirmComplete')}
          </ActionBtn>
        </>
      }
    >
      <ActionErrorBanner message={error} onDismiss={onDismissError} testId="obligation-complete-error" />
      <p style={{ fontSize: 12, color: 'var(--color-fg-2)', margin: '0 0 12px' }}>
        {t('watchDesk.obligations.completeBody')}
      </p>
      {target.recurrence_months != null && (
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--color-fg-1)', cursor: 'pointer' }}>
          <input type="checkbox" checked={advanceNext} onChange={(e) => onChangeAdvance(e.target.checked)} />
          <span>{t('watchDesk.obligations.advanceNextLabel', { months: target.recurrence_months })}</span>
        </label>
      )}
    </ModalShell>
  );
};
