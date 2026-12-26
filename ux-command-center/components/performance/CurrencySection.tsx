import React, { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { BarChart, Bar, Cell, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine, CartesianGrid } from 'recharts';
import { api } from '../../src/services/api';
import type { FxEffectMethod, FxEffectPeriod, FxEffectResponse, FxEffectSeriesResponse, FxEffectRow } from '../../src/services/api';
import { useLanguage } from '../../src/context/useLanguage';
import { servedOf } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { ServedCnyNote } from '../ServedCnyNote';
import { EMPTY_VALUE, formatPercent } from '../../src/utils/formatMoney';
import { FX_TONE_COLOR, formatFxAmount, formatFxRate, fxReasonKey, fxTone } from '../../src/utils/fxEffect';
import { FxAmount } from './FxAmount';
import { Card, ChipBtn, Disclosure, Icon, InfoTip, Notice, OpsKpi, OpsTable } from '../operations';
import type { ColDef } from '../operations';

// Huinsight design system (design-system/curated): Card + CardHeader band like the page's table
// cards, ChipBtn period chips, OpsKpi headline tiles, OpsTable rows, Notice for degraded values.
const PAD_X = 20; // CardHeader's horizontal padding; table edges and notes line up with it

const rateChip: React.CSSProperties = {
    display: 'inline-flex', alignItems: 'center', gap: 6, padding: '5px 10px', borderRadius: 8,
    border: '1px solid var(--color-border)', background: 'var(--color-card)',
    fontFamily: 'var(--font-mono)', fontSize: 11, fontWeight: 500, color: 'var(--color-fg-2)', whiteSpace: 'nowrap',
};
const axisTick = { fontSize: 10, fill: 'var(--color-fg-4)', fontFamily: 'var(--font-mono)' };

const PERIODS: FxEffectPeriod[] = ['this_month', 'ytd', '1y', 'all', 'since_last_sync'];
const DEFAULT_PERIOD: FxEffectPeriod = 'all';
const SERIES_MONTHS = 12;

/**
 * Performance › Currency effect (Program DCY, fx-effect.md Section B, A9.16): how much of the change
 * came from exchange-rate moves. Period chips, headline currency effect (all groups) + price effect
 * (exact groups only: brokers and RSU), by-account table, monthly bar chart with the workbook-rate
 * flag, reconciliation line, QDII not-included line. Read-only. Every unknown is `—` with its
 * reason; estimate rows (monthly balances) have no price split (`price_reason: balance_only`); an
 * incomplete total says which accounts are missing.
 */
export const CurrencySection: React.FC = () => {
    const { t } = useTranslation('performance');
    const { lang } = useLanguage();
    const [period, setPeriod] = useState<FxEffectPeriod>(DEFAULT_PERIOD);
    const [effect, setEffect] = useState<FxEffectResponse | null>(null);
    const [series, setSeries] = useState<FxEffectSeriesResponse | null>(null);
    const [seriesFailed, setSeriesFailed] = useState(false);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [accountsOpen, setAccountsOpen] = useState(false);
    const [monthlyOpen, setMonthlyOpen] = useState(false);
    // Each response is formatted in the currency it was served in (use-money.md U1.1).
    const fxMoney = useMoney(servedOf(effect));
    const seriesMoney = useMoney(servedOf(series));
    const symbol = fxMoney.symbol;

    useEffect(() => {
        let cancelled = false;
        setLoading(true);
        setError(null);
        api.getFxEffect(period, 'account')
            .then((r) => { if (!cancelled) setEffect(r); })
            .catch((e: Error) => { if (!cancelled) { setEffect(null); setError(e.message || t('fxEffect.loadError')); } })
            .finally(() => { if (!cancelled) setLoading(false); });
        return () => { cancelled = true; };
    }, [period, t]);

    // The monthly series does not depend on the period chip.
    useEffect(() => {
        let cancelled = false;
        api.getFxEffectSeries(SERIES_MONTHS)
            .then((r) => { if (!cancelled) setSeries(r); })
            .catch(() => { if (!cancelled) { setSeries(null); setSeriesFailed(true); } });
        return () => { cancelled = true; };
    }, []);

    const groupLabel = (key: string, row?: FxEffectRow): string =>
        t(`fxEffect.groups.${key}`, { defaultValue: row ? (lang === 'zh-CN' ? row.label_cn ?? row.label : row.label) : key });

    const methodLabel = (m: FxEffectMethod | null): string | null => (m ? t(`fxEffect.method.${m}`) : null);

    const chartData = useMemo(() => (series?.items ?? []).map((m) => ({
        month: m.month,
        value: m.currency_effect,
        partial: m.partial,
        flag: m.rate_diff_flag,
        rateDiff: m.rate_diff_pct,
        workbookRate: m.workbook_usd_rate,
    })), [series]);
    const unknownMonths = chartData.filter((d) => d.value == null).map((d) => d.month);
    const flaggedMonths = chartData.filter((d) => d.flag).map((d) => `${d.month} (${formatPercent(d.rateDiff, { digits: 2 })})`);

    const total = effect?.total;
    const usd = effect?.rates?.USDCNY;
    const listSep = lang === 'zh-CN' ? '、' : ', ';
    const priceScope = (total?.price_scope ?? []).map((k) => groupLabel(k, effect?.rows.find((r) => r.key === k))).join(listSep);
    const balanceOnly = (effect?.rows ?? []).some((r) => r.price_reason === 'balance_only');
    const money = (v: number | null | undefined, decimals = 0) => formatFxAmount(v, lang, { decimals, signed: false, symbol });

    const rowLabel = (k: string) => groupLabel(k, effect?.rows.find((r) => r.key === k));
    const gapHigh = !!effect?.reconciliation && Math.abs(effect.reconciliation.difference) > 1;
    const reconciliationText = effect?.reconciliation
        ? t(gapHigh ? 'fxEffect.reconciliation.gapHigh' : 'fxEffect.reconciliation.line', {
            gap: formatFxAmount(effect.reconciliation.difference, lang, { decimals: 2, signed: false, symbol }),
            rsd: formatFxAmount(effect.reconciliation.rate_source_difference, lang, { decimals: 2, signed: false, symbol }),
        })
        : null;
    // Informational lines live behind info icons; only what needs action stays visible as a warning.
    const balanceTip = balanceOnly
        ? (() => { const text = t('fxEffect.balanceOnlyNote', { reason: t('fxEffect.reasons.balance_only'), currency: fxMoney.currencyName }); return { label: text, content: text }; })()
        : undefined;
    const notIncludedText = effect && effect.not_included.asset_count > 0
        ? t('fxEffect.notIncluded', { count: effect.not_included.asset_count, value: money(effect.not_included.value) })
        : null;
    const infoProblems = (effect?.problems ?? []).filter((p) => !(gapHigh && p === 'reconciliation_gap'));
    const rateTipLines = [
        ...(reconciliationText && !gapHigh ? [{ key: 'recon', testId: 'fx-reconciliation', text: reconciliationText }] : []),
        ...infoProblems.map((p) => ({ key: p, testId: 'fx-problem', text: t(`fxEffect.problems.${p}`, { defaultValue: p }) })),
    ];
    const showReconWarning = !!reconciliationText && gapHigh;

    const cols: ColDef<FxEffectRow>[] = [
        {
            label: t('fxEffect.columns.account'), padX: PAD_X,
            render: (r) => <span style={{ fontWeight: 600, color: 'var(--color-fg-1)' }}>{groupLabel(r.key, r)}</span>,
        },
        {
            label: t('fxEffect.columns.method'), color: 'var(--color-fg-3)',
            // A10.14: an estimate held at the latest value is not a monthly-balance estimate
            render: (r) => (r.price_reason === 'constant_value' ? t('fxEffect.method.estimate_constant') : methodLabel(r.method)) ?? EMPTY_VALUE,
        },
        {
            label: t('fxEffect.columns.currencyEffect'), align: 'right', mono: true, size: 11, nowrap: true,
            render: (r) => <span style={{ fontWeight: 700 }}><FxAmount value={r.currency_effect} reason={r.reason} symbol={symbol} /></span>,
        },
        {
            label: t('fxEffect.columns.priceEffect'), align: 'right', mono: true, size: 11, nowrap: true, tip: balanceTip,
            render: (r) => <FxAmount value={r.price_effect} reason={r.price_reason ?? r.reason} plain testId={`fx-row-price-${r.key}`} symbol={symbol} />,
        },
        {
            label: t('fxEffect.columns.total', { currency: fxMoney.currencyName }), align: 'right', mono: true, size: 11, nowrap: true, tip: balanceTip,
            render: (r) => <FxAmount value={r.total_change} reason={r.price_reason ?? r.reason} plain testId={`fx-row-change-${r.key}`} symbol={symbol} />,
        },
        {
            label: t('fxEffect.columns.valueNow'), align: 'right', mono: true, size: 11, nowrap: true, padX: PAD_X, color: 'var(--color-fg-3)',
            render: (r) => r.value_end == null
                ? <FxAmount value={null} reason={r.reason ?? 'unknown'} symbol={symbol} />
                : <span className="money-value">{money(r.value_end)}</span>,
        },
    ];

    return (
        <section data-testid="currency-section" aria-label={t('fxEffect.title')} style={{ marginBottom: 24 }}>
            <Card padding={0}>
                {/* Same header band as the page's other cards (Performance by Asset Class, Top / Bottom):
                    one row, uppercase title with its icon, period chips on the right (the owner, 2026-11-20). */}
                <div className="p-4 border-b border-slate-200 dark:border-border-dark flex flex-wrap justify-between items-center gap-3 bg-slate-50/50 dark:bg-surface-dark/30">
                    <h2 className="text-sm font-bold flex items-center gap-2 uppercase tracking-wider">
                        <span className="material-symbols-outlined text-primary text-lg" aria-hidden="true">currency_exchange</span>
                        {t('fxEffect.title')}
                        <span className="normal-case tracking-normal font-normal">
                            <InfoTip label={t('fxEffect.subtitle', { currency: fxMoney.currencyName })}>{t('fxEffect.subtitle', { currency: fxMoney.currencyName })}</InfoTip>
                        </span>
                    </h2>
                    <div role="tablist" aria-label={t('fxEffect.periodsLabel')} style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                        {PERIODS.map((p) => (
                            <ChipBtn
                                key={p} type="button" role="tab" aria-selected={period === p} data-testid={`fx-period-${p}`}
                                primary={period === p} onClick={() => setPeriod(p)}
                            >
                                {t(`fxEffect.periods.${p}`)}
                            </ChipBtn>
                        ))}
                    </div>
                </div>

                {loading && !effect && (
                    <div style={{ padding: PAD_X, textAlign: 'center', fontSize: 12, color: 'var(--color-fg-4)' }}>{t('fxEffect.loading')}</div>
                )}
                {error && <div style={{ padding: `16px ${PAD_X}px 0` }}><Notice tone="danger">{error}</Notice></div>}
                {effect && <ServedCnyNote served={fxMoney.served} style={{ padding: `12px ${PAD_X}px 0` }} />}

                {effect && total && (
                    <>
                        <div style={{ padding: `16px ${PAD_X}px 0`, display: 'flex', flexDirection: 'column', gap: 12 }}>
                            {/* Two headline figures (A9.16): the currency effect of every group, and the price
                                effect of the exact groups only. No third figure: 含汇率合计 belongs to total_including_fx. */}
                            <div data-testid="fx-headline" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12 }}>
                                <div style={{ display: 'grid' }}>
                                    <OpsKpi
                                        label={t('fxEffect.currencyEffect')}
                                        icon="currency_exchange"
                                        tip={notIncludedText ? { label: notIncludedText, content: <span data-testid="fx-not-included" className="money-value">{notIncludedText}</span> } : undefined}
                                        value={<FxAmount value={total.currency_effect} reason={total.reason} testId="fx-total-currency" symbol={symbol} />}
                                        sub={(total.currency_effect == null || methodLabel(total.method)) ? (
                                            <span style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                                                {total.currency_effect == null && (
                                                    <span data-testid="fx-total-reason" style={{ fontFamily: 'var(--font-sans)' }}>
                                                        {t(`fxEffect.reasons.${fxReasonKey(total.reason)}`)}
                                                    </span>
                                                )}
                                                {methodLabel(total.method) && <span data-testid="fx-method">{methodLabel(total.method)}</span>}
                                            </span>
                                        ) : undefined}
                                    />
                                </div>
                                <div style={{ display: 'grid' }} title={priceScope ? t('fxEffect.priceScopeHint', { groups: priceScope }) : undefined}>
                                    <OpsKpi
                                        label={t('fxEffect.priceEffectScoped')}
                                        icon="show_chart"
                                        value={<FxAmount value={total.price_effect} reason={total.price_reason ?? total.reason} testId="fx-total-price" plain symbol={symbol} />}
                                    />
                                </div>
                            </div>

                            {(usd || rateTipLines.length > 0) && (
                                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6 }}>
                                    {usd && <span style={rateChip}>
                                        <Icon name="currency_exchange" size={13} color="var(--color-fg-3)" />
                                        {usd.end ? (
                                            <span data-testid="fx-rate-line">
                                                {t('fxEffect.rate.line', {
                                                    pair: t('fxEffect.rate.pair'),
                                                    start: usd.start ? formatFxRate(usd.start.rate) : EMPTY_VALUE,
                                                    end: formatFxRate(usd.end.rate),
                                                    change: usd.change_pct == null ? EMPTY_VALUE : formatPercent(usd.change_pct, { digits: 2 }),
                                                })}
                                            </span>
                                        ) : (
                                            <span data-testid="fx-rate-line">{t('fxEffect.rate.unavailable', { pair: t('fxEffect.rate.pair') })}</span>
                                        )}
                                    </span>}
                                    {(() => {
                                        // One ⓘ for the rate chip: why the start/change is "—", then the
                                        // informational problem and reconciliation lines.
                                        const startNote = usd?.end && (!usd.start || usd.change_pct == null)
                                            ? (usd.start ? t('fxEffect.rate.changeNone') : t('fxEffect.rate.startNone'))
                                            : null;
                                        if (!startNote && rateTipLines.length === 0) return null;
                                        const label = [startNote, ...rateTipLines.map((l) => l.text)].filter(Boolean).join(' ');
                                        return (
                                            <InfoTip label={label}>
                                                <span style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                                                    {startNote && <span>{startNote}</span>}
                                                    {rateTipLines.map((l) => <span key={l.key} data-testid={l.testId}>{l.text}</span>)}
                                                </span>
                                            </InfoTip>
                                        );
                                    })()}
                                </div>
                            )}

                            {!total.complete && total.missing.length > 0 && (
                                <div data-testid="fx-partial">
                                    <Notice tone="warning" detail={t('fxEffect.partialHint')}>
                                        {t('fxEffect.partial', { groups: total.missing.map(rowLabel).join(listSep) })}
                                    </Notice>
                                </div>
                            )}
                        </div>

                        {effect.rows.length > 0 && (
                            <>
                                <Disclosure open={accountsOpen} onToggle={() => setAccountsOpen((v) => !v)} label={t('fxEffect.byAccount')} testId="fx-toggle-accounts" />
                                {accountsOpen && <div style={{ overflowX: 'auto' }} data-testid="fx-account-table">
                                    <OpsTable<FxEffectRow>
                                        cols={cols}
                                        rows={effect.rows}
                                        density="dense"
                                        rowKey={(r) => `${r.group}:${r.key}`}
                                        rowTestId={(r) => `fx-row-${r.key}`}
                                    />
                                </div>}
                            </>
                        )}

                        {showReconWarning && (
                            <div style={{ padding: `12px ${PAD_X}px 0` }} data-testid="fx-reconciliation">
                                <Notice tone="warning">{reconciliationText}</Notice>
                            </div>
                        )}
                    </>
                )}

                {seriesFailed && !error && (
                    <div data-testid="fx-monthly-error" style={{ padding: `12px ${PAD_X}px 0` }}>
                        <Notice tone="danger">{t('fxEffect.monthly.loadError')}</Notice>
                    </div>
                )}

                {series && chartData.length > 0 && (
                    <div data-testid="fx-monthly" style={{ marginTop: 16, borderTop: '1px solid var(--color-border-soft)' }}>
                        <Disclosure
                            open={monthlyOpen} onToggle={() => setMonthlyOpen((v) => !v)}
                            label={t('fxEffect.monthly.title')} testId="fx-toggle-monthly"
                            extra={unknownMonths.length > 0 && (
                                <span data-testid="fx-unknown-months">
                                    <InfoTip label={t('fxEffect.monthly.unknownMonths', { months: unknownMonths.join(', ') })}>
                                        {t('fxEffect.monthly.unknownMonths', { months: unknownMonths.join(', ') })}
                                    </InfoTip>
                                </span>
                            )}
                        />
                        {monthlyOpen && <div data-testid="fx-monthly-chart" style={{ height: 200, padding: `4px ${PAD_X - 8}px 0 4px` }}>
                            <ResponsiveContainer width="100%" height="100%">
                                <BarChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                                    <CartesianGrid vertical={false} stroke="var(--color-border-soft)" />
                                    <XAxis dataKey="month" tick={axisTick} tickLine={false} axisLine={{ stroke: 'var(--color-border)' }} />
                                    <YAxis tickFormatter={(v: number) => formatFxAmount(v, lang, { compact: true, signed: false, symbol: seriesMoney.symbol })} tick={axisTick} width={64} tickLine={false} axisLine={false} />
                                    <ReferenceLine y={0} stroke="var(--color-border)" />
                                    <Tooltip
                                        cursor={{ fill: 'var(--color-border-soft)' }}
                                        content={({ active, payload }) => {
                                            const d = active ? payload?.[0]?.payload as (typeof chartData)[number] | undefined : undefined;
                                            if (!d) return null;
                                            return (
                                                <div style={{
                                                    background: 'var(--color-card)', border: '1px solid var(--color-border)', borderRadius: 8,
                                                    padding: '8px 12px', fontSize: 12, boxShadow: 'var(--shadow-md)',
                                                }}>
                                                    <div style={{ fontWeight: 700, color: 'var(--color-fg-1)', marginBottom: 4 }}>
                                                        {d.partial ? t('fxEffect.monthly.partialMonth', { month: d.month }) : d.month}
                                                    </div>
                                                    <div style={{ fontFamily: 'var(--font-mono)', color: FX_TONE_COLOR[fxTone(d.value)] }}>
                                                        {d.value == null ? t('fxEffect.monthly.unknownMonth') : formatFxAmount(d.value, lang, { symbol: seriesMoney.symbol })}
                                                    </div>
                                                    {d.rateDiff != null && d.workbookRate != null && (
                                                        <div style={{ marginTop: 2, fontSize: 11, color: d.flag ? 'var(--zone-yellow-fg)' : 'var(--color-fg-4)' }}>
                                                            {t('fxEffect.monthly.workbookDiff', { rate: formatFxRate(d.workbookRate), diff: formatPercent(d.rateDiff, { digits: 2 }) })}
                                                        </div>
                                                    )}
                                                </div>
                                            );
                                        }}
                                    />
                                    <Bar dataKey="value" isAnimationActive={false} maxBarSize={32} radius={[2, 2, 2, 2]}>
                                        {chartData.map((d) => (
                                            <Cell
                                                key={d.month}
                                                fill={d.value != null && d.value < 0 ? 'var(--color-danger)' : 'var(--color-success)'}
                                                fillOpacity={d.partial ? 0.45 : 0.85}
                                                stroke={d.flag ? 'var(--color-warning)' : undefined}
                                                strokeWidth={d.flag ? 2 : 0}
                                            />
                                        ))}
                                    </Bar>
                                </BarChart>
                            </ResponsiveContainer>
                        </div>}
                        {flaggedMonths.length > 0 && (
                            <div style={{ padding: `8px ${PAD_X}px 0`, display: 'flex', flexDirection: 'column', gap: 6 }}>
                                {flaggedMonths.length > 0 && (
                                    <div data-testid="fx-workbook-flag">
                                        <Notice tone="warning">{t('fxEffect.monthly.workbookFlag', { months: flaggedMonths.join(', ') })}</Notice>
                                    </div>
                                )}
                            </div>
                        )}
                    </div>
                )}
                <div style={{ height: PAD_X }} />
            </Card>
        </section>
    );
};
