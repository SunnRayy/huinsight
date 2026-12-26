import React from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { DeferredPanel } from '../components/value-trap/ContextBlocks';
import { LastScannedLine } from '../components/value-trap/LastScannedLine';
import { ReviewList } from '../components/value-trap/ReviewList';
import { ReviewTabBar } from '../components/value-trap/ReviewTabBar';
import { CARD } from '../components/value-trap/rulingForm';
import { ScanSummaryCard } from '../components/value-trap/ScanSummaryCard';
import { useValueTrapReviews } from '../components/value-trap/useValueTrapReviews';

/**
 * The Loss reviews tab of the Reviews page (Program RVW). The page draws the title; the
 * standalone /value-trap-reviews route now redirects here (WS-8).
 * Deep link (WS-7): `?review_id=<id>` opens that review once the list has loaded; an id
 * that is not in the list is ignored.
 * This file only composes the tab; the parts are in `components/value-trap/`.
 */
export const ValueTrapReviews: React.FC = () => {
    const { t } = useTranslation('reports');
    const state = useValueTrapReviews();
    const {
        statusFilter, allReviews, loading, error, latestScan, scanning, scanSummary, scanRunAt, activeTile,
        handleScan, handleTileClick, handleTabChange,
    } = state;

    const today = new Date().toISOString().slice(0, 10);

    const deferredCount = scanSummary?.deferred_unreliable ?? latestScan?.deferred_stale ?? null;

    // ── Render ────────────────────────────────────────────────────────────────

    if (loading) {
        return (
            <div className="p-8 text-center text-slate-500 dark:text-slate-400 text-sm">
                {t('valueTrapReviews.loading')}
            </div>
        );
    }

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

            {scanSummary && (
                <ScanSummaryCard scanSummary={scanSummary} scanRunAt={scanRunAt} activeTile={activeTile} onTileClick={handleTileClick} />
            )}

            <ReviewTabBar allReviews={allReviews} deferredCount={deferredCount} statusFilter={statusFilter} onTabChange={handleTabChange} />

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

            {statusFilter !== 'deferred' && <ReviewList statusFilter={statusFilter} state={state} />}
        </div>
    );
};
