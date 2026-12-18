import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api, SettingsAPI } from '../src/services/api';
import type {
    ValueTrapReview, ValueTrapRuling, ValueTrapScanSummary, ValueTrapScanRun,
    ValueTrapContext, ValueTrapLinkageState, ValueTrapRulingSubmission,
} from '../src/services/api/types';
import {
    FactsStrip, MemoCard, LotDetailBlock, DecisionHistoryBlock, DeferredPanel,
} from '../components/value-trap/ContextBlocks';
import { EscalationLadder } from '../components/value-trap/EscalationLadder';
import { LastScannedLine } from '../components/value-trap/LastScannedLine';
import { RuledReviewPanel } from '../components/value-trap/RuledReviewPanel';
import { ReviewStatusChip, RulingCell, SinceRulingCell } from '../components/value-trap/RulingCells';
import { StaleBanner } from '../components/value-trap/StaleBanner';
import {
    REVIEW_TABS, filterReviews, pct, tabCounts, type ReviewTab,
} from '../components/value-trap/reviewFilters';

// ── Design tokens ─────────────────────────────────────────────────────────────
const CARD = 'rounded-xl border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark shadow-sm overflow-hidden';
const INPUT_CLS = 'w-full text-sm px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800/50 text-slate-800 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/30 transition-colors';
// Row grid: asset · loss % · rungs · days open · ruling · since ruling · status
const ROW_GRID = { gridTemplateColumns: '2fr 0.8fr 1.6fr 0.8fr 1fr 1.5fr 1fr' };

type RulingValue = ValueTrapRuling | '';
// Deferred is a UI-only tab (data comes from the scan summary, not a review filter)
type TabFilter = ReviewTab | 'deferred';
type ScanTile = 'evaluated' | 'triggered' | 'deferred' | 'exempt' | 'excluded';

const getRulingOptions = (t: TFunction): { value: ValueTrapRuling; label: string }[] => [
    { value: 'hold_with_thesis', label: t('valueTrapReviews.rulingOptions.hold') },
    { value: 'trim', label: t('valueTrapReviews.rulingOptions.trim') },
    { value: 'liquidate', label: t('valueTrapReviews.rulingOptions.liquidate') },
];

interface RulingFormState {
    thesis_restated: string;
    falsification_check: string;
    would_buy_today: string;
    ruling: RulingValue;
    adversarial_ack: boolean;
    next_review_date: string;
    linkage_ack: boolean;
}

