import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, FieldLabel, FormInput, FormTextarea, Notice } from './operations';
import type { MistakeOrigin } from './mistakeDrafts';

// Program RVW WS-6: the one form for logging and editing a mistake (docs/api-specs/mistakes-log.md
// Section C). Every field the API takes; cost empty = unknown (sent as null, never 0).

export interface MistakeFormValues {
  error_date: string;
  description: string;
  est_cost_cny: number | null;
  root_cause: string | null;
  linked_rule: string | null;
}

export interface MistakeFormInitial {
  error_date?: string | null;
  description?: string | null;
  est_cost_cny?: number | null;
  root_cause?: string | null;
  linked_rule?: string | null;
}

interface MistakeFormProps {
  mode: 'create' | 'edit';
  initial: MistakeFormInitial;
  origin?: MistakeOrigin | null;
  submitting: boolean;
  error: string | null;
  onSubmit: (values: MistakeFormValues) => void;
  onCancel: () => void;
}

const LINKED_RULE_MAX = 200;

const optionalStyle: React.CSSProperties = {
  marginLeft: 4, fontWeight: 400, textTransform: 'none', letterSpacing: 0, color: 'var(--color-fg-4)',
};

function parseCost(raw: string): number | null | 'invalid' {
  const trimmed = raw.trim();
  if (trimmed === '') return null;
  const n = Number(trimmed);
  return Number.isFinite(n) && n >= 0 ? n : 'invalid';
}

export function MistakeForm({ mode, initial, origin, submitting, error, onSubmit, onCancel }: MistakeFormProps) {
  const { t } = useTranslation('reports');
  const [date, setDate] = useState(initial.error_date ?? '');
  const [description, setDescription] = useState(initial.description ?? '');
  const [cost, setCost] = useState(initial.est_cost_cny != null ? String(initial.est_cost_cny) : '');
  const [rootCause, setRootCause] = useState(initial.root_cause ?? '');
  const [linkedRule, setLinkedRule] = useState(initial.linked_rule ?? '');
  const [costInvalid, setCostInvalid] = useState(false);

  const canSave = !submitting && date !== '' && description.trim() !== '';

  const submit = () => {
    if (!canSave) return;
    const parsed = parseCost(cost);
    if (parsed === 'invalid') {
      setCostInvalid(true);
      return;
    }
    setCostInvalid(false);
    onSubmit({
      error_date: date,
      description: description.trim(),
      est_cost_cny: parsed,
      root_cause: rootCause.trim() || null,
      linked_rule: linkedRule.trim() || null,
    });
  };

  const optional = <span style={optionalStyle}>({t('unforcedErrors.form.optional')})</span>;
  const required = <span style={optionalStyle}>({t('unforcedErrors.form.required')})</span>;

  return (
    <div
      data-testid="mistake-form"
      style={{
        display: 'flex', flexDirection: 'column', gap: 12, padding: 16, borderRadius: 10,
        border: '1px solid var(--color-border)', background: 'var(--color-bg)',
      }}
    >
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', justifyContent: 'space-between', gap: 8 }}>
        <h3 style={{ margin: 0, fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>
          {mode === 'create' ? t('unforcedErrors.form.titleCreate') : t('unforcedErrors.form.titleEdit')}
        </h3>
        {origin && (
          <span data-testid="mistake-form-origin" style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
            {t('unforcedErrors.form.from', {
              source: t(`unforcedErrors.source.${origin.source_type}`, { id: origin.source_id }),
            })}
          </span>
        )}
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
        <div>
          <FieldLabel htmlFor="mistake-date">{t('unforcedErrors.form.date')}{required}</FieldLabel>
          <FormInput id="mistake-date" type="date" mono value={date} onChange={setDate} />
        </div>
        <div>
          <FieldLabel htmlFor="mistake-cost">{t('unforcedErrors.form.estCost')}{optional}</FieldLabel>
          <FormInput
            id="mistake-cost" type="number" mono value={cost} onChange={setCost}
            placeholder={t('unforcedErrors.form.estCostPlaceholder')}
          />
        </div>
      </div>

      <div>
        <FieldLabel htmlFor="mistake-description">{t('unforcedErrors.form.description')}{required}</FieldLabel>
        <FormTextarea
          id="mistake-description" rows={3} value={description} onChange={setDescription}
          placeholder={t('unforcedErrors.form.descriptionPlaceholder')}
        />
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12 }}>
        <div>
          <FieldLabel htmlFor="mistake-root-cause">{t('unforcedErrors.form.rootCause')}{optional}</FieldLabel>
          <FormTextarea
            id="mistake-root-cause" rows={2} value={rootCause} onChange={setRootCause}
            placeholder={t('unforcedErrors.form.rootCausePlaceholder')}
          />
        </div>
        <div>
          <FieldLabel htmlFor="mistake-linked-rule">{t('unforcedErrors.form.linkedRule')}{optional}</FieldLabel>
          <FormInput
            id="mistake-linked-rule" maxLength={LINKED_RULE_MAX} value={linkedRule} onChange={setLinkedRule}
            placeholder={t('unforcedErrors.form.linkedRulePlaceholder')}
          />
        </div>
      </div>

      {costInvalid && <Notice tone="danger">{t('unforcedErrors.errors.invalidCost')}</Notice>}
      {error && <Notice tone="danger">{error}</Notice>}

      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
        <ActionBtn variant="primary" icon="check" onClick={submit} disabled={!canSave}>
          {submitting ? t('unforcedErrors.form.saving') : t('unforcedErrors.form.save')}
        </ActionBtn>
        <ActionBtn onClick={onCancel} disabled={submitting}>{t('unforcedErrors.cancel')}</ActionBtn>
        {mode === 'create' && (
          <span style={{ fontSize: 11, color: 'var(--color-fg-4)' }}>{t('unforcedErrors.form.notSavedYet')}</span>
        )}
      </div>
    </div>
  );
}
