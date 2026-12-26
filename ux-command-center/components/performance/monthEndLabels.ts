import type { TFunction } from 'i18next';
import type { MonthEndInput, MonthEndMonth } from '../../src/services/api';
import type { MonthCell } from '../operations';

/** "November 2026" / "2026年11月" for a YYYY-MM-DD month start (UTC, so no day shift). */
export function monthLabel(isoDate: string | null | undefined, lang?: string): string {
    if (!isoDate) return '—';
    return new Date(`${isoDate.slice(0, 10)}T12:00:00Z`)
        .toLocaleDateString(lang, { month: 'long', year: 'numeric', timeZone: 'UTC' });
}

/** The last day of the month that starts at ``isoDate`` (YYYY-MM-DD). */
export function monthEnd(isoDate: string | null | undefined): string | null {
    if (!isoDate) return null;
    const [y, m] = isoDate.slice(0, 10).split('-').map(Number);
    return new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
}

const REVIEW_KEYS: Record<string, string> = {
    reviews: 'open_reviews', fs_value_check: 'fs_value_check',
    ibkr_cash_transactions: 'ibkr_cash_transactions_missing', fx: 'fx_unavailable',
};

/** True for the inputs that are confirmations (a count of open items, no file). */
export function isReviewInput(input: MonthEndInput): boolean {
    return input.code in REVIEW_KEYS;
}

/**
 * One month-end input in words: what is missing and what to do about it, or that it is in
 * (plan 2026-12-04-data-completeness-ux.md §4.2). Used by the Data Sources checklist and the
 * Returns status tip, so both say the same thing. `t` is bound to the `performance` namespace.
 */
export function monthEndInputText(
    t: TFunction, input: MonthEndInput, ctx: { month: string; through?: string | null },
): string {
    const source = input.source ? t(`flows.sources.${input.source}`, { defaultValue: input.source }) : '';
    const vars = {
        month: ctx.month, end: input.needed_through || '—', latest: input.latest_date || '—',
        through: ctx.through || input.latest_date || '—', source, count: input.count ?? 0,
    };
    if (isReviewInput(input)) return t(`monthEnd.inputs.${REVIEW_KEYS[input.code]}`, vars);
    if (input.done && input.code === 'ttfund' && input.evidence === 'holdings_check') return t('monthEnd.done.ttfundWorkbook', vars);
    if (input.done) return t(`monthEnd.done.${input.code}`, vars);
    if (input.code === 'fs_row') return t('monthEnd.inputs.fs_month_missing', vars);
    const gaps = input.units_check?.mismatches?.length ?? 0;
    if (input.code === 'ttfund') return gaps ? t('monthEnd.ttfundGapTitle', { ...vars, count: gaps }) : t('monthEnd.ttfundTodo', vars);
    return input.action === 'confirm_no_activity'
        ? t('monthEnd.inputs.source_data_behind_confirm', vars)
        : t('monthEnd.inputs.source_data_behind', vars);
}

/** "Nov 2026" / "2026年11月" for a YYYY-MM month (UTC). */
export function shortMonth(month: string, lang?: string): string {
    return new Date(`${month}-15T12:00:00Z`).toLocaleDateString(lang, { month: 'short', year: 'numeric', timeZone: 'UTC' });
}

/** Every input for the waiting month is in: only the next sync is left, so it is never overdue
 *  (the backend's overdue flag is date-only). Both cards use this one rule. */
export function monthReady(m?: MonthEndMonth | null): boolean {
    return !!m && m.state === 'waiting' && !!m.total && m.done === m.total;
}

/** The month strip cells, shared by Data Sources → Month-end data and Performance → Returns so
 *  both read the same: reviewed (lock), included (check), ready (sync), waiting (clock, n/m), in progress. */
export function monthCells(t: TFunction, months: MonthEndMonth[], lang?: string): MonthCell[] {
    return months.map(m => {
        const ready = monthReady(m);
        const overdue = m.state === 'waiting' && !!m.overdue && !ready;
        const caption = ready ? t('monthEnd.state.ready') : overdue ? t('monthEnd.state.overdue')
            : m.state === 'waiting' && m.total ? `${t('monthEnd.state.waiting')} · ${m.done}/${m.total}`
            : t(`monthEnd.state.${m.state}`);
        return {
            key: m.month, label: shortMonth(m.month, lang), caption, current: m.state === 'waiting',
            icon: ready ? 'sync' : { reviewed: 'lock', included: 'check_circle', waiting: overdue ? 'error' : 'schedule', queued: 'more_horiz', in_progress: 'pending' }[m.state],
            tone: overdue ? 'warning' : ready || m.state === 'included' ? 'success' : m.state === 'in_progress' || m.state === 'queued' ? 'muted' : 'neutral',
            title: `${monthLabel(`${m.month}-01`, lang)} · ${caption}`,
        };
    });
}
