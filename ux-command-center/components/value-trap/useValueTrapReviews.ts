import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api, SettingsAPI } from '../../src/services/api';
import type {
    ValueTrapReview, ValueTrapRuling, ValueTrapScanSummary, ValueTrapScanRun,
    ValueTrapLinkageState, ValueTrapRulingSubmission,
} from '../../src/services/api/types';
import { EMPTY_FORM, getSaveExplain, type RulingFormState, type ScanTile, type TabFilter } from './rulingForm';
import { useReviewContexts } from './useReviewContexts';

/** State and actions of the Loss reviews tab: list and tabs, the manual scan, and the open review's ruling form. */
export function useValueTrapReviews() {
    const { t } = useTranslation('reports');
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const deepLinkHandled = useRef<string | null>(null);

    // List + filter state. Every review is loaded once (status=all); the tabs filter it
    // client-side so each tab's count is the same filter as its list.
    const [statusFilter, setStatusFilter] = useState<TabFilter>('open');
    const [allReviews, setAllReviews] = useState<ValueTrapReview[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    // Scan state: the persisted newest run (header line) + this session's manual-scan detail
    const [latestScan, setLatestScan] = useState<ValueTrapScanRun | null | undefined>(undefined);
    const [scanning, setScanning] = useState(false);
    const [scanSummary, setScanSummary] = useState<ValueTrapScanSummary | null>(null);
    const [scanRunAt, setScanRunAt] = useState<string | null>(null);   // client-side timestamp
    const [activeTile, setActiveTile] = useState<ScanTile | null>(null);

    // Expand / form state. reruleId: the ruled review whose "Re-rule" form is open.
    const [expandedId, setExpandedId] = useState<number | null>(null);
    const [reruleId, setReruleId] = useState<number | null>(null);
    const [form, setForm] = useState<RulingFormState>(EMPTY_FORM);
    const [submitting, setSubmitting] = useState(false);
    const [submitError, setSubmitError] = useState<string | null>(null);

    // Refresh-price state (stale-price refusal, loss-review-loop A6)
    const [refreshingPrice, setRefreshingPrice] = useState(false);
    const [refreshError, setRefreshError] = useState<string | null>(null);

    // AI draft state
    const [draftLoading, setDraftLoading] = useState(false);
    const [draftError, setDraftError] = useState<string | null>(null);
    const [draftIs503, setDraftIs503] = useState(false);

    const contexts = useReviewContexts(expandedId);
    const { contextMap, loadContext, fetchContext } = contexts;

    // ── Load reviews + the newest scan ────────────────────────────────────────

    const load = useCallback(async () => {
        setError(null);
        try {
            const [data, scan] = await Promise.all([
                api.getValueTrapReviews('all'),
                // Deliberate (B60): undefined = unknown, and the "last scanned" line is not shown; the reviews still are.
                api.getLatestValueTrapScan().catch(() => undefined),
            ]);
            setAllReviews(data);
            setLatestScan(scan);
        } catch (e) {
            console.error('Failed to fetch value-trap reviews:', e);
            setError(t('valueTrapReviews.errors.load'));
        } finally {
            setLoading(false);
        }
    }, [t]);

    useEffect(() => { load(); }, [load]);

    // ── Handlers ──────────────────────────────────────────────────────────────

    const handleScan = async () => {
        setScanning(true);
        setError(null);
        setScanSummary(null);
        try {
            const summary = await api.scanValueTraps();
            setScanSummary(summary);
            setScanRunAt(new Date().toLocaleString('sv').replace('T', ' ').slice(0, 16));
            await load();
        } catch (e) {
            console.error('Failed to run value-trap scan:', e);
            setError(t('valueTrapReviews.errors.scanFailed'));
        } finally {
            setScanning(false);
        }
    };

    const resetForm = () => {
        setForm(EMPTY_FORM);
        setSubmitError(null);
        setDraftError(null);
        setDraftIs503(false);
        setRefreshError(null);
    };

    const openReviewForm = (review: ValueTrapReview) => {
        setExpandedId(review.id);
        setReruleId(null);
        resetForm();
        fetchContext(review);
    };

    const startRerule = (review: ValueTrapReview) => {
        resetForm();
        setReruleId(review.id);
        fetchContext(review);
    };

    const closeForm = () => {
        setExpandedId(null);
        setReruleId(null);
    };

    // Deep link: open the requested review on the tab that lists it, once per id.
    const requestedReviewId = searchParams.get('review_id');
    useEffect(() => {
        if (loading || !requestedReviewId || deepLinkHandled.current === requestedReviewId) return;
        deepLinkHandled.current = requestedReviewId;
        const review = allReviews.find(r => String(r.id) === requestedReviewId);
        if (!review) return;
        setStatusFilter(review.status === 'open' ? 'open' : review.status === 'ruled' ? 'ruled' : 'resolved');
        setActiveTile(null);
        openReviewForm(review);
        requestAnimationFrame(() => {
            document.querySelector(`[data-testid="loss-review-row-${review.id}"]`)?.scrollIntoView?.({ block: 'start' });
        });
    }, [loading, requestedReviewId, allReviews]);

    const handleSubmitRuling = async (review: ValueTrapReview) => {
        setSubmitting(true);
        setSubmitError(null);
        const body: ValueTrapRulingSubmission = {
            thesis_restated: form.thesis_restated,
            falsification_check: form.falsification_check,
            would_buy_today: form.would_buy_today,
            ruling: form.ruling as ValueTrapRuling,
            adversarial_ack: form.adversarial_ack,
            next_review_date: form.next_review_date || undefined,
            linkage_ack: form.linkage_ack,
        };
        try {
            // An open review is ruled in place; a ruled one gets a NEW review row (Re-rule):
            // its recorded answers are never overwritten.
            if (review.status === 'open') {
                await api.submitValueTrapRuling(review.id, body);
            } else {
                await api.reruleValueTrapReview(review.id, body);
            }
            closeForm();
            await load();
        } catch (e) {
            console.error('Failed to submit value-trap ruling:', e);
            setSubmitError(e instanceof Error ? e.message : t('valueTrapReviews.errors.submitRuling'));
            // Re-check freshness: a stale-price refusal then shows the banner with "Refresh price".
            loadContext(review.id);
        } finally {
            setSubmitting(false);
        }
    };

    const handleRefreshPrice = async (review: ValueTrapReview) => {
        setRefreshingPrice(true);
        setRefreshError(null);
        try {
            await SettingsAPI.refreshMarketData();
            await loadContext(review.id);
            setSubmitError(null);
        } catch (e) {
            console.error('Failed to refresh prices:', e);
            setRefreshError(t('valueTrapReviews.errors.refreshPrice'));
        } finally {
            setRefreshingPrice(false);
        }
    };

    const handleDraft = async (review: ValueTrapReview) => {
        setDraftLoading(true);
        setDraftError(null);
        setDraftIs503(false);
        try {
            const draft = await api.draftValueTrap(review.id);
            setForm(prev => ({
                ...prev,
                thesis_restated: draft.thesis_draft,
                falsification_check: draft.falsification_draft,
                would_buy_today: draft.buy_today_draft,
            }));
        } catch (e) {
            const msg = e instanceof Error ? e.message : t('valueTrapReviews.errors.draftFailed');
            setDraftError(msg);
            const is503 = msg.includes('503') || /no llm|key configured/i.test(msg);
            setDraftIs503(is503);
        } finally {
            setDraftLoading(false);
        }
    };

    const handleOpenCaseFile = (assetId: string) => {
        navigate(`/asset-case-file?asset_id=${encodeURIComponent(assetId)}`);
    };

    const handleTileClick = (tile: ScanTile) => {
        setActiveTile(tile);
        closeForm();
        if (tile === 'deferred') setStatusFilter('deferred');
        else if (tile === 'triggered' || tile === 'evaluated') setStatusFilter('open');
        // Exempt and Excluded: just mark the tile visually, no tab switch
    };

    const handleTabChange = (tab: TabFilter) => {
        setStatusFilter(tab);
        closeForm();
        setActiveTile(null);
    };

    // ── Derived state of the open review's form ───────────────────────────────

    const currentContext = expandedId != null ? contextMap[expandedId] ?? null : null;
    const linkageState: ValueTrapLinkageState | null = currentContext?.memo_linkage?.state ?? null;
    const isUnresolved = linkageState === 'unresolved';

    const isPriceFresh =
        !currentContext?.position ||
        currentContext.position.freshness?.fresh !== false;

    const canDraft =
        form.thesis_restated.trim() === '' &&
        form.falsification_check.trim() === '' &&
        form.would_buy_today.trim() === '';

    const submitDisabled =
        submitting ||
        !form.ruling ||
        (form.ruling === 'hold_with_thesis' && !form.next_review_date) ||
        (form.ruling === 'liquidate' && !form.adversarial_ack) ||
        (isUnresolved && !form.linkage_ack) ||
        !isPriceFresh;

    const saveExplain = getSaveExplain(form, isUnresolved, isPriceFresh, t);

    return {
        ...contexts,
        statusFilter, allReviews, loading, error,
        latestScan, scanning, scanSummary, scanRunAt, activeTile, handleScan, handleTileClick, handleTabChange,
        expandedId, reruleId, setReruleId, openReviewForm, startRerule, closeForm,
        form, setForm, submitting, submitError, handleSubmitRuling, submitDisabled, saveExplain, isPriceFresh,
        refreshingPrice, refreshError, handleRefreshPrice,
        draftLoading, draftError, draftIs503, canDraft, handleDraft, handleOpenCaseFile,
    };
}

export type ValueTrapReviewsState = ReturnType<typeof useValueTrapReviews>;
