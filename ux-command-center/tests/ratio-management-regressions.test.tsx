/** Regression tests for Phase 1B Opus review Must-fix #1–#8, inline group error, and polish. Synthetic data only. */
import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import { api } from '../src/services/api';
import { RatioConfigModal } from '../components/ratio/RatioConfigModal';
import { RatioManagementBar } from '../components/ratio/RatioManagementBar';
import { RatioRulesCard } from '../components/settings/RatioRulesCard';
import { Dashboard } from '../pages/Dashboard';
import { Valuation } from '../pages/Valuation';
import type { RatioManagementStatus, RatioSettingsResponse } from '../components/ratio/ratioTypes';

vi.mock('../src/services/api', () => ({
  API_BASE: '/api',
  api: {
    getRatioManagementStatus: vi.fn(),
    getRatioSettings: vi.fn(),
    updateRatioDenominator: vi.fn(),
    createRatioGroup: vi.fn(),
    updateRatioGroup: vi.fn(),
    deleteRatioGroup: vi.fn(),
    getValuationSnapshots: vi.fn(),
    getValuationMacro: vi.fn(),
    getValuationWatchlist: vi.fn(),
    getValuationD1: vi.fn(),
    getValuationAnchors: vi.fn(),
    triggerValuationRefresh: vi.fn(),
    addValuationWatchlist: vi.fn(),
    deleteValuationWatchlist: vi.fn(),
    getKPI: vi.fn(),
    getAuditSummary: vi.fn(),
    getPerformanceHistory: vi.fn(),
    getReturns: vi.fn(),
    getCompassAllocation: vi.fn(),
    getGainsAnalysis: vi.fn(),
    getDecisionsIntelligence: vi.fn(),
    getDecisionAlerts: vi.fn(),
    getDecisionsTimeline: vi.fn(),
    getFxEffect: vi.fn(),
    getPerformanceRiskMetrics: vi.fn(),
    getMovers: vi.fn(),
  },
  SentimentAPI: { getCached: vi.fn().mockResolvedValue({ indicators: [] }) },
  FxRateAPI: { get: vi.fn().mockResolvedValue({ rate: null, as_of: null, reason: 'no_rate_stored', stale: true, changes: {} }) },
  AnalyticsAPI: { getCashFlowTrends: vi.fn().mockResolvedValue({ trends: { avg_income: 30000, avg_expense: 10000, avg_net: 20000 } }) },
  ExportAPI: { downloadAiContext: vi.fn() },
}));

const makeStatus = (over: Partial<RatioManagementStatus> = {}): RatioManagementStatus => ({
  reporting_currency: 'CNY',
  fx_rate: 7.0,
  fx_as_of: '2026-12-22',
  currency_meta: { requested: 'CNY', requested_from: 'default', fx_pair: 'USDCNY', fx_source: 'fred', fx_basis: 'stored', reason: null },
  as_of_date: '2026-12-22',
  oldest_snapshot_date: '2026-12-20',
  excludes_pending_trades: true,
  denominator: {
    mode: 'fixed_amount',
    basis: 'net_of_emergency_fund',
    investable_net_worth: 1100000,
    investable_net_worth_reason: null,
    total_net_worth: 1350000,
    total_net_worth_reason: null,
    emergency_fund_status: 'configured',
    emergency_fund_amount: 100000,
    emergency_fund_reason: null,
    emergency_fund_fixed_amount: 100000,
    emergency_fund_fixed_currency: 'CNY',
    emergency_fund_linked_asset_ids: [],
    emergency_fund_unmatched_asset_ids: [],
    emergency_fund_notes: 'Reserve buffer',
    effective_denominator: 1000000,
    effective_denominator_reason: null,
  },
  groups: [
    {
      group_key: 'alt_sleeve',
      name: 'Alt Sleeve',
      name_cn: '另类组合',
      target_pct: 3.0,
      buy_below_pct: 2.0,
      sell_above_pct: 4.0,
      exception_low_pct: 1.0,
      exception_high_pct: 6.5,
      rounding_step: 12.5,
      funding_source_note: 'Unallocated bond ETF',
      notes: null,
      match_asset_ids: ['DEMO_ALT_A'],
      match_classes: [],
      matched_assets: [
        {
          asset_id: 'DEMO_ALT_A',
          asset_name: 'Sample Alt Fund A',
          asset_class: 'Crypto',
          snapshot_date: '2026-12-20',
          market_value: 19862.5,
          market_value_reason: null,
          share_pct: 1.99,
        },
      ],
      oldest_snapshot_date: '2026-12-20',
      excluded_emergency_fund_asset_ids: ['CASH_EF_1'],
      excluded_non_rebalanceable_asset_ids: ['PROP_01'],
      invalid_match_references: ['GHOST_ASSET'],
      group_value: 19862.5,
      group_value_reason: null,
      current_pct: 1.99,
      current_pct_reason: null,
      drift_from_target_pct: -1.01,
      status: 'buy',
      status_reason: null,
      action_direction: 'buy',
      action_reason: null,
      action_target_pct: 2.0,
      raw_action_amount: 137.5,
      action_amount: 137.5,
      requires_exception_review: false,
    },
  ],
  overlap_warnings: [],
  ...over,
});

