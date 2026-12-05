import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '../test-utils';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import i18n from '../src/i18n';
import { ReturnsInputs } from '../components/settings/ReturnsInputs';
import { ReturnsTab } from '../components/performance/ReturnsTab';
import { api, SettingsAPI } from '../src/services/api';
import type { MonthEndInput, PerformanceReturns } from '../src/services/api';

vi.mock('../src/services/api', () => ({
    api: { getReturnsInputs: vi.fn(), getTwrRereview: vi.fn(), applyTwrRereview: vi.fn(), importTtfundPull: vi.fn(),
        attestTtfund: vi.fn(), getFlowReview: vi.fn(), saveFlowReview: vi.fn() },
    SettingsAPI: { getSources: vi.fn(), uploadSourceFile: vi.fn() },
}));

const coverage = {
    frozen_end: '2026-08-31', coverage_end: '2026-10-31', next_month: '2026-11-01', blockers: [],
    cn_coverage: { through: '2026-11-09', records: [
        { from: '2026-09-12', to: '2026-11-09', basis: 'cli_pull' as const, recorded_at: null },
        { from: '2026-11-10', to: '2026-11-20', basis: 'owner_attestation' as const, recorded_at: null },
    ] },
};
const included = [
    { month: '2026-07', end: '2026-07-31', state: 'reviewed' as const },
    { month: '2026-08', end: '2026-08-31', state: 'reviewed' as const },
    { month: '2026-09', end: '2026-09-30', state: 'included' as const },
    { month: '2026-10', end: '2026-10-31', state: 'included' as const },
];
/** Nothing waiting: November is included, December in progress. */
const upToDate = { ...coverage, coverage_end: '2026-11-30', month_end: {
    reviewed_through: '2026-08-31', included_through: '2026-11-30', months: [...included,
        { month: '2026-11', end: '2026-11-30', state: 'included' as const },
        { month: '2026-12', end: '2026-12-31', state: 'in_progress' as const }] } };
const novInputs = [
    { code: 'fs_row' as const, done: true, latest_date: '2026-11-01', needed_through: '2026-11-30', action: 'upload_reader:financial_summary' },
    { code: 'ttfund' as const, done: false, latest_date: '2026-11-09', needed_through: '2026-11-30', action: 'ttfund_export' },
    { code: 'source' as const, source: 'Gold', source_system: 'Gold_Excel', done: false, latest_date: '2026-10-20',
        needed_through: '2026-11-30', action: 'confirm_no_activity', event_key: 'no-activity:Gold_Excel:2026-11', upload: 'gold' },
    { code: 'source' as const, source: 'Schwab', source_system: 'Schwab_CSV', done: true, latest_date: '2026-12-01',
        needed_through: '2026-11-30', action: 'upload_reader:schwab' },
    { code: 'reviews' as const, done: false, count: 1, action: 'confirm_reviews' },
];
const waitingNov = (overdue = false, inputs: MonthEndInput[] = novInputs) => ({ ...coverage, month_end: {
    reviewed_through: '2026-08-31', included_through: '2026-10-31', months: [...included,
        { month: '2026-11', end: '2026-11-30', state: 'waiting' as const, overdue, overdue_after: '2026-12-15',
            done: 2, total: 5, inputs },
        { month: '2026-12', end: '2026-12-31', state: 'in_progress' as const }] } });
/** November complete (every input in) and past its overdue date: only the next sync is left. */
const readyNov = () => {
    const cov = waitingNov(true, novInputs.map(i => ({ ...i, done: true }) as MonthEndInput));
    return { ...cov, month_end: { ...cov.month_end,
        months: cov.month_end.months.map(m => m.state === 'waiting' ? { ...m, done: 5, total: 5 } : m) } };
};
const preview = {
    available: true, frozen_end: '2026-08-31', workbook: 'funding.xlsx', evidence_text_changes: 3, net_change_cny: -38937.57,
    needs_review: true, history_changed_since_review: false,
    changes: [{ flow_id: 'flow-1', change: 'changed' as const, event_date: '2026-03-15', source: 'RSU', before_cny: 120000, after_cny: 104000 }],
};

