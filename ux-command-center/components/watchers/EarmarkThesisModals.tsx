import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, FieldLabel, FormInput, FormSelect, FormTextarea, ModalShell } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { MORE_PANEL_STYLE, MoreOptionsToggle } from './WatchDeskParts';
import type {
  AssetThesisItem, CashEarmarkItem, EarmarkAllocationMode, EarmarkCandidateAsset,
  EarmarkCategory, EarmarkCurrency, EarmarkStatus, RuleBucket, ThesisCandidateAsset,
} from './watcherTypes';

const EARMARK_CATEGORIES: EarmarkCategory[] = [
  'deployment_pool', 'standing_order', 'tax_reserve', 'major_expense', 'staging_pool', 'other',
];
const EARMARK_MODES: EarmarkAllocationMode[] = ['fixed_amount', 'linked_asset_amount', 'linked_asset_shares'];
const CURRENCIES: EarmarkCurrency[] = ['CNY', 'USD', 'HKD'];
const EARMARK_STATUSES: EarmarkStatus[] = ['active', 'released', 'spent'];
const BUCKETS: RuleBucket[] = ['compliance', 'value', 'ratio', 'liquidity'];
const GRID_2: React.CSSProperties = { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 };

export interface EarmarkFormState {
  name: string;
  purpose: string;
  category: EarmarkCategory;
  allocation_mode: EarmarkAllocationMode;
  asset_id: string;
  account_label: string;
  amount: string;
  currency: EarmarkCurrency;
  shares: string;
  status: EarmarkStatus;
  deadline_date: string;
  notes: string;
}

function countEarmarkSecondary(f: EarmarkFormState): number {
  let n = 0;
  if (f.allocation_mode !== 'fixed_amount') n += 1;
  if (f.category !== 'other') n += 1;
  if (f.status !== 'active') n += 1;
  if (f.account_label.trim() !== '') n += 1;
  if (f.deadline_date.trim() !== '') n += 1;
  if (f.notes.trim() !== '') n += 1;
  return n;
}