const makeSettings = (over: Partial<RatioSettingsResponse> = {}): RatioSettingsResponse => ({
  denominator: {
    mode: 'fixed_amount',
    fixed_amount: 100000,
    fixed_currency: 'CNY',
    linked_asset_ids: [],
    notes: 'Reserve buffer',
    updated_at: '2026-12-23T00:00:00+00:00',
  },
  groups: [
    {
      group_key: 'metal_basket',
      name: 'Metal Basket',
      name_cn: '贵金属篮子',
      match_asset_ids: ['SOLD_ALT_99'],
      match_classes: ['LegacyClass', 'Gold'],
      target_pct: 7.0,
      buy_below_pct: 6.0,
      sell_above_pct: 8.0,
      exception_low_pct: 4.0,
      exception_high_pct: 11.0,
      rounding_step: 100,
      funding_source_note: null,
      notes: null,
    },
  ],
  candidate_assets: [
    { asset_id: 'CASH_RESERVE_01', asset_name: 'Reserve Cash', asset_class: 'Cash', asset_class_cn: '现金', is_cash_like: true },
    { asset_id: 'DEMO_ALT_A', asset_name: 'Sample Alt Fund A', asset_class: 'Crypto', asset_class_cn: '加密货币', is_cash_like: false },
  ],
  candidate_classes: [
    { name: 'Gold', name_cn: '黄金', parent_name: 'Commodity' },
    { name: 'Crypto', name_cn: '加密货币', parent_name: 'Alternative' },
  ],
  max_groups: 20,
  ...over,
});

