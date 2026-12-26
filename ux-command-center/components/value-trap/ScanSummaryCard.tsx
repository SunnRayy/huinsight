import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ValueTrapScanSummary } from '../../src/services/api/types';
import { CARD, type ScanTile } from './rulingForm';

interface ScanSummaryCardProps {
    scanSummary: ValueTrapScanSummary;
    scanRunAt: string | null;
    activeTile: ScanTile | null;
    onTileClick: (tile: ScanTile) => void;
}

/** Scan summary card: this session's manual scan as clickable tiles, with a line that adds them up. */
export const ScanSummaryCard: React.FC<ScanSummaryCardProps> = ({ scanSummary, scanRunAt, activeTile, onTileClick }) => {
    const { t } = useTranslation('reports');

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

    const SCAN_TILES: { key: ScanTile; label: string; sub: string; value: number; danger?: boolean }[] = [
        { key: 'evaluated', label: t('valueTrapReviews.scanTiles.evaluated'), sub: t('valueTrapReviews.scanTiles.thisScan'), value: scanSummary.evaluated },
        { key: 'triggered', label: t('valueTrapReviews.scanTiles.triggered'), sub: t('valueTrapReviews.scanTiles.newOpenReview'), value: scanSummary.hits, danger: scanSummary.hits > 0 },
        { key: 'deferred', label: t('valueTrapReviews.scanTiles.deferred'), sub: t('valueTrapReviews.scanTiles.staleValuation'), value: scanSummary.deferred_unreliable },
        { key: 'exempt', label: t('valueTrapReviews.scanTiles.exempt'), sub: t('valueTrapReviews.scanTiles.cashLike'), value: scanSummary.exempt_cash_like },
        { key: 'excluded', label: t('valueTrapReviews.scanTiles.excluded'), sub: t('valueTrapReviews.scanTiles.ruleBucket'), value: scanSummary.skipped_bucket },
    ];

    return (
        <div className={CARD}>
            <div className="flex items-stretch">
                {SCAN_TILES.map((tile, i) => {
                    const isActive = activeTile === tile.key;
                    const isLast = i === SCAN_TILES.length - 1;
                    return (
                        <button
                            key={tile.key}
                            onClick={() => onTileClick(tile.key)}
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
    );
};
