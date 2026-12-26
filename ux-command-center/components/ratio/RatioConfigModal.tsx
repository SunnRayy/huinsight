/** Modal wrapper for configuring emergency fund denominator & ratio groups from Compass. */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, ModalShell } from '../operations';
import { RatioEditorBody } from './RatioEditorBody';

interface Props {
  onClose: () => void;
  onChanged: () => void;
}

export function RatioConfigModal({ onClose, onChanged }: Props) {
  const { t } = useTranslation('reports');
  return (
    <ModalShell
      title={t('ratio.modalTitle')}
      subtitle={t('ratio.modalSub')}
      width={680}
      closeLabel={t('ratio.close')}
      onClose={onClose}
      footer={<ActionBtn onClick={onClose}>{t('ratio.close')}</ActionBtn>}
    >
      <RatioEditorBody onChanged={onChanged} />
    </ModalShell>
  );
}
