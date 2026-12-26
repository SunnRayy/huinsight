/** Synthetic answers of the D1 routes (docs/api-specs/valuation-d1-engine.md A2, A5). Every figure is invented. */
import { vi } from 'vitest';
import type {
  D1AutoValue, D1CsiRow, D1HsiSource, D1ManualValue, D1PanelData, D1Reading, D1RefreshResponse, ValuationAnchor,
} from '../components/valuation/d1Types';

export const auto = (over: Partial<D1AutoValue> = {}): D1AutoValue => ({
  pe_ttm: 13.5, percentile: 49.03, as_of_date: '2026-12-22', age_days: 1, max_age_days: 14, is_expired: false,
  window_start: '2016-12-23', window_end: '2026-12-23', first_date: '2016-12-23', sample_count: 2427, count_le: 1190,
  actual_years: 10, is_short_history: false, history_status: 'full', near_decision_lines: [], data_source: 'csindex',
  latest_point_source: 'csindex', frequency: 'daily', gap_missing_days: 0, uncertainty_band: null, unusable_reason: null,
  calendar: { calendar_source: 'csi300', dropped_dates: [], missing_dates: [] }, fetched_at: '2026-12-23T01:05:12+00:00',
  ...over,
});
export const manual = (over: Partial<D1ManualValue> = {}): D1ManualValue => ({
  pe_ttm: 12.4, percentile: 55.5, as_of_date: '2026-12-21', age_days: 2, is_expired: false, near_decision_lines: [],
  source_label: 'Synthetic screen', notes: null, updated_at: '2026-12-22T02:10:00+00:00', ...over,
});
const reading = (over: Partial<D1Reading>): D1Reading => ({
  series_key: 'csi_000300', code: '000300', name: 'CSI 300', name_cn: '沪深300', in_use: 'auto', is_manual: false,
  not_in_use_reason: null, needs_recheck: false, recheck_reasons: [], auto: auto(), manual: null, max_age_days: 14,
  last_attempt: { status: 'ok', error_code: null, attempted_at: '2026-12-23T01:05:12+00:00' }, ...over,
});
export const csi = (over: Partial<D1CsiRow> = {}): D1CsiRow =>
  ({ ...reading({}), veto_gate: 'pass', dca_multiplier: 1, dca_reason: null, ...over });
export const hsi = (over: Partial<D1HsiSource> = {}): D1HsiSource => ({
  ...reading({ series_key: 'hsi_official', code: 'HSI', name: 'Hang Seng Index', name_cn: '恒生指数',
    auto: auto({ percentile: 58, calendar: null, latest_point_source: 'eniu' }) }),
  at_or_above_veto_line: false, ...over,
});
const danjuan = (over: Partial<D1HsiSource> = {}) =>
  hsi({ series_key: 'hsi_danjuan', auto: auto({ percentile: 40.7, calendar: null, frequency: 'weekly' }), ...over });

/** Source 1 in Official Month-End Mode (B73): one official point per calendar month, no daily gap. */
export const monthlyAuto = (over: Partial<D1AutoValue> = {}) => auto({
  percentile: 58, as_of_date: '2027-02-26', age_days: 7, max_age_days: 45, sample_count: 120, count_le: 70, actual_years: 9.9,
  data_source: 'hsi_month_end', latest_point_source: 'hsi_month_end', frequency: 'monthly', calendar: null, ...over,
});

export const NEAR = csi({
  series_key: 'csi_000905', code: '000905', name: 'CSI 500', name_cn: '中证500', needs_recheck: true, recheck_reasons: ['near_line'],
  auto: auto({ percentile: 74.95, near_decision_lines: [75] }),
});
export const SHORT = csi({
  series_key: 'csi_931139', code: '931139', name: 'CSI Consumer 50', name_cn: '中证消费50', dca_multiplier: null, dca_reason: 'short_history',
  auto: auto({ percentile: 36.84, sample_count: 1900, actual_years: 7.8, is_short_history: true, history_status: 'short_history' }),
});

