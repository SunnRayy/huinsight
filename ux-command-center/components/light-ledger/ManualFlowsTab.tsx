/** Dated cash-flow editor for bank wealth / fixed-income / pension assets (Phase 1D Part 1). */
import React, { useCallback, useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import { lightLedgerApi } from '../../src/services/api/lightLedger';
import { servedOf } from '../../src/services/servedCurrency';
import { useMoney, useNativeMoney } from '../../src/utils/useMoney';
import { ActionBtn, ChipBtn, FieldLabel, FormInput, FormSelect, Notice, Pill } from '../operations';
import { typedNumber } from '../valuation/typedNumber';
import { ManualFlowAssetPicker, flowAssetOptions } from './ManualFlowAssetPicker';
import { ManualFlowsSummary } from './ManualFlowsSummary';
import type {
  BeforeAfterImpact,
  ManualFlowCurrency,
  ManualFlowDirection,
  ManualFlowRow,
  ManualFlowsAsset,
  ManualFlowsResponse,
} from './lightLedgerTypes';

interface Props {
  assetId?: string;
  assetName?: string;
  allowAssetSelect?: boolean;
  onChanged?: () => void;
}

const CURRENCIES: ManualFlowCurrency[] = ['CNY', 'USD', 'HKD'];

export const ManualFlowsTab: React.FC<Props> = ({ assetId, allowAssetSelect = false, onChanged }) => {
  const { t } = useTranslation('operations');
  const native = useNativeMoney();
  const idPrefix = useId();

  const [response, setResponse] = useState<ManualFlowsResponse | null>(null);
  const [selectedAssetId, setSelectedAssetId] = useState<string>(assetId ?? '');
  const [customAssetId, setCustomAssetId] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [editingId, setEditingId] = useState<number | null>(null);
  const [flowDate, setFlowDate] = useState<string>('');
  const [direction, setDirection] = useState<ManualFlowDirection>('opening');
  const [amountText, setAmountText] = useState<string>('');
  // What the owner picked by hand (or the row being edited holds); null follows the asset's own currency.
  const [currencyChoice, setCurrencyChoice] = useState<ManualFlowCurrency | null>(null);
  const [memo, setMemo] = useState<string>('');
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [taggingId, setTaggingId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [lastImpact, setLastImpact] = useState<BeforeAfterImpact | null>(null);
  const busy = saving || deletingId !== null || taggingId !== null;

  const money = useMoney(servedOf(response));

  const loadFlows = useCallback(async (targetId?: string, preserveAssetId?: string) => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await lightLedgerApi.getManualFlows(targetId);
      setResponse(res);
      if (preserveAssetId) {
        setSelectedAssetId(preserveAssetId);
        setCustomAssetId('');
      } else if (!targetId && res.assets.length > 0) {
        setSelectedAssetId((prev) => prev || res.assets[0].asset_id);
      }
      setLastImpact(null);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : t('lightLedger.manualFlows.loadError'));
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => {
    setSelectedAssetId(assetId ?? '');
    setCustomAssetId('');
    setEditingId(null);
    setCurrencyChoice(null);
    setAmountText('');
    setMemo('');
    setLastImpact(null);
    setActionError(null);
    void loadFlows(assetId);
  }, [assetId, loadFlows]);

  const effectiveAssetId = assetId ?? (selectedAssetId || customAssetId.trim());
  const assetData: ManualFlowsAsset | null = response?.assets.find((a) => a.asset_id === effectiveAssetId)
    ?? (assetId ? response?.assets[0] ?? null : null);
  const options = flowAssetOptions(response);
  // Never a guess: without a known currency the select stays empty and saving asks for one.
  const currency = currencyChoice ?? options.find((a) => a.asset_id === effectiveAssetId)?.currency ?? '';

  useEffect(() => {
    if (editingId !== null) return;
    setDirection(assetData?.opening ? 'in' : 'opening');
    if (response?.as_of) setFlowDate((prev) => prev || response.as_of);
  }, [assetData?.opening, editingId, response?.as_of]);

  const onAssetSwitched = () => {
    if (editingId !== null) setCurrencyChoice(null);      // it was the edited row's, not the owner's choice
    setEditingId(null);
    setAmountText('');
    setMemo('');
    setLastImpact(null);
    setActionError(null);
  };

  const resetForm = (hasOpening: boolean) => {
    setEditingId(null);
    setCurrencyChoice(null);
    setDirection(hasOpening ? 'in' : 'opening');
    setAmountText('');
    setMemo('');
    setActionError(null);
  };

  const startEdit = (row: ManualFlowRow) => {
    setEditingId(row.id);
    setFlowDate(row.flow_date);
    setDirection(row.direction);
    setAmountText(String(row.amount));
    setCurrencyChoice(row.currency);
    setMemo(row.memo ?? '');
    setActionError(null);
  };

  const handleSave = async () => {
    setActionError(null);
    const target = effectiveAssetId.trim();
    if (!target) {
      setActionError(t('lightLedger.manualFlows.errAssetRequired'));
      return;
    }
    if (!flowDate.trim()) {
      setActionError(t('lightLedger.manualFlows.errDateRequired'));
      return;
    }
    const parsed = typedNumber(amountText);
    if (typeof parsed === 'string') {
      setActionError(t('lightLedger.manualFlows.errInvalidAmount', { value: parsed }));
      return;
    }
    if (parsed === null || parsed <= 0) {
      setActionError(t('lightLedger.manualFlows.errAmountPositive'));
      return;
    }
    if (!currency) {
      setActionError(t('lightLedger.manualFlows.errCurrencyRequired'));
      return;
    }
    setSaving(true);
    try {
      const payload = {
        asset_id: target,
        flow_date: flowDate.trim(),
        direction,
        amount: parsed,
        currency,
        memo: memo.trim() || null,
      };
      const result = editingId !== null
        ? await lightLedgerApi.updateManualFlow(editingId, payload)
        : await lightLedgerApi.createManualFlow(payload);
      resetForm(true);
      await loadFlows(assetId, assetId ? undefined : target);
      if (result.before_after_impact) setLastImpact(result.before_after_impact);
      onChanged?.();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : t('lightLedger.manualFlows.errSaveFailed'));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (flowId: number) => {
    setActionError(null);
    setDeletingId(flowId);
    try {
      await lightLedgerApi.deleteManualFlow(flowId);
      setLastImpact(null);
      if (editingId === flowId) resetForm(Boolean(assetData?.opening));
      await loadFlows(assetId, assetId ? undefined : effectiveAssetId.trim() || undefined);
      onChanged?.();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : t('lightLedger.manualFlows.errDeleteFailed'));
    } finally {
      setDeletingId(null);
    }
  };

  const handleToggleInternalTransfer = async (row: ManualFlowRow) => {
    setActionError(null);
    setTaggingId(row.id);
    try {
      if (row.internal_tag_source === 'flow') {
        await api.untagFlows({ items: [{ source_table: 'manual_asset_flows', source_row_key: String(row.id) }] });
      } else if (row.internal_tag_source === 'month') {
        const key = `fscash:${row.asset_id}|${row.flow_date.slice(0, 7)}`;
        await api.untagFlows({ items: [{ source_table: 'fs_cash_delta', source_row_key: key }] });
      } else {
        await api.tagFlow({ source_table: 'manual_asset_flows', source_row_key: String(row.id), classification: 'internal_transfer' });
      }
      await loadFlows(assetId, assetId ? undefined : effectiveAssetId.trim() || undefined);
      onChanged?.();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : t('lightLedger.manualFlows.errTagFailed'));
    } finally {
      setTaggingId(null);
    }
  };

  const impact = assetData?.before_after_impact ?? lastImpact ?? null;
  const dirLabel = (dir: ManualFlowDirection) =>
    dir === 'opening' ? t('lightLedger.manualFlows.dirOpening')
      : dir === 'in' ? t('lightLedger.manualFlows.dirIn') : t('lightLedger.manualFlows.dirOut');
  const tagLabel = (f: ManualFlowRow) =>
    taggingId === f.id ? t('lightLedger.manualFlows.updatingTag')
      : f.internal_tag_source === 'flow' ? t('lightLedger.manualFlows.untagInternal')
        : f.internal_tag_source === 'month' ? t('lightLedger.manualFlows.untagMonthInternal')
          : t('lightLedger.manualFlows.markInternal');

  if (loading && !response) {
    return <div style={{ padding: '16px 0', fontSize: 12, color: 'var(--color-fg-4)' }}>{t('lightLedger.manualFlows.loading')}</div>;
  }

  return (
    <div data-testid="manual-flows-tab" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {loadError && <Notice tone="danger">{loadError}</Notice>}

      {allowAssetSelect && !assetId && (
        <ManualFlowAssetPicker
          options={options}
          selectedId={selectedAssetId}
          customId={customAssetId}
          loading={loading}
          loadFailed={loadError !== null}
          onSelect={(v) => { setSelectedAssetId(v); setCustomAssetId(''); onAssetSwitched(); }}
          onCustom={(v) => { setCustomAssetId(v); if (v.trim()) setSelectedAssetId(''); onAssetSwitched(); }}
          onRetry={() => void loadFlows()}
        />
      )}

      {assetData && <ManualFlowsSummary assetData={assetData} money={money} impact={impact} />}

      <div style={{ border: '1px solid var(--color-border-soft)', borderRadius: 8, overflowX: 'auto' }}>
        {!assetData || assetData.flows.length === 0 ? (
          <div style={{ padding: 14, fontSize: 12, color: 'var(--color-fg-4)' }}>{t('lightLedger.manualFlows.empty')}</div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--color-border-soft)', textAlign: 'left', color: 'var(--color-fg-4)', fontSize: 10, textTransform: 'uppercase' }}>
                <th style={{ padding: '8px 10px' }}>{t('lightLedger.manualFlows.colDate')}</th>
                <th style={{ padding: '8px 10px' }}>{t('lightLedger.manualFlows.colDirection')}</th>
                <th style={{ padding: '8px 10px', textAlign: 'right' }}>{t('lightLedger.manualFlows.colAmount')}</th>
                <th style={{ padding: '8px 10px' }}>{t('lightLedger.manualFlows.colStatus')}</th>
                <th style={{ padding: '8px 10px' }}>{t('lightLedger.manualFlows.colMemo')}</th>
                <th style={{ padding: '8px 10px', textAlign: 'right' }}>{t('lightLedger.manualFlows.colActions')}</th>
              </tr>
            </thead>
            <tbody>
              {assetData.flows.map((f) => (
                <tr key={f.id} data-testid={`manual-flow-row-${f.id}`} style={{ borderTop: '1px solid var(--color-border-soft)' }}>
                  <td style={{ padding: '7px 10px', fontFamily: 'var(--font-mono)' }}>{f.flow_date}</td>
                  <td style={{ padding: '7px 10px' }}>
                    <Pill tone={f.direction === 'opening' ? 'primary' : f.direction === 'in' ? 'success' : 'warning'}>
                      {dirLabel(f.direction)}
                    </Pill>
                  </td>
                  <td style={{ padding: '7px 10px', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: 600 }}>
                    <span className="money-value">{native(f.amount, f.currency, { decimals: 2 })}</span>
                  </td>
                  <td style={{ padding: '7px 10px' }}>
                    <div style={{ display: 'inline-flex', flexWrap: 'wrap', gap: 4 }}>
                      {f.pending
                        ? <Pill tone="warning">{t('lightLedger.manualFlows.statusPending')}</Pill>
                        : f.counted === false
                          ? <Pill tone="warning">{t('lightLedger.manualFlows.statusNotCounted')}</Pill>
                          : <Pill tone="neutral">{t('lightLedger.manualFlows.statusCounted')}</Pill>}
                      {f.contribution_reason === 'internal_transfer_tag' && (
                        <Pill tone="neutral">{t('lightLedger.manualFlows.statusInternalTransfer')}</Pill>
                      )}
                    </div>
                  </td>
                  <td style={{ padding: '7px 10px', color: 'var(--color-fg-3)' }}>{f.memo ?? '—'}</td>
                  <td style={{ padding: '7px 10px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                    <div style={{ display: 'inline-flex', gap: 6 }}>
                      {f.direction !== 'opening' && f.contribution_reason !== 'superseded_by_reader_ledger' && (
                        <ChipBtn type="button" data-testid={`toggle-internal-${f.id}`} onClick={() => void handleToggleInternalTransfer(f)} disabled={busy}>
                          {tagLabel(f)}
                        </ChipBtn>
                      )}
                      <ChipBtn type="button" onClick={() => startEdit(f)} disabled={busy}>
                        {t('lightLedger.manualFlows.edit')}
                      </ChipBtn>
                      <ChipBtn type="button" data-testid={`delete-flow-${f.id}`} onClick={() => void handleDelete(f.id)} disabled={busy}>
                        {deletingId === f.id ? t('lightLedger.manualFlows.deleting') : t('lightLedger.manualFlows.delete')}
                      </ChipBtn>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {assetData?.flows.some((f) => f.contribution_reason === 'internal_transfer_tag') && (
        <div data-testid="manual-flows-internal-note" style={{ fontSize: 11, color: 'var(--color-fg-4)' }}>
          {t('lightLedger.manualFlows.internalTransferHint')}
        </div>
      )}

      <div style={{
        padding: 12, borderRadius: 8, background: 'var(--color-bg)',
        border: '1px solid var(--color-border-soft)', display: 'flex', flexDirection: 'column', gap: 10,
      }}>
        <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>
          {editingId !== null ? t('lightLedger.manualFlows.formEditTitle') : t('lightLedger.manualFlows.formAddTitle')}
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8 }}>
          <div>
            <FieldLabel htmlFor={`${idPrefix}-date`}>{t('lightLedger.manualFlows.fieldDate')}</FieldLabel>
            <FormInput id={`${idPrefix}-date`} type="date" value={flowDate} onChange={(v) => { setFlowDate(v); setActionError(null); }} />
          </div>
          <div>
            <FieldLabel htmlFor={`${idPrefix}-dir`}>{t('lightLedger.manualFlows.fieldDirection')}</FieldLabel>
            <FormSelect
              id={`${idPrefix}-dir`}
              value={direction}
              onChange={(v) => { setDirection(v as ManualFlowDirection); setActionError(null); }}
              options={[
                { value: 'opening', label: t('lightLedger.manualFlows.dirOpening') },
                { value: 'in', label: t('lightLedger.manualFlows.dirIn') },
                { value: 'out', label: t('lightLedger.manualFlows.dirOut') },
              ]}
            />
          </div>
          <div>
            <FieldLabel htmlFor={`${idPrefix}-amt`}>{t('lightLedger.manualFlows.fieldAmount')}</FieldLabel>
            <FormInput
              id={`${idPrefix}-amt`}
              mono
              className="money-value"
              value={amountText}
              onChange={(v) => { setAmountText(v); setActionError(null); }}
              placeholder={t('lightLedger.manualFlows.fieldAmountPlaceholder')}
            />
          </div>
          <div>
            <FieldLabel htmlFor={`${idPrefix}-ccy`}>{t('lightLedger.manualFlows.fieldCurrency')}</FieldLabel>
            <FormSelect
              id={`${idPrefix}-ccy`}
              value={currency}
              onChange={(v) => { setCurrencyChoice((v || null) as ManualFlowCurrency | null); setActionError(null); }}
              options={[
                ...(currency ? [] : [{ value: '', label: t('lightLedger.manualFlows.currencySelectEmpty') }]),
                ...CURRENCIES.map((c) => ({ value: c, label: c })),
              ]}
            />
          </div>
        </div>
        <div>
          <FieldLabel htmlFor={`${idPrefix}-memo`}>{t('lightLedger.manualFlows.fieldMemo')}</FieldLabel>
          <FormInput id={`${idPrefix}-memo`} value={memo} onChange={setMemo} placeholder={t('lightLedger.manualFlows.fieldMemoPlaceholder')} />
        </div>

        {actionError && (
          <div data-testid="manual-flows-inline-error">
            <Notice tone="danger">{actionError}</Notice>
          </div>
        )}

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          {editingId !== null && (
            <ChipBtn type="button" onClick={() => resetForm(Boolean(assetData?.opening))} disabled={saving}>
              {t('lightLedger.manualFlows.cancelEdit')}
            </ChipBtn>
          )}
          <ActionBtn variant="primary" icon={saving ? 'progress_activity' : 'save'} disabled={saving} onClick={() => void handleSave()}>
            {saving
              ? t('lightLedger.manualFlows.saving')
              : editingId !== null
                ? t('lightLedger.manualFlows.update')
                : t('lightLedger.manualFlows.save')}
          </ActionBtn>
        </div>
      </div>
    </div>
  );
};
