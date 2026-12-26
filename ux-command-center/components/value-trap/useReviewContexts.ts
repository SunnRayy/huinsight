import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import type { ValueTrapContext, ValueTrapReview } from '../../src/services/api/types';

/** Per-review context (position, memos, lots, decisions), loaded when a review is opened, and "confirm no memo". */
export function useReviewContexts(expandedId: number | null) {
    const { t } = useTranslation('reports');

    // Context state (per-review)
    const [contextMap, setContextMap] = useState<Record<number, ValueTrapContext | null>>({});
    const [contextLoading, setContextLoading] = useState<Record<number, boolean>>({});
    const [contextError, setContextError] = useState<Record<number, string | null>>({});

    // Confirm-no-memo state (per-asset)
    const [confirmingNoMemo, setConfirmingNoMemo] = useState<Record<string, boolean>>({});
    const [noMemoError, setNoMemoError] = useState<Record<string, string | null>>({});

    const loadContext = async (id: number) => {
        setContextLoading(prev => ({ ...prev, [id]: true }));
        setContextError(prev => ({ ...prev, [id]: null }));
        try {
            const ctx = await api.getValueTrapContext(id);
            setContextMap(prev => ({ ...prev, [id]: ctx }));
        } catch (e) {
            console.error('Failed to fetch context for review', id, e);
            setContextError(prev => ({
                ...prev,
                [id]: e instanceof Error ? e.message : t('valueTrapReviews.errors.loadContext'),
            }));
            setContextMap(prev => ({ ...prev, [id]: null }));
        } finally {
            setContextLoading(prev => ({ ...prev, [id]: false }));
        }
    };

    const fetchContext = (review: ValueTrapReview) => {
        if (contextMap[review.id] !== undefined || contextLoading[review.id]) return;
        loadContext(review.id);
    };

    const handleConfirmNoMemo = async (assetId: string) => {
        setConfirmingNoMemo(prev => ({ ...prev, [assetId]: true }));
        setNoMemoError(prev => ({ ...prev, [assetId]: null }));
        try {
            await api.confirmNoMemo(assetId);
            if (expandedId != null) loadContext(expandedId);
        } catch (e) {
            console.error('Failed to confirm no memo:', e);
            setNoMemoError(prev => ({ ...prev, [assetId]: t('valueTrapReviews.errors.confirmNoMemo', { message: e instanceof Error ? e.message : '' }) }));
        } finally {
            setConfirmingNoMemo(prev => ({ ...prev, [assetId]: false }));
        }
    };

    return {
        contextMap, contextLoading, contextError, loadContext, fetchContext,
        confirmingNoMemo, noMemoError, handleConfirmNoMemo,
    };
}
