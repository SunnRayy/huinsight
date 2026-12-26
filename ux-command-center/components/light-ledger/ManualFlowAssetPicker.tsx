/** Asset selector for ManualFlowsTab: every asset a flow can be recorded for, plus an ID field for one not listed. */
import React, { useId } from 'react';
import { useTranslation } from 'react-i18next';
import { ChipBtn, FieldLabel, FormInput, FormSelect } from '../operations';
import type { EligibleFlowAsset, ManualFlowsResponse } from './lightLedgerTypes';

/** The eligible assets, then any with recorded flows that no longer take new ones (their history stays readable). */
export function flowAssetOptions(response: ManualFlowsResponse | null): EligibleFlowAsset[] {
  const eligible = response?.eligible_assets ?? [];
  const listed = new Set(eligible.map((a) => a.asset_id));
  const others = (response?.assets ?? [])
    .filter((a) => !listed.has(a.asset_id))
    .map(({ asset_id, asset_name, currency }) => ({ asset_id, asset_name, currency: currency ?? null }));
  return [...eligible, ...others];
}

interface Props {
  options: EligibleFlowAsset[];
  selectedId: string;
  customId: string;
  loading: boolean;
  loadFailed: boolean;
  onSelect: (assetId: string) => void;
  onCustom: (assetId: string) => void;
  onRetry: () => void;
}

export const ManualFlowAssetPicker: React.FC<Props> = ({
  options, selectedId, customId, loading, loadFailed, onSelect, onCustom, onRetry,
}) => {
  const { t } = useTranslation('operations');
  const idPrefix = useId();
  const empty = !loading && !loadFailed && options.length === 0;

  return (
    <div>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
        <div>
          <FieldLabel htmlFor={`${idPrefix}-select`}>{t('lightLedger.manualFlows.assetSelectLabel')}</FieldLabel>
          <FormSelect
            id={`${idPrefix}-select`}
            value={selectedId}
            onChange={onSelect}
            options={[
              { value: '', label: t('lightLedger.manualFlows.assetSelectEmpty') },
              ...options.map((a) => ({
                value: a.asset_id,
                label: a.asset_name ? `${a.asset_name} (${a.asset_id})` : a.asset_id,
              })),
            ]}
          />
        </div>
        <div>
          <FieldLabel htmlFor={`${idPrefix}-custom`}>{t('lightLedger.manualFlows.assetCustomLabel')}</FieldLabel>
          <FormInput
            id={`${idPrefix}-custom`}
            mono
            value={customId}
            onChange={onCustom}
            placeholder={t('lightLedger.manualFlows.assetPlaceholder')}
          />
        </div>
      </div>
      {empty && (
        <div data-testid="manual-flows-no-assets" style={{ marginTop: 6, fontSize: 11, color: 'var(--color-fg-4)' }}>
          {t('lightLedger.manualFlows.assetListEmpty')}
        </div>
      )}
      {loadFailed && (
        <div style={{ marginTop: 6 }}>
          <ChipBtn type="button" icon="refresh" disabled={loading} onClick={onRetry}>
            {t('lightLedger.manualFlows.retry')}
          </ChipBtn>
        </div>
      )}
    </div>
  );
};
