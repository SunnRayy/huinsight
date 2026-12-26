import React from 'react';
import { render, screen, waitFor, fireEvent } from '../test-utils';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { Valuation } from '../pages/Valuation';
import { api } from '../src/services/api';

// Synthetic data only — verifies exact 21-column page-order CSV export
// (Core Indexes & Market Benchmarks → Holdings → Watchlist) per valuation-consolidation.md §3.4.

vi.mock('../src/services/api', () => ({
    api: {
        getValuationSnapshots: vi.fn(),
        getValuationMacro: vi.fn(),
        getValuationWatchlist: vi.fn(),
        triggerValuationRefresh: vi.fn(),
        refreshValuationD1: vi.fn(),
        addValuationWatchlist: vi.fn(),
        deleteValuationWatchlist: vi.fn(),
        getValuationD1: vi.fn(),
        getValuationAnchors: vi.fn(),
    },
}));

const snapshot = (over: Record<string, unknown> = {}) => ({
    id: 1,
    snapshot_date: '2026-08-30',
    ticker: 'ACME',
    display_name: 'Acme Corp',
    row_kind: 'holding',
    linked_ticker: null,
    asset_id: 'US_STOCK_ACME',
    asset_class: 'US_STOCK',
    pe_ttm: 24.5,
    pe_forward: 22.1,
    pb_ratio: 4.2,
    peg_ratio: null,
    fcf_yield: 0.031,
    dividend_yield: 0.013,
    ev_ebitda: null,
    sec_yield: null,
    pe_ttm_pct: 0.72,
    pe_fwd_pct: null,
    pb_pct: null,
    percentile_value: 72,
    percentile_metric: 'pe_ttm',
    pct_years: 10,
    valuation_signal: 'FAIR',
    signal_basis: 'pe_ttm percentile',
    rate_adjustment_factor: 1,
    data_source: 'synthetic',
    is_estimable: true,
    notes: null,
    created_at: '2026-08-30T02:00:00',
    ...over,
});

function captureDownload() {
    const csv: string[] = [];
    const RealBlob = globalThis.Blob;
    class RecordingBlob extends RealBlob {
        constructor(parts: BlobPart[], options?: BlobPropertyBag) {
            super(parts, options);
            csv.push(parts.map(String).join(''));
        }
    }
    globalThis.Blob = RecordingBlob as unknown as typeof Blob;

    const createObjectURL = vi.fn(() => 'blob:mock');
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, 'createObjectURL', { value: createObjectURL, writable: true });
    Object.defineProperty(URL, 'revokeObjectURL', { value: revokeObjectURL, writable: true });

    const clicked: HTMLAnchorElement[] = [];
    const realClick = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function (this: HTMLAnchorElement) {
        clicked.push(this);
    };

    return {
        csv,
        clicked,
        revokeObjectURL,
        restore: () => {
            HTMLAnchorElement.prototype.click = realClick;
            globalThis.Blob = RealBlob;
        },
    };
}

