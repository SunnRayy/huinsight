import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ValueTrapReview } from '../../src/services/api/types';
import { FactsStrip, MemoCard, LotDetailBlock, DecisionHistoryBlock } from './ContextBlocks';
import { StaleBanner } from './StaleBanner';
import type { ValueTrapReviewsState } from './useValueTrapReviews';

/** What the ruling is based on: price freshness, facts, memos, lots, past decisions, case file link. */
export const ReviewContextPanel: React.FC<{ review: ValueTrapReview; state: ValueTrapReviewsState }> = ({ review, state }) => {
    const { t } = useTranslation('reports');
    const {
        contextMap, contextLoading, contextError, refreshingPrice, refreshError, handleRefreshPrice,
        form, setForm, handleConfirmNoMemo, confirmingNoMemo, noMemoError, handleOpenCaseFile,
    } = state;
    const ctx = contextMap[review.id] ?? null;

    return (
        <>
            {/* Context loading / error */}
            {contextLoading[review.id] && (
                <div className="mb-3 text-xs text-slate-400 dark:text-slate-500 italic">
                    {t('valueTrapReviews.loadingContext')}
                </div>
            )}
            {contextError[review.id] && (
                <div className="mb-3 text-xs text-red-500 dark:text-red-400">
                    {contextError[review.id]}
                </div>
            )}

            {ctx && (
                <>
                    {/* Stale banner */}
                    {ctx.position?.freshness?.fresh === false && (
                        <StaleBanner
                            priceDate={ctx.position.price_date ?? ctx.position.snapshot_date ?? '—'}
                            refreshing={refreshingPrice}
                            refreshError={refreshError}
                            onRefresh={() => handleRefreshPrice(review)}
                        />
                    )}

                    {/* Facts strip */}
                    {ctx.position && <FactsStrip context={ctx} />}

                    {/* Memo card */}
                    <MemoCard
                        state={ctx.memo_linkage.state}
                        memos={ctx.memo_linkage.memos}
                        displayText={ctx.memo_linkage.display_text}
                        assetId={ctx.asset_id}
                        linkageAck={form.linkage_ack}
                        onLinkageAckChange={(v) => setForm({ ...form, linkage_ack: v })}
                        onConfirmNoMemo={handleConfirmNoMemo}
                        confirmingNoMemo={!!confirmingNoMemo[ctx.asset_id]}
                        confirmError={noMemoError[ctx.asset_id]}
                    />

                    {/* Analysis blocks */}
                    {ctx.lot_detail && (
                        <LotDetailBlock
                            lotDetail={ctx.lot_detail}
                            costPriceUnit={ctx.position?.cost_price_unit ?? null}
                            currency={ctx.position?.currency ?? 'CNY'}
                        />
                    )}
                    <DecisionHistoryBlock
                        history={ctx.decision_history}
                        total={ctx.decision_history_total ?? ctx.decision_history.length}
                    />

                    {/* Case file link */}
                    <a
                        href="#"
                        onClick={(e) => { e.preventDefault(); handleOpenCaseFile(ctx.case_file.asset_id); }}
                        className="inline-flex items-center gap-1 my-3 text-[11px] text-blue-600 dark:text-blue-400 hover:underline"
                    >
                        {t('valueTrapReviews.openCaseFile')}
                    </a>
                </>
            )}
        </>
    );
};
