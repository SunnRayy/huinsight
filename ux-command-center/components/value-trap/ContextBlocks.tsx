import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type {
    ValueTrapContext, ValueTrapMemoEntry, ValueTrapLinkageState, DeferredAssetEntry, LotDetail,
} from '../../src/services/api/types';
import { pct } from './reviewFilters';
import { useMoney, useNativeMoney } from '../../src/utils/useMoney';
import { servedOf } from '../../src/services/servedCurrency';

/**
 * Context blocks of an expanded loss review — moved unchanged out of
 * pages/ValueTrapReviews.tsx (loss-review loop, WS-5): facts strip, memo card, lot detail,
 * decision history, and the deferred-assets panel.
 */

const EYEBROW = 'text-[9.5px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400';

function daysStale(priceDate: string | null, today: string): number | null {
    if (!priceDate) return null;
    const ms = new Date(today).getTime() - new Date(priceDate).getTime();
    return Math.floor(ms / (1000 * 60 * 60 * 24));
}

/** Deferred-panel staleness chip color — pure CSS class selection, not display text.
 *  Pulled out of the JSX child-expression tree so the i18n ratchet's rule-3 scan
 *  (which cannot distinguish a className ternary from a display-string ternary once
 *  both sit inside a .map() callback) doesn't flag these Tailwind class lists. */
function staleChipStyle(staleDays: number | null): string {
    return staleDays != null && staleDays >= 30
        ? 'bg-rose-100 dark:bg-rose-900/30 text-rose-800 dark:text-rose-300'
        : 'bg-amber-100 dark:bg-amber-900/30 text-amber-800 dark:text-amber-400';
}

// ── Facts Strip ───────────────────────────────────────────────────────────────

export const FactsStrip: React.FC<{ context: ValueTrapContext }> = ({ context }) => {
    const { t } = useTranslation('reports');
    const pos = context.position;
    const loss = context.loss;
    const served = servedOf(context);
    const money = useMoney(served);
    const native = useNativeMoney();
    const isStale = pos?.freshness?.fresh === false;

    return (
        <div className="grid grid-cols-6 gap-6 px-4 py-3.5 mb-3.5 bg-slate-50 dark:bg-slate-900/30 border border-slate-200 dark:border-slate-700/50 rounded-[10px]">
            {/* 1. Current Value */}
            <div className="flex flex-col gap-0.5">
                <div className={EYEBROW}>{t('valueTrapReviews.factsStrip.currentValue')}</div>
                <div className="font-mono text-[13px] font-bold text-slate-900 dark:text-slate-100 mt-0.5">
                    {pos ? (pos.market_value == null
                        ? money.node(null, pos.market_value_reason)
                        : native(pos.market_value, pos.value_currency ?? served.currency)) : '—'}
                </div>
                <div className="text-[9.5px] font-mono text-slate-400 dark:text-slate-500">
                    {t('valueTrapReviews.factsStrip.snapshot', { date: pos?.snapshot_date ?? '—' })}
                </div>
            </div>
            {/* 2. Quantity */}
            <div className="flex flex-col gap-0.5">
                <div className={EYEBROW}>{t('valueTrapReviews.factsStrip.quantity')}</div>
                <div className="font-mono text-[13px] font-bold text-slate-900 dark:text-slate-100 mt-0.5">
                    {pos ? pos.qty.toLocaleString() : '—'}
                </div>
            </div>
            {/* 3. Cost / Unit */}
            <div className="flex flex-col gap-0.5">
                <div className={EYEBROW}>{t('valueTrapReviews.factsStrip.costUnit')}</div>
                <div className="font-mono text-[13px] font-bold text-slate-900 dark:text-slate-100 mt-0.5">
                    {pos ? pos.cost_price_unit.toFixed(4) : '—'}
                    {pos && <span className="font-normal text-[9.5px] text-slate-400 dark:text-slate-500 ml-1">{pos.currency}</span>}
                </div>
                <div className={`text-[9.5px] font-mono ${isStale ? 'text-amber-600 dark:text-amber-400 font-semibold' : 'text-slate-400 dark:text-slate-500'}`}>
                    {t('valueTrapReviews.factsStrip.priceAsOf', { date: pos?.price_date ?? pos?.snapshot_date ?? '—' })}
                </div>
            </div>
            {/* 4. Freshness */}
            <div className="flex flex-col gap-0.5">
                <div className={EYEBROW}>{t('valueTrapReviews.factsStrip.freshness')}</div>
                <div className="mt-0.5">
                    {pos?.freshness ? (
                        pos.freshness.fresh ? (
                            <span className="inline-flex items-center gap-1 text-[9.5px] font-bold px-1.5 py-0.5 rounded bg-emerald-100 dark:bg-emerald-900/30 text-emerald-800 dark:text-emerald-400">
                                {t('valueTrapReviews.factsStrip.fresh')}
                            </span>
                        ) : (
                            <span className="inline-flex items-center gap-1 text-[9.5px] font-bold px-1.5 py-0.5 rounded bg-rose-100 dark:bg-rose-900/30 text-rose-800 dark:text-rose-300">
                                {t('valueTrapReviews.factsStrip.staleMark')}
                            </span>
                        )
                    ) : (
                        <span className="font-mono text-[13px] text-slate-400 dark:text-slate-500">—</span>
                    )}
                </div>
            </div>
            {/* 5. Unrealized */}
            <div className="flex flex-col gap-0.5">
                <div className={EYEBROW}>{t('valueTrapReviews.factsStrip.unrealized')}</div>
                <div className="font-mono text-[13px] font-bold text-rose-700 dark:text-rose-400 mt-0.5">
                    {pct(loss.unrealized_return_pct)}
                </div>
                <div className="text-[9.5px] font-mono text-slate-400 dark:text-slate-500">
                    {t('valueTrapReviews.factsStrip.threshold', { value: pct(loss.trigger_threshold_pct) })}
                </div>
            </div>
            {/* 6. Days Open */}
            <div className="flex flex-col gap-0.5">
                <div className={EYEBROW}>{t('valueTrapReviews.factsStrip.daysOpen')}</div>
                <div className="font-mono text-[13px] font-bold text-slate-900 dark:text-slate-100 mt-0.5">
                    {loss.days_open != null ? `${loss.days_open}d` : '—'}
                </div>
            </div>
        </div>
    );
};