describe('Valuation CSV export', () => {
    let dl: ReturnType<typeof captureDownload>;

    beforeEach(() => {
        vi.clearAllMocks();
        dl = captureDownload();
        (api.getValuationMacro as any).mockResolvedValue({
            us10y: 4.2, rate_adjustment_factor: 1, source: 'FRED', fallback_used: false, usd_cny: 7,
        });
        (api.getValuationWatchlist as any).mockResolvedValue([]);
        (api.getValuationD1 as any).mockResolvedValue({
            evaluated_for: '2026-12-23',
            method: { decision_lines: [25, 50, 75], near_pp: 0.1 },
            csi: [],
            hsi: { sources: [], veto_gate: 'incomplete', uses_manual: false, dca_pause: null },
        });
        (api.getValuationAnchors as any).mockResolvedValue([]);
    });

    afterEach(() => dl.restore());

    it('writes one CSV row per rendered snapshot in page order (Benchmarks → Holdings), with 21-column header', async () => {
        (api.getValuationSnapshots as any).mockResolvedValue([
            snapshot(),
            snapshot({ id: 2, ticker: 'S&P500', row_kind: 'tracked_index', display_name: 'S&P500', asset_class: 'US_INDEX', pb_ratio: null }),
        ]);

        render(<Valuation />);

        const button = await screen.findByRole('button', { name: /export/i });
        await waitFor(() => expect(button).not.toBeDisabled());
        fireEvent.click(button);

        await waitFor(() => expect(dl.csv.length).toBe(1));
        const lines = dl.csv[0].trim().split('\n');

        expect(lines[0].split(',')).toHaveLength(21);
        expect(lines).toHaveLength(3);
        // Exact page order: benchmark row first, holding row second
        expect(lines[1]).toContain('S&P500');
        expect(lines[2]).toContain('ACME');
        expect(dl.clicked[0].download).toMatch(/^valuation-\d{4}-\d{2}-\d{2}\.csv$/);
        expect(dl.revokeObjectURL).toHaveBeenCalled();
    });

    it('quotes only values that would otherwise break the row', async () => {
        (api.getValuationSnapshots as any).mockResolvedValue([
            snapshot({ display_name: 'Berkshire Hathaway, Inc.', signal_basis: 'plain' }),
        ]);

        render(<Valuation />);
        const button = await screen.findByRole('button', { name: /export/i });
        await waitFor(() => expect(button).not.toBeDisabled());
        fireEvent.click(button);

        await waitFor(() => expect(dl.csv.length).toBe(1));
        expect(dl.csv[0]).toContain('"Berkshire Hathaway, Inc."');
        expect(dl.csv[0]).toContain(',plain,');
    });

    it('is disabled, and exports nothing, when there are no exportable rows', async () => {
        (api.getValuationSnapshots as any).mockResolvedValue([]);

        render(<Valuation />);

        const button = await screen.findByRole('button', { name: /export/i });
        await waitFor(() => expect(button).toBeDisabled());
        fireEvent.click(button);

        expect(dl.csv).toHaveLength(0);
    });

    it('exports exact 21-column page order: CSI D1 (incl. PB & null in_use) → 2 unmerged HSI rows → Group 3 → Holdings → Watchlist', async () => {
        const baseAuto = {
            pe_ttm: 13.5, percentile: 49.03, as_of_date: '2026-12-22', age_days: 1, max_age_days: 14, is_expired: false,
            window_start: '2016-12-23', window_end: '2026-12-23', first_date: '2016-12-23', sample_count: 2427, count_le: 1190,
            actual_years: 10, is_short_history: false, history_status: 'full', near_decision_lines: [], data_source: 'csindex',
            latest_point_source: 'csindex', frequency: 'daily', gap_missing_days: 0, uncertainty_band: null, unusable_reason: null,
            calendar: null, fetched_at: '2026-12-23T01:05:12+00:00',
        };
        (api.getValuationD1 as any).mockResolvedValue({
            evaluated_for: '2026-12-23',
            method: { decision_lines: [25, 50, 75], near_pp: 0.1, veto_rules: { csi: { line: 75 }, hsi: { line: 75 } } },
            csi: [
                {
                    series_key: 'csi_000300', code: '000300', name: 'CSI 300', name_cn: '沪深300',
                    in_use: 'auto', is_manual: false, not_in_use_reason: null, needs_recheck: false, recheck_reasons: [],
                    auto: baseAuto, manual: null, max_age_days: 14,
                    last_attempt: { status: 'ok', error_code: null, attempted_at: null },
                    veto_gate: 'pass', dca_multiplier: 1, dca_reason: null,
                },
                {
                    series_key: 'csi_000016', code: '000016', name: 'SSE 50', name_cn: '上证50',
                    in_use: null, is_manual: false, not_in_use_reason: 'auto_expired', needs_recheck: false, recheck_reasons: [],
                    auto: { ...baseAuto, pe_ttm: 11.2, percentile: 74.5, is_expired: true }, manual: null, max_age_days: 14,
                    last_attempt: { status: 'ok', error_code: null, attempted_at: null },
                    veto_gate: 'incomplete', dca_multiplier: null, dca_reason: 'no_usable_value',
                },
            ],
            hsi: {
                veto_gate: 'incomplete', uses_manual: false, dca_pause: false,
                sources: [
                    {
                        series_key: 'hsi_official', code: 'HSI', name: 'Hang Seng Index', name_cn: '恒生指数',
                        in_use: 'auto', is_manual: false, not_in_use_reason: null, needs_recheck: false, recheck_reasons: [],
                        auto: { ...baseAuto, pe_ttm: 11.8, percentile: 77.4, data_source: 'hsi_official' },
                        manual: null, max_age_days: 14,
                        last_attempt: { status: 'ok', error_code: null, attempted_at: null },
                        at_or_above_veto_line: true,
                    },
                    {
                        series_key: 'hsi_danjuan', code: 'HSI', name: 'Hang Seng Index', name_cn: '恒生指数',
                        in_use: 'auto', is_manual: false, not_in_use_reason: null, needs_recheck: false, recheck_reasons: [],
                        auto: { ...baseAuto, pe_ttm: 9.6, percentile: 40.7, data_source: 'danjuan', frequency: 'weekly' },
                        manual: null, max_age_days: 14,
                        last_attempt: { status: 'ok', error_code: null, attempted_at: null },
                        at_or_above_veto_line: false,
                    },
                ],
            },
        });
        (api.getValuationSnapshots as any).mockResolvedValue([
            // Companion CSI snapshot supplies PB (1.34) and must NOT duplicate in Group 3
            snapshot({ id: 10, ticker: '沪深300', row_kind: 'tracked_index', display_name: '沪深300', asset_class: 'CN_INDEX', pb_ratio: 1.34, d1_series_key: 'csi_000300', percentile_method: 'd1' }),
            snapshot({ id: 11, ticker: '3033.HK', row_kind: 'tracked_index', display_name: '3033.HK', asset_class: 'HK_INDEX', pe_ttm: 21.35, pb_ratio: null, percentile_value: 34.2, pct_years: 4, valuation_signal: 'FAIR' }),
            snapshot({ id: 12, ticker: 'ACME', row_kind: 'holding', display_name: 'Acme Corp', asset_class: 'US_STOCK', pe_ttm: 20, pb_ratio: 3 }),
        ]);
        (api.getValuationWatchlist as any).mockResolvedValue([
            { ticker: 'QQQ', display_name: 'Nasdaq 100 ETF', asset_type: 'US_INDEX', note: 'watch entry', added_at: '2026-12-01' },
        ]);

        const { container } = render(<Valuation />);
        await screen.findByTestId('d1-row-csi_000300');

        expect(container.textContent).not.toContain('See Core Index Valuation above');
        expect(screen.queryByText(/cn 10y/i)).not.toBeInTheDocument();
        expect(screen.queryByText(/regime/i)).not.toBeInTheDocument();
        expect(screen.getByText(/7\.0000/)).toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', { name: /export/i }));
        await waitFor(() => expect(dl.csv.length).toBe(1));

        const rows = dl.csv[0].trim().split('\n').map((line) => line.split(','));
        expect(rows).toHaveLength(8); // header + 2 CSI + 2 HSI + 1 Group 3 (3033.HK) + 1 Holding (ACME) + 1 Watchlist (QQQ)
        for (const r of rows) expect(r).toHaveLength(21);

        // Order check: 000300 → 000016 → hsi_official → hsi_danjuan → 3033.HK → ACME → QQQ (zero duplicate 沪深300)
        expect(rows.slice(1).map((r) => r[1])).toEqual([
            '000300', '000016', 'hsi_official', 'hsi_danjuan', '3033.HK', 'ACME', 'QQQ',
        ]);

        // Row 1 (000300): PE 13.50, PB 1.34 from companion, Pct 49.03, Years 10.0, Signal=pass, Basis=d1_auto
        expect(rows[1][5]).toBe('13.50');
        expect(rows[1][7]).toBe('1.34');
        expect(rows[1][13]).toBe('49.03');
        expect(rows[1][15]).toBe('10.0');
        expect(rows[1][16]).toBe('pass');
        expect(rows[1][17]).toBe('d1_auto');

        // Row 2 (000016, in_use === null): blank PE & Percentile, Signal=incomplete, Basis=auto_expired
        expect(rows[2][5]).toBe('');
        expect(rows[2][13]).toBe('');
        expect(rows[2][16]).toBe('incomplete');
        expect(rows[2][17]).toBe('auto_expired');

        // Rows 3 & 4 (unmerged HSI): hsi_official -> vetoed (77.40), hsi_danjuan -> pass (40.70)
        expect([rows[3][13], rows[3][16]]).toEqual(['77.40', 'vetoed']);
        expect([rows[4][13], rows[4][16]]).toEqual(['40.70', 'pass']);
    });
});
