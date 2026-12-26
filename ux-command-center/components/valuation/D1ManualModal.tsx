/** The manual value of one reading (valuation-d1-engine.md A4). The server checks every field. */
import React, { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { ActionBtn, FieldLabel, FormInput, FormTextarea, ModalShell } from '../operations';
import { captionStyle, useReadingName } from './d1Parts';
import { typedNumber } from './typedNumber';
import type { D1Reading } from './d1Types';

const HSI_MONTH_END_MAX_AGE_DAYS = 45;

export function D1ManualModal({ row, onClose, onSaved }: { row: D1Reading; onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation('valuation');
  const name = useReadingName();
  const id = useId();
  // An expired value is not edited: a new one is typed, and only the label carries over.
  const current = row.manual && !row.manual.is_expired ? row.manual : null;
  const [pe, setPe] = useState(current ? String(current.pe_ttm) : '');
  const [percentile, setPercentile] = useState(current ? String(current.percentile) : '');
  const [asOf, setAsOf] = useState(current?.as_of_date ?? '');
  const [label, setLabel] = useState(row.manual?.source_label ?? '');
  const [notes, setNotes] = useState(current?.notes ?? '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleClose = () => { if (!saving) onClose(); };
  const handleSaveManual = async () => {
    setSaving(true);
    setError(null);
    try {
      await api.putD1ManualOverride(row.series_key, {
        pe_ttm: typedNumber(pe), percentile: typedNumber(percentile), as_of_date: asOf || null,
        source_label: label, notes: notes.trim() || null,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setSaving(false);
      return;
    }
    onSaved();
  };

  const isHsi = row.series_key.startsWith('hsi_');
  const monthEndDays =
    row.auto?.latest_point_source === 'hsi_month_end' ? row.auto.max_age_days : HSI_MONTH_END_MAX_AGE_DAYS;
  return (
    <ModalShell title={t('d1.manual.title', { source: name(row) })} onClose={handleClose} closeLabel={t('d1.close')} footer={(
      <>
        <ActionBtn disabled={saving} onClick={handleClose}>{t('d1.cancel')}</ActionBtn>
        <ActionBtn variant="primary" disabled={saving} onClick={handleSaveManual}>{t(saving ? 'd1.saving' : 'd1.save')}</ActionBtn>
      </>
    )}>
      <ActionErrorBanner message={error} onDismiss={() => setError(null)} testId="d1-manual-error" />
      <p style={{ ...captionStyle, margin: '0 0 14px' }}>
        {t(isHsi ? 'd1.manual.helpHsi' : 'd1.manual.helpCsi', { days: row.max_age_days, monthEndDays })}
      </p>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14, alignItems: 'end' }}>
        <div>
          <FieldLabel htmlFor={`${id}-pe`}>{t('d1.cols.pe')}</FieldLabel>
          <FormInput id={`${id}-pe`} mono value={pe} onChange={setPe} />
        </div>
        <div>
          <FieldLabel htmlFor={`${id}-percentile`}>{t('d1.manual.percentile')}</FieldLabel>
          <FormInput id={`${id}-percentile`} mono value={percentile} onChange={setPercentile} />
        </div>
        <div>
          <FieldLabel htmlFor={`${id}-date`}>{t('d1.manual.asOf')}</FieldLabel>
          <FormInput id={`${id}-date`} mono type="date" value={asOf} onChange={setAsOf} />
        </div>
        <div>
          <FieldLabel htmlFor={`${id}-label`}>{t('d1.manual.sourceLabel')}</FieldLabel>
          <FormInput id={`${id}-label`} value={label} onChange={setLabel} />
        </div>
        <div style={{ gridColumn: '1 / -1' }}>
          <FieldLabel htmlFor={`${id}-notes`}>{t('d1.manual.notes')}</FieldLabel>
          <FormTextarea id={`${id}-notes`} rows={2} value={notes} onChange={setNotes} />
        </div>
      </div>
    </ModalShell>
  );
}
