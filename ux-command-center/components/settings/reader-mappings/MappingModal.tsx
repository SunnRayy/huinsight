import React from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, ModalShell } from '../../operations';
import { getSaveGate, modalTitle } from './mappingForm';
import { MappingFormFields } from './MappingFormFields';
import type { ReaderMappingsState } from './useReaderMappings';

/** Add / Edit modal */
export const MappingModal: React.FC<{ reader: string; state: ReaderMappingsState }> = ({ reader, state }) => {
  const { t } = useTranslation('system');
  const { kind, modalMode, form, formError, saving, closeModal, handleSave } = state;
  const saveGate = getSaveGate(kind, modalMode, form, t);

  return (
    <ModalShell
      title={`${modalMode === 'add' ? t('readerMappingsPanel.action.add') : t('readerMappingsPanel.action.edit')} ${modalTitle(kind, t)}`}
      subtitle={reader}
      onClose={closeModal}
      footer={
        <>
          <ActionBtn variant="secondary" onClick={closeModal}>{t('readerMappingsPanel.action.cancel')}</ActionBtn>
          <ActionBtn variant="primary" onClick={handleSave} disabled={saving || saveGate.blocked}>
            {saving ? t('readerMappingsPanel.action.saving') : t('readerMappingsPanel.action.save')}
          </ActionBtn>
        </>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <MappingFormFields reader={reader} state={state} />

        {formError && (
          <div style={{ fontSize: 11, color: 'var(--color-danger)' }}>{formError}</div>
        )}
      </div>
    </ModalShell>
  );
};
