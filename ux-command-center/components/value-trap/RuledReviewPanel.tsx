import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import type { UnforcedError, ValueTrapReview } from '../../src/services/api/types';
import { logMistakeFromReviewUrl, mistakeEntryUrl } from '../mistakeDrafts';
import { pct, shortDate } from './reviewFilters';
import { returnThenNow } from './RulingCells';

const EYEBROW = 'text-[9.5px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400';

/**
 * Opening a review that is not open (loss-review-loop A5 / Section B): the recorded answers
 * read-only, the ruling, what happened since, and "Re-rule" as a separate explicit action
 * (a ruled review only). Nothing here can save over the recorded answers.
 */
export const RuledReviewPanel: React.FC<{
    review: ValueTrapReview;
    reruling: boolean;
    onRerule: () => void;
}> = ({ review, reruling, onRerule }) => {
    const { t } = useTranslation('reports');
    const since = review.since_ruling;
    const answers: { key: string; title: string; text: string | null }[] = [
        { key: 'q1', title: t('valueTrapReviews.questions.q1Title'), text: review.thesis_restated },
        { key: 'q2', title: t('valueTrapReviews.questions.q2Title'), text: review.falsification_check },
        { key: 'q3', title: t('valueTrapReviews.questions.q3Title'), text: review.would_buy_today },
    ];
    const resolved = review.status === 'resolved_sold' || review.status === 'resolved_recovered';
    const isRuled = review.status === 'ruled' && !!review.ruling;
    // Mistakes log (docs/api-specs/mistakes-log.md Section C): the live entry logged from this
    // ruling, null when there is none, undefined while unknown (nothing shown yet).
    const [logged, setLogged] = useState<UnforcedError | null | undefined>(undefined);
    const [loggedCheckFailed, setLoggedCheckFailed] = useState(false);
    useEffect(() => {
        if (!isRuled) return undefined;
        let cancelled = false;
        setLoggedCheckFailed(false);
        api.getUnforcedErrors()
            .then((list) => {
                if (!cancelled) setLogged(list.find((e) => e.source_type === 'loss_review' && e.source_id === review.id) ?? null);
            })
            .catch((e) => {
                // Unknown, not "none": offering "Log as a mistake" here could record the same one twice.
                console.error('Failed to check the mistakes log', e);
                if (!cancelled) { setLogged(undefined); setLoggedCheckFailed(true); }
            });
        return () => { cancelled = true; };
    }, [isRuled, review.id]);
    const change = since?.position_change ? t(`valueTrapReviews.since.change.${since.position_change}`) : '—';
    const sinceDetail = since?.trades_since != null
        ? t('valueTrapReviews.since.changeAndTrades', {
            change, trades: t('valueTrapReviews.since.trades', { count: since.trades_since }),
        })
        : change;

    return (
        <div data-testid="loss-review-readonly" className="border border-slate-200 dark:border-border-dark rounded-xl bg-white dark:bg-card-dark px-6 py-5 mb-3.5 space-y-4">
            {review.ruling && (
                <div className="flex flex-wrap items-end gap-6">
                    <div>
                        <div className={EYEBROW}>{t('valueTrapReviews.reviewCols.ruling')}</div>
                        <div className="text-[13px] font-semibold text-slate-800 dark:text-slate-100 mt-0.5">
                            {t(`valueTrapReviews.rulingShort.${review.ruling}`)}
                        </div>
                        <div className="text-[10px] font-mono text-slate-400 dark:text-slate-500">
                            {t('valueTrapReviews.readOnly.ruledOn', { date: shortDate(review.ruled_at) })}
                        </div>
                    </div>
                    <div>
                        <div className={EYEBROW}>{t('valueTrapReviews.rulingCard.nextReviewDate')}</div>
                        <div className={`font-mono text-[13px] font-bold mt-0.5 ${review.recheck_due ? 'text-amber-700 dark:text-amber-400' : 'text-slate-800 dark:text-slate-100'}`}>
                            {shortDate(review.next_review_date)}
                        </div>
                        {review.recheck_due && (
                            <div className="text-[10px] text-amber-700 dark:text-amber-400">{t('valueTrapReviews.statusRecheckDue')}</div>
                        )}
                    </div>
                    {since && (
                        <div data-testid="loss-review-since-panel">
                            <div className={EYEBROW}>{t('valueTrapReviews.reviewCols.sinceRuling')}</div>
                            <div className="font-mono text-[13px] font-bold text-slate-800 dark:text-slate-100 mt-0.5">
                                {returnThenNow(since)}
                            </div>
                            <div className="text-[10px] text-slate-500 dark:text-slate-400">{sinceDetail}</div>
                            {since.return_now_pct == null && since.position_change !== 'closed' && (
                                <div className="text-[10px] text-slate-400 dark:text-slate-500">{t('valueTrapReviews.since.nowUnknown')}</div>
                            )}
                        </div>
                    )}
                </div>
            )}

            {resolved && (
                <div className="text-xs text-slate-600 dark:text-slate-300">
                    {t(review.status === 'resolved_sold' ? 'valueTrapReviews.readOnly.resolvedSold' : 'valueTrapReviews.readOnly.resolvedRecovered', {
                        date: shortDate(review.resolved_at),
                        value: pct(review.resolved_return_pct),
                    })}
                </div>
            )}

            {review.ruling && (
                <div className="space-y-3">
                    {answers.map((a, i) => (
                        <div key={a.key} className="pt-3 border-t border-slate-200/60 dark:border-slate-700/40">
                            <div className="text-[10.5px] font-bold font-mono text-blue-600 dark:text-blue-400 mb-0.5">{String(i + 1).padStart(2, '0')}</div>
                            <div className="text-[12.5px] font-semibold text-slate-800 dark:text-slate-100 mb-1">{a.title}</div>
                            <p className="text-[12.5px] text-slate-700 dark:text-slate-300 whitespace-pre-wrap">
                                {a.text && a.text.trim() ? a.text : t('valueTrapReviews.readOnly.noAnswer')}
                            </p>
                        </div>
                    ))}
                </div>
            )}

            {isRuled && !reruling && loggedCheckFailed && (
                <p role="alert" data-testid="loss-review-mistake-error" className="text-[12px] text-red-600 dark:text-red-400">
                    {t('valueTrapReviews.readOnly.mistakeCheckFailed')}
                </p>
            )}

            {isRuled && !reruling && logged !== undefined && (
                <div className="flex flex-wrap items-center gap-3 pt-1" data-testid="loss-review-mistake-link">
                    {logged ? (
                        <>
                            <span className="text-[12px] font-semibold text-slate-700 dark:text-slate-200">{t('valueTrapReviews.readOnly.loggedMistake')}</span>
                            <Link to={mistakeEntryUrl(logged.id)} className="text-[12px] font-semibold text-blue-600 dark:text-blue-400 hover:underline">
                                {t('valueTrapReviews.readOnly.viewMistake')}
                            </Link>
                        </>
                    ) : (
                        <>
                            <Link
                                to={logMistakeFromReviewUrl(review.id)}
                                className="px-4 py-2 rounded-lg text-sm font-bold border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-500/10 transition-colors"
                            >
                                {t('valueTrapReviews.readOnly.logMistake')}
                            </Link>
                            <span className="text-[11px] text-slate-500 dark:text-slate-400">{t('valueTrapReviews.readOnly.logMistakeHint')}</span>
                        </>
                    )}
                </div>
            )}

            {review.status === 'ruled' && !reruling && (
                <div className="flex items-center gap-3 pt-1">
                    <button
                        type="button"
                        onClick={onRerule}
                        className="px-4 py-2 rounded-lg text-sm font-bold border border-blue-500 text-blue-600 dark:text-blue-400 hover:bg-blue-500/10 transition-colors"
                    >
                        {t('valueTrapReviews.readOnly.rerule')}
                    </button>
                    <span className="text-[11px] text-slate-500 dark:text-slate-400">{t('valueTrapReviews.readOnly.reruleHint')}</span>
                </div>
            )}
        </div>
    );
};
