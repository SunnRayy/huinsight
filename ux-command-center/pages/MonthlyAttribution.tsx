/**
 * MonthlyAttribution — Reports page (Attribution & Flows Program WS-1)
 *
 * Monthly per-asset Δ market-value decomposition — "this month's change is
 * price action or capital flow?" Contract-first against
 * docs/api-specs/attribution.md (Section B: Frontend).
 *
 * Features:
 *   • From/To month range picker (default: latest completed calendar month;
 *     "To" optional — when set, activates the API's range mode)
 *   • Level toggle: top_class (default) → sub_class → asset, with
 *     click-to-drill (per-asset rows are the drill-down floor — no further
 *     navigation, per owner decision in the spec)
 *   • Summary strip: month totals split price / flows / income + the
 *     classified-flows savings numbers from GET /attribution/summary
 *     (single-month mode only — the /summary endpoint is per-month, not
 *     range-aware; hidden while a range is active)
 *   • Waterfall chart: Start (mv_start) → Price → Trade → Transfer → Income →
 *     Residual → End (mv_end) for the current level's totals, currency- and
 *     demo-mode aware
 *   • dq_flag badges on rows whose residual exceeds the spec's threshold,
 *     with dq_reason surfaced as a tooltip + muted asset-level caption
 *
 * This file only composes the page; the parts are in `pages/monthly-attribution/`.
 */
import React from 'react';
import { ServedCnyNote } from '../components/ServedCnyNote';
import { servedOf } from '../src/services/servedCurrency';
import { useMoney } from '../src/utils/useMoney';
import { AttributionHeader } from './monthly-attribution/AttributionHeader';
import { DecompositionCard } from './monthly-attribution/DecompositionCard';
import { SummaryStrip } from './monthly-attribution/SummaryStrip';
import { useMonthlyAttribution } from './monthly-attribution/useMonthlyAttribution';
import { WaterfallCard } from './monthly-attribution/WaterfallCard';

export const MonthlyAttribution: React.FC = () => {
    const state = useMonthlyAttribution();
    const { monthly, summaryResponse, loading, error, rangeCaption } = state;
    // Amounts are formatted in the currency each response was served in.
    const monthlyMoney = useMoney(servedOf(monthly));
    const summaryMoney = useMoney(servedOf(summaryResponse));

    return (
        <div style={{ minHeight: '100vh', background: 'var(--color-bg)', padding: '24px 28px' }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
                <ServedCnyNote served={monthlyMoney.served} />

                <AttributionHeader state={state} />
                <SummaryStrip state={state} summaryMoney={summaryMoney} />

                {/* Global error */}
                {error && (
                    <div style={{
                        padding: '12px 16px', background: 'var(--color-danger-bg)',
                        border: '1px solid var(--color-danger)', borderRadius: 10,
                        fontSize: 13, color: 'var(--color-danger)',
                    }}>
                        {error}
                    </div>
                )}

                <WaterfallCard monthly={monthly} monthlyMoney={monthlyMoney} loading={loading} rangeCaption={rangeCaption} />
                <DecompositionCard state={state} monthlyMoney={monthlyMoney} />
            </div>
        </div>
    );
};
