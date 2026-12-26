import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ValueTrapReview } from '../../src/services/api/types';
import { INPUT_CLS } from './rulingForm';
import type { ValueTrapReviewsState } from './useValueTrapReviews';

/** Structured review (questions doc): the three written answers, with the optional AI draft. */
export const StructuredReviewForm: React.FC<{ review: ValueTrapReview; state: ValueTrapReviewsState }> = ({ review, state }) => {
    const { t } = useTranslation('reports');
    const { form, setForm, draftLoading, draftError, draftIs503, canDraft, isPriceFresh, handleDraft } = state;

    return (
        <div className="border border-slate-200 dark:border-border-dark rounded-xl bg-slate-50 dark:bg-slate-900/30 px-6 py-5 mb-3.5">
            <div className="flex items-center justify-between mb-1.5">
                <div className="text-[13px] font-bold text-slate-900 dark:text-slate-100">
                    {t('valueTrapReviews.structuredReview.title')}
                </div>
                <button
                    onClick={() => handleDraft(review)}
                    disabled={draftLoading || !canDraft || !isPriceFresh}
                    title={
                        !isPriceFresh
                            ? t('valueTrapReviews.structuredReview.draftBlockedStale')
                            : !canDraft
                                ? t('valueTrapReviews.structuredReview.draftClearFields')
                                : t('valueTrapReviews.structuredReview.draftHint')
                    }
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-[11.5px] font-bold border border-indigo-400 dark:border-indigo-600 text-indigo-600 dark:text-indigo-400 bg-indigo-500/8 hover:bg-indigo-500/15 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                    style={{ background: 'rgb(99 102 241 / 0.08)' }}
                >
                    <svg className="w-3.5 h-3.5" fill="currentColor" viewBox="0 0 20 20" aria-hidden>
                        <path d="M15.98 1.804a1 1 0 00-1.96 0l-.24 1.192a1 1 0 01-.784.785l-1.192.238a1 1 0 000 1.962l1.192.238a1 1 0 01.785.785l.238 1.192a1 1 0 001.962 0l.238-1.192a1 1 0 01.785-.785l1.192-.238a1 1 0 000-1.962l-1.192-.238a1 1 0 01-.785-.785l-.238-1.192zM6.949 5.684a1 1 0 00-1.898 0l-.683 2.051a1 1 0 01-.633.633l-2.051.683a1 1 0 000 1.898l2.051.684a1 1 0 01.633.632l.683 2.051a1 1 0 001.898 0l.683-2.051a1 1 0 01.633-.633l2.051-.683a1 1 0 000-1.898l-2.051-.683a1 1 0 01-.633-.633L6.95 5.684z" />
                    </svg>
                    {draftLoading ? t('valueTrapReviews.structuredReview.drafting') : t('valueTrapReviews.structuredReview.draftWithAI')}
                </button>
            </div>

            {/* LLM unavailable danger strip (503) */}
            {draftIs503 && draftError && (
                <div className="flex items-center gap-2 mt-2 mb-3 px-3 py-2 rounded-lg bg-rose-100 dark:bg-rose-900/30 text-[11.5px] text-rose-800 dark:text-rose-300">
                    <svg className="w-4 h-4 flex-shrink-0" fill="currentColor" viewBox="0 0 20 20" aria-hidden>
                        <path fillRule="evenodd" d="M18 10a8 8 0 11-16 0 8 8 0 0116 0zm-7 4a1 1 0 11-2 0 1 1 0 012 0zm-1-9a1 1 0 00-1 1v4a1 1 0 102 0V6a1 1 0 00-1-1z" clipRule="evenodd" />
                    </svg>
                    {t('valueTrapReviews.structuredReview.noLlmKey')}
                </div>
            )}
            {/* Other draft errors */}
            {!draftIs503 && draftError && (
                <p className="mt-2 mb-3 text-xs text-amber-600 dark:text-amber-400 bg-amber-50 dark:bg-amber-900/20 rounded px-3 py-2 border border-amber-200 dark:border-amber-800">
                    {draftError}
                </p>
            )}

            {/* Q1 */}
            <div className="pt-4 border-t border-slate-200/60 dark:border-slate-700/40">
                <div className="text-[10.5px] font-bold font-mono text-blue-600 dark:text-blue-400 mb-0.5">01</div>
                <div className="text-[13px] font-semibold text-slate-800 dark:text-slate-100 mb-2">
                    {t('valueTrapReviews.questions.q1Title')}
                </div>
                <textarea
                    className={INPUT_CLS}
                    rows={6}
                    style={{ overflow: 'hidden', minHeight: '9rem', resize: 'vertical' }}
                    placeholder={t('valueTrapReviews.questions.q1Placeholder')}
                    value={form.thesis_restated}
                    onInput={(e) => {
                        const t = e.currentTarget;
                        t.style.height = 'auto';
                        t.style.height = `${t.scrollHeight}px`;
                    }}
                    onChange={(e) => setForm({ ...form, thesis_restated: e.target.value })}
                />
            </div>

            {/* Q2 */}
            <div className="pt-4 border-t border-slate-200/60 dark:border-slate-700/40">
                <div className="text-[10.5px] font-bold font-mono text-blue-600 dark:text-blue-400 mb-0.5">02</div>
                <div className="text-[13px] font-semibold text-slate-800 dark:text-slate-100 mb-1">
                    {t('valueTrapReviews.questions.q2Title')}
                </div>
                <div className="text-[10.5px] font-mono text-slate-400 dark:text-slate-500 mb-2">
                    {t('valueTrapReviews.questions.q2Hint')}
                </div>
                <textarea
                    className={INPUT_CLS}
                    rows={6}
                    style={{ overflow: 'hidden', minHeight: '9rem', resize: 'vertical' }}
                    placeholder={t('valueTrapReviews.questions.q2Placeholder')}
                    value={form.falsification_check}
                    onInput={(e) => {
                        const t = e.currentTarget;
                        t.style.height = 'auto';
                        t.style.height = `${t.scrollHeight}px`;
                    }}
                    onChange={(e) => setForm({ ...form, falsification_check: e.target.value })}
                />
            </div>

            {/* Q3 */}
            <div className="pt-4 border-t border-slate-200/60 dark:border-slate-700/40">
                <div className="text-[10.5px] font-bold font-mono text-blue-600 dark:text-blue-400 mb-0.5">03</div>
                <div className="text-[13px] font-semibold text-slate-800 dark:text-slate-100 mb-1">
                    {t('valueTrapReviews.questions.q3Title')}
                </div>
                <div className="text-[10.5px] font-mono text-slate-400 dark:text-slate-500 mb-2">
                    {t('valueTrapReviews.questions.q3Hint')}
                </div>
                <textarea
                    className={INPUT_CLS}
                    rows={6}
                    style={{ overflow: 'hidden', minHeight: '9rem', resize: 'vertical' }}
                    placeholder={t('valueTrapReviews.questions.q3Placeholder')}
                    value={form.would_buy_today}
                    onInput={(e) => {
                        const t = e.currentTarget;
                        t.style.height = 'auto';
                        t.style.height = `${t.scrollHeight}px`;
                    }}
                    onChange={(e) => setForm({ ...form, would_buy_today: e.target.value })}
                />
            </div>
        </div>
    );
};
