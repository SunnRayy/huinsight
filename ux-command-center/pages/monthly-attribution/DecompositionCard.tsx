import React, { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Card, ChipBtn, OpsTable, Section, Toolbar } from '../../components/operations';
import type { ColDef } from '../../components/operations';
import { useLanguage } from '../../src/context/useLanguage';
import type { AttributionLevel, AttributionRow } from '../../src/services/api/types';
import { localizedClassName } from '../../src/utils/localizedClassName';
import type { Money } from '../../src/utils/useMoney';
import { buildAttributionColumns } from './attributionColumns';
import { TotalsFooter } from './TotalsFooter';
import type { MonthlyAttributionState } from './useMonthlyAttribution';

/** Roll-up table: level toggle, drill-down breadcrumb, flagged assets, rows, totals. */
export const DecompositionCard: React.FC<{ state: MonthlyAttributionState; monthlyMoney: Money }> = ({ state, monthlyMoney }) => {
    const { t } = useTranslation('reports');
    const { lang } = useLanguage();
    const {
        level, drillTop, drillTopCn, drillSub, drillSubCn, handleLevelToggle, handleRowClick, handleResetDrill,
        monthly, displayRows, loading, error, rangeCaption, recomputing, recomputeError, handleRecompute,
    } = state;

    const LEVEL_LABELS: Record<AttributionLevel, string> = useMemo(() => ({
        top_class: t('monthlyAttribution.levels.topClass'),
        sub_class: t('monthlyAttribution.levels.subClass'),
        asset: t('monthlyAttribution.levels.asset'),
        total: t('monthlyAttribution.levels.total'),
    }), [t]);

    const cols: ColDef<AttributionRow>[] = useMemo(
        () => buildAttributionColumns({ level, levelLabel: LEVEL_LABELS[level], monthlyMoney, lang, t }),
        [level, monthlyMoney, t, LEVEL_LABELS, lang],
    );

    const breadcrumb: string[] = [];
    if (drillTop) breadcrumb.push(localizedClassName(drillTop, drillTopCn, lang));
    if (drillSub) breadcrumb.push(localizedClassName(drillSub, drillSubCn, lang));

    return (
        <Card>
            <Section icon="table_chart" title={t('monthlyAttribution.decomposition.title')}>
                <Toolbar style={{ marginBottom: 16, justifyContent: 'space-between' }}>
                    <div style={{ display: 'flex', gap: 8 }}>
                        <ChipBtn primary={level === 'top_class'} onClick={() => handleLevelToggle('top_class')}>
                            {LEVEL_LABELS.top_class}
                        </ChipBtn>
                        <ChipBtn primary={level === 'sub_class'} onClick={() => handleLevelToggle('sub_class')}>
                            {LEVEL_LABELS.sub_class}
                        </ChipBtn>
                        <ChipBtn primary={level === 'asset'} onClick={() => handleLevelToggle('asset')}>
                            {LEVEL_LABELS.asset}
                        </ChipBtn>
                    </div>
                    {breadcrumb.length > 0 && (
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                            <span style={{ fontSize: 11, color: 'var(--color-fg-4)', fontFamily: 'var(--font-mono)' }}>
                                {breadcrumb.join(' › ')}
                            </span>
                            <ActionBtn icon="undo" variant="secondary" onClick={handleResetDrill}>
                                {t('monthlyAttribution.reset')}
                            </ActionBtn>
                        </div>
                    )}
                </Toolbar>

                {monthly && monthly.dq_flagged_assets.length > 0 && (
                    <div style={{
                        display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12,
                        padding: '8px 12px', background: 'var(--fill-danger-soft)',
                        border: '1px solid color-mix(in srgb, var(--color-danger) 25%, transparent)',
                        borderRadius: 8, fontSize: 12, color: 'var(--color-danger)',
                    }}>
                        <span className="material-symbols-outlined" style={{ fontSize: 14 }}>flag</span>
                        {t('monthlyAttribution.flaggedAssets', { count: monthly.dq_flagged_assets.length, names: monthly.dq_flagged_assets.join(', ') })}
                    </div>
                )}

                {loading ? (
                    <div style={{ padding: '32px', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-4)' }}>
                        {t('monthlyAttribution.decomposition.loading')}
                    </div>
                ) : displayRows.length === 0 ? (
                    <div style={{
                        padding: '32px', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-4)',
                        display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12,
                    }}>
                        <span>
                            {error ? t('monthlyAttribution.decomposition.unableToLoad') : monthly?.available === false ? t('money.unknown.not_computed', { ns: 'common' }) : t('monthlyAttribution.decomposition.noRows', { caption: rangeCaption, level: LEVEL_LABELS[level].toLowerCase() })}
                        </span>
                        <ActionBtn
                            icon="calculate"
                            variant="primary"
                            onClick={handleRecompute}
                            disabled={recomputing}
                        >
                            {recomputing ? t('monthlyAttribution.computing') : t('monthlyAttribution.computeAttribution')}
                        </ActionBtn>
                        {recomputeError && (
                            <span style={{ color: 'var(--color-danger)' }}>{recomputeError}</span>
                        )}
                    </div>
                ) : (
                    <div style={{ overflowX: 'auto' }}>
                        <OpsTable
                            cols={cols}
                            rows={displayRows}
                            rowKey={(r) => r.asset_id ?? r.key}
                            onRowClick={level === 'asset' ? undefined : handleRowClick}
                        />
                    </div>
                )}

                {monthly?.totals && <TotalsFooter monthly={monthly} monthlyMoney={monthlyMoney} />}
            </Section>
        </Card>
    );
};
