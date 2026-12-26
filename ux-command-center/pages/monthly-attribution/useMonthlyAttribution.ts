import { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import type {
    AttributionLevel,
    AttributionRow,
    AttributionMonthlyResponse,
    AttributionSummaryMonth,
    AttributionSummaryResponse,
} from '../../src/services/api/types';
import { usePortfolioFilter } from '../../src/context/usePortfolioFilter';
import { MIN_MONTH, defaultMonth } from './attributionFormat';

/**
 * State of the Monthly Attribution page: month range, level and drill-down, the two responses, and
 * Recompute. `monthly` and `summaryResponse` are kept as returned, so their served-currency tag
 * survives in state; nothing is converted here.
 */
export function useMonthlyAttribution() {
    const { t } = useTranslation('reports');
    const { includeNonRebalanceable } = usePortfolioFilter();

    // ── State ────────────────────────────────────────────────────────────────

    const [monthFrom, setMonthFrom] = useState<string>(defaultMonth());
    const [monthTo, setMonthTo] = useState<string>(''); // optional — empty = single-month mode
    const [level, setLevel] = useState<AttributionLevel>('top_class');
    const [drillTop, setDrillTop] = useState<string | null>(null);
    const [drillTopCn, setDrillTopCn] = useState<string | null>(null);
    const [drillSub, setDrillSub] = useState<string | null>(null);
    const [drillSubCn, setDrillSubCn] = useState<string | null>(null);

    const [monthly, setMonthly] = useState<AttributionMonthlyResponse | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const [summaryMonths, setSummaryMonths] = useState<AttributionSummaryMonth[]>([]);
    // Full response — needed for the response-level trailing-12m fields
    // (savings_rate_ttm etc.), which are NOT per-month (plan
    // 2026-07-20-investment-contributions-savings.md).
    const [summaryResponse, setSummaryResponse] = useState<AttributionSummaryResponse | null>(null);
    const [summaryLoading, setSummaryLoading] = useState(false);
    const [summaryError, setSummaryError] = useState<string | null>(null);

    const [recomputing, setRecomputing] = useState(false);
    const [recomputeError, setRecomputeError] = useState<string | null>(null);

    // ── Range validation (Item 5) — disable invalid states, never error ──────

    const monthValid = (m: string): boolean => /^\d{4}-\d{2}$/.test(m) && m >= MIN_MONTH;
    const fromValid = monthValid(monthFrom);
    const rangeValid = !monthTo || (monthValid(monthTo) && monthTo >= monthFrom);
    const fetchEnabled = fromValid && rangeValid;
    const isRangeActive = Boolean(monthTo) && rangeValid;

    // ── Data loading ─────────────────────────────────────────────────────────

    const loadMonthly = useCallback(async (m: string, lvl: AttributionLevel, mTo?: string) => {
        setLoading(true);
        setError(null);
        try {
            const res = await api.getMonthlyAttribution(m, lvl, includeNonRebalanceable, mTo);
            setMonthly(res);
        } catch (e) {
            console.error('Failed to load monthly attribution:', e);
            setError(t('monthlyAttribution.errors.loadMonth'));
            setMonthly(null);
        } finally {
            setLoading(false);
        }
    }, [includeNonRebalanceable]);

    useEffect(() => {
        if (!fetchEnabled) return;
        loadMonthly(monthFrom, level, monthTo || undefined);
    }, [monthFrom, monthTo, level, fetchEnabled, loadMonthly]);

    const loadSummary = useCallback(async () => {
        setSummaryLoading(true);
        setSummaryError(null);
        try {
            const res = await api.getAttributionSummary(24);
            setSummaryMonths(res.months ?? []);
            setSummaryResponse(res);
        } catch (e) {
            console.error('Failed to load attribution summary:', e);
            setSummaryError(t('monthlyAttribution.errors.loadSummary'));
        } finally {
            setSummaryLoading(false);
        }
    }, []);

    useEffect(() => { loadSummary(); }, [loadSummary]);

    // ── Recompute (Rule 19: empty state must have an action, not a dead end) ──

    const handleRecompute = useCallback(async () => {
        setRecomputing(true);
        setRecomputeError(null);
        try {
            await api.recomputeAttribution({ months: 7 });
            const tasks: Promise<unknown>[] = [loadSummary()];
            if (fetchEnabled) tasks.push(loadMonthly(monthFrom, level, monthTo || undefined));
            await Promise.all(tasks);
        } catch (e) {
            console.error('Recompute attribution failed:', e);
            setRecomputeError(t('monthlyAttribution.errors.recompute'));
        } finally {
            setRecomputing(false);
        }
    }, [loadMonthly, loadSummary, monthFrom, monthTo, level, fetchEnabled]);

    const currentSummary = useMemo(
        () => (isRangeActive ? null : summaryMonths.find(s => s.month === monthFrom) ?? null),
        [summaryMonths, monthFrom, isRangeActive],
    );

    // ── Level / drill-down handling ──────────────────────────────────────────

    const handleLevelToggle = (lvl: AttributionLevel) => {
        setDrillTop(null);
        setDrillTopCn(null);
        setDrillSub(null);
        setDrillSubCn(null);
        setLevel(lvl);
    };

    const handleMonthFromChange = (m: string) => {
        setMonthFrom(m);
        setDrillTop(null);
        setDrillTopCn(null);
        setDrillSub(null);
        setDrillSubCn(null);
    };

    const handleMonthToChange = (m: string) => {
        setMonthTo(m);
        setDrillTop(null);
        setDrillTopCn(null);
        setDrillSub(null);
        setDrillSubCn(null);
    };

    const handleClearRange = () => handleMonthToChange('');

    const handleRowClick = (row: AttributionRow) => {
        if (level === 'top_class') {
            setDrillTop(row.key);
            setDrillTopCn(row.key_cn ?? null);
            setLevel('sub_class');
        } else if (level === 'sub_class') {
            setDrillSub(row.key);
            setDrillSubCn(row.key_cn ?? null);
            setLevel('asset');
        }
        // level === 'asset' → drill-down floor, no-op.
    };

    const handleResetDrill = () => {
        setDrillTop(null);
        setDrillTopCn(null);
        setDrillSub(null);
        setDrillSubCn(null);
        setLevel('top_class');
    };

    // Client-side narrow by parent key — the spec's endpoint doesn't take a
    // parent filter, so each level fetch returns the full roll-up and we
    // filter to the drilled branch. Falls back to the unfiltered set if the
    // expected parent field isn't present on any row (defensive — the field
    // isn't in the spec's documented example payload).
    const displayRows = useMemo<AttributionRow[]>(() => {
        const rows = monthly?.rows ?? [];
        if (level === 'sub_class' && drillTop) {
            const filtered = rows.filter(r => r.top_class === drillTop);
            return filtered.length > 0 ? filtered : rows;
        }
        if (level === 'asset' && drillSub) {
            const filtered = rows.filter(r => r.sub_class === drillSub || r.top_class === drillSub);
            return filtered.length > 0 ? filtered : rows;
        }
        return rows;
    }, [monthly, level, drillTop, drillSub]);

    const toMinAttr = monthFrom > MIN_MONTH ? monthFrom : MIN_MONTH;
    const rangeCaption = monthly
        ? (isRangeActive ? `Range: ${monthly.month}` : `Month: ${monthly.month}`)
        : (isRangeActive ? `Range: ${monthFrom} → ${monthTo}` : `Month: ${monthFrom}`);

    return {
        monthFrom, monthTo, fromValid, rangeValid, isRangeActive, toMinAttr, rangeCaption,
        handleMonthFromChange, handleMonthToChange, handleClearRange,
        level, drillTop, drillTopCn, drillSub, drillSubCn, handleLevelToggle, handleRowClick, handleResetDrill,
        monthly, displayRows, loading, error,
        summaryResponse, currentSummary, summaryLoading, summaryError,
        recomputing, recomputeError, handleRecompute,
    };
}

export type MonthlyAttributionState = ReturnType<typeof useMonthlyAttribution>;
