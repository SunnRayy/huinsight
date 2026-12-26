import React from 'react';
import { useTranslation } from 'react-i18next';
import { OpsKpi } from '../../components/operations';
import type { AttributionSummaryMonth, AttributionSummaryResponse } from '../../src/services/api/types';
import { formatPercent } from '../../src/utils/formatMoney';
import type { Money } from '../../src/utils/useMoney';
import { amt, fmtAmt } from './attributionFormat';
import { MoneyKpi } from './MoneyKpi';

interface SummaryKpisProps {
    currentSummary: AttributionSummaryMonth;
    /** Full response — needed for the response-level trailing-12m fields. */
    summaryResponse: AttributionSummaryResponse | null;
    summaryMoney: Money;
}

// Program BIL / WS-2: fraction-based (0-1) local fmtPct → delegates to
// formatMoney.ts's formatPercent (one of WS-1's ~6 flagged definitions).
const fmtPctVal = (n: number | null | undefined): string =>
    formatPercent(n == null ? null : n * 100, { signed: false, signStyle: 'inline', digits: 1 });

/** The month's KPI tiles: price / fx / flows / income split, then the trailing-12m savings numbers. */
export const SummaryKpis: React.FC<SummaryKpisProps> = ({ currentSummary, summaryResponse, summaryMoney }) => {
    const { t } = useTranslation('reports');
    return (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 12 }}>
            <MoneyKpi
                label={t('monthlyAttribution.kpi.totalDelta')}
                value={amt(summaryMoney, currentSummary.delta, currentSummary.unknown_reason, { compact: true, signed: true })}
                accent={currentSummary.delta == null ? undefined : currentSummary.delta >= 0 ? 'var(--color-success)' : 'var(--color-danger)'}
                icon="trending_up"
            />
            <MoneyKpi label={t('monthlyAttribution.kpi.priceEffect')} value={amt(summaryMoney, currentSummary.price_effect, currentSummary.unknown_reason, { compact: true, signed: true })} icon="show_chart" />
            <div style={{ display: 'grid' }} title={currentSummary.fx_effect == null ? t('monthlyAttribution.fxNotSeparatedHint') : undefined}>
                <MoneyKpi
                    label={t('monthlyAttribution.kpi.fxEffect')}
                    value={currentSummary.unknown_reason
                        ? amt(summaryMoney, null, currentSummary.unknown_reason)
                        : currentSummary.fx_effect == null ? '—' : amt(summaryMoney, currentSummary.fx_effect, null, { compact: true, signed: true })}
                    sub={currentSummary.fx_effect == null && !currentSummary.unknown_reason ? t('monthlyAttribution.fxNotSeparated') : undefined}
                    icon="currency_exchange"
                />
            </div>
            <MoneyKpi
                label={t('monthlyAttribution.kpi.netFlows')}
                // flows === null → month has NO classified cash_flow_tags at
                // all ("we don't know"), distinct from a true zero (Item E); in the USD view
                // `flows_reason` says a tag of the month has no rate.
                value={currentSummary.flows ? amt(summaryMoney, currentSummary.flows.net_external, null, { compact: true, signed: true })
                    : currentSummary.flows_reason ? amt(summaryMoney, null, currentSummary.flows_reason) : '—'}
                sub={currentSummary.flows
                    ? t('monthlyAttribution.kpi.netFlowsSub', { in: fmtAmt(summaryMoney, currentSummary.flows.external_in, { compact: true }), out: fmtAmt(summaryMoney, currentSummary.flows.external_out, { compact: true }) })
                    : t('monthlyAttribution.kpi.noClassifiedFlows')}
                icon="swap_horiz"
            />
            <MoneyKpi label={t('monthlyAttribution.kpi.incomeEffect')} value={amt(summaryMoney, currentSummary.income_effect, currentSummary.unknown_reason, { compact: true, signed: true })} icon="payments" />
            {/* Two DIFFERENT rates (plan 2026-08-01 §WS-G) — ~19pp apart
                on live data. Never collapse them into one tile: money
                earned and left in a bank account is saved, just not
                deployed. Both from the 月度收支 ledger, trailing 12 DATA
                months; per-month omitted (lump-sum investing makes a
                single month meaningless). */}
            <div title={t('monthlyAttribution.kpi.savingsRateTooltip')}>
                <OpsKpi
                    label={t('monthlyAttribution.kpi.savingsRate12m')}
                    value={fmtPctVal(summaryResponse?.savings_rate_ttm)}
                    sub={t('monthlyAttribution.kpi.savingsRateSub')}
                    icon="savings"
                />
            </div>
            <div title={t('monthlyAttribution.kpi.investmentRateTooltip')}>
                <OpsKpi
                    label={t('monthlyAttribution.kpi.investmentRate12m')}
                    value={fmtPctVal(summaryResponse?.investment_rate_ttm)}
                    sub={t('monthlyAttribution.kpi.investmentRateSub')}
                    icon="trending_up"
                />
            </div>
            <div title={t('monthlyAttribution.kpi.undeployedCashTooltip')}>
                <MoneyKpi
                    label={t('monthlyAttribution.kpi.undeployedCash12m')}
                    value={amt(summaryMoney, summaryResponse?.undeployed_cash_ttm, summaryResponse?.ttm_unavailable_reason, { compact: true })}
                    sub={t('monthlyAttribution.kpi.undeployedCashSub')}
                    icon="account_balance_wallet"
                />
            </div>
            <OpsKpi label={t('monthlyAttribution.kpi.investRatio')} value={fmtPctVal(currentSummary.invest_ratio)} icon="pie_chart" />
            <OpsKpi
                label={t('monthlyAttribution.kpi.dqFlags')}
                value={currentSummary.dq_count}
                accent={currentSummary.dq_count > 0 ? 'var(--color-danger)' : undefined}
                icon="flag"
            />
        </div>
    );
};
