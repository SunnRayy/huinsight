import React from 'react';
import { Trans, useTranslation } from 'react-i18next';

/**
 * Stale-price banner above the ruling form (moved out of pages/ValueTrapReviews.tsx).
 * A ruling is refused while the price is stale (loss-review-loop A6); "Refresh price" runs
 * the existing price refresh (POST /market-data/refresh) and the page then re-checks.
 */
export const StaleBanner: React.FC<{
    priceDate: string;
    refreshing: boolean;
    refreshError: string | null;
    onRefresh: () => void;
}> = ({ priceDate, refreshing, refreshError, onRefresh }) => {
    const { t } = useTranslation('reports');
    return (
        <div data-testid="loss-review-stale-banner" className="flex flex-wrap items-center gap-2.5 px-3.5 py-2.5 mb-3.5 bg-rose-100 dark:bg-rose-900/30 border border-rose-400/40 dark:border-rose-700/50 rounded-lg text-xs text-rose-800 dark:text-rose-300 font-medium">
            <svg className="w-4 h-4 flex-shrink-0" fill="currentColor" viewBox="0 0 20 20" aria-hidden>
                <path fillRule="evenodd" d="M8.485 2.495c.673-1.167 2.357-1.167 3.03 0l6.28 10.875c.673 1.167-.17 2.625-1.516 2.625H3.72c-1.347 0-2.189-1.458-1.515-2.625L8.485 2.495zM10 5a.75.75 0 01.75.75v3.5a.75.75 0 01-1.5 0v-3.5A.75.75 0 0110 5zm0 9a1 1 0 100-2 1 1 0 000 2z" clipRule="evenodd" />
            </svg>
            <span className="flex-1 min-w-[200px]">
                <Trans
                    t={t}
                    i18nKey="valueTrapReviews.staleBanner"
                    values={{ priceDate }}
                    components={{ b: <b className="font-mono font-bold" /> }}
                />
            </span>
            <button
                type="button"
                onClick={onRefresh}
                disabled={refreshing}
                className="px-3 py-1 rounded-md text-[11px] font-bold bg-white/70 dark:bg-slate-900/40 border border-rose-400/60 hover:bg-white dark:hover:bg-slate-900/70 disabled:opacity-60 transition-colors"
            >
                {refreshing ? t('valueTrapReviews.refreshingPrice') : t('valueTrapReviews.refreshPrice')}
            </button>
            {refreshError && <span className="w-full text-[11px]">{refreshError}</span>}
        </div>
    );
};
