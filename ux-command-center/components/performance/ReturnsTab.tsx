import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ComposedChart, Area, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, Legend } from 'recharts';
import type { PerformanceReturns } from '../../src/services/api';
import { servedOf } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { ServedCnyNote } from '../ServedCnyNote';
import { monthCells, monthEndInputText, monthLabel, monthReady } from './monthEndLabels';
import { Card, ChecklistRow, Disclosure, Icon, MonthStrip, Notice, Pill } from '../operations';

export function ReturnsTab({
    returns,
    onDrilldown,
}: {
    returns: PerformanceReturns;
    onDrilldown?: (metric: 'xirr' | 'lifetime_gain') => void;
}) {
    const { t, i18n } = useTranslation('performance');
    // Money in the currency this response was served in; TWR / XIRR carry "in USD terms" in the USD view (U6.1).
    const money = useMoney(servedOf(returns));
    const [methodOpen, setMethodOpen] = useState(false);
    const bridge = returns.investment_bridge;
    const card = 'bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark rounded-xl';
    const uiLang = i18n.resolvedLanguage;
    // One status line built from month_end (P10 D1, plan §4.1): where Returns stand, what the
    // waiting month needs, and a link to Data Sources → Month-end data. Performance only reports.
    const status = returns.coverage_status;
    const monthEndData = status?.month_end ?? null;
    const waitingMonth = monthEndData?.months.find(m => m.state === 'waiting');
    const progressMonth = monthEndData?.months.find(m => m.state === 'in_progress');
    const corrections = returns.locked_history_corrections ?? 0;
    const through = status?.coverage_end || returns.twr_as_of;
    const waitingName = waitingMonth ? monthLabel(`${waitingMonth.month}-01`, uiLang) : '';
    const missing = (waitingMonth?.inputs ?? []).filter(i => !i.done);
    const ready = monthReady(waitingMonth);
    const needsYou = (!!waitingMonth?.overdue && !ready) || corrections > 0;
    const statusTone = needsYou ? 'warning' : ready ? 'primary' : waitingMonth ? 'neutral' : 'success';
    const statusPill = needsYou ? 'needsYou' : ready ? 'ready' : waitingMonth ? 'waiting' : 'upToDate';
    const counts = { month: waitingName, done: waitingMonth?.done ?? 0, total: waitingMonth?.total ?? 0 };
    const nextSentence = waitingMonth
        ? (missing.length === 0 ? t('returns.status.readyNextSync', counts)
            : t(waitingMonth.overdue ? 'returns.status.overdue' : 'returns.status.waiting', counts))
        : progressMonth ? t('monthEnd.allIn', { month: monthLabel(`${progressMonth.month}-01`, uiLang) }) : null;
    const records = [...(status?.cn_coverage?.records ?? [])].sort((a, b) => a.from.localeCompare(b.from));
    const cells = monthCells(t, monthEndData?.months ?? [], uiLang);
    const measures: Array<[string, React.ReactNode]> = [
        ['method', t('returns.measure.methodText')],
        ...(returns.twr_quality === 'estimated' ? [['accuracy', <><Pill tone="neutral">{t('returns.measure.estimate')}</Pill>{' '}{t('returns.measure.accuracyText')}</>] as [string, React.ReactNode]] : []),
        ['review', t(`returns.review.${returns.twr_review_state || 'candidate'}`)],
        ...(records.length ? [['ttfund', <span className="space-y-0.5 flex flex-col">{records.map(r => <span key={`${r.from}-${r.basis}`} data-testid="ttfund-basis-chip">
            <span className="font-mono">{r.from} → {r.to}</span> · {t(`returnsInputs.ttfund.basis.${r.basis}`)}</span>)}</span>] as [string, React.ReactNode]] : []),
        ...(returns.mwr_solver_status !== 'solved' ? [['xirr', t(returns.mwr_xirr == null ? 'returns.xirrNoSolution' : 'returns.xirrAmbiguity')] as [string, React.ReactNode]] : []),
    ];
    // The Returns period card (P10 follow-up, 12-04, rebuilt on the
    // design system): same Card, MonthStrip and ChecklistRow as Data Sources → Month-end data, so the two
    // pages read alike. Performance only reports; the actions stay on Data Sources.
    const header = through ? <section data-testid="returns-period" aria-label={t('returns.status.through', { end: through })}>
        <Card padding={0}>
            <div role="status" data-testid="returns-status" style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'flex-start',
                justifyContent: 'space-between', gap: '8px 16px', padding: '16px 20px', borderBottom: '1px solid var(--color-border)' }}>
                <div style={{ display: 'flex', gap: 12, minWidth: 0, flex: '1 1 320px' }}>
                    <span aria-hidden="true" style={{ display: 'inline-flex', paddingTop: 2 }}>
                        <Icon name={needsYou ? 'error' : ready ? 'sync' : waitingMonth ? 'schedule' : 'event_available'} size={20}
                            color={needsYou ? 'var(--zone-yellow-fg)' : 'var(--color-primary)'} /></span>
                    <div style={{ minWidth: 0 }}>
                        <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, lineHeight: 1.35, color: 'var(--color-fg-1)' }}>
                            {t('returns.status.through', { end: through })}</h2>
                        {nextSentence && <p className="uis-body" style={{ margin: '2px 0 0', color: 'var(--color-fg-2)' }}>{nextSentence}</p>}
                    </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                    <Pill tone={statusTone}>{t(`monthEnd.pill.${statusPill}`)}</Pill>
                    {(waitingMonth || corrections > 0) && <Link to="/data-sources#month-end"
                        className="text-sm font-semibold text-primary whitespace-nowrap hover:underline">{t('returns.status.open')}</Link>}
                </div>
            </div>
            {cells.length > 0 && <div style={{ padding: '14px 20px 6px' }}>
                <MonthStrip cells={cells} label={t('monthEnd.strip')} testId="returns-month-strip" />
            </div>}
            {missing.length > 0 && <ul data-testid="returns-month-end-inputs" aria-label={t('returns.status.missingLabel')} style={{ margin: '8px 0 0', padding: 0 }}>
                {missing.map(i => <React.Fragment key={`${i.code}-${i.source_system ?? ''}`}><ChecklistRow done={false}
                    title={monthEndInputText(t, i, { month: waitingName, through: status?.cn_coverage?.through })} /></React.Fragment>)}
            </ul>}
            {corrections > 0 && <div data-testid="returns-corrections" style={{ padding: '12px 20px 0' }}>
                <Notice tone="warning">{t('returns.inputsBanner.corrections', { count: corrections, date: status?.frozen_end || '—' })}</Notice>
            </div>}
            <div style={{ borderTop: missing.length ? undefined : '1px solid var(--color-border-soft)', marginTop: missing.length ? 0 : 10 }}>
                <Disclosure open={methodOpen} onToggle={() => setMethodOpen(v => !v)} label={t('returns.methodology')}
                    testId="returns-method-toggle" style={{ padding: '12px 20px' }} />
                {methodOpen && <dl data-testid="returns-method" style={{ display: 'grid', gridTemplateColumns: 'minmax(96px, max-content) 1fr',
                    gap: '8px 20px', margin: 0, padding: '0 20px 16px 42px', fontSize: 12 }}>
                    {measures.map(([key, value]) => <React.Fragment key={key}>
                        <dt className="uis-eyebrow" style={{ fontSize: 10, paddingTop: 2 }}>{t(`returns.measure.${key}`)}</dt>
                        <dd style={{ margin: 0, color: 'var(--color-fg-2)', lineHeight: 1.5 }}>{value}</dd>
                    </React.Fragment>)}
                </dl>}
            </div>
        </Card>
    </section> : null;
    if (!bridge || returns.twr_cumulative == null) {
        return <div className="space-y-6 min-w-0">{header}<div className={`${card} p-8 text-center text-slate-500 dark:text-slate-400`}>
            {t(`returns.unavailableReasons.${returns.twr_unavailable_reason || 'default'}`)}
        </div></div>;
    }
    const metrics = [
        ['twrCumulative', 'twrCumulativeDesc', returns.twr_cumulative],
        ['twrYtd', 'twrYtdDesc', returns.twr_ytd],
        ['twr1y', 'twr1yDesc', returns.twr_1y],
        ['mwrXirr', 'mwrXirrDesc', returns.mwr_xirr],
    ] as const;
    // The confirmed month-end series, then a dashed segment to today's account value (returns-latest-point.md):
    // both dashed keys start at the last month-end so the segment joins the solid line.
    const latest = returns.latest_point;
    const series = returns.account_series || [];
    const chartData: Array<{ date: string; value?: number; invested?: number; latestValue?: number | null; latestInvested?: number | null }> =
        series.map(p => ({ ...p }));
    if (latest && latest.value != null && chartData.length) {
        const last = chartData[chartData.length - 1];
        last.latestValue = last.value;
        last.latestInvested = latest.invested != null ? last.invested : null;
        chartData.push({ date: latest.date, latestValue: latest.value, latestInvested: latest.invested });
    }
    const values = [
        ['openingValue', bridge.opening_value],
        ['netContribution', bridge.net_external_flow],
        ['investmentGain', bridge.investment_gain],
        ['closingValue', bridge.closing_value],
    ] as const;
    return <div className="space-y-6 min-w-0">
        <ServedCnyNote served={money.served} />
        {header}
        <div className={`${card} p-6 shadow-sm min-w-0`}>
            <h3 className="text-sm font-bold mb-1">{t('returns.accountValue')}</h3>
            <p data-testid="returns-scope" className="text-xs text-slate-500 dark:text-slate-400 mb-4">{t('returns.scope')}</p>
            <div className="h-[300px] min-w-0">
                <ResponsiveContainer width="100%" height="100%">
                    <ComposedChart data={chartData} margin={{ top: 10, right: 10, left: 10, bottom: 0 }}>
                        <XAxis dataKey="date" tick={{ fontSize: 10 }} minTickGap={36} tickFormatter={date => date.slice(0, 7)} />
                        <YAxis width={60} tick={{ fontSize: 10 }} tickFormatter={value => money.axis(value)} />
                        <Tooltip formatter={(value: number | null) => money.str(value)} />
                        <Legend wrapperStyle={{ fontSize: 12 }} />
                        <Area type="monotone" dataKey="value" name={t('returns.accountValue')} stroke="#3b82f6" strokeWidth={2} fill="#3b82f6" fillOpacity={0.15} />
                        <Line type="monotone" dataKey="invested" name={t('returns.amountInvested')} stroke="#94a3b8" strokeWidth={1} dot={false} />
                        {latest && latest.value != null && <Line type="linear" dataKey="latestValue" name={t('returns.latestValue')} stroke="#3b82f6"
                            strokeWidth={2} strokeDasharray="4 3" connectNulls isAnimationActive={false}
                            dot={(props: { cx?: number; cy?: number; index?: number }) => props.index === chartData.length - 1 && props.cx != null && props.cy != null
                                ? <circle key="latest-dot" cx={props.cx} cy={props.cy} r={4} fill="#3b82f6" stroke="#fff" strokeWidth={1.5} />
                                : <g key={`latest-dot-${props.index}`} />} />}
                        {latest && latest.invested != null && <Line type="linear" dataKey="latestInvested" name={t('returns.amountInvested')} stroke="#94a3b8"
                            strokeWidth={1} strokeDasharray="5 4" dot={false} legendType="none" connectNulls isAnimationActive={false} />}
                    </ComposedChart>
                </ResponsiveContainer>
            </div>
            {latest && latest.value != null && <p data-testid="returns-latest-note" className="mt-3 text-xs text-slate-500 dark:text-slate-400">
                {t('returns.latestNote', { date: latest.date, asOf: returns.twr_as_of })}
            </p>}
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {metrics.map(([label, description, value]) => <div key={label} className={`${card} p-5 min-w-0`}>
                <div className="flex items-center justify-between gap-2 mb-3">
                    <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{t(`returns.${label}`)}</p>
                    {label === 'mwrXirr' && onDrilldown && (
                        <button
                            type="button"
                            data-testid="returns-drilldown-xirr"
                            onClick={() => onDrilldown('xirr')}
                            className="text-xs font-semibold text-primary hover:underline"
                        >
                            {t('drilldown.trigger')}
                        </button>
                    )}
                </div>
                <h3 className={`text-2xl font-mono font-bold ${value == null ? 'text-slate-400' : value === 0 ? 'text-slate-400' : value > 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'}`}>
                    {value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(2)}%`}
                </h3>
                <hr className="my-3 border-slate-100 dark:border-border-dark" />
                <p className="text-xs text-slate-400">{t(`returns.${description}`)}{money.inTerms && <span data-testid="returns-in-terms"> · {money.inTerms}</span>}</p>
            </div>)}
        </div>
        <div className={`${card} p-5 flex flex-wrap items-center gap-y-4`}>
            {values.map(([label, value], i) => <React.Fragment key={label}>
                {i > 0 && <span aria-hidden="true" className="text-slate-400 px-2">{i === 3 ? '=' : '+'}</span>}
                <div className="flex-1 min-w-[125px]">
                    <div className="flex items-center gap-2 mb-1">
                        <p className="text-xs text-slate-500">{t(`returns.${label}`)}</p>
                        {label === 'investmentGain' && onDrilldown && (
                            <button
                                type="button"
                                data-testid="returns-drilldown-gain"
                                onClick={() => onDrilldown('xirr')}
                                className="text-xs font-semibold text-primary hover:underline"
                            >
                                {t('drilldown.trigger')}
                            </button>
                        )}
                    </div>
                    <p className="font-mono font-bold text-sm break-words">{money.node(value)}</p>
                </div>
            </React.Fragment>)}
        </div>
    </div>;
}
