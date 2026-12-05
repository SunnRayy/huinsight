import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ValueTrapScanRun } from '../../src/services/api/types';
import { shortStamp } from './reviewFilters';

/**
 * "Last scanned <when> · N evaluated, M skipped for stale prices" from the newest recorded
 * scan (GET /reviews/value-trap/scans/latest). "Not scanned yet" only when no scan row exists;
 * nothing while the row is still loading (`undefined`).
 */
export const LastScannedLine: React.FC<{ scan: ValueTrapScanRun | null | undefined }> = ({ scan }) => {
    const { t } = useTranslation('reports');
    if (scan === undefined) return null;
    const text = scan === null
        ? t('valueTrapReviews.notScannedYet')
        : t('valueTrapReviews.lastScanned', {
            when: shortStamp(scan.started_at),
            evaluated: scan.evaluated,
            skipped: scan.deferred_stale,
        }) + (scan.error ? t('valueTrapReviews.lastScanStopped') : '');
    return (
        <p data-testid="loss-review-last-scanned" className="text-xs text-slate-500 dark:text-slate-400 mt-1 font-mono">
            {text}
        </p>
    );
};
