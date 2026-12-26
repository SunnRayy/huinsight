/** Unified 3-tab Light Web Ledger modal hosted from TransactionBrowser (Phase 1D). */
import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { lightLedgerApi } from '../../src/services/api/lightLedger';
import { ChipBtn, ModalShell, Notice } from '../operations';
import { GoldRsuEntryForm } from './GoldRsuEntryForm';
import { ManualFlowsTab } from './ManualFlowsTab';
import type { AuthorityStatusResponse } from './lightLedgerTypes';

type LedgerTab = 'manual' | 'gold' | 'rsu';

interface Props {
  initialTab?: LedgerTab;
  onClose: () => void;
  onChanged: () => void;
  onOpenCutover: () => void;
}

const GOLD_SOURCE = 'Gold_Excel' as const;
const RSU_SOURCE = 'RSU_Excel' as const;

export const LightLedgerModal: React.FC<Props> = ({
  initialTab = 'manual',
  onClose,
  onChanged,
  onOpenCutover,
}) => {
  const { t } = useTranslation('operations');
  const [tab, setTab] = useState<LedgerTab>(initialTab);
  const [authority, setAuthority] = useState<AuthorityStatusResponse | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);

  const loadAuthority = useCallback(async () => {
    setAuthLoading(true);
    setAuthError(null);
    try {
      setAuthority(await lightLedgerApi.getAuthority());
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : t('lightLedger.cutover.loadError'));
    } finally {
      setAuthLoading(false);
    }
  }, [t]);

  useEffect(() => {
    void loadAuthority();
  }, [loadAuthority]);

  const goldAuth = authority?.sources.find((s) => s.source_system === 'Gold_Excel') ?? null;
  const rsuAuth = authority?.sources.find((s) => s.source_system === 'RSU_Excel') ?? null;

  const handleChanged = () => {
    void loadAuthority();
    onChanged();
  };

  const renderAuthorityTab = (sourceSystem: 'Gold_Excel' | 'RSU_Excel') => {
    if (authLoading && !authority) {
      return (
        <div data-testid="authority-loading" style={{ padding: '16px 0', fontSize: 12, color: 'var(--color-fg-4)' }}>
          {t('lightLedger.cutover.loading')}
        </div>
      );
    }
    if (!authority && authError) return null;
    return (
      <GoldRsuEntryForm
        key={sourceSystem}
        sourceSystem={sourceSystem}
        authority={sourceSystem === 'Gold_Excel' ? goldAuth : rsuAuth}
        onChanged={handleChanged}
        onOpenCutover={onOpenCutover}
      />
    );
  };

  return (
    <ModalShell
      title={t('lightLedger.modal.title')}
      subtitle={t('lightLedger.modal.subtitle')}
      width={780}
      closeLabel={t('lightLedger.modal.close')}
      onClose={onClose}
      footer={<ChipBtn type="button" onClick={onClose}>{t('lightLedger.modal.close')}</ChipBtn>}
    >
      <div data-testid="light-ledger-modal" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div role="tablist" style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <ChipBtn type="button" role="tab" aria-selected={tab === 'manual'} primary={tab === 'manual'} onClick={() => setTab('manual')}>
            {t('lightLedger.modal.tabManual')}
          </ChipBtn>
          <ChipBtn type="button" role="tab" aria-selected={tab === 'gold'} primary={tab === 'gold'} onClick={() => setTab('gold')}>
            {t('lightLedger.modal.tabGold')}
          </ChipBtn>
          <ChipBtn type="button" role="tab" aria-selected={tab === 'rsu'} primary={tab === 'rsu'} onClick={() => setTab('rsu')}>
            {t('lightLedger.modal.tabRsu')}
          </ChipBtn>
        </div>

        {authError && <Notice tone="danger">{authError}</Notice>}

        {tab === 'manual' && <ManualFlowsTab allowAssetSelect onChanged={handleChanged} />}
        {tab === 'gold' && renderAuthorityTab(GOLD_SOURCE)}
        {tab === 'rsu' && renderAuthorityTab(RSU_SOURCE)}
      </div>
    </ModalShell>
  );
};
