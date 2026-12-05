import React from 'react';
import { useTranslation } from 'react-i18next';
import { InfoTip } from './operations/InfoTip';
import { EMPTY_VALUE } from '../src/utils/formatMoney';

/** Reason text for an unknown figure (`common:money.unknown.*`), same keys as MoneyValue. */
export function useUnknownWhy(reason?: string | null): string {
  const { t } = useTranslation('common');
  return t(`money.unknown.${reason ?? 'generic'}`, { defaultValue: t('money.unknown.generic') });
}

/** A percentage that may be unknown: `—` with a reason tooltip, never 0 and never a crash. */
export const UnknownPct: React.FC<{
  value: number | null | undefined;
  reason?: string | null;
  digits?: number;
  signed?: boolean;
}> = ({ value, reason, digits = 1, signed = false }) => {
  const why = useUnknownWhy(reason);
  if (value != null && !Number.isNaN(value)) {
    return <>{`${signed && value > 0 ? '+' : ''}${value.toFixed(digits)}%`}</>;
  }
  return (
    <span data-reason={reason ?? 'unknown'} style={{ display: 'inline-flex', alignItems: 'center', gap: 2 }}>
      {EMPTY_VALUE}
      <InfoTip label={why}>{why}</InfoTip>
    </span>
  );
};
