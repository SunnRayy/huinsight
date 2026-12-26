import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ValueTrapReview } from '../../src/services/api/types';
import { INPUT_CLS, getRulingOptions, type RulingValue } from './rulingForm';
import type { ValueTrapReviewsState } from './useValueTrapReviews';

/** Ruling card: the ruling itself, its next review date, the acknowledgements, and Save. */
export const RulingCard: React.FC<{ review: ValueTrapReview; state: ValueTrapReviewsState }> = ({ review, state }) => {
    const { t } = useTranslation('reports');
    const {
        form, setForm, isPriceFresh, reruleId, setReruleId, closeForm, handleSubmitRuling, submitDisabled,
        submitting, submitError, saveExplain,
    } = state;

    return (
        <div className="border border-slate-200 dark:border-border-dark rounded-xl px-5 py-4">
            <div className="flex items-end gap-4 flex-wrap">
                <div className="flex-1 min-w-[180px]">
                    <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                        {t('valueTrapReviews.rulingCard.ruling')} <span className="text-red-500">*</span>
                    </label>
                    <select
                        className={INPUT_CLS}
                        value={form.ruling}
                        disabled={!isPriceFresh}
                        onChange={(e) => setForm({ ...form, ruling: e.target.value as RulingValue })}
                    >
                        <option value="" disabled>{t('valueTrapReviews.rulingCard.selectRuling')}</option>
                        {getRulingOptions(t).map((opt) => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                        ))}
                    </select>
                </div>

                {/* Hold → next review date (required) */}
                {form.ruling === 'hold_with_thesis' && (
                    <div className="flex-1 min-w-[180px]">
                        <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                            {t('valueTrapReviews.rulingCard.nextReviewDate')} <span className="text-red-500">*</span>
                        </label>
                        <input
                            type="date"
                            className={INPUT_CLS}
                            value={form.next_review_date}
                            onChange={(e) => setForm({ ...form, next_review_date: e.target.value })}
                        />
                    </div>
                )}

                {/* Trim / Liquidate → next review date (optional) */}
                {form.ruling !== '' && form.ruling !== 'hold_with_thesis' && (
                    <div className="flex-1 min-w-[180px]">
                        <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                            {t('valueTrapReviews.rulingCard.nextReviewDate')}
                        </label>
                        <input
                            type="date"
                            className={INPUT_CLS}
                            value={form.next_review_date}
                            onChange={(e) => setForm({ ...form, next_review_date: e.target.value })}
                        />
                    </div>
                )}

                <div className="flex items-end gap-2">
                    <button
                        onClick={() => (reruleId === review.id ? setReruleId(null) : closeForm())}
                        className="px-4 py-2 text-sm font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-lg transition-colors"
                    >
                        {t('valueTrapReviews.rulingCard.cancel')}
                    </button>
                    <button
                        onClick={() => handleSubmitRuling(review)}
                        disabled={submitDisabled}
                        className="px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-400 text-white rounded-lg text-sm font-bold transition-colors"
                    >
                        {submitting ? t('valueTrapReviews.rulingCard.saving') : t('valueTrapReviews.rulingCard.saveRuling')}
                    </button>
                </div>
            </div>

            {/* Liquidate adversarial ack */}
            {form.ruling === 'liquidate' && (
                <label className="flex items-center gap-2 mt-3 text-sm text-red-700 dark:text-red-400 bg-red-50 dark:bg-red-900/10 border border-red-200 dark:border-red-900/30 rounded-lg px-3 py-2 cursor-pointer">
                    <input
                        type="checkbox"
                        className="w-4 h-4 accent-red-600"
                        checked={form.adversarial_ack}
                        onChange={(e) => setForm({ ...form, adversarial_ack: e.target.checked })}
                    />
                    {t('valueTrapReviews.rulingCard.adversarialAck')}
                </label>
            )}

            {/* Save explain line */}
            {saveExplain.text && (
                <div className={`mt-2.5 text-[11px] font-mono ${saveExplain.blocked ? 'text-rose-700 dark:text-rose-400' : 'text-slate-400 dark:text-slate-500'}`}>
                    {saveExplain.text}
                </div>
            )}

            {/* Submit error */}
            {submitError && (
                <p data-testid="loss-review-submit-error" className="mt-2 text-sm text-red-600 dark:text-red-400">{submitError}</p>
            )}
        </div>
    );
};