export const CashEarmarkFormModal: React.FC<{
  editing: CashEarmarkItem | null;
  form: EarmarkFormState;
  candidates: EarmarkCandidateAsset[];
  saving: boolean;
  error: string | null;
  onChange: (next: EarmarkFormState) => void;
  onDismissError: () => void;
  onClose: () => void;
  onSave: () => void;
}> = ({ editing, form, candidates, saving, error, onChange, onDismissError, onClose, onSave }) => {
  const { t } = useTranslation('aiAdvisor');
  const secondaryCount = countEarmarkSecondary(form);
  const [moreOpen, setMoreOpen] = useState<boolean>(() => Boolean(editing) && secondaryCount > 0);

  useEffect(() => {
    if (error && secondaryCount > 0) setMoreOpen(true);
  }, [error, secondaryCount]);

  return (
    <ModalShell
      title={editing ? t('watchDesk.earmarks.editTitle') : t('watchDesk.earmarks.addTitle')}
      width={560}
      closeLabel={t('watchDesk.close')}
      onClose={() => !saving && onClose()}
      footer={
        <>
          <ActionBtn onClick={onClose} disabled={saving}>{t('watchDesk.cancel')}</ActionBtn>
          <ActionBtn variant="primary" onClick={onSave} disabled={saving || !form.name.trim() || !form.purpose.trim()}>
            {saving ? t('watchDesk.saving') : t('watchDesk.save')}
          </ActionBtn>
        </>
      }
    >
      <ActionErrorBanner message={error} onDismiss={onDismissError} testId="earmark-form-error" />
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div>
          <FieldLabel htmlFor="em-name">{t('watchDesk.earmarks.fields.name')}</FieldLabel>
          <FormInput id="em-name" maxLength={100} value={form.name} onChange={(v) => onChange({ ...form, name: v })} />
        </div>
        <div>
          <FieldLabel htmlFor="em-purpose">{t('watchDesk.earmarks.fields.purpose')}</FieldLabel>
          <FormInput id="em-purpose" maxLength={300} value={form.purpose} onChange={(v) => onChange({ ...form, purpose: v })} />
        </div>
        {form.allocation_mode !== 'fixed_amount' && (
          <div>
            <FieldLabel htmlFor="em-asset">{t('watchDesk.earmarks.fields.assetId')}</FieldLabel>
            <FormSelect
              id="em-asset"
              value={form.asset_id}
              onChange={(v) => onChange({ ...form, asset_id: v })}
              options={[
                { value: '', label: t('watchDesk.selectAsset') },
                ...candidates.map((a) => ({ value: a.asset_id, label: `${a.asset_name} (${a.asset_id})` })),
              ]}
            />
          </div>
        )}
        {form.allocation_mode === 'linked_asset_shares' ? (
          <div>
            <FieldLabel htmlFor="em-shares">{t('watchDesk.earmarks.fields.shares')}</FieldLabel>
            <FormInput id="em-shares" type="number" mono value={form.shares} onChange={(v) => onChange({ ...form, shares: v })} />
          </div>
        ) : (
          <div style={GRID_2}>
            <div>
              <FieldLabel htmlFor="em-amount">{t('watchDesk.earmarks.fields.amount')}</FieldLabel>
              <FormInput id="em-amount" type="number" mono value={form.amount} onChange={(v) => onChange({ ...form, amount: v })} />
            </div>
            <div>
              <FieldLabel htmlFor="em-currency">{t('watchDesk.earmarks.fields.currency')}</FieldLabel>
              <FormSelect id="em-currency" value={form.currency} onChange={(v) => onChange({ ...form, currency: v as EarmarkCurrency })} options={CURRENCIES.map((c) => ({ value: c, label: c }))} />
            </div>
          </div>
        )}

        <MoreOptionsToggle
          open={moreOpen}
          count={secondaryCount}
          testId="earmark-more-toggle"
          onToggle={() => setMoreOpen((v) => !v)}
        />

        {moreOpen && (
          <div data-testid="earmark-more-fields" style={MORE_PANEL_STYLE}>
            <div style={GRID_2}>
              <div>
                <FieldLabel htmlFor="em-mode">{t('watchDesk.earmarks.fields.mode')}</FieldLabel>
                <FormSelect id="em-mode" value={form.allocation_mode} onChange={(v) => onChange({ ...form, allocation_mode: v as EarmarkAllocationMode })} options={EARMARK_MODES.map((m) => ({ value: m, label: t(`watchDesk.earmarks.mode.${m}`) }))} />
              </div>
              <div>
                <FieldLabel htmlFor="em-category">{t('watchDesk.earmarks.fields.category')}</FieldLabel>
                <FormSelect id="em-category" value={form.category} onChange={(v) => onChange({ ...form, category: v as EarmarkCategory })} options={EARMARK_CATEGORIES.map((c) => ({ value: c, label: t(`watchDesk.earmarks.category.${c}`) }))} />
              </div>
            </div>
            <div style={GRID_2}>
              <div>
                <FieldLabel htmlFor="em-status">{t('watchDesk.earmarks.fields.status')}</FieldLabel>
                <FormSelect id="em-status" value={form.status} onChange={(v) => onChange({ ...form, status: v as EarmarkStatus })} options={EARMARK_STATUSES.map((s) => ({ value: s, label: t(`watchDesk.earmarks.status.${s}`) }))} />
              </div>
              <div>
                <FieldLabel htmlFor="em-account">{t('watchDesk.earmarks.fields.accountLabel')}</FieldLabel>
                <FormInput id="em-account" maxLength={80} value={form.account_label} onChange={(v) => onChange({ ...form, account_label: v })} placeholder={t('watchDesk.optional')} />
              </div>
            </div>
            <div style={GRID_2}>
              <div>
                <FieldLabel htmlFor="em-deadline">{t('watchDesk.earmarks.fields.deadlineDate')}</FieldLabel>
                <FormInput id="em-deadline" type="date" mono value={form.deadline_date} onChange={(v) => onChange({ ...form, deadline_date: v })} />
              </div>
              <div />
            </div>
            <div>
              <FieldLabel htmlFor="em-notes">{t('watchDesk.notes')}</FieldLabel>
              <FormTextarea id="em-notes" maxLength={1000} rows={2} value={form.notes} onChange={(v) => onChange({ ...form, notes: v })} placeholder={t('watchDesk.optional')} />
            </div>
          </div>
        )}
      </div>
    </ModalShell>
  );
};

export interface ThesisFormState {
  asset_id: string;
  thesis_summary: string;
  invalidation_criteria: string;
  exit_plan: string;
  rule_bucket: string;
  next_review_date: string;
  review_cadence_days: string;
  anchor_ticker: string;
  status: 'active' | 'archived';
}

function countThesisSecondary(f: ThesisFormState): number {
  let n = 0;
  if (f.exit_plan.trim() !== '') n += 1;
  if (f.next_review_date.trim() !== '') n += 1;
  if (f.review_cadence_days.trim() !== '' && f.review_cadence_days.trim() !== '90') n += 1;
  if (f.anchor_ticker.trim() !== '') n += 1;
  if (f.rule_bucket !== '') n += 1;
  if (f.status !== 'active') n += 1;
  return n;
}