// ── Memo Card ─────────────────────────────────────────────────────────────────

interface MemoCardProps {
    state: ValueTrapLinkageState;
    memos: ValueTrapMemoEntry[];
    displayText: string | null;
    assetId: string;
    linkageAck: boolean;
    onLinkageAckChange: (v: boolean) => void;
    onConfirmNoMemo: (assetId: string) => void;
    confirmingNoMemo: boolean;
    confirmError?: string | null;
}

export const MemoCard: React.FC<MemoCardProps> = ({
    state, memos, displayText, assetId,
    linkageAck, onLinkageAckChange, onConfirmNoMemo, confirmingNoMemo, confirmError,
}) => {
    const { t } = useTranslation('reports');
    if (state === 'linked') {
        return (
            <div className="rounded-[10px] px-4 py-3.5 mb-3.5 bg-emerald-50 dark:bg-emerald-900/20 border border-transparent">
                {memos.map((m) => (
                    <div key={m.memo_id}>
                        <div className="flex items-center gap-2 text-[11.5px] font-bold text-emerald-800 dark:text-emerald-400">
                            <svg className="w-3.5 h-3.5 flex-shrink-0" fill="currentColor" viewBox="0 0 20 20" aria-hidden>
                                <path d="M12.232 4.232a2.5 2.5 0 013.536 3.536l-1.225 1.224a.75.75 0 001.061 1.06l1.224-1.224a4 4 0 00-5.656-5.656l-3 3a4 4 0 00.225 5.865.75.75 0 00.977-1.138 2.5 2.5 0 01-.142-3.667l3-3z" />
                                <path d="M11.603 7.963a.75.75 0 00-.977 1.138 2.5 2.5 0 01.142 3.667l-3 3a2.5 2.5 0 01-3.536-3.536l1.225-1.224a.75.75 0 00-1.061-1.06l-1.224 1.224a4 4 0 105.656 5.656l3-3a4 4 0 00-.225-5.865z" />
                            </svg>
                            <span className="font-mono">{m.memo_id}</span>
                            <span className="font-medium text-slate-600 dark:text-slate-400">{m.title}</span>
                        </div>
                        {m.falsification_summary && (
                            <div className="mt-1.5 text-[11.5px] text-slate-600 dark:text-slate-300 leading-snug">
                                {m.falsification_summary}
                            </div>
                        )}
                    </div>
                ))}
            </div>
        );
    }

    if (state === 'confirmed_none') {
        return (
            <div className="rounded-[10px] px-4 py-3.5 mb-3.5 bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark">
                <div className="text-[11.5px] text-slate-500 dark:text-slate-400">
                    <span className="font-semibold text-slate-700 dark:text-slate-300 mr-1.5">{t('valueTrapReviews.memoCard.valueMemo')}</span>
                    <span className="italic">{displayText}</span>
                </div>
            </div>
        );
    }

    // unresolved
    return (
        <div className="rounded-[10px] px-4 py-3.5 mb-3.5 bg-amber-50 dark:bg-amber-900/20 border border-amber-400/60 dark:border-amber-700/60">
            <div className="flex items-center gap-2 text-[11.5px] font-bold text-amber-800 dark:text-amber-400 mb-1.5">
                <svg className="w-3.5 h-3.5 flex-shrink-0" fill="currentColor" viewBox="0 0 20 20" aria-hidden>
                    <path fillRule="evenodd" d="M18 10a8 8 0 11-16 0 8 8 0 0116 0zM8.94 6.94a.75.75 0 11-1.061-1.061 3 3 0 112.871 5.026v.345a.75.75 0 01-1.5 0v-.5c0-.72.57-1.172 1.081-1.287A1.5 1.5 0 108.94 6.94zM10 15a1 1 0 100-2 1 1 0 000 2z" clipRule="evenodd" />
                </svg>
                {t('valueTrapReviews.memoCard.notBackfilled')}
            </div>
            <div className="text-[11.5px] text-slate-700 dark:text-slate-300 leading-snug mb-3">
                {displayText ?? t('valueTrapReviews.memoCard.verifyManually')}
            </div>
            <label className="flex items-center gap-2 text-[11.5px] text-slate-700 dark:text-slate-300 cursor-pointer">
                <input
                    type="checkbox"
                    className="w-4 h-4 rounded border-amber-400 dark:border-amber-600 accent-amber-600"
                    checked={linkageAck}
                    onChange={(e) => onLinkageAckChange(e.target.checked)}
                />
                {t('valueTrapReviews.memoCard.verifiedManuallyAck')}
            </label>
            <button
                onClick={() => onConfirmNoMemo(assetId)}
                disabled={confirmingNoMemo}
                className="mt-2 text-[11px] font-semibold text-slate-400 dark:text-slate-500 underline underline-offset-2 hover:text-slate-600 dark:hover:text-slate-300 disabled:opacity-50"
                title={t('valueTrapReviews.memoCard.confirmNoMemoTitle')}
            >
                {confirmingNoMemo ? t('valueTrapReviews.memoCard.confirming') : t('valueTrapReviews.memoCard.ownerConfirmsNoMemo')}
            </button>
            {confirmError && <p role="alert" data-testid="no-memo-error" className="mt-1.5 text-[11.5px] text-red-600 dark:text-red-400">{confirmError}</p>}
        </div>
    );
};