const EMPTY_FORM: RulingFormState = {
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
function getSaveExplain(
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

// ── Main Page ─────────────────────────────────────────────────────────────────

/**
 * The Loss reviews tab of the Reviews page (Program RVW). The page draws the title; the
 * standalone /value-trap-reviews route now redirects here (WS-8).
 * Deep link (WS-7): `?review_id=<id>` opens that review once the list has loaded; an id
 * that is not in the list is ignored.
 */
export const ValueTrapReviews: React.FC = () => {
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

    // Context state (per-review)
    const [contextMap, setContextMap] = useState<Record<number, ValueTrapContext | null>>({});
    const [contextLoading, setContextLoading] = useState<Record<number, boolean>>({});
    const [contextError, setContextError] = useState<Record<number, string | null>>({});

    // Refresh-price state (stale-price refusal, loss-review-loop A6)
    const [refreshingPrice, setRefreshingPrice] = useState(false);
    const [refreshError, setRefreshError] = useState<string | null>(null);

    // AI draft state
    const [draftLoading, setDraftLoading] = useState(false);
    const [draftError, setDraftError] = useState<string | null>(null);
    const [draftIs503, setDraftIs503] = useState(false);

    // Confirm-no-memo state (per-asset)
    const [confirmingNoMemo, setConfirmingNoMemo] = useState<Record<string, boolean>>({});

    const today = new Date().toISOString().slice(0, 10);

    // ── Load reviews + the newest scan ────────────────────────────────────────

    const load = useCallback(async () => {
        setError(null);
        try {
            const [data, scan] = await Promise.all([
                api.getValueTrapReviews('all'),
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

    // ── Context loading ───────────────────────────────────────────────────────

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

    const handleConfirmNoMemo = async (assetId: string) => {
        setConfirmingNoMemo(prev => ({ ...prev, [assetId]: true }));
        try {
            await api.confirmNoMemo(assetId);
            if (expandedId != null) loadContext(expandedId);
        } catch (e) {
            console.error('Failed to confirm no memo:', e);
        } finally {
            setConfirmingNoMemo(prev => ({ ...prev, [assetId]: false }));
        }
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

    // ── Derived state ─────────────────────────────────────────────────────────

    const reviews = statusFilter === 'deferred' ? [] : filterReviews(allReviews, statusFilter);
    const counts = tabCounts(allReviews);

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

    const deferredCount = scanSummary?.deferred_unreliable ?? latestScan?.deferred_stale ?? null;

    // Reconciliation equation for scan banner footer
    function buildReconciliationLine(s: ValueTrapScanSummary, ts: string | null): string {
        const eq = [
            t('valueTrapReviews.reconciliation.evaluated', { count: s.evaluated }),
            t('valueTrapReviews.reconciliation.deferred', { count: s.deferred_unreliable }),
            t('valueTrapReviews.reconciliation.exempt', { count: s.exempt_cash_like }),
            t('valueTrapReviews.reconciliation.excluded', { count: s.skipped_bucket }),
        ];
        if (s.skipped_no_cost > 0) eq.push(t('valueTrapReviews.reconciliation.zeroCost', { count: s.skipped_no_cost }));
        const parts: string[] = [t('valueTrapReviews.reconciliation.holdingsScanned', { count: s.scanned })];
        if (ts) parts.push(t('valueTrapReviews.reconciliation.lastRun', { ts }));
        parts.push(eq.join(' + ') + ` = ${s.scanned}`);
        return parts.join(' · ');
    }

    // Empty-list text depends on whether any scan has run (loss-review-loop Section B).
    const emptyText = (): string => {
        if (statusFilter === 'open') {
            return latestScan === null ? t('valueTrapReviews.emptyNotScanned') : t('valueTrapReviews.noOpenReviews');
        }
        return t(`valueTrapReviews.empty.${statusFilter}`);
    };

    // ── Render ────────────────────────────────────────────────────────────────

    if (loading) {
        return (
            <div className="p-8 text-center text-slate-500 dark:text-slate-400 text-sm">
                {t('valueTrapReviews.loading')}
            </div>
        );
    }

    const TABS: { key: TabFilter; label: string; count: number | null }[] = [
        ...REVIEW_TABS.map(key => ({ key, label: t(`valueTrapReviews.tabs.${key}`), count: counts[key] })),
        { key: 'deferred', label: t('valueTrapReviews.tabs.deferred'), count: deferredCount },
    ];

    const SCAN_TILES: { key: ScanTile; label: string; sub: string; value: number; danger?: boolean }[] = scanSummary
        ? [
            { key: 'evaluated', label: t('valueTrapReviews.scanTiles.evaluated'), sub: t('valueTrapReviews.scanTiles.thisScan'), value: scanSummary.evaluated },
            { key: 'triggered', label: t('valueTrapReviews.scanTiles.triggered'), sub: t('valueTrapReviews.scanTiles.newOpenReview'), value: scanSummary.hits, danger: scanSummary.hits > 0 },
            { key: 'deferred', label: t('valueTrapReviews.scanTiles.deferred'), sub: t('valueTrapReviews.scanTiles.staleValuation'), value: scanSummary.deferred_unreliable },
            { key: 'exempt', label: t('valueTrapReviews.scanTiles.exempt'), sub: t('valueTrapReviews.scanTiles.cashLike'), value: scanSummary.exempt_cash_like },
            { key: 'excluded', label: t('valueTrapReviews.scanTiles.excluded'), sub: t('valueTrapReviews.scanTiles.ruleBucket'), value: scanSummary.skipped_bucket },
        ]
        : [];

    return (
        <div
            data-testid="value-trap-reviews-page"
            className="w-full space-y-5"
        >
            {/* ── Error banner ── */}
            {error && (
                <div className="flex items-center gap-2 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800/50 rounded-lg px-4 py-3">
                    <svg className="w-4 h-4 text-red-500 flex-shrink-0" fill="currentColor" viewBox="0 0 20 20" aria-hidden>
                        <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zM8.28 7.22a.75.75 0 00-1.06 1.06L8.94 10l-1.72 1.72a.75.75 0 101.06 1.06L10 11.06l1.72 1.72a.75.75 0 101.06-1.06L11.06 10l1.72-1.72a.75.75 0 00-1.06-1.06L10 8.94 8.28 7.22z" clipRule="evenodd" />
                    </svg>
                    <p className="text-red-700 dark:text-red-300 text-sm">{error}</p>
                </div>
            )}

            {/* ── Page header ── */}
            <header className="flex justify-between items-start gap-4">
                <div>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                        {t('valueTrapReviews.subtitle')}
                    </p>
                    <LastScannedLine scan={latestScan} />
                </div>
                <button
                    onClick={handleScan}
                    disabled={scanning}
                    className="flex-shrink-0 flex items-center gap-2 px-5 py-2 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-400 text-white rounded-lg text-sm font-bold transition-colors shadow-sm"
                    style={{ boxShadow: '0 10px 15px -3px rgb(59 130 246 / 0.20), 0 4px 6px -4px rgb(59 130 246 / 0.20)' }}
                >
                    <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2} aria-hidden>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M9 3H5a2 2 0 00-2 2v4m6-6h10a2 2 0 012 2v4M9 3v18m0 0h10a2 2 0 002-2V9M9 21H5a2 2 0 01-2-2V9m0 0h18" />
                    </svg>
                    {scanning ? t('valueTrapReviews.scanning') : t('valueTrapReviews.runScanNow')}
                </button>
            </header>

            {/* ── Scan summary card ── */}
            {scanSummary && (
                <div className={CARD}>
                    <div className="flex items-stretch">
                        {SCAN_TILES.map((tile, i) => {
                            const isActive = activeTile === tile.key;
                            const isLast = i === SCAN_TILES.length - 1;
                            return (
                                <button
                                    key={tile.key}
                                    onClick={() => handleTileClick(tile.key)}
                                    className={[
                                        'flex-1 flex flex-col gap-1 px-4 py-3.5 text-left cursor-pointer transition-colors',
                                        !isLast ? 'border-r border-slate-100 dark:border-slate-800/60' : '',
                                        isActive
                                            ? 'bg-blue-500/10 dark:bg-blue-500/10'
                                            : 'hover:bg-slate-50 dark:hover:bg-slate-800/30',
                                    ].join(' ')}
                                >
                                    <div className={[
                                        'font-mono font-bold text-[22px] leading-none',
                                        tile.value === 0
                                            ? 'text-slate-400 dark:text-slate-500'
                                            : tile.danger
                                                ? 'text-rose-700 dark:text-rose-400'
                                                : 'text-slate-900 dark:text-slate-100',
                                    ].join(' ')}>
                                        {tile.value}
                                    </div>
                                    <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                                        {tile.label}
                                    </div>
                                    <div className="text-[10px] font-mono text-slate-400 dark:text-slate-500">
                                        {tile.sub}
                                    </div>
                                </button>
                            );
                        })}
                    </div>
                    <div className="px-5 py-3 font-mono text-[10.5px] text-slate-400 dark:text-slate-500 border-t border-slate-100 dark:border-slate-800/50">
                        {buildReconciliationLine(scanSummary, scanRunAt)}
                    </div>
                </div>
            )}

            {/* ── Filter tabs ── */}
            <div className="flex flex-wrap items-center gap-1">
                {TABS.map((tab) => (
                    <button
                        key={tab.key}
                        data-testid={`loss-review-tab-${tab.key}`}
                        onClick={() => handleTabChange(tab.key)}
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

            {/* ── Panel: Deferred ── */}
            {statusFilter === 'deferred' && (
                <div className={CARD}>
                    {scanSummary ? (
                        <DeferredPanel
                            assets={scanSummary.deferred_assets ?? []}
                            today={today}
                        />
                    ) : (
                        <div className="px-5 py-12 text-center text-slate-400 dark:text-slate-500 text-sm">
                            <Trans
                                t={t}
                                i18nKey="valueTrapReviews.noScanYet"
                                components={{ b: <span className="font-semibold text-slate-600 dark:text-slate-300" /> }}
                            />
                        </div>
                    )}
                </div>
            )}

            {/* ── Panel: review list (Open / Due / Ruled / Resolved / All) ── */}
            {statusFilter !== 'deferred' && (
                <div className={CARD}>
                    {/* Table header */}
                    <div className="grid gap-3 px-5 py-3 border-b border-slate-100 dark:border-slate-800/50 bg-slate-50/50 dark:bg-slate-900/20"
                        style={ROW_GRID}>
                        {[
                            t('valueTrapReviews.reviewCols.asset'),
                            t('valueTrapReviews.reviewCols.lossPct'),
                            t('valueTrapReviews.reviewCols.escalation'),
                            t('valueTrapReviews.reviewCols.daysOpen'),
                            t('valueTrapReviews.reviewCols.ruling'),
                            t('valueTrapReviews.reviewCols.sinceRuling'),
                            t('valueTrapReviews.reviewCols.status'),
                        ].map((h, i) => (
                            <div key={i} className="text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                                {h}
                            </div>
                        ))}
                    </div>

                    {/* Empty state */}
                    {reviews.length === 0 && (
                        <div data-testid="loss-review-empty" className="px-5 py-10 text-center text-slate-400 dark:text-slate-500 text-sm">
                            {emptyText()}
                        </div>
                    )}

                    {/* Review rows */}
                    {reviews.map((review) => {
                        const isExpanded = expandedId === review.id;
                        const ctx = contextMap[review.id] ?? null;
                        // An open review is ruled in place; a ruled one only through "Re-rule".
                        const showForm = review.status === 'open' || reruleId === review.id;

                        return (
                            <div
                                key={review.id}
                                className="border-b border-slate-100 dark:border-slate-800/50 last:border-b-0"
                            >
                                {/* Row */}
                                <div
                                    className={[
                                        'grid gap-3 px-5 py-3.5 cursor-pointer transition-colors items-center',
                                        'hover:bg-slate-50/60 dark:hover:bg-slate-800/20',
                                        review.overdue ? 'bg-red-50/60 dark:bg-red-900/10' : '',
                                    ].join(' ')}
                                    style={ROW_GRID}
                                    data-testid={`loss-review-row-${review.id}`}
                                    onClick={() => (isExpanded ? closeForm() : openReviewForm(review))}
                                >
                                    {/* Col 1: Asset */}
                                    <div>
                                        <div className="text-[13px] font-semibold text-slate-800 dark:text-slate-100">
                                            {review.asset_name || review.asset_id}
                                        </div>
                                        <div className="text-[10.5px] font-mono text-slate-400 dark:text-slate-500 mt-0.5">
                                            {review.asset_id}
                                        </div>
                                    </div>

                                    {/* Col 2: Loss % */}
                                    <div className="font-mono font-bold text-[15px] text-rose-700 dark:text-rose-400">
                                        {pct(review.unrealized_return_pct)}
                                    </div>

                                    {/* Col 3: Escalation ladder */}
                                    <EscalationLadder review={review} />

                                    {/* Col 4: Days open */}
                                    <div className={[
                                        'font-mono text-xs',
                                        review.overdue
                                            ? 'text-rose-700 dark:text-rose-400 font-bold'
                                            : 'text-slate-600 dark:text-slate-300',
                                    ].join(' ')}>
                                        {review.days_open != null ? `${review.days_open}d` : '—'}
                                        {review.overdue && review.status === 'open' && (
                                            <span className="ml-1.5 inline-flex items-center text-[9.5px] font-bold px-1.5 py-0.5 rounded bg-rose-100 dark:bg-rose-900/30 text-rose-800 dark:text-rose-300">
                                                {t('valueTrapReviews.overdue')}
                                            </span>
                                        )}
                                    </div>

                                    {/* Col 5: Ruling */}
                                    <RulingCell review={review} />

                                    {/* Col 6: Since ruling */}
                                    <SinceRulingCell review={review} />

                                    {/* Col 7: Status + chevron */}
                                    <div className="flex items-center gap-2">
                                        <ReviewStatusChip review={review} />
                                        <svg
                                            className={`w-4 h-4 text-slate-400 dark:text-slate-500 transition-transform ${isExpanded ? 'rotate-90' : ''}`}
                                            fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2} aria-hidden
                                        >
                                            <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
                                        </svg>
                                    </div>
                                </div>

                                {/* Expanded detail */}
                                {isExpanded && (
                                    <div className="px-5 pb-6 pt-3 bg-slate-50/40 dark:bg-slate-900/10 border-t border-slate-100 dark:border-slate-800/50">
                                        {/* A review that is not open: its record, read-only */}
                                        {review.status !== 'open' && (
                                            <RuledReviewPanel
                                                review={review}
                                                reruling={reruleId === review.id}
                                                onRerule={() => startRerule(review)}
                                            />
                                        )}
                                        {showForm && (<>
                                        {reruleId === review.id && (
                                            <div data-testid="loss-review-rerule-note" className="mb-3 text-xs font-semibold text-blue-700 dark:text-blue-400">
                                                {t('valueTrapReviews.readOnly.reruleFormTitle')}
                                            </div>
                                        )}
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

                                        {/* ── Structured review (questions doc) ── */}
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

                                        {/* ── Ruling card ── */}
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
                                        </>)}
                                    </div>
                                )}
                            </div>
                        );
                    })}
                </div>
            )}

        </div>
    );
};
