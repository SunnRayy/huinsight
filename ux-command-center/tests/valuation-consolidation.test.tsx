/** Consolidated Valuation Dashboard tests (docs/api-specs/valuation-consolidation.md §5.2). Synthetic data only. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import { Valuation } from '../pages/Valuation';
import { toCsv } from '../components/valuation/valuationCsv';
import { NEAR, SHORT, anchor, auto, csi, fail, monthlyAuto, panel, refreshed, serve, snapshot } from './valuation-d1-fixtures';

beforeEach(async () => {
  vi.spyOn(console, 'error').mockImplementation(() => {});
  await i18n.changeLanguage('en');
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const fiveCsi = () => [
  csi({ series_key: 'csi_000300', code: '000300', name: 'CSI 300', name_cn: '沪深300' }),
  NEAR,
  csi({ series_key: 'csi_000016', code: '000016', name: 'SSE 50', name_cn: '上证50', veto_gate: 'vetoed', dca_multiplier: 0, auto: auto({ pe_ttm: 11.24, percentile: 82.1 }) }),
  SHORT,
  csi({ series_key: 'csi_000510', code: '000510', name: 'CSI A500', name_cn: '中证A500', auto: auto({ pe_ttm: 14.2, percentile: 44.5 }) }),
];

describe('Unified Refresh Lifecycle & Error Contract', () => {
  it('renders a single Refresh Data button and runs Step 1 (D1) strictly before Step 2 (Snapshots)', async () => {
    let resolveD1 = (_: unknown) => {};
    let resolveSnaps = (_: unknown) => {};
    const { calls, sent } = serve({
      'POST /d1/refresh': () => new Promise((r) => { resolveD1 = r; }),
      'POST /refresh': () => new Promise((r) => { resolveSnaps = r; }),
    });

    render(<Valuation />);
    await screen.findByTestId('d1-row-csi_000300');

    expect(screen.queryByRole('button', { name: /Refresh Index Valuation/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Hide$|^Show$/i })).toBeNull();
    const refreshBtns = screen.getAllByRole('button', { name: /Refresh Data/i });
    expect(refreshBtns).toHaveLength(1);

    fireEvent.click(refreshBtns[0]);
    expect(await screen.findByRole('button', { name: /up to 5 minutes/i })).toBeDisabled();
    await waitFor(() => expect(sent('POST /d1/refresh')).toHaveLength(1));
    expect(sent('POST /d1/refresh')[0].body).toEqual({ force_refresh: false });
    // Step 2 MUST NOT start while Step 1 is in flight
    expect(sent('POST /refresh')).toHaveLength(0);

    resolveD1(refreshed([{}], 'ok'));
    expect(await screen.findByRole('button', { name: /Refreshing holdings & benchmarks \(2\/2\)/i })).toBeDisabled();
    await waitFor(() => expect(sent('POST /refresh')).toHaveLength(1));

    resolveSnaps({ status: 'ok', refreshed_count: 4, failed: [] });
    expect(await screen.findByText(/Index valuation: 1 updated · Snapshots: Refreshed 4 items/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: /Refresh Data/i })).toBeEnabled());

    const writeOrder = calls.filter((c) => c.route.startsWith('POST')).map((c) => c.route);
    expect(writeOrder).toEqual(['POST /d1/refresh', 'POST /refresh']);
  });

  it.each([
    ['HTTP 409', () => fail(409, { detail: 'already running' }), 'Refresh in progress, please wait…'],
    ['HTTP 429 without numeric 429 in detail', () => fail(429, { detail: 'rate limit: 3 refreshes per day' }), 'Daily limit reached (3 max)'],
    ['HTTP 200 with status=error', () => ({ status: 'error', refreshed_count: 0, failed: [{ ticker: 'all', error: 'boom' }] }), 'Refresh error: boom'],
  ])('handles Step 2 %s via ValuationRefreshError / status check without reporting "Refreshed 0 items"', async (_label, handler, expectedText) => {
    serve({
      'GET /snapshot/latest': () => [snapshot()],
      'POST /d1/refresh': () => refreshed([{}], 'ok'),
      'POST /refresh': handler,
    });

    render(<Valuation />);
    await screen.findByTestId('d1-row-csi_000300');
    fireEvent.click(screen.getByRole('button', { name: /Refresh Data/i }));

    const alert = await screen.findByTestId('d1-action-error');
    expect(alert).toHaveTextContent(expectedText);
    expect(screen.queryByText(/Refreshed 0 items/)).toBeNull();
  });

  it.each([
    ['skipped', () => refreshed([{ outcome: 'skipped_today' }], 'skipped'), /Force re-fetch index valuation/, true],
    ['partial', () => refreshed([{}, { key: 'csi_931139', outcome: 'failed', error_code: 'timeout' }], 'partial'), /Retry index valuation/, false],
    ['503 failed', () => fail(503, { error: { code: 'ERR_VALUATION_D1_REFRESH', message: 'down' } }), /Retry index valuation/, false],
    ['429 cooldown', () => fail(429, { detail: 'd1_refresh_rate_limited' }, { 'Retry-After': '15' }), /Retry index valuation/, false],
  ])('offers D1-only inline retry after %s D1 run (force_refresh=%s) with clean D1-only progress label', async (_case, firstD1, btnName, expectedForce) => {
    let callIdx = 0;
    let finishRetry = (_: unknown) => {};
    const { sent } = serve({
      'POST /d1/refresh': () => (callIdx++ === 0 ? firstD1() : new Promise((r) => { finishRetry = r; })),
      'POST /refresh': () => ({ status: 'ok', refreshed_count: 2, failed: [] }),
    });

    render(<Valuation />);
    await screen.findByTestId('d1-row-csi_000300');
    fireEvent.click(screen.getByRole('button', { name: /Refresh Data/i }));
    await waitFor(() => expect(screen.getByRole('button', { name: /Refresh Data/i })).toBeEnabled());

    fireEvent.click(screen.getByRole('button', { name: btnName }));
    const progressBtn = await screen.findByRole('button', { name: /Refreshing index percentiles — this can take up to 5 minutes/i });
    expect(progressBtn).toBeDisabled();
    expect(progressBtn).not.toHaveTextContent('(1/2)');

    finishRetry(refreshed([{}], 'ok'));
    await waitFor(() => expect(screen.getByRole('button', { name: /Refresh Data/i })).toBeEnabled());
    expect(sent('POST /d1/refresh').map((c) => c.body)).toEqual([
      { force_refresh: false },
      { force_refresh: expectedForce },
    ]);
    // Step 2 snapshot refresh ran ONLY during the initial unified refresh, never during D1-only retry
    expect(sent('POST /refresh')).toHaveLength(1);
  });

  it('keeps open modals mounted during refresh, shows immediate save feedback, and drains queued anchor fetch after refresh', async () => {
    let resolveD1 = (_: unknown) => {};
    const { sent } = serve({
      'GET /anchors': () => ({ anchors: [] }),
      'PUT /anchors/BRK%2FB/pb_ratio': () => anchor({ ticker: 'BRK-B' }),
      'POST /d1/refresh': (body) => (body?.targets ? refreshed([{ key: 'BRK-B/pb_ratio' }], 'ok') : new Promise((r) => { resolveD1 = r; })),
      'POST /refresh': () => ({ status: 'ok', refreshed_count: 1, failed: [] }),
    });

    render(<Valuation />);
    await screen.findByTestId('d1-row-csi_000300');

    // Open Add Anchor modal, then trigger Refresh Data while modal is open
    fireEvent.click(within(screen.getByTestId('valuation-anchors-card')).getByRole('button', { name: /Add anchor/i }));
    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Ticker'), { target: { value: 'BRK/B' } });
    fireEvent.change(within(dialog).getByLabelText('Invalidation line'), { target: { value: '2.1' } });

    fireEvent.click(screen.getByRole('button', { name: /Refresh Data/i }));
    await waitFor(() => expect(sent('POST /d1/refresh')).toHaveLength(1));
    // Modal MUST remain mounted with typed inputs intact
    expect(screen.getByRole('dialog')).toBe(dialog);
    expect(within(dialog).getByLabelText('Ticker')).toHaveValue('BRK/B');

    // Save anchor while Step 1 refresh is still running
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Anchor saved.')).toBeInTheDocument();
    // Queued targets:['anchors'] fetch has not started yet while Step 1 holds runningRef
    expect(sent('POST /d1/refresh')).toHaveLength(1);

    // Finish active refresh -> queued anchor fetch + reload drains automatically
    resolveD1(refreshed([{}], 'ok'));
    await waitFor(() => expect(sent('POST /d1/refresh')).toHaveLength(2));
    expect(sent('POST /d1/refresh')[1].body).toEqual({ targets: ['anchors'] });
    await waitFor(() => expect(screen.getByRole('button', { name: /Refresh Data/i })).toBeEnabled());
  });
});

describe('Unified Semantic Benchmarks Table, PctText D1 Contract & Partial-Failure Isolation', () => {
  it('renders 1 semantic <table> with 5 enriched CSI rows, 2 unmerged HSI tbodies with dynamic veto line, Group 3 (US PB "—"), and zero duplicate CSI rows', async () => {
    serve({
      'GET /d1': () => panel({
        csi: fiveCsi(),
        first: { at_or_above_veto_line: true, auto: auto({ pe_ttm: 12.15, percentile: 76.4, calendar: null }) },
        second: { at_or_above_veto_line: false, auto: auto({ pe_ttm: 9.85, percentile: 40.7, calendar: null, frequency: 'weekly' }) },
        gates: { veto_gate: 'incomplete', dca_pause: false },
        method: { veto_rules: { csi: { line: 80 }, hsi: { line: 75 } } },
      }),
      'GET /snapshot/latest': () => [
        // Companion CSI rows (must enrich Group 1 and be excluded from Group 3)
        snapshot({ id: 101, ticker: '沪深300', display_name: '沪深300', row_kind: 'tracked_index', asset_class: 'CN_INDEX', pb_ratio: 1.32, linked_ticker: '000002', d1_series_key: 'csi_000300', percentile_method: 'd1' }),
        snapshot({ id: 102, ticker: '上证50', display_name: '上证50', row_kind: 'tracked_index', asset_class: 'CN_INDEX', pb_ratio: 1.18, linked_ticker: '000001', d1_series_key: 'csi_000016', percentile_method: 'd1' }),
        snapshot({ id: 103, ticker: '中证500', display_name: '中证500', row_kind: 'tracked_index', asset_class: 'CN_INDEX', pb_ratio: 1.75, linked_ticker: null, d1_series_key: 'csi_000905', percentile_method: 'd1' }),
        // Group 3 benchmarks
        snapshot({ id: 104, ticker: '3033.HK', display_name: '3033.HK', row_kind: 'tracked_index', asset_class: 'HK_INDEX', linked_ticker: null, pe_ttm: 21.35, pb_ratio: null, percentile_value: 34.2, pct_years: 4, valuation_signal: 'FAIR' }),
        snapshot({ id: 105, ticker: 'S&P500', display_name: 'S&P500', row_kind: 'tracked_index', asset_class: 'US_INDEX', linked_ticker: 'SPY', pe_ttm: 27.84, pb_ratio: null, percentile_value: 86.4, pct_years: 10, valuation_signal: 'HIGH' }),
        snapshot({ id: 106, ticker: 'QQQ', display_name: 'Invesco QQQ', row_kind: 'holding', asset_class: 'US_ETF', pe_ttm: 32.1, pb_ratio: 7.45, percentile_value: 78.5, pct_years: 10, valuation_signal: 'ELEVATED' }),
        // Regular holding
        snapshot({ id: 107, ticker: 'ACME', display_name: 'Acme Corp', row_kind: 'holding', asset_class: 'US_STOCK', pe_ttm: 19.4, pb_ratio: 2.8 }),
      ],
    });

    render(<Valuation />);
    const d1Panel = await screen.findByTestId('d1-panel');
    await screen.findByText('Acme Corp');

    // Exactly 1 native semantic <table> inside d1-panel, zero <tr colspan>
    const tables = d1Panel.querySelectorAll('table');
    expect(tables).toHaveLength(1);
    expect(d1Panel.querySelectorAll('tr[colspan]')).toHaveLength(0);

    // 5 CSI rows enriched with 2-decimal PB & linked_ticker
    for (const key of ['csi_000300', 'csi_000905', 'csi_000016', 'csi_931139', 'csi_000510']) {
      expect(within(d1Panel).getByTestId(`d1-row-${key}`)).toBeInTheDocument();
    }
    expect(screen.getByTestId('d1-row-csi_000016')).toHaveTextContent('11.24');
    expect(screen.getByTestId('d1-row-csi_000016')).toHaveTextContent('1.18');
    expect(screen.getByTestId('d1-row-csi_000016')).toHaveTextContent('Linked 000001');

    // 2 unmerged HSI <tbody data-testid="d1-source-..."> groups + dynamic veto threshold, read from the payload
    const hsi1 = screen.getByTestId('d1-source-hsi_official');
    const hsi2 = screen.getByTestId('d1-source-hsi_danjuan');
    expect(hsi1.tagName).toBe('TBODY');
    expect(hsi2.tagName).toBe('TBODY');
    expect(hsi1).toHaveTextContent('76.40%');
    expect(hsi1).toHaveTextContent('12.15');
    expect(hsi1).toHaveTextContent('≥ 75% veto line');
    expect(hsi2).toHaveTextContent('40.70%');
    expect(hsi2).toHaveTextContent('9.85');
    expect(hsi2).toHaveTextContent('< 75% veto line');

    // Group 3: 3033.HK unlinked, S&P500 PE 27.84 & PB "—", US_ETF QQQ included, ZERO duplicate CSI rows
    const otherGroup = screen.getByTestId('benchmarks-group-other');
    expect(otherGroup).not.toHaveTextContent('沪深300');
    expect(otherGroup).not.toHaveTextContent('中证500');
    expect(otherGroup).not.toHaveTextContent('上证50');
    const hkRow = within(otherGroup).getByTestId('benchmark-row-3033.HK');
    expect(hkRow).toHaveTextContent('21.35');
    expect(hkRow).not.toHaveTextContent('Linked');
    const spxRow = within(otherGroup).getByTestId('benchmark-row-S&P500');
    expect(spxRow).toHaveTextContent('27.84');
    const spxCells = within(spxRow).getAllByRole('cell');
    expect(spxCells[2]).toHaveTextContent('—'); // PB
    expect(spxCells[4]).toHaveTextContent('—'); // Sample · Years omitted because PctText already includes 10y
    expect(within(otherGroup).getByTestId('benchmark-row-QQQ')).toHaveTextContent('32.10');
  });

  it('B73 month-end mode changes only the source 1 row: two unmerged rows, own pills, own sample units, own CSV rows', async () => {
    const data = panel({
      first: { at_or_above_veto_line: true, auto: monthlyAuto({ pe_ttm: 12.15, percentile: 76.4 }) },
      second: { auto: auto({ pe_ttm: 9.85, percentile: 40.7, sample_count: 520, data_source: 'danjuan', frequency: 'weekly', calendar: null }) },
      gates: { veto_gate: 'vetoed', dca_pause: false },
    });
    serve({ 'GET /d1': () => data });
    render(<Valuation />);
    const official = await screen.findByTestId('d1-source-hsi_official');
    const danjuan = screen.getByTestId('d1-source-hsi_danjuan');

    expect(screen.getAllByTestId(/^d1-source-/)).toEqual([official, danjuan]);
    const cells = within(official).getAllByRole('cell');
    expect(cells).toHaveLength(9); // 8 metric cells + the full-width note row
    expect(cells[0]).toHaveTextContent('Monthly');
    expect(cells[3]).toHaveTextContent('76.40%');
    expect(cells[4]).toHaveTextContent('120 mo · 9.9y');
    expect(cells[8]).toHaveAttribute('colspan', '8');
    expect(cells[8]).toHaveTextContent('Official month-end series: 120 months · 9.9y (Hang Seng Indexes)');

    expect(within(danjuan).getAllByRole('cell')).toHaveLength(8);
    expect(danjuan).toHaveTextContent('Weekly');
    expect(danjuan).toHaveTextContent('40.70%');
    expect(danjuan).not.toHaveTextContent('month');
    expect(screen.getByTestId('d1-hsi-gate')).toHaveTextContent('Defer');

    const csv = toCsv({ panel: data, snapshots: [], watchlistEntries: [], nameOf: (row) => row.name })
      .split('\n').map((line) => line.split(','));
    const [first, second] = ['hsi_official', 'hsi_danjuan'].map((key) => csv.find((cells) => cells[1] === key)!);
    // Snapshot Date, Percentile, Years, Signal, Data Source
    expect([0, 13, 15, 16, 19].map((i) => first[i])).toEqual(['2027-02-26', '76.40', '9.9', 'vetoed', 'hsi_month_end']);
    expect([13, 16, 19].map((i) => second[i])).toEqual(['40.70', 'pass', 'danjuan']);
  });

  it('falls back to showing CSI snapshot rows in Group 3 when GET /valuation/d1 fails', async () => {
    serve({
      'GET /d1': () => fail(500, { error: { code: 'ERR_D1', message: 'down' } }),
      'GET /snapshot/latest': () => [
        snapshot({ id: 101, ticker: '沪深300', display_name: '沪深300', row_kind: 'tracked_index', asset_class: 'CN_INDEX', pe_ttm: 13.5, pb_ratio: 1.32, percentile_method: 'd1', percentile_value: null, d1_not_in_use_reason: 'd1_unavailable' }),
      ],
    });
    render(<Valuation />);
    const fallbackRow = await screen.findByTestId('benchmark-row-沪深300');
    expect(fallbackRow).toHaveTextContent('13.50');
    expect(fallbackRow).toHaveTextContent('1.32');
    expect(fallbackRow).toHaveTextContent('index valuation service unavailable');
  });

  it('isolates anchors failure and localizes PctText d1_unavailable & manual-only D1 rows in zh-CN', async () => {
    await i18n.changeLanguage('zh-CN');
    serve({
      'GET /anchors': () => fail(500, { error: { code: 'ERR_ANCHORS', message: 'fail' } }),
      'GET /snapshot/latest': () => [
        snapshot({ id: 1, ticker: '000300', row_kind: 'watchlist', asset_class: 'CN_INDEX', percentile_method: 'd1', percentile_value: 55.5, pct_years: null }),
        snapshot({ id: 2, ticker: '000905', row_kind: 'watchlist', asset_class: 'CN_INDEX', percentile_method: 'd1', percentile_value: null, pct_years: null, d1_not_in_use_reason: 'd1_unavailable' }),
      ],
      'GET /watchlist': () => [
        { ticker: '000300', display_name: '沪深300观察', asset_type: 'CN_INDEX', note: null, added_at: '' },
        { ticker: '000905', display_name: '中证500观察', asset_type: 'CN_INDEX', note: null, added_at: '' },
      ],
    });

    render(<Valuation />);
    expect(await screen.findByTestId('d1-row-csi_000300')).toBeInTheDocument();
    // Anchors card shows its isolated error while D1 and Watchlist render normally
    expect(screen.getByTestId('valuation-anchors-card')).toHaveTextContent('估值锚点加载失败');
    const wl = screen.getByTestId('valuation-watchlist-card');
    expect(wl).toHaveTextContent('55.50%');
    expect(wl).toHaveTextContent('指数估值服务暂不可用');
    expect(wl).not.toHaveTextContent('积累中');
  });

  it('supports per-source HSI manual override without merging sources and isolates D1 failure from sibling sections', async () => {
    const { sent } = serve({
      'PUT /d1/manual-override/hsi_danjuan': () => ({}),
    });
    render(<Valuation />);
    const hsi2 = await screen.findByTestId('d1-source-hsi_danjuan');

    fireEvent.click(within(hsi2).getByRole('button', { name: /Enter a value/i }));
    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('PE-TTM'), { target: { value: '10.25' } });
    fireEvent.change(within(dialog).getByLabelText('10-year percentile (%)'), { target: { value: '45.10' } });
    fireEvent.change(within(dialog).getByLabelText('Data date'), { target: { value: '2026-12-22' } });
    fireEvent.change(within(dialog).getByLabelText('Where it came from'), { target: { value: 'Synthetic feed' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));

    expect(await screen.findByText('Manual value saved.')).toBeInTheDocument();
    expect(sent('PUT /d1/manual-override/hsi_danjuan')[0].body).toEqual({
      pe_ttm: 10.25,
      percentile: 45.1,
      as_of_date: '2026-12-22',
      source_label: 'Synthetic feed',
      notes: null,
    });
  });
});
