import React, { useMemo } from 'react';
import { useTranslation, Trans } from 'react-i18next';
import {
    BarChart, Bar, Cell, LabelList, XAxis, YAxis, Tooltip, ResponsiveContainer,
} from 'recharts';
import { Card, Section } from '../../components/operations';
import type { AttributionMonthlyResponse } from '../../src/services/api/types';
import type { Money } from '../../src/utils/useMoney';
import { fmtDisplayVal } from './attributionFormat';

type WaterfallKind = 'anchor' | 'increase' | 'decrease';

interface WaterfallDatum {
    name: string;
    /** Invisible base segment (transparent) — the standard Recharts
     *  stacked-bar waterfall technique. */
    base: number;
    /** Visible segment height (always >= 0). */
    value: number;
    /** Signed underlying amount, as served, for tooltip/label display. */
    raw: number;
    kind: WaterfallKind;
}

const waterfallBarColor = (kind: WaterfallKind): string =>
    kind === 'increase' ? 'var(--color-success)' : kind === 'decrease' ? 'var(--color-danger)' : 'var(--color-fg-4)';

// Custom tooltip content — formats in the served currency. Recharts wraps custom content in
// .recharts-tooltip-wrapper, which the demo-mode CSS already blurs.
const WaterfallTooltipContent = ({ active, payload, money }: { active?: boolean; payload?: Array<{ payload: WaterfallDatum }>; money: Money }) => {
    if (!active || !payload || payload.length === 0) return null;
    const d = payload[0].payload;
    return (
        <div style={{
            background: 'var(--color-card)', border: '1px solid var(--color-border)',
            borderRadius: 8, padding: '8px 12px', fontSize: 12, boxShadow: 'var(--shadow-md)',
        }}>
            <div style={{ fontWeight: 700, color: 'var(--color-fg-1)', marginBottom: 4 }}>{d.name}</div>
            <div style={{ fontFamily: 'var(--font-mono)', color: waterfallBarColor(d.kind) }}>
                {money.str(d.raw, { signed: d.kind !== 'anchor', signStyle: 'prefix' })}
            </div>
        </div>
    );
};

interface WaterfallCardProps {
    monthly: AttributionMonthlyResponse | null;
    monthlyMoney: Money;
    loading: boolean;
    rangeCaption: string;
}

/** Waterfall chart — Start → Price → Trade → Transfer → Income →
 *  Residual → End, for the current level's totals (never the
 *  drilled-down subset). */
