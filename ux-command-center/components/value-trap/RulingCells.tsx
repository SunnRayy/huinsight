import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ValueTrapReview, ValueTrapSinceRuling } from '../../src/services/api/types';
import { pct, shortDate } from './reviewFilters';

/** Ruling chip tones — CSS classes only, kept out of the JSX tree. */
const RULING_TONE: Record<string, string> = {
    hold_with_thesis: 'bg-blue-100 dark:bg-blue-900/30 text-blue-800 dark:text-blue-300',
    trim: 'bg-amber-100 dark:bg-amber-900/30 text-amber-800 dark:text-amber-400',
    liquidate: 'bg-rose-100 dark:bg-rose-900/30 text-rose-800 dark:text-rose-300',
};

/** Row column "Ruling": chip + the day it was saved; "—" for a review without a ruling. */
export const RulingCell: React.FC<{ review: ValueTrapReview }> = ({ review }) => {
    const { t } = useTranslation('reports');
    if (!review.ruling) {
        return <div className="text-xs text-slate-400 dark:text-slate-500">—</div>;
    }
    return (
        <div data-testid={`loss-review-ruling-${review.id}`} className="flex flex-col items-start gap-0.5">
            <span className={`inline-flex items-center text-[9.5px] font-bold px-2 py-0.5 rounded ${RULING_TONE[review.ruling] ?? ''}`}>
                {t(`valueTrapReviews.rulingShort.${review.ruling}`)}
            </span>
            <span className="text-[10px] font-mono text-slate-400 dark:text-slate-500">{shortDate(review.ruled_at)}</span>
        </div>
    );
};

/** "−31.5% → −20.0%" (return at the ruling → now); "now" is "—" when the price is stale. */
export function returnThenNow(since: ValueTrapSinceRuling): string {
    return `${pct(since.return_at_ruling_pct)} → ${pct(since.return_now_pct)}`;
}

/** Row column "Since ruling": return then → now, position change, trades since. */
export const SinceRulingCell: React.FC<{ review: ValueTrapReview }> = ({ review }) => {
    const { t } = useTranslation('reports');
    const since = review.since_ruling;
    if (!since) {
        return <div className="text-xs text-slate-400 dark:text-slate-500">—</div>;
    }
    const change = since.position_change ? t(`valueTrapReviews.since.change.${since.position_change}`) : '—';
    const trades = since.trades_since != null ? t('valueTrapReviews.since.trades', { count: since.trades_since }) : '';
    return (
        <div data-testid={`loss-review-since-${review.id}`} className="flex flex-col gap-0.5">
            <span className="font-mono text-xs text-slate-700 dark:text-slate-200">{returnThenNow(since)}</span>
            <span className="text-[10px] text-slate-500 dark:text-slate-400">
                {trades ? t('valueTrapReviews.since.changeAndTrades', { change, trades }) : change}
            </span>
        </div>
    );
};

/** Status chip for a row: open / overdue / ruled / re-check due / resolved (sold | recovered). */
export const ReviewStatusChip: React.FC<{ review: ValueTrapReview }> = ({ review }) => {
    const { t } = useTranslation('reports');
    let key = 'statusOpen';
    let tone = 'bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400';
    if (review.status === 'open' && review.overdue) {
        key = 'overdue';
        tone = 'bg-rose-100 dark:bg-rose-900/30 text-rose-800 dark:text-rose-300';
    } else if (review.status === 'ruled') {
        key = review.recheck_due ? 'statusRecheckDue' : 'statusRuled';
        tone = review.recheck_due
            ? 'bg-amber-100 dark:bg-amber-900/30 text-amber-800 dark:text-amber-400'
            : 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-800 dark:text-emerald-400';
    } else if (review.status === 'resolved_sold') {
        key = 'statusResolvedSold';
    } else if (review.status === 'resolved_recovered') {
        key = 'statusResolvedRecovered';
        tone = 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-800 dark:text-emerald-400';
    }
    return (
        <span className={`inline-flex items-center text-[9.5px] font-bold px-2 py-0.5 rounded ${tone}`}>
            {t(`valueTrapReviews.${key}`)}
        </span>
    );
};
