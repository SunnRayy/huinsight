/** Web-managed Paper Gold & RSU entry form with live position preview (Phase 1D Part 2). */
import React, { useCallback, useEffect, useId, useMemo, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { lightLedgerApi } from '../../src/services/api/lightLedger';
import { ActionBtn, ChipBtn, FieldLabel, FormInput, FormSelect, Notice } from '../operations';
import { typedNumber } from '../valuation/typedNumber';
import { GoldRsuEntriesTable } from './GoldRsuEntriesTable';
import { validateGoldRsuEntry } from './goldRsuValidation';
import type {
  LedgerSourceSystem,
  SourceAuthorityStatus,
  WebLedgerEntry,
  WebLedgerTxType,
} from './lightLedgerTypes';

interface Props {
  sourceSystem: LedgerSourceSystem;
  authority: SourceAuthorityStatus | null;
  onChanged: () => void;
  onOpenCutover: () => void;
}

const GOLD_ASSET_ID = 'ALTS_Paper_Gold';

function signedQty(type: WebLedgerTxType, qty: number): number {
  return type === 'sell' ? -qty : qty;
}

export const GoldRsuEntryForm: React.FC<Props> = ({ sourceSystem, authority, onChanged, onOpenCutover }) => {
  const { t } = useTranslation('operations');
  const idPrefix = useId();
  const isGold = sourceSystem === 'Gold_Excel';
  const currency: 'CNY' | 'USD' = isGold ? 'CNY' : 'USD';
  const unitLabel = isGold ? t('lightLedger.entries.unitGrams') : t('lightLedger.entries.unitShares');
  const sourceLabel = isGold ? t('lightLedger.entries.goldLabel') : t('lightLedger.entries.rsuLabel');

  const [entries, setEntries] = useState<WebLedgerEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [editingEntry, setEditingEntry] = useState<WebLedgerEntry | null>(null);
  const [assetId, setAssetId] = useState<string>(isGold ? GOLD_ASSET_ID : (authority?.current_holding_asset_ids[0] ?? ''));
  const [txDate, setTxDate] = useState<string>('');
  const [txType, setTxType] = useState<WebLedgerTxType>(isGold ? 'buy' : 'vest');
  const [qtyText, setQtyText] = useState<string>('');
  const [priceText, setPriceText] = useState<string>('');
  const [grossText, setGrossText] = useState<string>('');
  const [grossManual, setGrossManual] = useState<boolean>(false);
  const [feeText, setFeeText] = useState<string>('0');
  const [account, setAccount] = useState<string>('');
  const [taxSharesText, setTaxSharesText] = useState<string>('');
  const [bankReceiptText, setBankReceiptText] = useState<string>('');
  const [memo, setMemo] = useState<string>('');
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const loadEntries = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      setEntries((await lightLedgerApi.listEntries({ source_system: sourceSystem })).entries);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : t('lightLedger.entries.loadError'));
    } finally {
      setLoading(false);
    }
  }, [sourceSystem, t]);

  useEffect(() => { if (authority?.mode === 'web') void loadEntries(); }, [authority?.mode, loadEntries]);
  useEffect(() => {
    if (!isGold && !assetId && authority?.current_holding_asset_ids.length) {
      setAssetId(authority.current_holding_asset_ids[0]);
    }
  }, [assetId, authority?.current_holding_asset_ids, isGold]);

  const isInterest = isGold && txType === 'interest';

  const handleTypeChange = (next: WebLedgerTxType) => {
    setTxType(next);
    setActionError(null);
    if (next === 'interest') {
      setPriceText('0');
      setGrossText('0');
      setFeeText('0');
      setGrossManual(false);
    }
  };

  const syncAutoGross = (nextQty: string, nextPrice: string, manualFlag: boolean) => {
    if (manualFlag || isInterest) return;
    const q = typedNumber(nextQty);
    const p = typedNumber(nextPrice);
    if (typeof q === 'number' && typeof p === 'number' && q > 0 && p > 0) {
      setGrossText((q * p).toFixed(2));
    }
  };

  const resetForm = () => {
    setEditingEntry(null); setTxType(isGold ? 'buy' : 'vest'); setQtyText(''); setPriceText('');
    setGrossText(''); setGrossManual(false); setFeeText('0'); setAccount('');
    setTaxSharesText(''); setBankReceiptText(''); setMemo(''); setActionError(null);
  };

  const startEdit = (entry: WebLedgerEntry) => {
    setEditingEntry(entry); setAssetId(entry.asset_id); setTxDate(entry.transaction_date);
    setTxType(entry.transaction_type); setQtyText(String(entry.quantity)); setPriceText(String(entry.unit_price));
    setGrossText(String(entry.gross_amount)); setGrossManual(true); setFeeText(String(entry.commission_fee));
    setAccount(entry.account ?? '');
    setTaxSharesText(entry.tax_withheld_shares != null ? String(entry.tax_withheld_shares) : '');
    setBankReceiptText(entry.bank_receipt != null ? String(entry.bank_receipt) : '');
    setMemo(entry.memo ?? ''); setActionError(null);
  };

  const currentQty = useMemo(() => {
    const target = isGold ? GOLD_ASSET_ID : assetId.trim();
    const matched = authority?.assets.find((a) => a.asset_id === target);
    if (matched) return matched.ledger_qty;
    return isGold ? (authority?.ledger_qty ?? 0) : 0;
  }, [assetId, authority, isGold]);

  const previewAfterQty = useMemo(() => {
    const q = typedNumber(qtyText);
    if (typeof q !== 'number' || q <= 0) return currentQty;
    const priorDelta = editingEntry && editingEntry.asset_id === (isGold ? GOLD_ASSET_ID : assetId.trim())
      ? signedQty(editingEntry.transaction_type, editingEntry.quantity)
      : 0;
    return Math.round((currentQty - priorDelta + signedQty(txType, q)) * 1e6) / 1e6;
  }, [assetId, currentQty, editingEntry, isGold, qtyText, txType]);

  if (authority?.mode !== 'web') {
    return (
      <div data-testid={`excel-mode-prompt-${sourceSystem}`} style={{ padding: '8px 0' }}>
        <Notice
          tone="warning"
          action={
            <ChipBtn type="button" primary data-testid={`open-cutover-from-${sourceSystem}`} onClick={onOpenCutover}>
              {t('lightLedger.entries.openCutover')}
            </ChipBtn>
          }
        >
          {t('lightLedger.entries.excelModePrompt', { source: sourceLabel })}
        </Notice>
      </div>
    );
  }

  const handleSave = async () => {
    setActionError(null);
    const validated = validateGoldRsuEntry(
      {
        sourceSystem, isGold, currency, assetId, txDate, txType,
        qtyText, priceText, grossText, feeText, account, taxSharesText, bankReceiptText, memo,
      },
      t,
    );
    if ('error' in validated) {
      setActionError(validated.error);
      return;
    }
    setSaving(true);
    try {
      if (editingEntry) {
        await lightLedgerApi.updateEntry(editingEntry.id, validated.payload);
      } else {
        await lightLedgerApi.createEntry(validated.payload);
      }
      resetForm();
      await loadEntries();
      onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : t('lightLedger.entries.errSaveFailed'));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (entryId: number) => {
    setDeleteError(null);
    setDeletingId(entryId);
    try {
      await lightLedgerApi.deleteEntry(entryId);
      if (editingEntry?.id === entryId) resetForm();
      await loadEntries();
      onChanged();
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : t('lightLedger.entries.errDeleteFailed'));
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div data-testid={`web-ledger-form-${sourceSystem}`} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <Notice tone="info">
        {t('lightLedger.entries.cutoverActive', { date: authority.cutover_date ?? '—' })}
      </Notice>

      <div
        data-testid={`position-preview-${sourceSystem}`}
        style={{
          display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 10,
          padding: '10px 12px', borderRadius: 8, background: 'var(--color-bg)', border: '1px solid var(--color-border-soft)',
          fontSize: 12,
        }}
      >
        <span style={{ fontWeight: 700, color: 'var(--color-fg-2)' }}>{t('lightLedger.entries.previewTitle')}</span>
        <div style={{ display: 'flex', gap: 14, fontFamily: 'var(--font-mono)' }}>
          <span>
            <Trans
              t={t}
              i18nKey="lightLedger.entries.previewCurrent"
              values={{ qty: currentQty, unit: unitLabel }}
              components={{ money: <span className="money-value" data-testid="preview-current-qty" style={{ fontWeight: 700 }} /> }}
            />
          </span>
          <span>→</span>
          <span>
            <Trans
              t={t}
              i18nKey="lightLedger.entries.previewAfter"
              values={{ qty: previewAfterQty, unit: unitLabel }}
              components={{
                money: (
                  <span
                    className="money-value"
                    data-testid="preview-after-qty"
                    style={{ fontWeight: 700, color: previewAfterQty < 0 ? 'var(--color-danger)' : 'var(--color-primary)' }}
                  />
                ),
              }}
            />
          </span>
        </div>
      </div>

      <div style={{
        padding: 12, borderRadius: 8, background: 'var(--color-bg)',
        border: '1px solid var(--color-border-soft)', display: 'flex', flexDirection: 'column', gap: 10,
      }}>
        <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>
          {editingEntry ? t('lightLedger.entries.formEditTitle') : t('lightLedger.entries.formAddTitle')}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 8 }}>
          {!isGold && (
            <div>
              <FieldLabel htmlFor={`${idPrefix}-asset`}>{t('lightLedger.entries.fieldAssetId')}</FieldLabel>
              <FormInput
                id={`${idPrefix}-asset`}
                mono
                disabled={editingEntry !== null}
                value={assetId}
                onChange={(v) => { setAssetId(v); setActionError(null); }}
                placeholder={t('lightLedger.entries.fieldAssetPlaceholder')}
              />
            </div>
          )}
          <div>
            <FieldLabel htmlFor={`${idPrefix}-date`}>{t('lightLedger.entries.fieldDate')}</FieldLabel>
            <FormInput id={`${idPrefix}-date`} type="date" value={txDate} onChange={(v) => { setTxDate(v); setActionError(null); }} />
          </div>
          <div>
            <FieldLabel htmlFor={`${idPrefix}-type`}>{t('lightLedger.entries.fieldType')}</FieldLabel>
            <FormSelect
              id={`${idPrefix}-type`}
              value={txType}
              onChange={(v) => handleTypeChange(v as WebLedgerTxType)}
              options={isGold
                ? [
                    { value: 'buy', label: t('lightLedger.entries.typeBuy') },
                    { value: 'sell', label: t('lightLedger.entries.typeSell') },
                    { value: 'interest', label: t('lightLedger.entries.typeInterest') },
                  ]
                : [
                    { value: 'vest', label: t('lightLedger.entries.typeVest') },
                    { value: 'sell', label: t('lightLedger.entries.typeSell') },
                  ]}
            />
          </div>
          <div>
            <FieldLabel htmlFor={`${idPrefix}-qty`}>{t('lightLedger.entries.fieldQty', { unit: unitLabel })}</FieldLabel>
            <FormInput
              id={`${idPrefix}-qty`}
              mono
              className="money-value"
              value={qtyText}
              onChange={(v) => { setQtyText(v); setActionError(null); syncAutoGross(v, priceText, grossManual); }}
              placeholder={t('lightLedger.entries.fieldQtyPlaceholder')}
            />
          </div>
          <div>
            <FieldLabel htmlFor={`${idPrefix}-price`}>{t('lightLedger.entries.fieldUnitPrice', { currency })}</FieldLabel>
            <FormInput
              id={`${idPrefix}-price`}
              mono
              className="money-value"
              disabled={isInterest}
              value={isInterest ? '0' : priceText}
              onChange={(v) => { setPriceText(v); setActionError(null); syncAutoGross(qtyText, v, grossManual); }}
              placeholder={t('lightLedger.entries.fieldUnitPricePlaceholder')}
            />
          </div>
          <div>
            <FieldLabel htmlFor={`${idPrefix}-gross`}>{t('lightLedger.entries.fieldGross', { currency })}</FieldLabel>
            <FormInput
              id={`${idPrefix}-gross`}
              mono
              className="money-value"
              disabled={isInterest}
              value={isInterest ? '0' : grossText}
              onChange={(v) => { setGrossText(v); setGrossManual(true); setActionError(null); }}
              placeholder={t('lightLedger.entries.fieldGrossPlaceholder')}
            />
          </div>
          <div>
            <FieldLabel htmlFor={`${idPrefix}-fee`}>{t('lightLedger.entries.fieldFee', { currency })}</FieldLabel>
            <FormInput
              id={`${idPrefix}-fee`}
              mono
              className="money-value"
              disabled={isInterest}
              value={isInterest ? '0' : feeText}
              onChange={(v) => { setFeeText(v); setActionError(null); }}
              placeholder={t('lightLedger.entries.fieldFeePlaceholder')}
            />
          </div>
          {isGold && (
            <div>
              <FieldLabel htmlFor={`${idPrefix}-acct`}>{t('lightLedger.entries.fieldAccount')}</FieldLabel>
              <FormInput id={`${idPrefix}-acct`} value={account} onChange={setAccount} placeholder={t('lightLedger.entries.fieldAccountPlaceholder')} />
            </div>
          )}
          {!isGold && txType === 'vest' && (
            <div>
              <FieldLabel htmlFor={`${idPrefix}-tax`}>{t('lightLedger.entries.fieldTaxShares')}</FieldLabel>
              <FormInput id={`${idPrefix}-tax`} mono className="money-value" value={taxSharesText} onChange={(v) => { setTaxSharesText(v); setActionError(null); }} placeholder={t('lightLedger.entries.fieldTaxSharesPlaceholder')} />
            </div>
          )}
          {!isGold && txType === 'sell' && (
            <div>
              <FieldLabel htmlFor={`${idPrefix}-receipt`}>{t('lightLedger.entries.fieldBankReceipt')}</FieldLabel>
              <FormInput id={`${idPrefix}-receipt`} mono className="money-value" value={bankReceiptText} onChange={(v) => { setBankReceiptText(v); setActionError(null); }} placeholder={t('lightLedger.entries.fieldBankReceiptPlaceholder')} />
            </div>
          )}
        </div>

        {isInterest && <div style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>{t('lightLedger.entries.interestZeroNote')}</div>}

        <div>
          <FieldLabel htmlFor={`${idPrefix}-memo`}>{t('lightLedger.entries.fieldMemo')}</FieldLabel>
          <FormInput id={`${idPrefix}-memo`} value={memo} onChange={setMemo} placeholder={t('lightLedger.entries.fieldMemoPlaceholder')} />
        </div>

        {actionError && (
          <div data-testid="web-ledger-inline-error">
            <Notice tone="danger">{actionError}</Notice>
          </div>
        )}

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          {editingEntry && (
            <ChipBtn type="button" onClick={resetForm} disabled={saving}>{t('lightLedger.entries.cancelEdit')}</ChipBtn>
          )}
          <ActionBtn variant="primary" icon={saving ? 'progress_activity' : 'save'} disabled={saving} onClick={() => void handleSave()}>
            {saving ? t('lightLedger.entries.saving') : editingEntry ? t('lightLedger.entries.update') : t('lightLedger.entries.save')}
          </ActionBtn>
        </div>
      </div>

      {loadError && <Notice tone="danger">{loadError}</Notice>}

      <GoldRsuEntriesTable
        entries={entries}
        loading={loading}
        disabled={saving || deletingId !== null}
        deletingId={deletingId}
        deleteError={deleteError}
        onEdit={startEdit}
        onDelete={(id) => void handleDelete(id)}
      />
    </div>
  );
};