export const WaterfallCard: React.FC<WaterfallCardProps> = ({ monthly, monthlyMoney, loading, rangeCaption }) => {
    const { t } = useTranslation('reports');

    // ── Waterfall chart data (Item 3) — current level's TOTALS, never the
    //    drilled-down subset, so it always reads "the whole month/range". ────

    // The bars are the served values. A "not separated" currency effect (null) has no bar: its move is
    // inside the price bar, and the chart notes it. A start value or an effect unknown in the served
    // currency leaves no chart at all (never a 0 bar); the other bars then could not add up to the end.
    const waterfallFxUnknown = !!monthly?.totals && monthly.totals.fx_effect == null;
    const waterfallData = useMemo<WaterfallDatum[]>(() => {
        const totals = monthly?.totals;
        if (!monthly || !totals) return [];
        const rows = monthly.rows ?? [];
        const startValues = rows.map(r => r.mv_start);
        const effects: Array<[string, number | null]> = [
            [t('monthlyAttribution.effects.price'), totals.price_effect],
            ...(totals.fx_effect == null ? [] : [[t('monthlyAttribution.effects.fx'), totals.fx_effect] as [string, number | null]]),
            [t('monthlyAttribution.effects.trade'), totals.trade_effect],
            [t('monthlyAttribution.effects.transfer'), totals.transfer_effect],
            [t('monthlyAttribution.effects.income'), totals.income_effect],
            [t('monthlyAttribution.effects.residual'), totals.residual],
        ];
        if (startValues.some(v => v == null) || effects.some(([, v]) => v == null)) return [];
        const mvStartTotal = startValues.reduce<number>((sum, v) => sum + (v as number), 0);
        const data: WaterfallDatum[] = [
            { name: t('monthlyAttribution.effects.start'), base: 0, value: mvStartTotal, raw: mvStartTotal, kind: 'anchor' },
        ];
        let running = mvStartTotal;
        effects.forEach(([name, v]) => {
            const val = v as number;
            const base = val >= 0 ? running : running + val;
            data.push({ name, base, value: Math.abs(val), raw: val, kind: val >= 0 ? 'increase' : 'decrease' });
            running += val;
        });
        data.push({ name: t('monthlyAttribution.effects.end'), base: 0, value: running, raw: running, kind: 'anchor' });
        return data;
    }, [monthly, t]);

    return (
        <Card>
            <Section icon="waterfall_chart" title={t('monthlyAttribution.waterfall.title')} right={
                <span style={{ fontSize: 11, color: 'var(--color-fg-4)', fontFamily: 'var(--font-mono)' }}>{rangeCaption}</span>
            }>
                <div style={{ fontSize: 11, color: 'var(--color-fg-4)', marginBottom: 8 }}>
                    <Trans
                        t={t}
                        i18nKey="monthlyAttribution.waterfall.description"
                        components={{ strong: <strong /> }}
                    />
                </div>
                {loading ? (
                    <div style={{ padding: '32px', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-4)' }}>
                        {t('monthlyAttribution.waterfall.loading')}
                    </div>
                ) : waterfallData.length === 0 ? (
                    <div style={{ padding: '32px', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-4)' }}>
                        {monthly?.available === false
                            ? t('money.unknown.not_computed', { ns: 'common' })
                            : monthly?.totals?.unknown_reason
                                ? t(`money.unknown.${monthly.totals.unknown_reason}`, { ns: 'common' })
                                : t('monthlyAttribution.waterfall.noData')}
                    </div>
                ) : (
                    <div style={{ height: 320 }}>
                        <ResponsiveContainer width="100%" height="100%">
                            <BarChart data={waterfallData} margin={{ top: 24, right: 16, left: 8, bottom: 0 }} barCategoryGap={2}>
                                <XAxis dataKey="name" tick={{ fontSize: 11, fill: 'var(--color-fg-4)' }} tickLine={false} axisLine={{ stroke: 'var(--color-border)' }} />
                                <YAxis tickFormatter={(v: number) => monthlyMoney.axis(v)} tick={{ fontSize: 10 }} width={64} tickLine={false} axisLine={false} />
                                <Tooltip content={<WaterfallTooltipContent money={monthlyMoney} />} cursor={{ fill: 'var(--color-border-soft)' }} />
                                <Bar dataKey="base" stackId="wf" fill="transparent" isAnimationActive={false} />
                                <Bar dataKey="value" stackId="wf" radius={[2, 2, 2, 2]} isAnimationActive={false} maxBarSize={72}>
                                    {waterfallData.map((d, i) => (
                                        <Cell key={i} fill={waterfallBarColor(d.kind)} />
                                    ))}
                                    <LabelList
                                        dataKey="value"
                                        content={(props: unknown) => {
                                            const { x, y, width, index } = props as { x: number; y: number; width: number; index: number };
                                            if (width == null || width < 20) return null;
                                            const d = waterfallData[index];
                                            if (!d) return null;
                                            const label = fmtDisplayVal(monthlyMoney.symbol, d.raw, { compact: true, signed: d.kind !== 'anchor' });
                                            return (
                                                <text
                                                    x={x + width / 2}
                                                    y={y - 6}
                                                    textAnchor="middle"
                                                    className="money-value"
                                                    fontSize={10}
                                                    fontFamily="var(--font-mono)"
                                                    fill="var(--color-fg-3)"
                                                >
                                                    {label}
                                                </text>
                                            );
                                        }}
                                    />
                                </Bar>
                            </BarChart>
                        </ResponsiveContainer>
                    </div>
                )}
                {!loading && waterfallData.length > 0 && waterfallFxUnknown && (
                    <div data-testid="waterfall-fx-not-separated" title={t('monthlyAttribution.fxNotSeparatedHint')} style={{ marginTop: 8, fontSize: 11, color: 'var(--color-fg-4)' }}>
                        {t('monthlyAttribution.effects.fx')}: {t('monthlyAttribution.fxNotSeparated')}
                    </div>
                )}
            </Section>
        </Card>
    );
};
