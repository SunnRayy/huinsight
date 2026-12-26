import React from 'react';
import { useTranslation } from 'react-i18next';
import { InfoTip } from './operations/InfoTip';
import { EMPTY_VALUE } from '../src/utils/formatMoney';
import type { FmtOpts, Money } from '../src/utils/useMoney';

interface MoneyValueProps {
  value: number | null | undefined;
  /** Why the value is unknown (key of `common:money.unknown.*`); unlisted reasons read "Value unknown". */
  reason?: string | null;
  money: Money;
  opts?: FmtOpts;
}

/** One money figure. Unknown is `—` with a reason tooltip, never `¥0`, `$0`, `0` or `NaN` (use-money.md U2.2). */
export const MoneyValue: React.FC<MoneyValueProps> = ({ value, reason, money, opts }) => {
  const { t } = useTranslation('common');
  if (value != null && !Number.isNaN(value)) {
    return <span className="money-value">{money.str(value, opts)}</span>;
  }
  const why = t(`money.unknown.${reason ?? 'generic'}`, { defaultValue: t('money.unknown.generic') });
  return (
    <span data-reason={reason ?? 'unknown'} style={{ display: 'inline-flex', alignItems: 'center', gap: 2 }}>
      {EMPTY_VALUE}
      <InfoTip label={why}>{why}</InfoTip>
    </span>
  );
};
