import React from 'react';
import { useTranslation, Trans } from 'react-i18next';
import { Card, Section } from '../../components/operations';
import type { Money } from '../../src/utils/useMoney';
import { SummaryKpis } from './SummaryKpis';
import type { MonthlyAttributionState } from './useMonthlyAttribution';

/** Summary strip — single-month mode only; /summary is per-month,
 *  not range-aware, so we never sum it client-side across a range. */
export const SummaryStrip: React.FC<{ state: MonthlyAttributionState; summaryMoney: Money }> = ({ state, summaryMoney }) => {
    const { t } = useTranslation('reports');
    const { monthFrom, isRangeActive, rangeCaption, summaryResponse, currentSummary, summaryLoading, summaryError } = state;

    return isRangeActive ? (
        <Card>
            <Section icon="date_range" title={t('monthlyAttribution.rangeMode.title')}>
                <p style={{ margin: 0, fontSize: 12, color: 'var(--color-fg-3)' }}>
                    <Trans
                        t={t}
                        i18nKey="monthlyAttribution.rangeMode.body"
                        values={{ rangeCaption }}
                        components={{ strong: <strong /> }}
                    />
                </p>
            </Section>
        </Card>
    ) : (
        <Card>
            <Section icon="insights" title={t('monthlyAttribution.summaryTitle', { month: monthFrom })}>
                {summaryLoading ? (
                    <div style={{ padding: '16px', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-4)' }}>
                        {t('monthlyAttribution.loadingSummary')}
                    </div>
                ) : summaryError ? (
                    <div style={{ padding: '12px 16px', fontSize: 12, color: 'var(--color-danger)' }}>
                        {summaryError}
                    </div>
                ) : !currentSummary ? (
                    <div data-testid="attribution-summary-empty" style={{ padding: '16px', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-4)' }}>
                        {/* Not computed in this currency: the page's one state, as the waterfall says (B27). */}
                        {summaryResponse?.available === false
                            ? t('money.unknown.not_computed', { ns: 'common' })
                            : t('monthlyAttribution.noSummaryData', { month: monthFrom })}
                    </div>
                ) : (
                    <SummaryKpis currentSummary={currentSummary} summaryResponse={summaryResponse} summaryMoney={summaryMoney} />
                )}
                {!isRangeActive && !summaryLoading && !summaryError && (
                    <p style={{ margin: '10px 2px 0', fontSize: 11, color: 'var(--color-fg-4)' }}>
                        {t('monthlyAttribution.contributionsNote')}
                    </p>
                )}
            </Section>
        </Card>
    );
};
