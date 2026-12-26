/** Month, amount and flag formatting of the Monthly Attribution page (moved out of MonthlyAttribution.tsx). */
import type { Money } from '../../src/utils/useMoney';

/** Earliest selectable month — reader-era history floor (spec: 2026-01). */
export const MIN_MONTH = '2026-01';

/** The flag's reason: translated for the kinds that have a label, else the server's text. */
export function dqText(t: (key: string) => string, row: { dq_reason?: string | null; dq_detail?: { kind: string } | null }): string | undefined {
    if (row.dq_detail?.kind === 'fx_rate_missing') return t('monthlyAttribution.dq.fxRateMissing');
    if (row.dq_detail?.kind === 'policy_value_updated') return t('monthlyAttribution.dq.policyValueUpdated');
    if (row.dq_detail?.kind === 'money_move_unrecorded') return t('monthlyAttribution.dq.moneyMoveUnrecorded');
    return row.dq_reason ?? undefined;
}

/** Latest *completed* calendar month as YYYY-MM (data is typically not fully
 *  settled for the in-progress month). */
export function defaultMonth(): string {
    const now = new Date();
    const firstOfThisMonth = new Date(now.getFullYear(), now.getMonth(), 1);
    firstOfThisMonth.setMonth(firstOfThisMonth.getMonth() - 1);
    const y = firstOfThisMonth.getFullYear();
    const m = String(firstOfThisMonth.getMonth() + 1).padStart(2, '0');
    return `${y}-${m}`;
}

export interface AmtOpts { compact?: boolean; signed?: boolean }

/** Compact / full amount with the served currency's symbol (K/M suffix, as the page always did). */
export function fmtDisplayVal(symbol: string, displayVal: number, opts: AmtOpts = {}): string {
    const { compact = false, signed = false } = opts;
    const sign = signed ? (displayVal > 0 ? '+' : displayVal < 0 ? '−' : '') : displayVal < 0 ? '−' : '';
    const abs = Math.abs(displayVal);
    if (compact) {
        if (abs >= 1_000_000) return `${sign}${symbol}${(abs / 1_000_000).toFixed(2)}M`;
        if (abs >= 1_000) return `${sign}${symbol}${(abs / 1_000).toFixed(1)}K`;
        return `${sign}${symbol}${abs.toFixed(0)}`;
    }
    return `${sign}${symbol}${abs.toLocaleString('en-US', { maximumFractionDigits: 0 })}`;
}

export const fmtAmt = (m: Money, n: number | null | undefined, opts: AmtOpts = {}): string =>
    n == null ? '—' : fmtDisplayVal(m.symbol, n, opts);
/** One amount: the figure, or a dash with the reason it is unknown (never 0). */
export const amt = (m: Money, n: number | null | undefined, reason: string | null | undefined, opts: AmtOpts = {}) =>
    n == null ? m.node(null, reason) : <span className="money-value">{fmtDisplayVal(m.symbol, n, opts)}</span>;
