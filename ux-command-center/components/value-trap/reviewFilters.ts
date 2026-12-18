import type { ValueTrapReview } from '../../src/services/api/types';

/**
 * Loss-review filter tabs (docs/api-specs/loss-review-loop.md Section B). The page loads
 * every review once (`status=all`) and filters here, so each tab's count is the length of
 * the same filter — the same rules as the API's `status` query (A5):
 * `due` = open and overdue, plus ruled with recheck_due.
 */
export type ReviewTab = 'open' | 'due' | 'ruled' | 'resolved' | 'all';

export const REVIEW_TABS: ReviewTab[] = ['open', 'due', 'ruled', 'resolved', 'all'];

export function isResolved(review: ValueTrapReview): boolean {
    return review.status === 'resolved_sold' || review.status === 'resolved_recovered';
}

export function filterReviews(reviews: ValueTrapReview[], tab: ReviewTab): ValueTrapReview[] {
    switch (tab) {
        case 'open':
            return reviews.filter(r => r.status === 'open');
        case 'due':
            return reviews.filter(r => (r.status === 'open' && r.overdue) || (r.status === 'ruled' && r.recheck_due));
        case 'ruled':
            return reviews.filter(r => r.status === 'ruled');
        case 'resolved':
            return reviews.filter(isResolved);
        default:
            return reviews;
    }
}

export function tabCounts(reviews: ValueTrapReview[]): Record<ReviewTab, number> {
    return {
        open: filterReviews(reviews, 'open').length,
        due: filterReviews(reviews, 'due').length,
        ruled: filterReviews(reviews, 'ruled').length,
        resolved: filterReviews(reviews, 'resolved').length,
        all: reviews.length,
    };
}

/** "2026-11-15 08:30" from an ISO / DuckDB timestamp string; "—" when absent. */
export function shortStamp(value: string | null | undefined): string {
    if (!value) return '—';
    return value.replace('T', ' ').slice(0, 16);
}

export function shortDate(value: string | null | undefined): string {
    if (!value) return '—';
    return value.slice(0, 10);
}

export function pct(v: number | null | undefined): string {
    if (v == null) return '—';
    return `${v.toFixed(1)}%`;
}
