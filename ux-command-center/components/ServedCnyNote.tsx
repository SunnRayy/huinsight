import React from 'react';
import { useTranslation } from 'react-i18next';
import type { Served } from '../src/services/servedCurrency';
import { Notice } from './operations';

/**
 * "Shown in CNY: <reason>" when USD was requested but the block came back in CNY
 * (use-money.md U6.3). Nothing is rendered when the request and the response agree.
 * The reason is known only for object bodies; an array body gets the generic wording.
 */
export const ServedCnyNote: React.FC<{ served: Served; style?: React.CSSProperties }> = ({ served, style }) => {
  const { t } = useTranslation('common');
  if (served.requested !== 'USD' || served.currency !== 'CNY') return null;
  const reason = served.reason === 'rate_unavailable'
    ? t('money.unknown.rate_unavailable')
    : served.reason === 'endpoint_not_converted' ? t('money.endpointNotConverted') : '';
  return <div data-testid="served-cny-note" style={style}><Notice tone="info">{t('money.servedCny', { reason }).trim()}</Notice></div>;
};