// ── Lot Detail Block (collapsible) ────────────────────────────────────────────

export const LotDetailBlock: React.FC<{
    lotDetail: LotDetail;
    costPriceUnit: number | null;
    currency: string;
}> = ({ lotDetail, costPriceUnit, currency }) => {
    const { t } = useTranslation('reports');
    const [open, setOpen] = useState(false);

    return (
        <div className="border border-slate-200 dark:border-slate-700 rounded-[10px] mb-2.5 overflow-hidden">
            <button
                onClick={() => setOpen(v => !v)}
                className="w-full flex items-center gap-2 px-4 py-2.5 text-left text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors"
            >
                <svg className="w-4 h-4 text-slate-400 dark:text-slate-500 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8} aria-hidden>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M6 6h12M6 12h12M6 18h12" />
                </svg>
                {t('valueTrapReviews.lotDetail.title')}
                <span className="ml-auto text-[10.5px] font-mono font-normal text-slate-400 dark:text-slate-500">
                    {t('valueTrapReviews.lotDetail.openLots', { count: lotDetail.open_lot_count, avgCost: lotDetail.avg_cost.toFixed(4) })}
                    {costPriceUnit != null ? t('valueTrapReviews.lotDetail.reconciles') : ''}
                </span>
                <svg
                    className={`w-4 h-4 text-slate-400 dark:text-slate-500 flex-shrink-0 transition-transform ${open ? 'rotate-90' : ''}`}
                    fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2} aria-hidden
                >
                    <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
                </svg>
            </button>
            {open && (
                <div className="border-t border-slate-100 dark:border-slate-700/50">
                    <div className="overflow-y-auto max-h-56">
                        <table className="w-full text-xs font-mono">
                            <thead>
                                <tr className="text-[10px] text-slate-400 dark:text-slate-500 uppercase sticky top-0 bg-slate-50 dark:bg-slate-900">
                                    <th className="text-left pl-5 pr-4 py-2 font-semibold">{t('valueTrapReviews.lotDetail.cols.date')}</th>
                                    <th className="text-right pr-4 py-2 font-semibold">{t('valueTrapReviews.lotDetail.cols.qty')}</th>
                                    <th className="text-right pr-5 py-2 font-semibold">{t('valueTrapReviews.lotDetail.cols.price', { currency })}</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 dark:divide-slate-700/30">
                                {lotDetail.lots.map((lot, i) => (
                                    <tr key={i}>
                                        <td className="pl-5 pr-4 py-1 text-slate-600 dark:text-slate-300">{lot.date}</td>
                                        <td className="pr-4 py-1 text-right">{lot.quantity.toLocaleString(undefined, { maximumFractionDigits: 4 })}</td>
                                        <td className="pr-5 py-1 text-right">{lot.price_unit.toFixed(4)}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                    <div className="px-5 py-2 text-[10.5px] text-slate-400 dark:text-slate-500">
                        {t('valueTrapReviews.lotDetail.showingLots', { shown: lotDetail.lots.length, total: lotDetail.open_lot_count })}
                        {lotDetail.truncated ? t('valueTrapReviews.lotDetail.firstShown') : ''}.
                    </div>
                </div>
            )}
        </div>
    );
};

// ── Decision History Block (collapsible) ──────────────────────────────────────

export const DecisionHistoryBlock: React.FC<{
    history: ValueTrapContext['decision_history'];
    total: number;
}> = ({ history, total }) => {
    const { t } = useTranslation('reports');
    const [open, setOpen] = useState(false);
    if (!history.length) return null;

    return (
        <div className="border border-slate-200 dark:border-slate-700 rounded-[10px] mb-2.5 overflow-hidden">
            <button
                onClick={() => setOpen(v => !v)}
                className="w-full flex items-center gap-2 px-4 py-2.5 text-left text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors"
            >
                <svg className="w-4 h-4 text-slate-400 dark:text-slate-500 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8} aria-hidden>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
                {t('valueTrapReviews.decisionHistory.title')}
                <span className="ml-auto text-[10.5px] font-mono font-normal text-slate-400 dark:text-slate-500">
                    {t('valueTrapReviews.decisionHistory.showing', { count: history.length, total })}
                </span>
                <svg
                    className={`w-4 h-4 text-slate-400 dark:text-slate-500 flex-shrink-0 transition-transform ${open ? 'rotate-90' : ''}`}
                    fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2} aria-hidden
                >
                    <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
                </svg>
            </button>
            {open && (
                <div className="border-t border-slate-100 dark:border-slate-700/50">
                    <table className="w-full text-xs">
                        <thead>
                            <tr className="text-[10px] text-slate-400 dark:text-slate-500 uppercase bg-slate-50 dark:bg-slate-900">
                                <th className="text-left pl-5 pr-3 py-2 font-semibold">{t('valueTrapReviews.decisionHistory.cols.date')}</th>
                                <th className="text-left pr-3 py-2 font-semibold">{t('valueTrapReviews.decisionHistory.cols.action')}</th>
                                <th className="text-right pr-3 py-2 font-semibold">{t('valueTrapReviews.decisionHistory.cols.qty')}</th>
                                <th className="text-right pr-3 py-2 font-semibold">{t('valueTrapReviews.decisionHistory.cols.price')}</th>
                                <th className="text-left pr-3 py-2 font-semibold">{t('valueTrapReviews.decisionHistory.cols.bucket')}</th>
                                <th className="text-left pr-5 py-2 font-semibold">{t('valueTrapReviews.decisionHistory.cols.status')}</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800/50">
                            {history.map((h, i) => (
                                <tr key={i}>
                                    <td className="pl-5 pr-3 py-1.5 font-mono text-slate-600 dark:text-slate-300">{h.log_date ?? '—'}</td>
                                    <td className="pr-3 py-1.5 text-slate-700 dark:text-slate-300">{h.action ?? '—'}</td>
                                    <td className="pr-3 py-1.5 font-mono text-right text-slate-700 dark:text-slate-300">
                                        {h.quantity != null ? h.quantity.toLocaleString() : '—'}
                                    </td>
                                    <td className="pr-3 py-1.5 font-mono text-right text-slate-700 dark:text-slate-300">
                                        {h.price != null ? h.price.toFixed(4) : '—'}
                                    </td>
                                    <td className="pr-3 py-1.5 text-slate-500 dark:text-slate-400">{h.rule_bucket ?? '—'}</td>
                                    <td className="pr-5 py-1.5 text-slate-500 dark:text-slate-400">{h.verification_status ?? '—'}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
    );
};

// ── Deferred Panel (redesigned) ───────────────────────────────────────────────

export const DeferredPanel: React.FC<{
    assets: DeferredAssetEntry[];
    today: string;
}> = ({ assets, today }) => {
    const { t } = useTranslation('reports');
    if (!assets.length) {
        return (
            <div className="px-5 py-12 text-center text-slate-400 dark:text-slate-500 text-xs">
                {t('valueTrapReviews.deferredPanel.none')}
            </div>
        );
    }

    return (
        <>
            <table className="w-full text-xs">
                <thead>
                    <tr className="border-b border-slate-100 dark:border-slate-800/50 bg-slate-50/50 dark:bg-slate-900/20 text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        <th className="text-left px-5 py-3">{t('valueTrapReviews.deferredPanel.cols.asset')}</th>
                        <th className="text-left px-5 py-3">{t('valueTrapReviews.deferredPanel.cols.lastPriceDate')}</th>
                        <th className="text-left px-5 py-3">{t('valueTrapReviews.deferredPanel.cols.freshness')}</th>
                        <th className="text-left px-5 py-3">{t('valueTrapReviews.deferredPanel.cols.dataFixId')}</th>
                        <th className="text-left px-5 py-3">{t('valueTrapReviews.deferredPanel.cols.dueDate')}</th>
                        <th className="text-left px-5 py-3">{t('valueTrapReviews.deferredPanel.cols.status')}</th>
                    </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/50">
                    {assets.map((a) => {
                        const overdue = a.data_fix_due_at != null && a.data_fix_due_at < today;
                        const staleDays = daysStale(a.price_date, today);
                        // stale (danger) for ≥30d; aging (warning) for <30d
                        const chipStyle = staleChipStyle(staleDays);
                        return (
                            <tr key={a.asset_id} className="hover:bg-slate-50/50 dark:hover:bg-slate-800/20 transition-colors">
                                <td className="px-5 py-2.5 font-mono text-slate-700 dark:text-slate-300 font-medium">
                                    {a.asset_id}
                                </td>
                                <td className="px-5 py-2.5 font-mono text-slate-500 dark:text-slate-400">
                                    {a.price_date ?? '—'}
                                </td>
                                <td className="px-5 py-2.5">
                                    {staleDays != null ? (
                                        <span className={`text-[9.5px] font-bold px-1.5 py-0.5 rounded ${chipStyle}`}>
                                            {t('valueTrapReviews.deferredPanel.staleDays', { days: staleDays })}
                                        </span>
                                    ) : (
                                        <span className="text-slate-400 dark:text-slate-500">—</span>
                                    )}
                                </td>
                                <td className="px-5 py-2.5 font-mono text-slate-500 dark:text-slate-400">
                                    {a.data_fix_id != null ? `#${a.data_fix_id}` : '—'}
                                </td>
                                <td className="px-5 py-2.5 font-mono text-slate-500 dark:text-slate-400">
                                    {a.data_fix_due_at ?? '—'}
                                </td>
                                <td className="px-5 py-2.5">
                                    {overdue ? (
                                        <span className="inline-flex items-center text-[9.5px] font-bold px-2 py-0.5 rounded bg-rose-100 dark:bg-rose-900/30 text-rose-800 dark:text-rose-300">
                                            {t('valueTrapReviews.deferredPanel.overdue')}
                                        </span>
                                    ) : (
                                        <span className="inline-flex items-center text-[9.5px] font-bold px-2 py-0.5 rounded bg-amber-100 dark:bg-amber-900/30 text-amber-800 dark:text-amber-400">
                                            {t('valueTrapReviews.deferredPanel.withinDueDate')}
                                        </span>
                                    )}
                                </td>
                            </tr>
                        );
                    })}
                </tbody>
            </table>
            <div className="px-5 py-3 text-[10.5px] font-mono text-slate-400 dark:text-slate-500 border-t border-slate-100 dark:border-slate-800/50">
                {t('valueTrapReviews.deferredPanel.showingAssets', { count: assets.length })}
            </div>
        </>
    );
};
