import type { TFunction } from 'i18next';
import { Pill } from '../../components/operations';
import type { ColDef } from '../../components/operations';
import type { AttributionLevel, AttributionRow } from '../../src/services/api/types';
import { localizedClassName } from '../../src/utils/localizedClassName';
import type { Money } from '../../src/utils/useMoney';
import { amt, dqText, fmtAmt } from './attributionFormat';

interface AttributionColumnsArgs {
    level: AttributionLevel;
    levelLabel: string;
    monthlyMoney: Money;
    lang: Parameters<typeof localizedClassName>[2];
    t: TFunction<'reports'>;
}

/** Columns of the roll-up table for one level. */
export const buildAttributionColumns = ({ level, levelLabel, monthlyMoney, lang, t }: AttributionColumnsArgs): ColDef<AttributionRow>[] => [
    {
        label: levelLabel,
        key: 'key',
        render: (r) => (
            <div>
                <div style={{ fontWeight: 600, color: 'var(--color-fg-1)' }}>
                    {r.asset_name ?? localizedClassName(r.key, r.key_cn, lang)}
                </div>
                {level === 'asset' && r.asset_id && (
                    <div style={{ fontSize: 10, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-4)' }}>
                        {r.asset_id}
                    </div>
                )}
                {level !== 'top_class' && r.top_class && (
                    <div style={{ fontSize: 10, color: 'var(--color-fg-4)' }}>{localizedClassName(r.top_class, r.top_class_cn, lang)}</div>
                )}
                {level === 'asset' && r.dq_flag && r.dq_reason && (
                    <div style={{ fontSize: 10, color: 'var(--color-fg-4)', marginTop: 3, maxWidth: 280, lineHeight: 1.4 }}>
                        {dqText(t, r)}
                    </div>
                )}
            </div>
        ),
    },
    { label: t('monthlyAttribution.columns.mvEnd', { currency: monthlyMoney.currency }), align: 'right', mono: true, render: (r) => amt(monthlyMoney, r.mv_end, r.unknown_reason, { compact: true }) },
    {
        label: t('monthlyAttribution.columns.delta'), align: 'right', mono: true,
        render: (r) => r.delta == null ? amt(monthlyMoney, null, r.unknown_reason) : (
            <span className="money-value" style={{ color: r.delta >= 0 ? 'var(--color-success)' : 'var(--color-danger)', fontWeight: 600 }}>
                {fmtAmt(monthlyMoney, r.delta, { compact: true, signed: true })}
            </span>
        ),
    },
    { label: t('monthlyAttribution.effects.price'), align: 'right', mono: true, render: (r) => amt(monthlyMoney, r.price_effect, r.unknown_reason, { compact: true, signed: true }) },
    {
        label: t('monthlyAttribution.effects.fx'), align: 'right', mono: true,
        render: (r) => r.unknown_reason ? amt(monthlyMoney, null, r.unknown_reason) : r.fx_effect == null ? (
            <span title={t('monthlyAttribution.fxNotSeparatedHint')} data-testid="fx-not-separated" style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--color-fg-4)', whiteSpace: 'nowrap' }}>
                {t('monthlyAttribution.fxNotSeparated')}
            </span>
        ) : amt(monthlyMoney, r.fx_effect, null, { compact: true, signed: true }),
    },
    { label: t('monthlyAttribution.effects.trade'), align: 'right', mono: true, render: (r) => amt(monthlyMoney, r.trade_effect, r.unknown_reason, { compact: true, signed: true }) },
    { label: t('monthlyAttribution.effects.transfer'), align: 'right', mono: true, render: (r) => amt(monthlyMoney, r.transfer_effect, r.unknown_reason, { compact: true, signed: true }) },
    { label: t('monthlyAttribution.effects.income'), align: 'right', mono: true, render: (r) => amt(monthlyMoney, r.income_effect, r.unknown_reason, { compact: true, signed: true }) },
    { label: t('monthlyAttribution.effects.residual'), align: 'right', mono: true, render: (r) => amt(monthlyMoney, r.residual, r.unknown_reason, { compact: true, signed: true }) },
    {
        label: t('monthlyAttribution.columns.dq'), align: 'center',
        render: (r) => r.dq_flag ? (
            <span title={dqText(t, r)}>
                <Pill tone="danger">{t('monthlyAttribution.flagged')}</Pill>
            </span>
        ) : null,
    },
];
