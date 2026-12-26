/** Shared styles, ruling form state and its save rules (moved out of pages/ValueTrapReviews.tsx). */
import type { TFunction } from 'i18next';
import type { ValueTrapRuling } from '../../src/services/api/types';
import type { ReviewTab } from './reviewFilters';

// ── Design tokens ─────────────────────────────────────────────────────────────
export const CARD = 'rounded-xl border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark shadow-sm overflow-hidden';
export const INPUT_CLS = 'w-full text-sm px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800/50 text-slate-800 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/30 transition-colors';
// Row grid: asset · loss % · rungs · days open · ruling · since ruling · status
export const ROW_GRID = { gridTemplateColumns: '2fr 0.8fr 1.6fr 0.8fr 1fr 1.5fr 1fr' };

export type RulingValue = ValueTrapRuling | '';
// Deferred is a UI-only tab (data comes from the scan summary, not a review filter)
export type TabFilter = ReviewTab | 'deferred';
export type ScanTile = 'evaluated' | 'triggered' | 'deferred' | 'exempt' | 'excluded';

export const getRulingOptions = (t: TFunction): { value: ValueTrapRuling; label: string }[] => [
    { value: 'hold_with_thesis', label: t('valueTrapReviews.rulingOptions.hold') },
    { value: 'trim', label: t('valueTrapReviews.rulingOptions.trim') },
    { value: 'liquidate', label: t('valueTrapReviews.rulingOptions.liquidate') },
];

export interface RulingFormState {
    thesis_restated: string;
    falsification_check: string;
    would_buy_today: string;
    ruling: RulingValue;
    adversarial_ack: boolean;
    next_review_date: string;
    linkage_ack: boolean;
}

export const EMPTY_FORM: RulingFormState = {
    thesis_restated: '',
    falsification_check: '',
    would_buy_today: '',
    ruling: '',
    adversarial_ack: false,
    next_review_date: '',
    linkage_ack: false,
};

// ── Helpers ───────────────────────────────────────────────────────────────────

/** Derive the first unmet save gate for display. */
export function getSaveExplain(
    form: RulingFormState,
    isUnresolved: boolean,
    isPriceFresh: boolean,
    t: TFunction,
): { text: string; blocked: boolean } {
    if (!isPriceFresh) return { text: t('valueTrapReviews.saveExplain.stalePrice'), blocked: true };
    if (!form.ruling) return { text: t('valueTrapReviews.saveExplain.selectRuling'), blocked: false };
    if (form.ruling === 'hold_with_thesis' && !form.next_review_date)
        return { text: t('valueTrapReviews.saveExplain.holdNeedsDate'), blocked: true };
    if (form.ruling === 'liquidate' && !form.adversarial_ack)
        return { text: t('valueTrapReviews.saveExplain.liquidateNeedsAck'), blocked: true };
    if (isUnresolved && !form.linkage_ack)
        return { text: t('valueTrapReviews.saveExplain.linkageAckRequired'), blocked: true };
    return { text: '', blocked: false };
}