beforeEach(async () => {
    vi.resetAllMocks();
    await i18n.changeLanguage('en');
    vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: upToDate, corrections: 0 });
    vi.mocked(SettingsAPI.getSources).mockResolvedValue({ fallback_dir: null, sources: [
        { key: 'gold', format: 'xlsx', file_patterns: { workbook: '*.xlsx' } },
        { key: 'financial_summary', format: 'xlsx', file_patterns: { workbook: '*.xlsx' } },
    ] } as never);
    vi.mocked(api.getFlowReview).mockResolvedValue({ items: [] });
});

describe('Data Sources: Month-end data', () => {
    it('shows the month strip, every November input and the quiet reviewed-history line', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: waitingNov(), corrections: 0 });
        vi.mocked(api.getFlowReview).mockResolvedValue({ items: [
            { event_key: 'no-activity:Gold_Excel:2026-11', event_date: '2026-11-30', source: 'Gold', reason: 'no_activity_unconfirmed' },
            { event_key: 'schwab:1', event_date: '2026-11-05', source: 'Schwab', reason: 'Schwab unclassified cash action', amount: 100, currency: 'USD' },
        ] } as never);
        render(<ReturnsInputs />);
        const card = await screen.findByTestId('returns-inputs');
        expect(card).toHaveAttribute('id', 'month-end');
        expect(screen.getByText('Month-end data')).toBeInTheDocument();
        const strip = screen.getByTestId('month-strip');
        expect(strip).toHaveTextContent('Reviewed');
        expect(strip).toHaveTextContent('Included');
        expect(strip).toHaveTextContent('Waiting · 2/5');
        expect(strip).toHaveTextContent('In progress');
        expect(screen.getByText('What November 2026 needs')).toBeInTheDocument();
        expect(screen.getByTestId('month-end-input-fs_row')).toHaveTextContent('Financial Summary: the November 2026 row is in');
        expect(screen.getByTestId('month-end-input-ttfund')).toHaveTextContent('TTFund trades to 2026-11-30: known to 2026-11-09');
        expect(screen.getByTestId('month-end-input-source-Gold_Excel'))
            .toHaveTextContent('Gold file: data ends 2026-10-20. Upload a newer file, or confirm there was no Gold activity in November 2026.');
        expect(screen.getByTestId('month-end-input-source-Schwab_CSV')).toHaveTextContent('Schwab: ready for November 2026 · data ends 2026-12-01');
        expect(screen.getByTestId('month-end-input-reviews')).toHaveTextContent('1 money movement to confirm');
        // The confirmations moved here; the Gold "no activity" item is the Gold row, not repeated.
        const confirmations = await screen.findByTestId('month-end-confirmations');
        expect(confirmations).toHaveTextContent('Schwab');
        expect(confirmations).not.toHaveTextContent('Gold');
        expect(screen.getByText('Reviewed history (to 2026-08-31)')).toBeInTheDocument();
        expect(screen.getByText('Matches your workbook · nothing to approve')).toBeInTheDocument();
        expect(screen.getByText('Waiting')).toBeInTheDocument();     // neutral pill, not "Needs you"
    });

    it('confirms no activity for a source from its row', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: waitingNov(), corrections: 0 });
        vi.mocked(api.saveFlowReview).mockResolvedValue({ event_key: 'no-activity:Gold_Excel:2026-11', decision: 'internal' });
        render(<ReturnsInputs />);
        fireEvent.click(await screen.findByText('No Gold activity in November 2026'));
        await waitFor(() => expect(api.saveFlowReview).toHaveBeenCalledWith('no-activity:Gold_Excel:2026-11', { decision: 'internal' }));
        await waitFor(() => expect(api.getReturnsInputs).toHaveBeenCalledTimes(2));
    });

    it('uploads a reader file from its row', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: waitingNov(), corrections: 0 });
        vi.mocked(SettingsAPI.uploadSourceFile).mockResolvedValue({ reader: 'gold', is_valid: true, warnings: [] } as never);
        render(<ReturnsInputs />);
        await screen.findByTestId('month-end-input-source-Gold_Excel');
        const file = new File(['x'], 'gold.xlsx');
        fireEvent.change(screen.getByLabelText('Upload Gold'), { target: { files: [file] } });
        await waitFor(() => expect(SettingsAPI.uploadSourceFile).toHaveBeenCalledWith('gold', file));
        expect(await screen.findByText('Uploaded. The next sync reads it.')).toBeInTheDocument();
    });

    it('an overdue month needs you', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: waitingNov(true), corrections: 0 });
        render(<ReturnsInputs />);
        expect(await screen.findAllByText('Needs you')).toHaveLength(2);   // card pill and the strip cell
        expect(screen.getByText('November 2026 ended more than 15 days ago and is waiting on you.')).toBeInTheDocument();
    });

    it('a complete month past its overdue date is ready to sync, not waiting on you', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: readyNov(), corrections: 0 });
        render(<ReturnsInputs />);
        expect(await screen.findByText('Ready to sync')).toBeInTheDocument();
        expect(screen.getByTestId('month-strip')).toHaveTextContent('Ready · next sync');
        expect(screen.queryByText('Needs you')).not.toBeInTheDocument();
        expect(screen.queryByText(/ended more than 15 days ago/)).not.toBeInTheDocument();
        expect(screen.getByText('Everything for November 2026 is in. The next sync adds it to Returns.')).toBeInTheDocument();
    });

    it('says when every finished month is in, with TTFund ranges behind a toggle', async () => {
        render(<ReturnsInputs />);
        expect(await screen.findByText('Every finished month is in Returns. December 2026 is still in progress.')).toBeInTheDocument();
        expect(screen.getByText('Up to date')).toBeInTheDocument();
        expect(screen.queryByTestId('month-end-checklist')).not.toBeInTheDocument();
        expect(screen.queryByTestId('ttfund-coverage-records')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Show coverage periods' }));
        const table = screen.getByTestId('ttfund-coverage-records');
        expect(table).toHaveTextContent('2026-09-12 → 2026-11-09');
        expect(screen.getByText('Export')).toBeInTheDocument();
        expect(screen.getByText('Your declaration')).toBeInTheDocument();
    });

    it('explains the TTFund row and shows the export command with the dates filled in', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: waitingNov(), corrections: 0 });
        render(<ReturnsInputs />);
        const row = await screen.findByTestId('month-end-input-ttfund');
        fireEvent.click(within(row).getAllByRole('button', { name: 'Why this is needed' })[0]);
        expect(within(row).getByRole('tooltip')).toHaveTextContent('Returns count a month only when every TTFund trade');
        expect(row).toHaveTextContent('Paste TTFund holdings dated 2026-11-30 or later into the CN Funds workbook');
        fireEvent.click(screen.getByTestId('ttfund-other-ways-toggle'));
        fireEvent.click(screen.getByTestId('ttfund-howto-toggle'));
        expect(screen.getByTestId('ttfund-howto')).toHaveTextContent('--start 2026-11-10 --end 2026-11-30');
    });

    it('declares no trades in two steps, prefilled; only the second calls the server', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: waitingNov(), corrections: 0 });
        vi.mocked(api.attestTtfund).mockResolvedValue({ covered_from: '2026-11-10', covered_to: '2026-11-30', coverage: { coverage_end: '2026-11-30' } });
        render(<ReturnsInputs />);
        fireEvent.click(await screen.findByTestId('ttfund-other-ways-toggle'));
        fireEvent.click(await screen.findByText('No export? Declare no trades for these dates'));
        expect(screen.getByRole('dialog')).toHaveTextContent('TTFund · Step 1 of 2');
        expect(screen.getByLabelText('From')).toHaveValue('2026-11-10');
        expect(screen.getByLabelText('To')).toHaveValue('2026-11-30');
        const next = screen.getByText('Continue').closest('button')!;
        expect(next).toBeDisabled();
        fireEvent.change(screen.getByLabelText('How you checked'), { target: { value: 'app history' } });
        fireEvent.click(next);
        expect(screen.getByRole('dialog')).toHaveTextContent('Confirm there were no TTFund trades from 2026-11-10 to 2026-11-30?');
        expect(api.attestTtfund).not.toHaveBeenCalled();
        fireEvent.click(screen.getByText('Declare no trades', { selector: 'button' }));
        await waitFor(() => expect(api.attestTtfund).toHaveBeenCalledWith('2026-11-10', '2026-11-30', 'app history'));
        expect(await screen.findByText('Done. Returns are now calculated through 2026-11-30.')).toBeInTheDocument();
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('keeps the declaration when the server refuses it, and reopens it', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: waitingNov(), corrections: 0 });
        vi.mocked(api.attestTtfund).mockRejectedValue(new Error('covered_to must be before today'));
        render(<ReturnsInputs />);
        fireEvent.click(await screen.findByTestId('ttfund-other-ways-toggle'));
        fireEvent.click(await screen.findByText('No export? Declare no trades for these dates'));
        fireEvent.change(screen.getByLabelText('How you checked'), { target: { value: 'app' } });
        fireEvent.click(screen.getByText('Continue'));
        fireEvent.click(screen.getByText('Declare no trades', { selector: 'button' }));
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent("Couldn't save the declaration. The server said:");
        expect(alert).toHaveTextContent('covered_to must be before today');
        fireEvent.click(screen.getByText('Edit declaration'));
        expect(screen.getByLabelText('To')).toHaveValue('2026-11-30');
        expect(screen.getByLabelText('How you checked')).toHaveValue('app');
    });

    it('shows the server reason when an export is refused', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: waitingNov(), corrections: 0 });
        vi.mocked(api.importTtfundPull).mockRejectedValue(new Error('tradeType=all is required'));
        render(<ReturnsInputs />);
        fireEvent.click(await screen.findByTestId('ttfund-other-ways-toggle'));
        const file = new File(['{}'], 'pull.json', { type: 'application/json' });
        fireEvent.change(screen.getByLabelText('Upload export'), { target: { files: [file] } });
        expect(await screen.findByRole('alert')).toHaveTextContent('tradeType=all');
    });

    it('says when the CN Funds workbook proves TTFund trades, without asking for anything', async () => {
        const proven = { ...waitingNov(false, novInputs.map(i => i.code !== 'ttfund' ? i : { ...i, done: true,
            evidence: 'holdings_check' as const, units_check: { through: '2026-11-30', checked_from: '2026-08-27', ok: true, funds: 20, mismatches: [] } })),
            cn_coverage: { through: '2026-11-30', records: [
                { from: '2026-08-29', to: '2026-11-30', basis: 'holdings_check' as const, recorded_at: null }] } };
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: proven, corrections: 0 });
        render(<ReturnsInputs />);
        const row = await screen.findByTestId('month-end-input-ttfund');
        expect(row).toHaveAttribute('data-done', 'true');
        expect(row).toHaveTextContent('TTFund trades to 2026-11-30: known from your CN Funds workbook');
        expect(row).toHaveTextContent('Units of all 20 funds on 2026-11-30 match the trades in 基金交易记录.');
        expect(within(row).queryByText('Upload CN Funds workbook')).not.toBeInTheDocument();
        fireEvent.click(within(row).getByRole('button', { name: 'Show coverage periods' }));
        expect(screen.getByTestId('ttfund-coverage-records')).toHaveTextContent('CN Funds workbook');
    });

    it('names a fund whose units do not match and takes the fixed workbook', async () => {
        const gap = waitingNov(false, novInputs.map(i => i.code !== 'ttfund' ? i : { ...i, action: 'upload_reader:cn_fund',
            units_check: { through: '2026-11-30', checked_from: '2026-08-27', ok: false, funds: 20, mismatches: [
                { fund_code: '000001', fund_name: 'Synthetic Index', since: '2026-09-11', units_before: 100, units_after: 98.5,
                    recorded_change: 1020.83, gap: -1020.83, money_fund: false }] } }));
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: gap, corrections: 0 });
        vi.mocked(SettingsAPI.uploadSourceFile).mockResolvedValue({ reader: 'cn_fund', is_valid: true, warnings: [] } as never);
        render(<ReturnsInputs />);
        const row = await screen.findByTestId('month-end-input-ttfund');
        expect(row).toHaveTextContent("TTFund trades to 2026-11-30: units don't match for 1 fund");
        expect(screen.getByTestId('ttfund-unit-gaps')).toHaveTextContent(
            '000001 Synthetic Index: 1,020.83 fewer units on 2026-11-30 than the trades in 基金交易记录 explain (since 2026-09-11)');
        expect(row).toHaveTextContent('Add the missing trade or fix the row in the CN Funds workbook, then upload it.');
        const file = new File(['x'], 'funding_transactions.xlsx');
        fireEvent.change(screen.getByLabelText('Upload CN Funds workbook'), { target: { files: [file] } });
        await waitFor(() => expect(SettingsAPI.uploadSourceFile).toHaveBeenCalledWith('cn_fund', file));
        expect(await within(row).findByText('Uploaded. The next sync reads it.')).toBeInTheDocument();
    });

    it('opens the comparison by itself when corrections are waiting, and applies them after the confirm dialog', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage, corrections: 1 });
        vi.mocked(api.getTwrRereview).mockResolvedValue(preview);
        vi.mocked(api.applyTwrRereview).mockResolvedValue({ status: 'ok', coverage: { coverage_end: '2026-10-31' }, sync_log_id: 1 });
        render(<ReturnsInputs />);
        const table = await screen.findByTestId('rereview-preview');
        expect(screen.getByText('1 correction waiting')).toBeInTheDocument();
        expect(table).toHaveTextContent('RSU');
        expect(table).toHaveTextContent('changed');
        expect(table).toHaveTextContent('¥120,000.00');
        expect(table).not.toHaveTextContent('[object Object]');
        expect(screen.getByText('3 other records differ only in notes or file paths — no figure changes')).toBeInTheDocument();
        const apply = screen.getByText('Use the corrected records').closest('button')!;
        expect(apply).toBeDisabled();
        expect(screen.getByText('Fill in both fields to continue.')).toBeInTheDocument();
        fireEvent.change(screen.getByLabelText('Confirmed by'), { target: { value: 'me' } });
        fireEvent.change(screen.getByLabelText('Why (statement or reference)'), { target: { value: 'statement' } });
        fireEvent.click(apply);
        const dialog = screen.getByRole('dialog');
        expect(dialog).toHaveTextContent('Locked months · up to 2026-08-31');
        expect(dialog).toHaveTextContent('Confirmed by me · statement');
        expect(api.applyTwrRereview).not.toHaveBeenCalled();
        fireEvent.click(screen.getByText('Replace and recalculate'));
        await waitFor(() => expect(api.applyTwrRereview).toHaveBeenCalledWith('me', 'statement'));
        expect(await screen.findByRole('status')).toHaveTextContent('Done. Locked records up to 2026-08-31 replaced; Returns recalculated.');
    });

    it('shows the server reason when the replacement is refused', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage, corrections: 1 });
        vi.mocked(api.getTwrRereview).mockResolvedValue(preview);
        vi.mocked(api.applyTwrRereview).mockRejectedValue(new Error('history is not frozen yet'));
        render(<ReturnsInputs />);
        await screen.findByTestId('rereview-preview');
        fireEvent.change(screen.getByLabelText('Confirmed by'), { target: { value: 'me' } });
        fireEvent.change(screen.getByLabelText('Why (statement or reference)'), { target: { value: 'x' } });
        fireEvent.click(screen.getByText('Use the corrected records'));
        fireEvent.click(screen.getByText('Replace and recalculate'));
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent("Couldn't replace the locked records. The server said:");
        expect(alert).toHaveTextContent('history is not frozen yet');
    });

    it('says when the file matches the locked records after comparing again', async () => {
        vi.mocked(api.getTwrRereview).mockResolvedValue({ ...preview, changes: [], evidence_text_changes: 0, needs_review: false });
        render(<ReturnsInputs />);
        fireEvent.click(await screen.findByText('Check workbook again'));
        await waitFor(() => expect(api.getTwrRereview).toHaveBeenCalled());
        expect(await screen.findByText('Matches your workbook · nothing to approve')).toBeInTheDocument();
        expect(screen.queryByText('Use the corrected records')).not.toBeInTheDocument();
    });

    it('says why when the server cannot count corrections', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage, corrections: null });
        vi.mocked(api.getTwrRereview).mockResolvedValue({ available: false, reason: 'workbook_missing' } as never);
        render(<ReturnsInputs />);
        expect(await screen.findByText("Can't check: funding_transactions.xlsx is not on this computer.")).toBeInTheDocument();
    });

    it('reads in Chinese with the glossary terms', async () => {
        await i18n.changeLanguage('zh-CN');
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: waitingNov(), corrections: 0 });
        render(<ReturnsInputs />);
        expect(await screen.findByText('月末数据')).toBeInTheDocument();
        expect(screen.getByText('某月的月末数据齐全后，收益率才会计入该月')).toBeInTheDocument();
        expect(screen.getByTestId('month-end-input-ttfund')).toHaveTextContent('天天基金交易需确认至2026-11-30：目前已知至2026-11-09');
        expect(screen.getByText('已核对的历史（至2026-08-31）')).toBeInTheDocument();
        expect(screen.getByTestId('returns-inputs')).not.toHaveTextContent('业主');
    });

    it('says values changed after the review even when the workbook is not on this computer (B5)', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: upToDate, corrections: null, needs_review: true, history_changed_since_review: true });
        vi.mocked(api.getTwrRereview).mockResolvedValue({ available: false, reason: 'workbook_missing' } as never);
        render(<ReturnsInputs />);
        expect(await screen.findByTestId('values-changed')).toHaveTextContent('changed after your review');
        expect(await screen.findByText("Can't check: funding_transactions.xlsx is not on this computer.")).toBeInTheDocument();
        expect(screen.getAllByText('Needs you')).toHaveLength(2);   // card and row, one word for it
    });

    it('values changed after the review need a look even with no workbook corrections (B5)', async () => {
        vi.mocked(api.getReturnsInputs).mockResolvedValue({ coverage: upToDate, corrections: 0, needs_review: true, history_changed_since_review: true });
        vi.mocked(api.getTwrRereview).mockResolvedValue({ ...preview, changes: [], evidence_text_changes: 0, history_changed_since_review: true });
        render(<ReturnsInputs />);
        await screen.findByLabelText('Confirmed by');                // the preview loaded: approve form shown
        expect(screen.getByText(/Financial Summary month-end values up to 2026-08-31 changed after your review/)).toBeInTheDocument();
        expect(screen.queryByTestId('values-changed')).not.toBeInTheDocument();   // said once, by the preview
        expect(screen.getAllByText('Needs you').length).toBeGreaterThan(0);
        expect(api.getTwrRereview).toHaveBeenCalled();
    });
});

