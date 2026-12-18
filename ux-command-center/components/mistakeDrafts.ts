import type { TFunction } from 'i18next';
import type { MistakeProposal, MistakeSourceType, ValueTrapReview } from '../src/services/api/types';
import { pct, shortDate } from './value-trap/reviewFilters';

// Program RVW WS-6 (docs/api-specs/mistakes-log.md Section C): prefilled create-form values for
// a mistake that came from a loss-review ruling (the "Log as a mistake" button, or an accepted
// suggestion). Nothing here saves; the owner edits and presses Save.

export interface MistakeOrigin {
  source_type: MistakeSourceType;
  source_id: number;
  source_key?: string;
}

export interface MistakeDraft {
  error_date: string;
  description: string;
  origin: MistakeOrigin;
}

export const LOSS_REVIEW_FROM = 'loss-review';

/** URL that opens the Mistakes tab with the create form prefilled from a ruled loss review. */
export function logMistakeFromReviewUrl(reviewId: number): string {
  return `/advisor/lessons?tab=mistakes&from=${LOSS_REVIEW_FROM}&review_id=${reviewId}`;
}

/** URL of one entry in the log (the row opens expanded). */
export function mistakeEntryUrl(entryId: number): string {
  return `/advisor/lessons?tab=mistakes&entry=${entryId}`;
}

/** Where an entry's source lives in the app: the loss review or saved AI review itself
 *  (Reviews page deep links, Program RVW WS-7), or its tab when the id is unknown. */
export function sourceUrl(type: MistakeSourceType, id?: number | null): string {
  if (type === 'loss_review') {
    return id != null ? `/advisor/reviews?tab=loss-reviews&review_id=${id}` : '/advisor/reviews?tab=loss-reviews';
  }
  return id != null ? `/advisor/reviews?tab=review&report_id=${id}` : '/advisor/reviews?tab=review';
}

interface LossFacts {
  asset: string;
  ruling: string | null;
  ruledAt: string | null;
  then: number | null;
  now: number | null;
}

function lossReviewText(tr: TFunction, f: LossFacts): string {
  const values = {
    asset: f.asset,
    ruling: f.ruling ? tr(`valueTrapReviews.rulingShort.${f.ruling}`) : '—',
    date: shortDate(f.ruledAt),
    then: pct(f.then),
    now: pct(f.now),
  };
  return f.now == null
    ? tr('unforcedErrors.draft.lossReviewNowUnknown', values)
    : tr('unforcedErrors.draft.lossReview', values);
}

/** Draft from a ruled loss review (GET /reviews/value-trap/{id}); null when it has no ruling. */
export function draftFromLossReview(tr: TFunction, review: ValueTrapReview): MistakeDraft | null {
  if (review.status !== 'ruled' || !review.ruling) return null;
  const ruledAt = review.ruled_at ?? review.last_reviewed_at;
  const since = review.since_ruling;
  return {
    error_date: ruledAt ? ruledAt.slice(0, 10) : '',
    description: lossReviewText(tr, {
      asset: review.asset_name || review.asset_id,
      ruling: review.ruling,
      ruledAt,
      then: since?.return_at_ruling_pct ?? review.unrealized_return_pct,
      now: since?.return_now_pct ?? null,
    }),
    origin: { source_type: 'loss_review', source_id: review.id },
  };
}

/** Draft from an accepted suggestion. */
export function draftFromProposal(tr: TFunction, p: MistakeProposal): MistakeDraft {
  const lr = p.loss_review;
  const description = p.text ?? (lr
    ? lossReviewText(tr, {
      asset: lr.asset_name || lr.asset_id,
      ruling: lr.ruling,
      ruledAt: lr.ruled_at,
      then: lr.return_at_ruling_pct,
      now: lr.return_now_pct,
    })
    : '');
  return {
    error_date: p.suggested_date ?? '',
    description,
    origin: { source_type: p.source_type, source_id: p.source_id, source_key: p.source_key },
  };
}
