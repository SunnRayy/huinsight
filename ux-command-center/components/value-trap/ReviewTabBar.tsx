import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ValueTrapReview } from '../../src/services/api/types';
import { REVIEW_TABS, tabCounts } from './reviewFilters';
import type { TabFilter } from './rulingForm';

interface ReviewTabBarProps {
    allReviews: ValueTrapReview[];
    deferredCount: number | null;
    statusFilter: TabFilter;
    onTabChange: (tab: TabFilter) => void;
}

/** Filter tabs with their counts. */
export const ReviewTabBar: React.FC<ReviewTabBarProps> = ({ allReviews, deferredCount, statusFilter, onTabChange }) => {
    const { t } = useTranslation('reports');
    const counts = tabCounts(allReviews);

    const TABS: { key: TabFilter; label: string; count: number | null }[] = [
        ...REVIEW_TABS.map(key => ({ key, label: t(`valueTrapReviews.tabs.${key}`), count: counts[key] })),
        { key: 'deferred', label: t('valueTrapReviews.tabs.deferred'), count: deferredCount },
    ];

    return (
        <div className="flex flex-wrap items-center gap-1">
            {TABS.map((tab) => (
                <button
                    key={tab.key}
                    data-testid={`loss-review-tab-${tab.key}`}
                    onClick={() => onTabChange(tab.key)}
                    className={[
                        'px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors border',
                        statusFilter === tab.key
                            ? 'bg-blue-600 text-white border-transparent'
                            : 'bg-white dark:bg-card-dark text-slate-600 dark:text-slate-300 border-slate-200 dark:border-border-dark hover:bg-slate-50 dark:hover:bg-slate-800/40',
                    ].join(' ')}
                >
                    {tab.label}
                    {tab.count != null ? (
                        <span className={`ml-1.5 ${statusFilter === tab.key ? 'opacity-70' : 'opacity-50'}`}>
                            ({tab.count})
                        </span>
                    ) : (
                        tab.key === 'deferred' && (
                            <span className="ml-1.5 opacity-50">(—)</span>
                        )
                    )}
                </button>
            ))}
        </div>
    );
};