describe('Phase 1B Ratio Management Regressions (#1–#8 + polish)', () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    localStorage.clear();
    await i18n.changeLanguage('en');
    (api.getRatioManagementStatus as any).mockResolvedValue(makeStatus());
    (api.getRatioSettings as any).mockResolvedValue(makeSettings());
    (api.updateRatioDenominator as any).mockResolvedValue(makeSettings().denominator);
    (api.createRatioGroup as any).mockResolvedValue(makeSettings().groups[0]);
    (api.updateRatioGroup as any).mockResolvedValue(makeSettings().groups[0]);
    (api.deleteRatioGroup as any).mockResolvedValue({ group_key: 'metal_basket', deleted: true });
    (api.getKPI as any).mockResolvedValue({ net_worth: 1000000, pnl_24h: 0, market_pulse: 50, market_pulse_sentiment: 'Neutral', cash_available: 40000 });
    (api.getAuditSummary as any).mockResolvedValue({ total_logs: 0, last_sync_timestamp: '2026-12-22T10:00:00Z', unresolved_conflicts: 0 });
    (api.getPerformanceHistory as any).mockResolvedValue([{ name: '2026-11-22', value: 980000 }, { name: '2026-12-22', value: 1000000 }]);
    (api.getReturns as any).mockResolvedValue({ twr_ytd: 5.0, mwr_xirr: 4.5 });
    (api.getCompassAllocation as any).mockResolvedValue({ rows: [], meta: null });
    (api.getGainsAnalysis as any).mockResolvedValue({ assets: [] });
    (api.getDecisionsIntelligence as any).mockResolvedValue(null);
    (api.getDecisionAlerts as any).mockResolvedValue({ alerts: [], counts: { high: 0, medium: 0, low: 0 } });
    (api.getDecisionsTimeline as any).mockResolvedValue({ items: [], summary: { total: 0, adopted: 0, pending: 0 } });
    (api.getValuationMacro as any).mockResolvedValue({ us10y: 4.2, rate_adjustment_factor: 1, source: 'FRED', fallback_used: false });
    (api.getFxEffect as any).mockResolvedValue(null);
    (api.getPerformanceRiskMetrics as any).mockResolvedValue({ volatility_annual: null });
    (api.getMovers as any).mockResolvedValue({ window: '30d', window_start: '2026-11-22', level: 'asset', movers: [], excluded_unpriced_count: 0 });
  });

  it('#1 renders RatioConfigModal with width, subtitle, scrollable body, and localized close aria-label', async () => {
    await i18n.changeLanguage('zh-CN');
    render(<RatioConfigModal onClose={vi.fn()} onChanged={vi.fn()} />);

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveStyle({ width: '680px', maxHeight: 'calc(100vh - 32px)' });
    expect(dialog).toHaveTextContent('一次配置应急金扣减与资产组区间');
    expect(screen.getAllByRole('button', { name: '关闭' }).length).toBeGreaterThanOrEqual(2);
    const bodyEl = screen.getByTestId('ratio-editor-body').parentElement!;
    expect(bodyEl).toHaveStyle({ overflowY: 'auto', maxHeight: 'calc(100vh - 180px)' });
  });

  it('#2 toggles matched-assets disclosure panel showing assets, exclusions, and invalid references', async () => {
    render(<RatioManagementBar />);
    const toggle = await screen.findByTestId('ratio-matched-toggle-alt_sleeve');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByTestId('ratio-matched-panel-alt_sleeve')).toBeNull();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    const panel = screen.getByTestId('ratio-matched-panel-alt_sleeve');
    expect(panel).toHaveTextContent('Sample Alt Fund A (DEMO_ALT_A)');
    expect(panel).toHaveTextContent('CASH_EF_1');
    expect(panel).toHaveTextContent('PROP_01');
    expect(panel).toHaveTextContent('GHOST_ASSET');

    fireEvent.click(toggle);
    expect(screen.queryByTestId('ratio-matched-panel-alt_sleeve')).toBeNull();
  });

  it('#3 sends mistyped numeric strings verbatim and renders inline group-save error inside form next to Save Group', async () => {
    (api.createRatioGroup as any).mockRejectedValueOnce(new Error('Bands must satisfy 0 < buy ≤ target ≤ reduce ≤ 100'));
    render(<RatioRulesCard />);
    expect(await screen.findByTestId('ratio-rules-card')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '1,000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save Denominator' }));
    await waitFor(() => expect(api.updateRatioDenominator).toHaveBeenCalled());
    expect((api.updateRatioDenominator as any).mock.calls[0][0].fixed_amount).toBe('1,000');

    fireEvent.click(screen.getByRole('button', { name: /Add Group/ }));
    fireEvent.change(screen.getByLabelText(/Group Name/), { target: { value: 'Alt Sleeve' } });
    fireEvent.change(screen.getByLabelText(/Target %/), { target: { value: '3' } });
    fireEvent.change(screen.getByLabelText(/Buy Below %/), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText(/Reduce Above %/), { target: { value: '4' } });
    fireEvent.click(screen.getByTestId('ratio-advanced-toggle'));
    fireEvent.change(screen.getByLabelText(/Exception Low %/), { target: { value: '4%' } });
    fireEvent.change(screen.getByLabelText(/Exception High %/), { target: { value: '11,5' } });
    fireEvent.change(screen.getByLabelText(/Rounding Step/), { target: { value: '1,000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Crypto' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save Group' }));

    await waitFor(() => expect(api.createRatioGroup).toHaveBeenCalled());
    const sent = (api.createRatioGroup as any).mock.calls[0][0];
    expect(sent.exception_low_pct).toBe('4%');
    expect(sent.exception_high_pct).toBe('11,5');
    expect(sent.rounding_step).toBe('1,000');

    const groupForm = screen.getByTestId('ratio-group-form');
    const inlineErr = await within(groupForm).findByTestId('ratio-group-save-error');
    expect(inlineErr).toHaveAttribute('role', 'alert');
    expect(inlineErr).toHaveTextContent('Bands must satisfy');
  });

  it('#4 renders removable Not-selectable asset & Not-found class chips with asset name + aria-pressed', async () => {
    (api.getRatioSettings as any).mockResolvedValue(
      makeSettings({
        denominator: { mode: 'linked_assets', fixed_amount: null, fixed_currency: null, linked_asset_ids: ['SOLD_CASH_99', 'CASH_RESERVE_01'], notes: null, updated_at: null },
      }),
    );

    render(<RatioRulesCard />);
    const missingEfChip = await screen.findByTestId('ratio-ef-missing-SOLD_CASH_99');
    expect(missingEfChip).toHaveTextContent('SOLD_CASH_99 · Not selectable ×');
    expect(missingEfChip).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: /Reserve Cash \(CASH_RESERVE_01\)/ })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(missingEfChip);
    fireEvent.click(screen.getByRole('button', { name: 'Save Denominator' }));
    await waitFor(() => expect(api.updateRatioDenominator).toHaveBeenCalled());
    expect((api.updateRatioDenominator as any).mock.calls[0][0].linked_asset_ids).toEqual(['CASH_RESERVE_01']);

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    const missingGroupChip = screen.getByTestId('ratio-group-missing-asset-SOLD_ALT_99');
    expect(missingGroupChip).toHaveTextContent('SOLD_ALT_99 · Not selectable ×');
    const missingClassChip = screen.getByTestId('ratio-group-missing-class-LegacyClass');
    expect(missingClassChip).toHaveTextContent('LegacyClass · Not found ×');
    expect(missingClassChip).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(missingGroupChip);
    fireEvent.click(missingClassChip);
    fireEvent.click(screen.getByRole('button', { name: 'Save Group' }));
    await waitFor(() => expect(api.updateRatioGroup).toHaveBeenCalled());
    expect((api.updateRatioGroup as any).mock.calls[0][1].match_asset_ids).toEqual([]);
    expect((api.updateRatioGroup as any).mock.calls[0][1].match_classes).toEqual(['Gold']);
  });

  it('#5 preserves unsaved denominator edits across successful group save & delete reloads, and shows reload errors', async () => {
    render(<RatioRulesCard />);
    const amountInput = await screen.findByLabelText('Amount') as HTMLInputElement;
    fireEvent.change(amountInput, { target: { value: '250000' } });

    // 1. Successful group save + successful settings reload (server still returns 100000)
    fireEvent.click(screen.getByRole('button', { name: /Add Group/ }));
    fireEvent.change(screen.getByLabelText(/Group Name/), { target: { value: 'Alt Sleeve' } });
    fireEvent.change(screen.getByLabelText(/Target %/), { target: { value: '3' } });
    fireEvent.change(screen.getByLabelText(/Buy Below %/), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText(/Reduce Above %/), { target: { value: '4' } });
    fireEvent.click(screen.getByRole('button', { name: 'Crypto' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save Group' }));
    await waitFor(() => expect(api.getRatioSettings).toHaveBeenCalledTimes(2));
    expect((screen.getByLabelText('Amount') as HTMLInputElement).value).toBe('250000');

    // 2. Successful group delete + successful settings reload (server still returns 100000)
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Delete' }));
    await waitFor(() => expect(api.getRatioSettings).toHaveBeenCalledTimes(3));
    expect((screen.getByLabelText('Amount') as HTMLInputElement).value).toBe('250000');

    // 3. Reload error while settings already exist renders ratio-load-error and still preserves draft
    (api.getRatioSettings as any).mockRejectedValueOnce(new Error('Reload failed temporarily'));
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Delete' }));
    expect(await screen.findByTestId('ratio-load-error')).toHaveTextContent('Reload failed temporarily');
    expect((screen.getByLabelText('Amount') as HTMLInputElement).value).toBe('250000');
  });

  it('#6 wraps every monetary figure individually in .money-value + keeps fractional decimals', async () => {
    const { container } = render(<RatioManagementBar />);
    await screen.findByTestId('ratio-denominator-strip');

    const groupCard = screen.getByTestId('ratio-group-alt_sleeve');
    expect(groupCard).toHaveTextContent('137.50');
    expect(groupCard).not.toHaveTextContent('¥138');

    fireEvent.click(screen.getByTestId('ratio-matched-toggle-alt_sleeve'));

    const exactMoneyValues = Array.from(container.querySelectorAll('.money-value')).map((el) => (el.textContent ?? '').trim());
    expect(exactMoneyValues).toContain('¥1,000,000.00'); // effective denominator
    expect(exactMoneyValues).toContain('¥1,100,000.00'); // investable net worth
    expect(exactMoneyValues).toContain('¥100,000.00');   // emergency fund (distinct from 1,100,000)
    expect(exactMoneyValues.filter((v) => v === '¥137.50').length).toBe(2); // suggested action + exact gap
    expect(exactMoneyValues.filter((v) => v === '¥19,862.50').length).toBe(2); // Disclosure extra + asset row

    render(<RatioRulesCard />);
    expect(await screen.findByLabelText('Amount')).toHaveClass('money-value');
  });

  it('#7 mounts real Dashboard and renders visible ratio error alert when getRatioManagementStatus rejects', async () => {
    const errSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    (api.getRatioManagementStatus as any).mockRejectedValueOnce(new Error('Ratio API down'));

    render(<Dashboard />);
    const errStrip = await screen.findByTestId('dashboard-ratio-error');
    expect(errStrip).toHaveAttribute('role', 'alert');
    expect(errStrip).toHaveTextContent('Could not load ratio management status');
    errSpy.mockRestore();
  });

  it('#8 associates FormSelect id with FieldLabel and styles Confirm Delete as danger', async () => {
    render(<RatioRulesCard />);
    const modeSelect = await screen.findByLabelText('Mode');
    expect(modeSelect.tagName).toBe('SELECT');
    expect(modeSelect.id).toBe('ratio-ef-mode');
    const currencySelect = screen.getByLabelText('Currency');
    expect(currencySelect.tagName).toBe('SELECT');
    expect(currencySelect.id).toBe('ratio-ef-currency');

    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(screen.getByRole('button', { name: 'Confirm Delete' })).toHaveStyle({ color: 'var(--color-danger)' });
  });

  it('localizes Valuation ratio group name in zh-CN UI and adapts denominator note for illiquid scope', async () => {
    await i18n.changeLanguage('zh-CN');
    (api.getValuationWatchlist as any).mockResolvedValue([]);
    (api.getValuationD1 as any).mockResolvedValue({
      evaluated_for: '2026-12-23',
      method: { decision_lines: [25, 50, 75], near_pp: 0.1 },
      csi: [],
      hsi: { sources: [], veto_gate: 'incomplete', uses_manual: false, dca_pause: null },
    });
    (api.getValuationAnchors as any).mockResolvedValue([]);
    (api.getValuationSnapshots as any).mockResolvedValue([
      {
        id: 10, snapshot_date: '2026-12-22', ticker: 'DEMO_ALT_A', display_name: 'Sample Alt Fund A',
        row_kind: 'holding', linked_ticker: null, asset_id: 'DEMO_ALT_A', asset_class: 'NON_ESTIMABLE',
        pe_ttm: null, pe_forward: null, pb_ratio: null, peg_ratio: null, fcf_yield: null, dividend_yield: null,
        ev_ebitda: null, sec_yield: null, pe_ttm_pct: null, pe_fwd_pct: null, pb_pct: null,
        percentile_value: null, percentile_metric: null, pct_years: null, valuation_signal: null, signal_basis: null,
        rate_adjustment_factor: 1, data_source: 'none', is_estimable: false, notes: null, created_at: '2026-12-22T01:00:00',
        display_mode: 'band_position',
        band_position: {
          group_key: 'alt_sleeve', group_name: 'Alt Sleeve', current_pct: 1.99, asset_pct: 1.99,
          denominator_basis: 'net_of_emergency_fund',
          target_band: { target_pct: 3.0, buy_below_pct: 2.0, sell_above_pct: 4.0, exception_low_pct: 1.0, exception_high_pct: 6.5 },
          status: 'buy', status_reason: null,
        },
      },
    ]);

    render(<Valuation />);
    const sec = await screen.findByTestId('valuation-ratio-managed');
    await waitFor(() => expect(sec).toHaveTextContent('另类组合'));

    localStorage.setItem('uis-include-non-rebalanceable', 'true');
    await i18n.changeLanguage('en');
    render(<RatioManagementBar />);
    expect(await screen.findByText(/includes fixed\/illiquid assets/)).toBeInTheDocument();
  });
});
