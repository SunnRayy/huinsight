import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ValueTrapReview } from '../../src/services/api/types';
import { pct } from './reviewFilters';

/**
 * The three loss rungs of a review (moved out of pages/ValueTrapReviews.tsx). The rung
 * spacing is `escalation_step_pp` from the API (config/verification.yaml), not a constant.
 */
export const EscalationLadder: React.FC<{ review: ValueTrapReview }> = ({ review }) => {
    const { t: translate } = useTranslation('reports');
    const t = review.trigger_threshold_pct;
    const step = review.escalation_step_pp;
    const rungs = [t, t - step, t - 2 * step];
    const loss = review.unrealized_return_pct;

    // Rungs that the current loss has passed (loss <= rung value since both are negative)
    const crossed = rungs.filter(r => loss != null && loss <= r);
    // Deepest = most negative (Math.min on negative numbers)
    const deepest = crossed.length > 0 ? Math.min(...crossed) : null;
    const nextUncrossed = rungs.find(r => !crossed.includes(r));

    // For ruled reviews with next_trigger set, use that; else use first uncrossed rung
    const reArmsAt =
        review.status !== 'open' && review.next_trigger_threshold_pct != null
            ? review.next_trigger_threshold_pct
            : nextUncrossed;
    const noteText = reArmsAt != null ? translate('valueTrapReviews.reArmsAt', { value: pct(reArmsAt) }) : '';

    return (
        <div className="flex items-center gap-0.5">
            {rungs.map((r) => {
                const isCurrent = r === deepest;
                const isCrossed = crossed.includes(r) && !isCurrent;
                const cls = isCurrent
                    ? 'bg-red-500 text-white'
                    : isCrossed
                        ? 'bg-rose-100 dark:bg-rose-900/30 text-rose-800 dark:text-rose-300'
                        : 'border border-dashed border-slate-300 dark:border-slate-600 text-slate-400 dark:text-slate-500 bg-transparent';
                return (
                    <span
                        key={r}
                        className={`inline-flex items-center justify-center w-8 h-5 rounded text-[9.5px] font-mono font-bold ${cls}`}
                        style={isCurrent ? { boxShadow: '0 0 0 2px rgb(239 68 68 / 0.25)' } : undefined}
                    >
                        {r}
                    </span>
                );
            })}
            {noteText && (
                <span className="ml-2 text-[9.5px] font-mono text-slate-400 dark:text-slate-500">
                    {noteText}
                </span>
            )}
        </div>
    );
};
