/** An anchor's settings, and its delete (valuation-d1-engine.md A5). The server checks every field. */
import React, { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { ActionBtn, FieldLabel, FormInput, FormTextarea, ModalShell, Notice } from '../operations';
import { METRIC_NAME } from './d1Parts';
import { typedNumber } from './typedNumber';
import type { ValuationAnchor } from './d1Types';

interface Props {
  /** null: a new one. */
  anchor: ValuationAnchor | null;
  /** Tickers that have an anchor. A save replaces every setting, so "Add" must not land on one of them. */
  existing: string[];
  onClose: () => void;
  onSaved: () => void;
  onDeleted: () => void;
}

const text = (value: number | null | undefined) => (value == null ? '' : String(value));
/** BRK/B and BRK.B name the share the server stores as BRK-B. */
const sameTicker = (a: string, b: string) => {
  const key = (ticker: string) => ticker.trim().toUpperCase().replace(/[/.]/g, '-');
  return key(a) === key(b);
};

export function AnchorModal({ anchor, existing, onClose, onSaved, onDeleted }: Props) {
  const { t } = useTranslation('valuation');
  const id = useId();
  const [ticker, setTicker] = useState(anchor?.ticker ?? '');
  const [form, setForm] = useState({
    invalidation: text(anchor?.invalidation_threshold), recovery: text(anchor?.recovery_threshold),
    median: text(anchor?.historical_median), bvps: text(anchor?.manual_denominator),
    reportDate: anchor?.denominator_as_of ?? '', notes: anchor?.notes ?? '',
  });
  const [busy, setBusy] = useState<'save' | 'delete' | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (field: keyof typeof form) => (value: string) => setForm((f) => ({ ...f, [field]: value }));

  const run = async (kind: 'save' | 'delete', request: () => Promise<unknown>, done: () => void) => {
    setBusy(kind);
    setError(null);
    try {
      await request();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(null);
      return;
    }
    done();
  };
  const handleClose = () => { if (!busy) onClose(); };
  const handleSaveAnchor = () => {
    const taken = anchor ? undefined : existing.find((other) => sameTicker(other, ticker));
    if (taken) {
      setError(t('d1.anchors.exists', { ticker: taken }));
      return;
    }
    void run('save', () => api.putValuationAnchor(ticker.trim(), 'pb_ratio', {
      invalidation_threshold: typedNumber(form.invalidation), recovery_threshold: typedNumber(form.recovery),
      historical_median: typedNumber(form.median), manual_denominator: typedNumber(form.bvps),
      denominator_as_of: form.reportDate || null, notes: form.notes.trim() || null,
    }), onSaved);
  };
  const handleDeleteAnchor = () => {
    if (anchor) void run('delete', () => api.deleteValuationAnchor(anchor.ticker, anchor.metric), onDeleted);
  };

  const field = (name: 'invalidation' | 'recovery' | 'median' | 'bvps', label: string) => (
    <div>
      <FieldLabel htmlFor={`${id}-${name}`}>{label}</FieldLabel>
      <FormInput id={`${id}-${name}`} mono value={form[name]} onChange={set(name)} />
    </div>
  );
  return (
    <ModalShell onClose={handleClose} closeLabel={t('d1.close')}
      title={anchor ? t('d1.anchors.modalEdit', { ticker: anchor.ticker }) : t('d1.anchors.modalAdd')} footer={(
        <>
          {anchor && !confirming && (
            <span style={{ marginRight: 'auto' }}>
              <ActionBtn danger disabled={busy !== null} onClick={() => setConfirming(true)}>{t('d1.anchors.delete')}</ActionBtn>
            </span>
          )}
          <ActionBtn disabled={busy !== null} onClick={handleClose}>{t('d1.cancel')}</ActionBtn>
          <ActionBtn variant="primary" disabled={busy !== null} onClick={handleSaveAnchor}>{t(busy === 'save' ? 'd1.saving' : 'd1.save')}</ActionBtn>
        </>
      )}>
      <ActionErrorBanner message={error} onDismiss={() => setError(null)} testId="d1-anchor-error" />
      {confirming && (
        <div data-testid="d1-anchor-confirm" style={{ marginBottom: 14 }}>
          <Notice tone="warning" action={(
            <span style={{ display: 'inline-flex', gap: 8 }}>
              <ActionBtn disabled={busy !== null} onClick={() => setConfirming(false)}>{t('d1.cancel')}</ActionBtn>
              <ActionBtn danger disabled={busy !== null} onClick={handleDeleteAnchor}>{t('d1.anchors.delete')}</ActionBtn>
            </span>
          )}>{t('d1.anchors.confirmDelete')}</Notice>
        </div>
      )}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14, alignItems: 'end' }}>
        {!anchor && (
          <div>
            <FieldLabel htmlFor={`${id}-ticker`}>{t('d1.anchors.ticker')}</FieldLabel>
            <FormInput id={`${id}-ticker`} mono value={ticker} onChange={setTicker} />
          </div>
        )}
        {!anchor && (
          <div>
            <FieldLabel>{t('d1.anchors.metric')}</FieldLabel>
            <div style={{ padding: '8px 0', fontSize: 12, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-1)' }}>{METRIC_NAME.pb_ratio}</div>
          </div>
        )}
        {field('invalidation', t('d1.anchors.invalidation'))}
        {field('recovery', t('d1.anchors.recovery'))}
        {field('median', t('d1.anchors.median'))}
        <div />
        {field('bvps', t('d1.anchors.manualBvps'))}
        <div>
          <FieldLabel htmlFor={`${id}-report`}>{t('d1.anchors.reportDate')}</FieldLabel>
          <FormInput id={`${id}-report`} mono type="date" value={form.reportDate} onChange={set('reportDate')} />
        </div>
        <div style={{ gridColumn: '1 / -1' }}>
          <FieldLabel htmlFor={`${id}-notes`}>{t('d1.manual.notes')}</FieldLabel>
          <FormTextarea id={`${id}-notes`} rows={2} value={form.notes} onChange={set('notes')} />
        </div>
      </div>
    </ModalShell>
  );
}