export const AssetThesisFormModal: React.FC<{
  editing: AssetThesisItem | null;
  form: ThesisFormState;
  candidates: ThesisCandidateAsset[];
  saving: boolean;
  error: string | null;
  onChange: (next: ThesisFormState) => void;
  onDismissError: () => void;
  onClose: () => void;
  onSave: () => void;
}> = ({ editing, form, candidates, saving, error, onChange, onDismissError, onClose, onSave }) => {
  const { t } = useTranslation('aiAdvisor');
  const secondaryCount = countThesisSecondary(form);
  const [moreOpen, setMoreOpen] = useState<boolean>(() => Boolean(editing) && secondaryCount > 0);

  useEffect(() => {
    if (error && secondaryCount > 0) setMoreOpen(true);
  }, [error, secondaryCount]);

  return (
    <ModalShell
      title={editing ? t('watchDesk.theses.editTitle') : t('watchDesk.theses.addTitle')}
      width={580}
      closeLabel={t('watchDesk.close')}
      onClose={() => !saving && onClose()}
      footer={
        <>
          <ActionBtn onClick={onClose} disabled={saving}>{t('watchDesk.cancel')}</ActionBtn>
          <ActionBtn variant="primary" onClick={onSave} disabled={saving || !form.asset_id.trim() || !form.thesis_summary.trim() || !form.invalidation_criteria.trim()}>
            {saving ? t('watchDesk.saving') : t('watchDesk.save')}
          </ActionBtn>
        </>
      }
    >
      <ActionErrorBanner message={error} onDismiss={onDismissError} testId="thesis-form-error" />
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div>
          <FieldLabel htmlFor="th-asset">{t('watchDesk.theses.fields.asset')}</FieldLabel>
          {editing ? (
            <FormInput id="th-asset" mono value={form.asset_id} onChange={() => {}} disabled />
          ) : (
            <FormSelect
              id="th-asset"
              value={form.asset_id}
              onChange={(v) => onChange({ ...form, asset_id: v })}
              options={[
                { value: '', label: t('watchDesk.selectAsset') },
                ...candidates
                  .filter((a) => !a.has_thesis)
                  .map((a) => ({ value: a.asset_id, label: `${a.asset_name} (${a.asset_id})` })),
              ]}
            />
          )}
        </div>
        <div>
          <FieldLabel htmlFor="th-summary">{t('watchDesk.theses.fields.summary')}</FieldLabel>
          <FormTextarea id="th-summary" maxLength={1000} rows={3} value={form.thesis_summary} onChange={(v) => onChange({ ...form, thesis_summary: v })} />
        </div>
        <div>
          <FieldLabel htmlFor="th-inval">{t('watchDesk.theses.fields.invalidation')}</FieldLabel>
          <FormTextarea id="th-inval" maxLength={1000} rows={3} value={form.invalidation_criteria} onChange={(v) => onChange({ ...form, invalidation_criteria: v })} />
        </div>

        <MoreOptionsToggle
          open={moreOpen}
          count={secondaryCount}
          testId="thesis-more-toggle"
          onToggle={() => setMoreOpen((v) => !v)}
        />

        {moreOpen && (
          <div data-testid="thesis-more-fields" style={MORE_PANEL_STYLE}>
            <div>
              <FieldLabel htmlFor="th-exit">{t('watchDesk.theses.fields.exitPlan')}</FieldLabel>
              <FormTextarea id="th-exit" maxLength={1000} rows={2} value={form.exit_plan} onChange={(v) => onChange({ ...form, exit_plan: v })} placeholder={t('watchDesk.optional')} />
            </div>
            <div style={GRID_2}>
              <div>
                <FieldLabel htmlFor="th-next">{t('watchDesk.theses.fields.nextReviewDate')}</FieldLabel>
                <FormInput id="th-next" type="date" mono value={form.next_review_date} onChange={(v) => onChange({ ...form, next_review_date: v })} />
              </div>
              <div>
                <FieldLabel htmlFor="th-cadence">{t('watchDesk.theses.fields.cadenceDays')}</FieldLabel>
                <FormInput id="th-cadence" type="number" mono value={form.review_cadence_days} onChange={(v) => onChange({ ...form, review_cadence_days: v })} />
              </div>
            </div>
            <div style={GRID_2}>
              <div>
                <FieldLabel htmlFor="th-anchor">{t('watchDesk.theses.fields.anchorTicker')}</FieldLabel>
                <FormInput id="th-anchor" maxLength={32} mono value={form.anchor_ticker} onChange={(v) => onChange({ ...form, anchor_ticker: v })} placeholder={t('watchDesk.optional')} />
              </div>
              <div>
                <FieldLabel htmlFor="th-bucket">{t('watchDesk.theses.fields.ruleBucket')}</FieldLabel>
                <FormSelect id="th-bucket" value={form.rule_bucket} onChange={(v) => onChange({ ...form, rule_bucket: v })} options={[{ value: '', label: t('watchDesk.none') }, ...BUCKETS.map((b) => ({ value: b, label: t(`watchDesk.buckets.${b}`) }))]} />
              </div>
            </div>
            <div>
              <FieldLabel htmlFor="th-status">{t('watchDesk.theses.fields.status')}</FieldLabel>
              <FormSelect
                id="th-status"
                value={form.status}
                onChange={(v) => onChange({ ...form, status: v as 'active' | 'archived' })}
                options={[
                  { value: 'active', label: t('watchDesk.theses.status.active') },
                  { value: 'archived', label: t('watchDesk.theses.status.archived') },
                ]}
              />
            </div>
          </div>
        )}
      </div>
    </ModalShell>
  );
};