describe('Performance → Returns period card (P10 D, redesigned 12-04)', () => {
    const base = { twr_cumulative: null, twr_unavailable_reason: 'default' } as unknown as PerformanceReturns;
    const returnsWith = (cov: object, extra: object = {}) => ({ ...base, coverage_status: cov, ...extra }) as PerformanceReturns;

    it('up to date: title, all-in sentence, the month strip, no link and no upload controls', () => {
        render(<ReturnsTab returns={returnsWith(upToDate)} />);
        const head = screen.getByTestId('returns-status');
        expect(head).toHaveTextContent('Up to date');
        expect(screen.getByRole('heading', { name: 'Returns through 2026-11-30' })).toBeInTheDocument();
        expect(head).toHaveTextContent('Every finished month is in Returns. December 2026 is still in progress.');
        expect(screen.getByTestId('returns-month-strip')).toHaveTextContent('Included');
        expect(screen.queryByRole('link', { name: 'Month-end data →' })).not.toBeInTheDocument();
        expect(screen.queryByTestId('returns-month-end-inputs')).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /upload/i })).not.toBeInTheDocument();
    });

    it('waiting: neutral, counts ready inputs, lists what is missing in the card, links to #month-end', () => {
        render(<ReturnsTab returns={returnsWith(waitingNov())} />);
        const head = screen.getByTestId('returns-status');
        expect(head).toHaveTextContent('Waiting');
        expect(head).toHaveTextContent('Returns through 2026-10-31');
        expect(head).toHaveTextContent('November 2026 is added when its month-end data is in · 2 of 5 ready');
        expect(screen.getByRole('link', { name: 'Month-end data →' })).toHaveAttribute('href', '/data-sources#month-end');
        expect(screen.getByTestId('returns-month-strip')).toHaveTextContent('Waiting · 2/5');
        const items = Array.from(screen.getByTestId('returns-month-end-inputs').querySelectorAll('li .uis-body')).map(el => el.textContent);
        expect(items).toEqual([
            'TTFund trades to 2026-11-30: known to 2026-11-09',
            'Gold file: data ends 2026-10-20. Upload a newer file, or confirm there was no Gold activity in November 2026.',
            '1 money movement to confirm',
        ]);
    });

    it('overdue: needs you', () => {
        render(<ReturnsTab returns={returnsWith(waitingNov(true))} />);
        const head = screen.getByTestId('returns-status');
        expect(head).toHaveTextContent('Needs you');
        expect(head).toHaveTextContent('November 2026 is waiting on you: 2 of 5 month-end inputs are in');
    });

    it('complete month past its overdue date: ready to sync, with the next-sync sentence', () => {
        render(<ReturnsTab returns={returnsWith(readyNov())} />);
        const head = screen.getByTestId('returns-status');
        expect(head).toHaveTextContent('Ready to sync');
        expect(head).not.toHaveTextContent('Needs you');
        expect(head).toHaveTextContent("November 2026's month-end data is all in; the next sync adds it");
        expect(screen.getByTestId('returns-month-strip')).toHaveTextContent('Ready · next sync');
        expect(screen.queryByTestId('returns-month-end-inputs')).not.toBeInTheDocument();
    });

    it('corrections: needs you, with the reviewed-months notice', () => {
        render(<ReturnsTab returns={returnsWith(upToDate, { locked_history_corrections: 2 })} />);
        expect(screen.getByTestId('returns-status')).toHaveTextContent('Needs you');
        expect(screen.getByTestId('returns-corrections'))
            .toHaveTextContent('Your funding workbook changes 2 record(s) in reviewed months (to 2026-08-31).');
        expect(screen.getByRole('link', { name: 'Month-end data →' })).toBeInTheDocument();
    });

    it('reads in Chinese', async () => {
        await i18n.changeLanguage('zh-CN');
        render(<ReturnsTab returns={returnsWith(waitingNov())} />);
        const head = screen.getByTestId('returns-status');
        expect(head).toHaveTextContent('收益率计算至2026-10-31');
        expect(head).toHaveTextContent('的月末数据齐全后自动计入 · 已就绪2/5');
        expect(screen.getByRole('link', { name: '月末数据 →' })).toBeInTheDocument();
    });

    it('labels method, accuracy, review and TTFund ranges behind "How this is measured"', () => {
        render(<ReturnsTab returns={returnsWith(upToDate, { twr_quality: 'estimated', mwr_solver_status: 'solved' })} />);
        expect(screen.queryByTestId('returns-method')).not.toBeInTheDocument();
        fireEvent.click(screen.getByTestId('returns-method-toggle'));
        const terms = Array.from(screen.getByTestId('returns-method').querySelectorAll('dt')).map(dt => dt.textContent);
        expect(terms).toEqual(['Method', 'Accuracy', 'Review', 'TTFund trades']);
        expect(screen.getByTestId('returns-method')).toHaveTextContent('Estimate Month-end values and some settlement dates are approximate.');
        expect(screen.getAllByTestId('ttfund-basis-chip').map(p => p.textContent)).toEqual([
            '2026-09-12 → 2026-11-09 · Export', '2026-11-10 → 2026-11-20 · Your declaration']);
    });

    it('no period card while there is no Returns source row', () => {
        render(<ReturnsTab returns={{ ...base, coverage_status: { frozen_end: null, coverage_end: null, next_month: null, blockers: [], month_end: null } } as PerformanceReturns} />);
        expect(screen.queryByTestId('returns-status')).not.toBeInTheDocument();
    });
});
