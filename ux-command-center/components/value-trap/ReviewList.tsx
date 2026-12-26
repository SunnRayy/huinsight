import React from 'react';
import { useTranslation } from 'react-i18next';
import { filterReviews, type ReviewTab } from './reviewFilters';
import { ReviewRow } from './ReviewRow';
import { CARD, ROW_GRID } from './rulingForm';
import type { ValueTrapReviewsState } from './useValueTrapReviews';

/** Panel: review list (Open / Due / Ruled / Resolved / All) */
export const ReviewList: React.FC<{ statusFilter: ReviewTab; state: ValueTrapReviewsState }> = ({ statusFilter, state }) => {
    const { t } = useTranslation('reports');
    const { allReviews, latestScan } = state;
    const reviews = filterReviews(allReviews, statusFilter);

    // Empty-list text depends on whether any scan has run (loss-review-loop Section B).
    const emptyText = (): string => {
        if (statusFilter === 'open') {
            return latestScan === null ? t('valueTrapReviews.emptyNotScanned') : t('valueTrapReviews.noOpenReviews');
        }
        return t(`valueTrapReviews.empty.${statusFilter}`);
    };

    return (
        <div className={CARD}>
            {/* Table header */}
            <div className="grid gap-3 px-5 py-3 border-b border-slate-100 dark:border-slate-800/50 bg-slate-50/50 dark:bg-slate-900/20"
                style={ROW_GRID}>
                {[
                    t('valueTrapReviews.reviewCols.asset'),
                    t('valueTrapReviews.reviewCols.lossPct'),
                    t('valueTrapReviews.reviewCols.escalation'),
                    t('valueTrapReviews.reviewCols.daysOpen'),
                    t('valueTrapReviews.reviewCols.ruling'),
                    t('valueTrapReviews.reviewCols.sinceRuling'),
                    t('valueTrapReviews.reviewCols.status'),
                ].map((h, i) => (
                    <div key={i} className="text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        {h}
                    </div>
                ))}
            </div>

            {/* Empty state */}
            {reviews.length === 0 && (
                <div data-testid="loss-review-empty" className="px-5 py-10 text-center text-slate-400 dark:text-slate-500 text-sm">
                    {emptyText()}
                </div>
            )}

            {/* Review rows */}
            {reviews.map((review) => <ReviewRow key={review.id} review={review} state={state} />)}
        </div>
    );
};