export const panel = (over: {
  csi?: D1CsiRow[];
  first?: Partial<D1HsiSource>;
  second?: Partial<D1HsiSource>;
  gates?: object;
  method?: Partial<D1PanelData['method']>;
} = {}): D1PanelData => ({
  evaluated_for: '2026-12-23',
  method: {
    decision_lines: [25, 50, 75],
    near_pp: 0.1,
    veto_rules: { csi: { line: 75 }, hsi: { line: 75 } },
    ...over.method,
  },
  csi: over.csi ?? [csi(), NEAR, SHORT],
  hsi: { sources: [hsi(over.first), danjuan(over.second)], veto_gate: 'pass', uses_manual: false, dca_pause: false, ...over.gates },
});

export const anchor = (over: Partial<ValuationAnchor> = {}): ValuationAnchor => ({
  ticker: 'ACME', metric: 'pb_ratio', invalidation_threshold: 2.1, recovery_threshold: 1.3, historical_median: 1.5,
  manual_denominator: null, denominator_as_of: null, notes: 'Example anchor', current_value: 1.6, price: 320,
  price_currency: 'USD', price_date: '2026-12-22', price_source: 'market_daily', price_is_stale: false,
  denominator: { value: 200, as_of: '2026-09-30', source: 'yfinance', share_class_ratio: 1, is_stale: false, sec_check: 'not_applicable' },
  invalidation: { distance_pct: 31.25, target_price: 420 }, recovery: { distance_pct: -18.75, target_price: 260 },
  status: 'neutral', status_reason: null,
  last_attempt: { status: 'ok', error_code: null, attempted_at: '2026-12-23T01:06:09+00:00' }, ...over,
});

export const refreshed = (rows: Partial<D1RefreshResponse['results'][number]>[], status: D1RefreshResponse['status'] = 'ok'): D1RefreshResponse => ({
  status, forced: false, started_at: '2026-12-23T01:05:00+00:00', finished_at: '2026-12-23T01:06:00+00:00',
  results: rows.map((row) => ({ key: 'csi_000300', outcome: 'refreshed', as_of_date: '2026-12-22', error_code: null, ...row })),
});

export const snapshot = (over: object = {}) => ({
  id: 1, snapshot_date: '2026-12-22', ticker: 'ACME', display_name: null, row_kind: 'holding', linked_ticker: null, asset_id: null,
  asset_class: 'US_STOCK', pe_ttm: 20, pe_forward: null, pb_ratio: 3, sec_yield: null, percentile_value: 49.2, pct_years: 10,
  valuation_signal: 'FAIR', signal_basis: 'x', data_source: 'synthetic', is_estimable: true, created_at: '2026-12-22 02:00:00', ...over,
});

type Answer = { status?: number; body?: unknown; headers?: Record<string, string> };
export type Handler = (body: any) => unknown;
export const fail = (status: number, body: unknown, headers: Record<string, string> = {}): Answer & { __answer: true } =>
  ({ __answer: true, status, body, headers });

/** Answers by "METHOD path" (without /api/valuation). A handler returns the JSON body, or `fail(...)`. The
 *  calls are recorded, so a test can say what the page sent. Anything else is a 500. */
export function serve(over: Record<string, Handler> = {}) {
  const routes: Record<string, Handler> = {
    'GET /snapshot/latest': () => [snapshot()],
    'GET /macro': () => ({ us10y: 4.11, rate_adjustment_factor: 0.9, source: 'x', fallback_used: false, usd_cny: 7 }),
    'GET /watchlist': () => [],
    'GET /d1': () => panel(),
    'GET /anchors': () => ({ anchors: [anchor()] }),
    'POST /refresh': () => ({ status: 'ok', refreshed_count: 1, failed: [] }),
    ...over,
  };
  const calls: { route: string; body: any }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), 'http://x').pathname.replace('/api/valuation', '');
    const route = `${init?.method ?? 'GET'} ${path}`;
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ route, body });
    const result = await (routes[route] ?? (() => fail(500, { error: { code: 'ERR_X', message: 'RuntimeError' } })))(body) as any;
    const answer: Answer = result?.__answer ? result : { body: result };
    return new Response(JSON.stringify(answer.body), { status: answer.status ?? 200, headers: answer.headers });
  }));
  return { calls, sent: (route: string) => calls.filter((c) => c.route === route) };
}
