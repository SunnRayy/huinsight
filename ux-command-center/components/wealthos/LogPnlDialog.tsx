// Owner-logged Cash Flows (Phase 1D) & Legacy Cumulative P&L (V86) dialog for bank-bought assets.
// Contracts: docs/api-specs/light-web-ledger.md, docs/api-specs/manual-pnl.md
import React, { useEffect, useId, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { manualPnlApi, ManualPnL } from '../../src/services/api';
import { ActionBtn, ChipBtn, FieldLabel, FormInput, ModalShell, Notice } from '../operations';
import { typedNumber } from '../valuation/typedNumber';
import { ManualFlowsTab } from '../light-ledger/ManualFlowsTab';

interface Props {
  assetId: string;
  assetName: string;
  /** Existing V86 cumulative override, if any — null means none recorded. */
  existing: ManualPnL | null;
  onClose: () => void;
  /** Called after a successful save/clear/flow mutation so the caller can refetch. */
  onSaved: () => void;
}

type DialogTab = 'flows' | 'legacy';

export const LogPnlDialog: React.FC<Props> = ({ assetId, assetName, existing, onClose, onSaved }) => {
  const { t } = useTranslation('portfolio');
  const idPrefix = useId();
  const [tab, setTab] = useState<DialogTab>('flows');
  const [cost, setCost] = useState('');
  const [realized, setRealized] = useState('');
  const [asOf, setAsOf] = useState('');
  const [memo, setMemo] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setCost(existing?.cost_basis_cny != null ? String(existing.cost_basis_cny) : '');
    setRealized(existing?.realized_pnl_cny != null ? String(existing.realized_pnl_cny) : '');
    setAsOf(existing?.as_of_date ?? '');
    setMemo(existing?.memo ?? '');
  }, [existing]);

  const costAffectsUnrealized = existing?.cost_affects_unrealized ?? true;

  const handleSave = async () => {
    const costValue = typedNumber(cost);
    const realizedValue = typedNumber(realized);
    if (typeof costValue === 'string' || typeof realizedValue === 'string') {
      setError(t('wealthOS.logPnlDialog.errorNotNumbers'));
      return;
    }
    if (costValue === null && realizedValue === null) {
      setError(t('wealthOS.logPnlDialog.errorNeitherFigure'));
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await manualPnlApi.saveManualPnl(assetId, {
        cost_basis_cny: costValue,
        realized_pnl_cny: realizedValue,
        as_of_date: asOf.trim() === '' ? null : asOf.trim(),
        memo: memo.trim() === '' ? null : memo.trim(),
      });
      onSaved();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : t('wealthOS.logPnlDialog.errorSaveFailed'));
    } finally {
      setSaving(false);
    }
  };

  const handleClear = async () => {
    setSaving(true);
    setError(null);
    try {
      await manualPnlApi.deleteManualPnl(assetId);
      onSaved();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : t('wealthOS.logPnlDialog.errorClearFailed'));
    } finally {
      setSaving(false);
    }
  };

  const footer = tab === 'legacy' ? (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', width: '100%' }}>
      <div>
        {existing && (
          <ActionBtn danger disabled={saving} onClick={() => void handleClear()}>
            {t('wealthOS.logPnlDialog.clear')}
          </ActionBtn>
        )}
      </div>
      <div style={{ display: 'flex', gap: 8 }}>
        <ChipBtn type="button" disabled={saving} onClick={onClose}>
          {t('wealthOS.logPnlDialog.cancel')}
        </ChipBtn>
        <ActionBtn variant="primary" disabled={saving} onClick={() => void handleSave()}>
          {saving ? t('wealthOS.logPnlDialog.saving') : t('wealthOS.logPnlDialog.save')}
        </ActionBtn>
      </div>
    </div>
  ) : (
    <ChipBtn type="button" onClick={onClose}>{t('wealthOS.logPnlDialog.close')}</ChipBtn>
  );

  return (
    <div data-testid="log-pnl-backdrop">
      <ModalShell
        title={t('wealthOS.logPnlDialog.modalTitle')}
        subtitle={`${assetName} · ${assetId}`}
        width={720}
        closeLabel={t('wealthOS.logPnlDialog.close')}
        onClose={() => { if (!saving) onClose(); }}
        footer={footer}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div role="tablist" style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <ChipBtn
              type="button"
              role="tab"
              data-testid="log-pnl-tab-flows"
              aria-selected={tab === 'flows'}
              primary={tab === 'flows'}
              onClick={() => { setError(null); setTab('flows'); }}
            >
              {t('wealthOS.logPnlDialog.tabCashFlows')}
            </ChipBtn>
            <ChipBtn
              type="button"
              role="tab"
              data-testid="log-pnl-tab-legacy"
              aria-selected={tab === 'legacy'}
              primary={tab === 'legacy'}
              onClick={() => { setError(null); setTab('legacy'); }}
            >
              {t('wealthOS.logPnlDialog.tabLegacy')}
            </ChipBtn>
          </div>

          {tab === 'flows' ? (
            <ManualFlowsTab assetId={assetId} assetName={assetName} onChanged={onSaved} />
          ) : (
            <div data-testid="log-pnl-legacy-tab" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              {existing?.superseded_by_flows && (
                <div data-testid="log-pnl-superseded-by-flows">
                  <Notice tone="info">{t('wealthOS.logPnlDialog.supersededByFlowsWarning')}</Notice>
                </div>
              )}

              {existing?.superseded && (
                <Notice tone="warning">{t('wealthOS.logPnlDialog.supersededWarning')}</Notice>
              )}

              <p style={{ margin: 0, fontSize: 12, color: 'var(--color-fg-3)', lineHeight: 1.5 }}>
                <Trans t={t} i18nKey="wealthOS.logPnlDialog.intro" components={{ strong: <strong /> }} />
              </p>

              <div>
                <FieldLabel htmlFor={`${idPrefix}-cost`}>{t('wealthOS.logPnlDialog.costLabel')}</FieldLabel>
                <FormInput
                  id={`${idPrefix}-cost`}
                  mono
                  className="money-value"
                  value={cost}
                  onChange={(v) => { setCost(v); setError(null); }}
                  placeholder={t('wealthOS.logPnlDialog.costPlaceholder')}
                />
                <p style={{ margin: '4px 0 0', fontSize: 11, color: 'var(--color-fg-4)' }}>
                  {costAffectsUnrealized
                    ? t('wealthOS.logPnlDialog.unrealizedHint')
                    : t('wealthOS.logPnlDialog.cashEquivalentHint')}
                </p>
              </div>

              <div>
                <FieldLabel htmlFor={`${idPrefix}-profit`}>{t('wealthOS.logPnlDialog.profitLabel')}</FieldLabel>
                <FormInput
                  id={`${idPrefix}-profit`}
                  mono
                  className="money-value"
                  value={realized}
                  onChange={(v) => { setRealized(v); setError(null); }}
                  placeholder={t('wealthOS.logPnlDialog.profitPlaceholder')}
                />
                <p style={{ margin: '4px 0 0', fontSize: 11, color: 'var(--color-fg-4)' }}>
                  {t('wealthOS.logPnlDialog.profitHint')}
                </p>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <div>
                  <FieldLabel htmlFor={`${idPrefix}-asof`}>{t('wealthOS.logPnlDialog.asOfLabel')}</FieldLabel>
                  <FormInput id={`${idPrefix}-asof`} type="date" value={asOf} onChange={setAsOf} />
                </div>
                <div>
                  <FieldLabel htmlFor={`${idPrefix}-memo`}>{t('wealthOS.logPnlDialog.noteLabel')}</FieldLabel>
                  <FormInput
                    id={`${idPrefix}-memo`}
                    value={memo}
                    onChange={setMemo}
                    placeholder={t('wealthOS.logPnlDialog.notePlaceholder')}
                  />
                </div>
              </div>

              {existing?.value_looks_stale && (
                <Notice tone="warning">
                  <Trans
                    t={t}
                    i18nKey="wealthOS.logPnlDialog.staleWarning"
                    values={{
                      marketValueAtLog: existing.market_value_at_log?.toLocaleString(),
                      currentMarketValue: existing.current_market_value?.toLocaleString(),
                      sign: existing.value_move_pct != null && existing.value_move_pct > 0 ? '+' : '',
                      pct: existing.value_move_pct,
                    }}
                    components={{
                      strong1: <strong className="money-value" />,
                      strong2: <strong className="money-value" />,
                    }}
                  />
                </Notice>
              )}

              {error && (
                <div data-testid="log-pnl-inline-error">
                  <Notice tone="danger">{error}</Notice>
                </div>
              )}
            </div>
          )}
        </div>
      </ModalShell>
    </div>
  );
};
