/** The unified D1 benchmark section & anchors on Valuation (valuation-consolidation.md §5.2). Synthetic data only. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import { api } from '../src/services/api';
import { Valuation } from '../pages/Valuation';
import { NEAR, anchor, auto, csi, fail, manual, monthlyAuto, panel, refreshed, serve, snapshot } from './valuation-d1-fixtures';

beforeEach(() => { vi.spyOn(console, 'error').mockImplementation(() => {}); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const REFRESH = 'POST /d1/refresh';
const show = async () => { const view = render(<Valuation />); await screen.findByTestId('d1-row-csi_000300'); await screen.findByText('Holdings'); return view; };
const button = (name: string | RegExp, scope: HTMLElement = screen.getByTestId('d1-panel')) => within(scope).getByRole('button', { name });
const pageButton = (name: string | RegExp) => screen.getByRole('button', { name });
const source = (key = 'hsi_official') => screen.getByTestId(`d1-source-${key}`);
const type = (label: string, value: string) => fireEvent.change(within(screen.getByRole('dialog')).getByLabelText(label), { target: { value } });
const settled = () => waitFor(() => expect(pageButton(/Refresh Data/)).toBeEnabled());

describe('readings', () => {
  it('shows every percentile on the page at 2 decimals, without an ordinal', async () => {
    serve();
    const { container } = await show();
    expect(source().tagName).toBe('TBODY');
    expect(screen.getByTestId('d1-pct-csi_000300')).toHaveTextContent('49.03%');
    expect(screen.getByTestId('d1-pct-hsi_official')).toHaveTextContent('58.00%');
    expect(screen.getByText('49.20% · 10y')).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/\d(st|nd|rd|th) ·/);
  });

  it('a short history shows its percentile and years, and no multiplier', async () => {
    serve();
    await show();
    const row = screen.getByTestId('d1-row-csi_931139');
    expect(row).toHaveTextContent('36.84%');
    expect(row).toHaveTextContent('1,900 · 7.8y');
    expect(row).toHaveTextContent('Short history');
    expect(row).toHaveTextContent('Veto check only');
    expect(row).not.toHaveTextContent('×');
  });

  it.each([['pass', 'Pass', false, 'Continue'], ['vetoed', 'Defer', true, 'Pause'], ['incomplete', 'Incomplete', null, 'Unknown']] as const)(
    'gate %s reads %s', async (gate, text, pause, pauseText) => {
      serve({ 'GET /d1': () => panel({ csi: [csi({ veto_gate: gate, dca_multiplier: gate === 'vetoed' ? 0 : 1 })], gates: { veto_gate: gate, dca_pause: pause } }) });
      await show();
      expect(screen.getByTestId('d1-hsi-gate')).toHaveTextContent(text);
      expect(screen.getByTestId('d1-hsi-pause')).toHaveTextContent(pauseText);
      expect(screen.getByTestId('d1-row-csi_000300')).toHaveTextContent(text);
      expect(screen.getByTestId('d1-row-csi_000300')).toHaveTextContent(gate === 'vetoed' ? '0× · pause' : '1×');
      expect(screen.getByTestId('d1-hsi-gate')).not.toHaveTextContent(/manual/i);
    });

  it('an expired value stays, muted and labelled, including expired manual when auto is null', async () => {
    const old = auto({ percentile: 58, as_of_date: '2026-11-30', age_days: 23, is_expired: true });
    const unused = { in_use: null, not_in_use_reason: 'auto_expired', auto: old } as const;
    const oldManualOnly = { in_use: null, is_manual: false, not_in_use_reason: 'manual_expired', auto: null, manual: manual({ percentile: 62.5, age_days: 16, is_expired: true }) } as const;
    serve({ 'GET /d1': () => panel({ csi: [csi({ ...unused, veto_gate: 'incomplete', dca_multiplier: null, dca_reason: 'no_usable_value' })], first: unused, second: oldManualOnly }) });
    await show();
    for (const key of ['csi_000300', 'hsi_official', 'hsi_danjuan']) expect(screen.getByTestId(`d1-pct-${key}`)).toHaveAttribute('data-in-use', 'false');
    expect(screen.getByTestId('d1-row-csi_000300')).toHaveTextContent('Expired · 23 days old');
    expect(screen.getByTestId('d1-row-csi_000300')).toHaveTextContent('no usable value');
    expect(source()).toHaveTextContent('No value from the last 14 days: the automatic value has expired');
    expect(source('hsi_danjuan')).toHaveTextContent('Manual');
    expect(source('hsi_danjuan')).toHaveTextContent('Expired · 16 days old');
  });

  it.each([
    ['no_value', 'no value yet'], ['auto_expired', 'the automatic value has expired'], ['manual_expired', 'the manual value has expired'],
    ['series_gap', 'the series has a gap'], ['official_mismatch', 'differs from the official month-end figures'],
  ] as const)('a source without a value says why: %s', async (reason, text) => {
    serve({ 'GET /d1': () => panel({ first: { in_use: null, not_in_use_reason: reason, auto: null } }) });
    await show();
    expect(source()).toHaveTextContent(text);
    expect(source()).toHaveTextContent('—');
    expect(source()).not.toHaveTextContent(reason);
  });

  it('source 1 shows its month-end point, its gap and what the gap may change', async () => {
    serve({ 'GET /d1': () => panel({ first: { needs_recheck: true, recheck_reasons: ['gap_band'],
      auto: auto({ percentile: 74.8, latest_point_source: 'hsi_month_end', max_age_days: 45, gap_missing_days: 20, uncertainty_band: [74.2, 75.1] }) } }) });
    await show();
    expect(source()).toHaveTextContent('Monthly');
    expect(source()).not.toHaveTextContent('Daily');
    expect(source()).toHaveTextContent('month-end figure from Hang Seng Indexes');
    expect(source()).toHaveTextContent('20 trading days missing before it, so the percentile lies between 74.20% and 75.10%');
    expect(source()).toHaveTextContent('could move this reading across a decision line');
    expect(screen.queryByTestId('d1-near-hsi')).toBeNull();
  });

  it('source 1 month-end shows Monthly in zh-CN and reports 45 days when auto_expired', async () => {
    const expiredMonthEnd = auto({ percentile: 58, as_of_date: '2026-10-31', age_days: 46, max_age_days: 45, is_expired: true, latest_point_source: 'hsi_month_end' });
    serve({ 'GET /d1': () => panel({ first: { in_use: null, not_in_use_reason: 'auto_expired', auto: expiredMonthEnd } }) });
    await show();
    expect(source()).toHaveTextContent('Monthly');
    expect(source()).toHaveTextContent('No value from the last 45 days: the automatic value has expired');
    await i18n.changeLanguage('zh-CN');
    try { expect(source()).toHaveTextContent('月频'); expect(source()).toHaveTextContent('近 45 天内无可用数值：自动值已过期'); }
    finally { await i18n.changeLanguage('en'); }
  });

  it('source 1 pure monthly mode renders Monthly badge and official month-end series in en and zh-CN', async () => {
    serve({ 'GET /d1': () => panel({ first: { auto: monthlyAuto() } }) });
    await show();
    expect(source()).toHaveTextContent('Monthly');
    expect(source()).not.toHaveTextContent('Daily');
    expect(source()).toHaveTextContent('Official month-end series: 120 months · 9.9y (Hang Seng Indexes)');
    expect(source()).toHaveTextContent('120 mo · 9.9y');
    expect(source()).not.toHaveTextContent('month-end figure from Hang Seng Indexes');
    expect(source()).not.toHaveTextContent('trading days missing');
    expect(screen.getByTestId('d1-hsi-gate')).toHaveTextContent('Pass');
    await i18n.changeLanguage('zh-CN');
    try {
      expect(source()).toHaveTextContent('月频');
      expect(source()).toHaveTextContent('官方月末序列：120 个月 · 9.9 年（恒生指数公司）');
      expect(within(source()).getAllByRole('cell')[4]).toHaveTextContent(/^120 个月 · 9\.9 年$/);
    } finally {
      await i18n.changeLanguage('en');
    }
  });

  it('source 1 monthly mode keeps its month-end note beside a manual value, an expiry and a dispute', async () => {
    const note = 'Official month-end series: 120 months · 9.9y (Hang Seng Indexes)';
    const states = [
      [{ in_use: 'manual', is_manual: true, manual: manual({ percentile: 62.5 }), auto: monthlyAuto() }, 'Automatic: 58.00%'],
      [{ in_use: null, not_in_use_reason: 'auto_expired', auto: monthlyAuto({ age_days: 46, is_expired: true }) }, 'No value from the last 45 days'],
      [{ in_use: null, not_in_use_reason: 'official_mismatch', auto: monthlyAuto({ unusable_reason: 'official_mismatch' }) }, 'Automatic value not used'],
    ] as const;
    for (const [first, text] of states) {
      serve({ 'GET /d1': () => panel({ first }) });
      const { unmount } = await show();
      expect(source()).toHaveTextContent('Monthly');
      expect(source()).toHaveTextContent(note);
      expect(source()).toHaveTextContent(text);
      unmount();
    }
  });

  it('the calendar check opens and lists what was removed and missing', async () => {
    const calendar = { calendar_source: 'majority', dropped_dates: ['2018-06-18'], missing_dates: ['2024-09-09'] } as const;
    serve({ 'GET /d1': () => panel({ csi: [csi({ auto: auto({ calendar: { ...calendar, dropped_dates: [...calendar.dropped_dates], missing_dates: [...calendar.missing_dates] } }) })] }) });
    await show();
    expect(screen.queryByTestId('d1-calendar')).toBeNull();
    fireEvent.click(button(/Calendar check/));
    for (const text of ['Removed, CSI 300 did not trade: Jun 18, 2018', 'Missing, CSI 300 traded: Sep 9, 2024', 'majority vote']) {
      expect(screen.getByTestId('d1-calendar')).toHaveTextContent(text);
    }
  });
});

describe('refresh', () => {
  it('a reading near a line is flagged, and its notice fetches only its own target again', async () => {
    const near = { needs_recheck: true, recheck_reasons: ['near_line'] as ['near_line'], auto: auto({ percentile: 75.05, near_decision_lines: [75] }) };
    const { sent } = serve({ 'GET /d1': () => panel({ first: near }), [REFRESH]: () => refreshed([{}]) });
    await show();
    expect(screen.getByTestId('d1-row-csi_000905')).toHaveTextContent('Re-check');
    expect(within(screen.getByTestId('d1-row-csi_000905')).getByTitle(/within 0.1 pp of the 75% line/i)).toBeInTheDocument();
    expect(screen.getByTestId('d1-near-csindex')).toHaveTextContent(/CSI 500 within 0.1 pp of a decision line. Fetched Dec 23, 2026/);
    fireEvent.click(button('Fetch again', screen.getByTestId('d1-near-csindex')));
    await settled();
    fireEvent.click(button('Fetch again', screen.getByTestId('d1-near-hsi')));
    await settled();
    expect(sent(REFRESH).map((c) => c.body)).toEqual([{ force_refresh: true, targets: ['csindex'] }, { force_refresh: true, targets: ['hsi'] }]);
    expect(sent('POST /refresh')).toHaveLength(0);
  });

  it('a manual value near a line asks to check the value, not to fetch', async () => {
    serve({ 'GET /d1': () => panel({ csi: [csi()], first: { in_use: 'manual', is_manual: true, needs_recheck: true, recheck_reasons: ['near_line'], manual: manual({ percentile: 75.05, near_decision_lines: [75] }) } }) });
    await show();
    const notice = screen.getByTestId('d1-near-hsi');
    expect(notice).toHaveTextContent('Check the value you entered');
    expect(within(notice).queryByRole('button')).toBeNull();
  });

  it('waits visibly, and a second click sends nothing', async () => {
    let finish = (_: unknown) => {};
    const { sent } = serve({ [REFRESH]: () => new Promise((resolve) => { finish = resolve; }) });
    await show();
    const refresh = pageButton(/Refresh Data/);
    fireEvent.click(refresh);
    fireEvent.click(refresh);
    expect(pageButton(/this can take up to 5 minutes/)).toBeDisabled();
    expect(pageButton(/Add anchor/)).toBeDisabled();
    await waitFor(() => expect(sent(REFRESH)).toHaveLength(1));
    finish(refreshed([{}, { key: 'csi_931139', outcome: 'failed', error_code: 'timeout' }, { key: 'hsi_official', error_code: 'timeout' }], 'partial'));
    expect(await screen.findByText(/2 updated, 1 failed: CSI Consumer 50 · Updated with an incomplete fetch: Hang Seng source 1/)).toBeInTheDocument();
    await settled();
    expect(sent(REFRESH)).toHaveLength(1);
    expect(sent('GET /d1')).toHaveLength(2);
  });

  it('"already fetched today" offers a forced D1-only fetch without burning snapshot quota', async () => {
    const { sent } = serve({ [REFRESH]: (body) => (body.force_refresh ? refreshed([{}]) : refreshed([{ outcome: 'skipped_today' }], 'skipped')), 'GET /d1': () => panel({ csi: [csi()] }) });
    await show();
    fireEvent.click(pageButton(/Refresh Data/));
    await screen.findByText(/Already fetched today\./);
    await settled();
    fireEvent.click(pageButton(/Force re-fetch index valuation/));
    expect(await screen.findByText('1 updated')).toBeInTheDocument();
    expect(sent(REFRESH).map((c) => c.body)).toEqual([{ force_refresh: false }, { force_refresh: true }]);
    expect(sent('POST /refresh')).toHaveLength(1);
  });

  it('when every source fails: the banner, and the reason on each row from a new read', async () => {
    let ran = false;
    const { sent } = serve({
      [REFRESH]: () => { ran = true; return fail(503, { error: { code: 'ERR_VALUATION_D1_REFRESH', message: 'RuntimeError while processing valuation_d1_refresh' } }); },
      'GET /d1': () => panel({ csi: [csi(ran ? { last_attempt: { status: 'failed', error_code: 'rate_limited', attempted_at: '2026-12-23T02:00:00+00:00' } } : {})] }),
    });
    await show();
    fireEvent.click(pageButton(/Refresh Data/));
    expect(await screen.findByTestId('d1-action-error')).toHaveTextContent('No source answered. The previous values are kept.');
    await waitFor(() => expect(screen.getByTestId('d1-row-csi_000300')).toHaveTextContent('Last fetch failed: the source is limiting requests'));
    expect(screen.getByTestId('d1-pct-csi_000300')).toHaveTextContent('49.03%');
    expect(sent('GET /d1')).toHaveLength(2);
    await settled();
    fireEvent.click(within(screen.getByTestId('d1-action-error')).getByRole('button'));
    expect(screen.queryByTestId('d1-action-error')).toBeNull();
  });
});

describe('manual values', () => {
  it('a manual value in use is marked on the gate, beside auto or "Automatic: no value yet"', async () => {
    const first = { in_use: 'manual', is_manual: true, manual: manual(), auto: auto({ percentile: 58, as_of_date: '2026-11-30', age_days: 23, is_expired: true }) } as const;
    serve({ 'GET /d1': () => panel({ first, second: { in_use: 'manual', is_manual: true, manual: manual({ percentile: 48 }), auto: null }, gates: { uses_manual: true } }) });
    await show();
    expect(screen.getByTestId('d1-hsi-gate')).toHaveTextContent('Uses a manual value');
    expect(screen.getByTestId('d1-pct-hsi_official')).toHaveTextContent('55.50%');
    expect(source()).toHaveTextContent('As of Dec 21, 2026 · Synthetic screen');
    expect(screen.getByTestId('d1-auto-hsi_official')).toHaveTextContent('Automatic: 58.00% · PE-TTM 13.50 · as of Nov 30, 2026Expired · 23 days old');
    expect(screen.getByTestId('d1-auto-hsi_danjuan')).toHaveTextContent('Automatic: no value yet');
  });

  it('on standby it is said so, and a split across a line is explained', async () => {
    serve({ 'GET /d1': () => panel({ first: { manual: manual({ percentile: 72 }), needs_recheck: true, recheck_reasons: ['auto_manual_split'] } }) });
    await show();
    expect(screen.getByTestId('d1-manual-hsi_official')).toHaveTextContent('Manual: 72.00%');
    expect(source()).toHaveTextContent('On standby: the automatic value is used');
    expect(source()).toHaveTextContent('fall on different sides of a decision line');
  });

  it.each([[0, 'Manual value cleared.'], [2, /Older ones still stored: 2/]] as const)('clearing with %i older values left', async (remaining, text) => {
    let cleared = false;
    const { sent } = serve({
      'GET /d1': () => panel({ first: { in_use: 'manual', is_manual: true, manual: manual(cleared ? { percentile: 61, as_of_date: '2026-12-15' } : {}) } }),
      'DELETE /d1/manual-override/hsi_official': () => { cleared = true; return { source_key: 'hsi_official', cleared: true, removed: 1, remaining }; },
    });
    await show();
    fireEvent.click(button('Clear manual value', source()));
    expect(await screen.findByText(text)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('d1-pct-hsi_official')).toHaveTextContent('61.00%'));
    expect(sent('GET /d1')).toHaveLength(2);
  });

  it('an index offers a manual value only while its automatic one is not in use', async () => {
    const none = csi({ in_use: null, not_in_use_reason: 'no_value', auto: null, veto_gate: 'incomplete', dca_multiplier: null, dca_reason: 'no_usable_value' });
    serve({ 'GET /d1': () => panel({ csi: [none, NEAR] }) });
    await show();
    expect(within(screen.getByTestId('d1-row-csi_000905')).queryByRole('button')).toBeNull();
    fireEvent.click(button('Enter a value', screen.getByTestId('d1-row-csi_000300')));
    expect(screen.getByRole('dialog', { name: 'Manual value · CSI 300' })).toHaveTextContent('Used only while the automatic value is missing or more than 14 days old.');
  });

  it('a failed save keeps what was typed, with the reason inside the form; then it saves', async () => {
    let refuse = true;
    const { sent } = serve({ 'PUT /d1/manual-override/hsi_official': () => (refuse ? fail(422, { detail: 'override_label_invalid' }) : {}) });
    await show();
    fireEvent.click(button(/Enter a value/, source()));
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('the one with the later data date is used');
    expect(dialog).toHaveTextContent('Daily/weekly and manual values expire after 14 days; official month-end values expire after 45 days.');
    type('PE-TTM', '12.4'); type('10-year percentile (%)', '55,5'); type('Data date', '2026-12-21');
    fireEvent.click(button('Save', dialog));
    expect(await within(dialog).findByTestId('d1-manual-error')).toHaveTextContent('Say where the value came from, in 80 characters or fewer.');
    expect(within(dialog).getByLabelText('PE-TTM')).toHaveValue('12.4');
    expect(sent('PUT /d1/manual-override/hsi_official')[0].body).toEqual({ pe_ttm: 12.4, percentile: '55,5', as_of_date: '2026-12-21', source_label: '', notes: null });
    refuse = false;
    type('Where it came from', 'Synthetic screen');
    fireEvent.click(button('Save', dialog));
    expect(await screen.findByText('Manual value saved.')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('anchors', () => {
  const card = () => screen.getByTestId('d1-anchor-ACME');
  const anchorsCard = () => screen.getByTestId('valuation-anchors-card');

  it.each([
    ['below_recovery', 'At or below recovery line'], ['neutral', 'Between the lines'], ['near_invalidation', 'Near invalidation line'], ['invalidated', 'Invalidated'],
  ] as const)('status %s', async (status, text) => {
    serve({ 'GET /anchors': () => ({ anchors: [anchor({ status })] }) });
    await show();
    expect(card()).toHaveTextContent(text);
    expect(card()).toHaveTextContent('2.10 · +31.25% · $420.00');
    expect(card()).toHaveTextContent('1.30 · −18.75% · $260.00');
  });

  it('before the first fetch the currency and the report date are unknown: dashes, no crash', async () => {
    const a1 = anchor({ price_currency: null, status: null, status_reason: 'price_missing', price: null, price_date: null, current_value: null, denominator: null, invalidation: null, recovery: null });
    const a2 = anchor({ ticker: 'ACMB', price_currency: null, denominator: { value: 200, as_of: null, source: 'yfinance', share_class_ratio: 1, is_stale: true, sec_check: 'unavailable' } });
    serve({ 'GET /anchors': () => ({ anchors: [a1, a2] }) });
    await show();
    expect(card()).toHaveTextContent('no priceUnknown');
    expect(card()).toHaveTextContent('2.10 · — · —');
    const other = screen.getByTestId('d1-anchor-ACMB');
    expect(other).toHaveTextContent('Automatic · report of — · SEC check unavailable · Report date unknown');
    expect(other).toHaveTextContent('Currency unknown until the first fetch');
    expect(other).not.toHaveTextContent('320');
  });

  it('a save fetches the anchors, and a failed fetch is not reported as a failed save', async () => {
    const { sent } = serve({
      'GET /anchors': () => ({ anchors: [] }), 'PUT /anchors/BRK%2FB/pb_ratio': () => anchor(),
      [REFRESH]: () => fail(429, { detail: 'd1_refresh_rate_limited' }, { 'Retry-After': '42' }),
    });
    await show();
    fireEvent.click(button(/Add anchor/, anchorsCard()));
    type('Ticker', 'BRK/B'); type('Invalidation line', '2.1');
    fireEvent.click(button('Save', screen.getByRole('dialog')));
    expect(await screen.findByText('Anchor saved.')).toBeInTheDocument();
    expect(screen.getByTestId('d1-action-error')).toHaveTextContent('The price and book value could not be fetched: Too many index valuation refreshes. Try again in 42 seconds.');
    expect(sent('PUT /anchors/BRK%2FB/pb_ratio')[0].body).toEqual({ invalidation_threshold: 2.1, recovery_threshold: null, historical_median: null, manual_denominator: null, denominator_as_of: null, notes: null });
    expect(sent(REFRESH).map((c) => c.body)).toEqual([{ targets: ['anchors'] }]);
    expect(sent('GET /anchors')).toHaveLength(2);
  });

  it('"Add" does not overwrite an anchor that exists', async () => {
    const { calls } = serve();
    await show();
    fireEvent.click(button(/Add anchor/, anchorsCard()));
    type('Ticker', ' acme ');
    fireEvent.click(button('Save', screen.getByRole('dialog')));
    expect(screen.getByTestId('d1-anchor-error')).toHaveTextContent('ACME already has an anchor');
    expect(calls.some((c) => c.route.startsWith('PUT'))).toBe(false);
  });

  it('an edit keeps every setting and its input after a failure; delete asks first', async () => {
    let gone = false;
    const { sent } = serve({
      'PUT /anchors/ACME/pb_ratio': () => fail(422, { detail: 'anchor_lines_invalid' }),
      'DELETE /anchors/ACME/pb_ratio': () => (gone ? { deleted: true } : fail(404, { detail: 'anchor_not_found' })),
    });
    await show();
    fireEvent.click(button(/Edit/, card()));
    const dialog = screen.getByRole('dialog', { name: 'Edit anchor · ACME' });
    type('Recovery line', '3');
    fireEvent.click(button('Save', dialog));
    expect(await within(dialog).findByTestId('d1-anchor-error')).toHaveTextContent('the recovery line must be below the invalidation line');
    expect(within(dialog).getByLabelText('Recovery line')).toHaveValue('3');
    expect(sent('PUT /anchors/ACME/pb_ratio')[0].body).toMatchObject({ invalidation_threshold: 2.1, recovery_threshold: 3, historical_median: 1.5, notes: 'Example anchor' });
    fireEvent.click(button('Delete', dialog));
    expect(sent('DELETE /anchors/ACME/pb_ratio')).toHaveLength(0);
    fireEvent.click(button('Delete', screen.getByTestId('d1-anchor-confirm')));
    expect(await within(dialog).findByText(/This anchor no longer exists/)).toBeInTheDocument();
    gone = true;
    fireEvent.click(button('Delete', screen.getByTestId('d1-anchor-confirm')));
    expect(await screen.findByText('Anchor deleted.')).toBeInTheDocument();
  });
});

describe('section isolation & watched D1 rows', () => {
  it('D1 fails alone, and Retry reloads it while holdings and anchors stay', async () => {
    let down = true;
    serve({ 'GET /d1': () => (down ? fail(500, { error: { code: 'ERR_VALUATION_D1', message: 'fail' } }) : panel()) });
    render(<Valuation />);
    expect(await screen.findByText(/Could not load the index valuation readings/)).toBeInTheDocument();
    expect(await screen.findByText('49.20% · 10y')).toBeInTheDocument();
    expect(screen.getByTestId('d1-anchor-ACME')).toBeInTheDocument();
    down = false;
    fireEvent.click(button('Retry'));
    expect(await screen.findByTestId('d1-pct-csi_000300')).toHaveTextContent('49.03%');
  });

  it('snapshots fail alone while D1 renders normally', async () => {
    serve({ 'GET /snapshot/latest': () => fail(500, {}) });
    render(<Valuation />);
    expect(await screen.findByText(/Failed to load/)).toBeInTheDocument();
    expect(await screen.findByTestId('d1-pct-csi_000300')).toHaveTextContent('49.03%');
  });

  it('watched D1 CN_INDEX renders 2-decimal percentile (incl. manual-only) or d1_unavailable, never Accumulating', async () => {
    const snaps = [
      snapshot({ id: 1, ticker: '沪深300', row_kind: 'watchlist', asset_class: 'CN_INDEX', percentile_method: 'd1', percentile_value: 55.5, pct_years: null }),
      snapshot({ id: 2, ticker: '中证500', row_kind: 'watchlist', asset_class: 'CN_INDEX', percentile_method: 'd1', percentile_value: null, pct_years: null, d1_not_in_use_reason: 'd1_unavailable' }),
    ];
    const wlItems = ['沪深300', '中证500'].map((ticker) => ({ ticker, display_name: ticker, asset_type: 'CN_INDEX', note: null, added_at: '' }));
    serve({ 'GET /snapshot/latest': () => snaps, 'GET /watchlist': () => wlItems });
    const { container } = await show();
    const wl = screen.getByTestId('valuation-watchlist-card');
    expect(wl).toHaveTextContent('55.50%');
    expect(wl).toHaveTextContent('index valuation service unavailable');
    expect(wl).not.toHaveTextContent('Accumulating');
    expect(container.textContent).not.toContain('See Core Index Valuation above');
  });
});

describe.each(['en', 'zh-CN'])('error texts, %s', (lang) => {
  beforeEach(async () => { await i18n.changeLanguage(lang); });
  const messageOf = async (answer: ReturnType<typeof fail>) => {
    serve({ [REFRESH]: () => answer });
    return api.refreshValuationD1().then(() => '', (err: Error) => err.message);
  };
  const readable = (text: string) => {
    expect(text).not.toMatch(/[a-z]+_[a-z]+|errors:|\{\{/);
    expect(/[一-鿿]/.test(text)).toBe(lang === 'zh-CN');
  };
  it.each(['unknown_source', 'anchor_not_found', 'end_date_out_of_range', 'refresh_target_invalid', 'override_value_invalid', 'override_date_out_of_range', 'override_label_invalid', 'clear_scope_invalid', 'notes_too_long', 'anchor_metric_unsupported', 'anchor_lines_invalid', 'anchor_denominator_incomplete', 'anchor_ticker_invalid'])('%s', async (code) => {
    const text = await messageOf(fail(422, { detail: code }));
    expect(text).toBe(i18n.t(`errors:valuation.d1.${code}`));
    readable(text);
  });

  it('409 and 429 say how many seconds to wait', async () => {
    const running = await messageOf(fail(409, { detail: 'd1_refresh_in_progress' }, { 'Retry-After': '5' }));
    const limited = await messageOf(fail(429, { detail: 'd1_refresh_rate_limited' }, { 'Retry-After': '42' }));
    const daily = await messageOf(fail(429, { detail: 'd1_refresh_rate_limited' }, { 'Retry-After': '30000' }));
    expect([running, limited, daily].map((text) => text.match(/\d{1,5}(?= seconds| 秒)/)?.[0])).toEqual(['5', '42', '30000']);
    [running, limited, daily].forEach(readable);
  });

  it('a code without a text, and a lost connection, give the action and no code', async () => {
    readable(await messageOf(fail(422, { detail: 'some_new_code' })));
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    readable(await api.getValuationD1().then(() => '', (err: Error) => err.message));
  });

  it('every reason a row can carry (including d1_unavailable) has a text', () => {
    for (const code of ['rate_limited', 'timeout', 'network_error', 'http_error', 'bad_payload', 'no_pe_rows', 'series_gap', 'series_shrunk', 'official_mismatch', 'budget_exhausted', 'internal_error', 'no_value', 'auto_expired', 'manual_expired', 'thresholds_not_set', 'price_missing', 'denominator_missing', 'denominator_mismatch', 'currency_mismatch', 'd1_unavailable']) {
      expect(i18n.exists(`valuation:d1.reason.${code}`)).toBe(true);
      readable(i18n.t(`valuation:d1.reason.${code}`));
    }
  });
});
