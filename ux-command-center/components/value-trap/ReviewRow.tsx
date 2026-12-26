import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ValueTrapReview } from '../../src/services/api/types';
import { EscalationLadder } from './EscalationLadder';
import { ReviewContextPanel } from './ReviewContextPanel';
import { pct } from './reviewFilters';
import { RuledReviewPanel } from './RuledReviewPanel';
import { RulingCard } from './RulingCard';
import { ReviewStatusChip, RulingCell, SinceRulingCell } from './RulingCells';
import { ROW_GRID } from './rulingForm';
import { StructuredReviewForm } from './StructuredReviewForm';
import type { ValueTrapReviewsState } from './useValueTrapReviews';

/** One review: its row in the list, and the detail below it when it is open. */
export const ReviewRow: React.FC<{ review: ValueTrapReview; state: ValueTrapReviewsState }> = ({ review, state }) => {
    const { t } = useTranslation('reports');
    const { expandedId, reruleId, openReviewForm, startRerule, closeForm } = state;
    const isExpanded = expandedId === review.id;
    // An open review is ruled in place; a ruled one only through "Re-rule".
    const showForm = review.status === 'open' || reruleId === review.id;

    return (
        <div className="border-b border-slate-100 dark:border-slate-800/50 last:border-b-0">
            {/* Row */}
            <div
                className={[
                    'grid gap-3 px-5 py-3.5 cursor-pointer transition-colors items-center',
                    'hover:bg-slate-50/60 dark:hover:bg-slate-800/20',
                    review.overdue ? 'bg-red-50/60 dark:bg-red-900/10' : '',
                ].join(' ')}
                style={ROW_GRID}
                data-testid={`loss-review-row-${review.id}`}
                onClick={() => (isExpanded ? closeForm() : openReviewForm(review))}
            >
                {/* Col 1: Asset */}
                <div>
                    <div className="text-[13px] font-semibold text-slate-800 dark:text-slate-100">
                        {review.asset_name || review.asset_id}
                    </div>
                    <div className="text-[10.5px] font-mono text-slate-400 dark:text-slate-500 mt-0.5">
                        {review.asset_id}
                    </div>
                </div>

                {/* Col 2: Loss % */}
                <div className="font-mono font-bold text-[15px] text-rose-700 dark:text-rose-400">
                    {pct(review.unrealized_return_pct)}
                </div>

                {/* Col 3: Escalation ladder */}
                <EscalationLadder review={review} />

                {/* Col 4: Days open */}
                <div className={[
                    'font-mono text-xs',
                    review.overdue
                        ? 'text-rose-700 dark:text-rose-400 font-bold'
                        : 'text-slate-600 dark:text-slate-300',
                ].join(' ')}>
                    {review.days_open != null ? `${review.days_open}d` : '—'}
                    {review.overdue && review.status === 'open' && (
                        <span className="ml-1.5 inline-flex items-center text-[9.5px] font-bold px-1.5 py-0.5 rounded bg-rose-100 dark:bg-rose-900/30 text-rose-800 dark:text-rose-300">
                            {t('valueTrapReviews.overdue')}
                        </span>
                    )}
                </div>

                {/* Col 5: Ruling */}
                <RulingCell review={review} />

                {/* Col 6: Since ruling */}
                <SinceRulingCell review={review} />

                {/* Col 7: Status + chevron */}
                <div className="flex items-center gap-2">
                    <ReviewStatusChip review={review} />
                    <svg
                        className={`w-4 h-4 text-slate-400 dark:text-slate-500 transition-transform ${isExpanded ? 'rotate-90' : ''}`}
                        fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2} aria-hidden
                    >
                        <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
                    </svg>
                </div>
            </div>

            {/* Expanded detail */}
            {isExpanded && (
                <div className="px-5 pb-6 pt-3 bg-slate-50/40 dark:bg-slate-900/10 border-t border-slate-100 dark:border-slate-800/50">
                    {/* A review that is not open: its record, read-only */}
                    {review.status !== 'open' && (
                        <RuledReviewPanel
                            review={review}
                            reruling={reruleId === review.id}
                            onRerule={() => startRerule(review)}
                        />
                    )}
                    {showForm && (<>
                    {reruleId === review.id && (
                        <div data-testid="loss-review-rerule-note" className="mb-3 text-xs font-semibold text-blue-700 dark:text-blue-400">
                            {t('valueTrapReviews.readOnly.reruleFormTitle')}
                        </div>
                    )}
                    <ReviewContextPanel review={review} state={state} />
                    <StructuredReviewForm review={review} state={state} />
                    <RulingCard review={review} state={state} />
                    </>)}
                </div>
            )}
        </div>
    );
};
