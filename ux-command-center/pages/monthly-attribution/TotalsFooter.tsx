import React from 'react';
import { useTranslation, Trans } from 'react-i18next';
import type { AttributionMonthlyResponse } from '../../src/services/api/types';
import type { Money } from '../../src/utils/useMoney';
import { fmtAmt } from './attributionFormat';

/** Totals line under the roll-up table. */
export const TotalsFooter: React.FC<{ monthly: AttributionMonthlyResponse; monthlyMoney: Money }> = ({ monthly, monthlyMoney }) => {
    const { t } = useTranslation('reports');
    return (
        <div style={{
            display: 'flex', justifyContent: 'flex-end', gap: 20,
            marginTop: 14, paddingTop: 14, borderTop: '1px solid var(--color-border-soft)',
            fontSize: 11, color: 'var(--color-fg-3)', fontFamily: 'var(--font-mono)',
        }}>
            <span className="money-value">
                <Trans
                    t={t}
                    i18nKey="monthlyAttribution.footer.totalsDelta"
                    values={{ value: fmtAmt(monthlyMoney, monthly.totals?.delta, { compact: true, signed: true }) }}
                    components={{ strong: <strong /> }}
                />
            </span>
            <span className="money-value">{t('monthlyAttribution.footer.price', { value: fmtAmt(monthlyMoney, monthly.totals?.price_effect, { compact: true, signed: true }) })}</span>
            <span className="money-value" title={monthly.totals?.fx_effect == null ? t('monthlyAttribution.fxNotSeparatedHint') : undefined}>
                {monthly.totals?.fx_effect == null
                    ? t('monthlyAttribution.footer.fxNotSeparated')
                    : t('monthlyAttribution.footer.fx', { value: fmtAmt(monthlyMoney, monthly.totals?.fx_effect, { compact: true, signed: true }) })}
            </span>
            <span className="money-value">{t('monthlyAttribution.footer.trade', { value: fmtAmt(monthlyMoney, monthly.totals?.trade_effect, { compact: true, signed: true }) })}</span>
            <span className="money-value">{t('monthlyAttribution.footer.transfer', { value: fmtAmt(monthlyMoney, monthly.totals?.transfer_effect, { compact: true, signed: true }) })}</span>
            <span className="money-value">{t('monthlyAttribution.footer.income', { value: fmtAmt(monthlyMoney, monthly.totals?.income_effect, { compact: true, signed: true }) })}</span>
            <span className="money-value">{t('monthlyAttribution.footer.residual', { value: fmtAmt(monthlyMoney, monthly.totals?.residual, { compact: true, signed: true }) })}</span>
        </div>
    );
};
