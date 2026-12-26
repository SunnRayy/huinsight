/** Ruling modal for Reviews → Valuation Reviews. */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, FieldLabel, FormInput, FormSelect, FormTextarea, ModalShell } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import type { ValuationReviewItem, ValuationRuling } from './watcherTypes';

const RULINGS: ValuationRuling[] = ['hold_overvalued', 'pause_buying', 'start_trim_review'];
const GRID_2: React.CSSProperties = { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 };

export const ValuationRulingModal: React.FC<{
  target: ValuationReviewItem;
  ruling: ValuationRuling;
  rationale: string;
  nextReviewDate: string;
  recheckStep: string;
  submitting: boolean;
  error: string | null;
  onRulingChange: (v: ValuationRuling) => void;
  onRationaleChange: (v: string) => void;
  onNextReviewDateChange: (v: string) => void;
  onRecheckStepChange: (v: string) => void;
  onDismissError: () => void;
  onClose: () => void;
  onSubmit: () => void;
}> = ({
  target, ruling, rationale, nextReviewDate, recheckStep, submitting, error,
  onRulingChange, onRationaleChange, onNextReviewDateChange, onRecheckStepChange,
  onDismissError, onClose, onSubmit,
}) => {
  const { t } = useTranslation('aiAdvisor');
  return (
    <ModalShell
      title={t('valuationReviews.modal.title')}
      subtitle={`${target.asset_name || target.asset_id} (${target.asset_id})`}
      width={540}
      closeLabel={t('watchDesk.close')}
      onClose={() => !submitting && onClose()}
      footer={
        <>
          <ActionBtn onClick={onClose} disabled={submitting}>{t('watchDesk.cancel')}</ActionBtn>
          <ActionBtn variant="primary" onClick={onSubmit} disabled={submitting || rationale.trim().length < 5}>
            {submitting ? t('watchDesk.saving') : t('valuationReviews.modal.submit')}
          </ActionBtn>
        </>
      }
    >
      <ActionErrorBanner message={error} onDismiss={onDismissError} testId="valuation-ruling-error" />
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div>
          <FieldLabel htmlFor="vr-ruling">{t('valuationReviews.modal.rulingLabel')}</FieldLabel>
          <FormSelect
            id="vr-ruling"
            value={ruling}
            onChange={(v) => onRulingChange(v as ValuationRuling)}
            options={RULINGS.map((r) => ({ value: r, label: t(`valuationReviews.ruling.${r}`) }))}
          />
        </div>
        <div>
          <FieldLabel htmlFor="vr-rationale">{t('valuationReviews.modal.rationaleLabel')}</FieldLabel>
          <FormTextarea
            id="vr-rationale"
            maxLength={1000}
            rows={4}
            value={rationale}
            onChange={onRationaleChange}
            placeholder={t('valuationReviews.modal.rationalePlaceholder')}
          />
        </div>
        <div style={GRID_2}>
          <div>
            <FieldLabel htmlFor="vr-next-date">{t('valuationReviews.modal.nextReviewDate')}</FieldLabel>
            <FormInput id="vr-next-date" type="date" mono value={nextReviewDate} onChange={onNextReviewDateChange} />
          </div>
          <div>
            <FieldLabel htmlFor="vr-step">{t('valuationReviews.modal.recheckStep')}</FieldLabel>
            <FormInput id="vr-step" type="number" mono value={recheckStep} onChange={onRecheckStepChange} />
          </div>
        </div>
      </div>
    </ModalShell>
  );
};
