import React from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { ActionBtn, ModalShell } from '../../operations';
import type { ReaderMappingsState } from './useReaderMappings';

/** Archive -> deactivate-asset follow-up — fs_column only */
export const DeactivateAssetModal: React.FC<{ state: ReaderMappingsState }> = ({ state }) => {
  const { t } = useTranslation('system');
  const { deactivatePrompt, deactivating, deactivateError, closeDeactivatePrompt, handleDeactivateConfirm } = state;
  if (!deactivatePrompt) return null;

  return (
    <ModalShell
      title={t('readerMappingsPanel.deactivatePrompt.title')}
      subtitle={deactivatePrompt.assetId}
      onClose={closeDeactivatePrompt}
      footer={
        <>
          <ActionBtn variant="secondary" onClick={closeDeactivatePrompt} disabled={deactivating}>
            {t('readerMappingsPanel.action.keepHistory')}
          </ActionBtn>
          <ActionBtn variant="primary" onClick={handleDeactivateConfirm} disabled={deactivating}>
            {deactivating ? t('readerMappingsPanel.action.deactivating') : t('readerMappingsPanel.action.deactivateAsset')}
          </ActionBtn>
        </>
      }
    >
      <p style={{ fontSize: 12, color: 'var(--color-fg-2)', lineHeight: 1.5, margin: 0 }}>
        <Trans
          t={t}
          i18nKey="readerMappingsPanel.deactivatePrompt.body"
          values={{ mapKey: deactivatePrompt.mapping.map_key, assetId: deactivatePrompt.assetId }}
          components={{ code: <code />, b: <b /> }}
        />
      </p>
      {deactivateError && (
        <div style={{ marginTop: 10, fontSize: 11, color: 'var(--color-danger)' }}>{deactivateError}</div>
      )}
    </ModalShell>
  );
};
