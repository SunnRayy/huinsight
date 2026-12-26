/** Tests for Watch Desk guide banner, 4 modal disclosures, empty-state CTAs, and Valuation Reviews guidance. Synthetic fixtures only. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import { WatchDeskTab } from '../components/watchers/WatchDeskTab';
import { ValuationReviewsTab } from '../components/watchers/ValuationReviewsTab';
import type {
  AssetThesesResponse,
  CashEarmarksResponse,
  DeviationExemptionsResponse,
  ObligationsListResponse,
  ValuationReviewsResponse,
} from '../components/watchers/watcherTypes';

const apiMocks = vi.hoisted(() => ({
  getObligations: vi.fn(),
  createObligation: vi.fn(),
  updateObligation: vi.fn(),
  getCashEarmarks: vi.fn(),
  createCashEarmark: vi.fn(),
  updateCashEarmark: vi.fn(),
  getAssetTheses: vi.fn(),
  upsertAssetThesis: vi.fn(),
  getDeviationExemptions: vi.fn(),
  createDeviationExemption: vi.fn(),
  updateDeviationExemption: vi.fn(),
  getValuationReviews: vi.fn(),
  scanValuationReviews: vi.fn(),
  submitValuationRuling: vi.fn(),
}));

vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return { ...actual, api: { ...actual.api, ...apiMocks } };
});

const EMPTY_OBLIGATIONS: ObligationsListResponse = {
  as_of: '2026-12-24',
  summary: { active: 0, overdue: 0, due_soon: 0, snoozed: 0, completed: 0 },
  obligations: [],
};

const EMPTY_EARMARKS: CashEarmarksResponse = {
  reporting_currency: 'CNY',
  fx_rate: 7.0,
  fx_as_of: '2026-12-24',
  currency_meta: {
    requested: 'CNY', requested_from: 'default', fx_pair: 'USDCNY',
    fx_source: 'fred', fx_basis: 'stored', reason: null,
  },
  as_of: '2026-12-24',
  reconciliation: {
    emergency_fund_source: 'ratio_management_1b',
    emergency_fund_mode: 'unset',
    emergency_fund_status: 'not_set',
    emergency_fund_amount: null,
    emergency_fund_reason: 'not_set',
    emergency_fund_in_liquid: null,
    emergency_fund_in_liquid_reason: 'not_set',
    emergency_fund_linked_asset_ids: [],
    emergency_fund_non_liquid_asset_ids: [],
    active_earmarks_count: 0,
    active_earmarks_total: 0,
    active_earmarks_reason: null,
    liquid_earmarks_total: 0,
    liquid_earmarks_reason: null,
    non_liquid_earmarks_total: 0,
    non_liquid_earmarks_reason: null,
    liquid_cash_total: 100000,
    liquid_cash_reason: null,
    unencumbered_cash: 100000,
    unencumbered_cash_reason: 'gross_ef_unset',
    overlap_warnings: [],
    over_allocated_assets: [],
  },
  earmarks: [],
  candidate_assets: [
    { asset_id: 'DEMO_CASH_1', asset_name: 'Demo Cash', asset_class: 'Cash', asset_class_cn: '现金', currency: 'CNY', is_cash_like: true, in_liquid_set: true },
  ],
};

const EMPTY_THESES: AssetThesesResponse = {
  as_of: '2026-12-24',
  summary: { total_active: 0, held_with_thesis: 0, held_rebalanceable_non_cash_total: 2, review_due_count: 0, anchor_invalidated_count: 0 },
  theses: [],
  candidate_assets: [
    { asset_id: 'DEMO_EQ_A', asset_name: 'Demo Equity A', asset_class: 'Equity', asset_class_cn: '股票', has_thesis: false, effective_bucket: 'value' },
  ],
};

const EMPTY_EXEMPTIONS: DeviationExemptionsResponse = {
  as_of: '2026-12-24',
  exemptions: [],
  candidate_classes: [{ name: 'Cash', name_cn: '现金' }, { name: 'Equity', name_cn: '股票' }],
};

const EMPTY_VALUATION_REVIEWS: ValuationReviewsResponse = {
  as_of: '2026-12-24',
  counts: { needs_decision: 0, unruled_high: 0, due_for_recheck: 0, ruled_active: 0, resolved: 0, not_assessed: 3 },
  reviews: [],
};

beforeEach(async () => {
  vi.clearAllMocks();
  localStorage.clear();
  await act(async () => {
    await i18n.changeLanguage('en');
  });
  apiMocks.getObligations.mockResolvedValue(EMPTY_OBLIGATIONS);
  apiMocks.createObligation.mockResolvedValue({ id: 101 });
  apiMocks.getCashEarmarks.mockResolvedValue(EMPTY_EARMARKS);
  apiMocks.createCashEarmark.mockResolvedValue({ id: 201 });
  apiMocks.getAssetTheses.mockResolvedValue(EMPTY_THESES);
  apiMocks.upsertAssetThesis.mockResolvedValue({ asset_id: 'DEMO_EQ_A' });
  apiMocks.getDeviationExemptions.mockResolvedValue(EMPTY_EXEMPTIONS);
  apiMocks.createDeviationExemption.mockResolvedValue({ id: 301 });
  apiMocks.getValuationReviews.mockResolvedValue(EMPTY_VALUATION_REVIEWS);
});

afterEach(async () => {
  cleanup();
  localStorage.clear();
  await act(async () => {
    await i18n.changeLanguage('en');
  });
});

describe('Watch Desk onboarding guide, empty states & 4-modal More options', () => {
  it('shows dismissible guide banner and persists dismissal across remounts', async () => {
    const first = render(<WatchDeskTab />);
    expect(await screen.findByTestId('watch-desk-guide-banner')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('watch-desk-guide-dismiss'));
    expect(screen.queryByTestId('watch-desk-guide-banner')).toBeNull();
    expect(localStorage.getItem('uis.watchDesk.guideDismissed.v1')).toBe('true');

    first.unmount();
    render(<WatchDeskTab />);
    await screen.findByTestId('watch-desk-tab');
    expect(screen.queryByTestId('watch-desk-guide-banner')).toBeNull();
  });

  it('renders examples + direct Add CTAs in all 4 empty states, links unset EF to /settings, and collapses More options on Create', async () => {
    render(<WatchDeskTab />);

    // 1. Obligations empty state + Create modal collapsed More options
    const obEmpty = await screen.findByTestId('obligations-empty-state');
    expect(obEmpty).toHaveTextContent(/Example:/);
    fireEvent.click(within(obEmpty).getByRole('button', { name: /Add Reminder/ }));
    let dialog = screen.getByRole('dialog');
    expect(within(dialog).getByTestId('obligation-more-toggle')).toHaveAttribute('aria-expanded', 'false');
    expect(within(dialog).queryByTestId('obligation-more-fields')).toBeNull();
    fireEvent.click(within(dialog).getByTestId('obligation-more-toggle'));
    expect(within(dialog).getByTestId('obligation-more-fields')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    // 2. Earmarks empty state + EF link to /settings + Create modal collapsed More options
    fireEvent.click(screen.getByTestId('watch-desk-section-earmarks'));
    const emEmpty = await screen.findByTestId('earmarks-empty-state');
    expect(emEmpty).toHaveTextContent(/Example:/);
    expect(screen.getByTestId('earmarks-ef-settings-link')).toHaveAttribute('href', '/settings');
    fireEvent.click(within(emEmpty).getByRole('button', { name: /Add Earmark/ }));
    dialog = screen.getByRole('dialog');
    expect(within(dialog).getByTestId('earmark-more-toggle')).toHaveAttribute('aria-expanded', 'false');
    expect(within(dialog).queryByTestId('earmark-more-fields')).toBeNull();
    fireEvent.click(within(dialog).getByTestId('earmark-more-toggle'));
    expect(within(dialog).getByTestId('earmark-more-fields')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    // 3. Theses empty state + Create modal collapsed More options
    fireEvent.click(screen.getByTestId('watch-desk-section-theses'));
    const thEmpty = await screen.findByTestId('theses-empty-state');
    expect(thEmpty).toHaveTextContent(/Example:/);
    fireEvent.click(within(thEmpty).getByRole('button', { name: /Add Thesis/ }));
    dialog = screen.getByRole('dialog');
    expect(within(dialog).getByTestId('thesis-more-toggle')).toHaveAttribute('aria-expanded', 'false');
    expect(within(dialog).queryByTestId('thesis-more-fields')).toBeNull();
    fireEvent.click(within(dialog).getByTestId('thesis-more-toggle'));
    expect(within(dialog).getByTestId('thesis-more-fields')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    // 4. Exemptions empty state + Create modal collapsed More options
    fireEvent.click(screen.getByTestId('watch-desk-section-exemptions'));
    const exEmpty = await screen.findByTestId('exemptions-empty-state');
    expect(exEmpty).toHaveTextContent(/Example:/);
    fireEvent.click(within(exEmpty).getByRole('button', { name: /Add Exemption/ }));
    dialog = screen.getByRole('dialog');
    expect(within(dialog).getByTestId('exemption-more-toggle')).toHaveAttribute('aria-expanded', 'false');
    expect(within(dialog).queryByTestId('exemption-more-fields')).toBeNull();
    fireEvent.click(within(dialog).getByTestId('exemption-more-toggle'));
    expect(within(dialog).getByTestId('exemption-more-fields')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
  });

  it('auto-expands More options on Edit when secondary fields are populated across modals', async () => {
    apiMocks.getObligations.mockResolvedValue({
      as_of: '2026-12-24',
      summary: { active: 1, overdue: 0, due_soon: 0, snoozed: 0, completed: 0 },
      obligations: [{
        id: 1, title: 'Quarterly review', category: 'review_calendar', due_date: '2027-01-15',
        days_until_due: 22, remind_days_before: 14, status: 'active', urgency: 'upcoming',
        snoozed_until: null, snooze_expired: false, recurrence_months: 3, recurrence_anchor_day: 15,
        parent_obligation_id: null, asset_id: null, asset_name: null, group_key: null,
        rule_bucket: null, target_quantity: null, notes: null, completed_at: null,
        created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
      }],
    });
    apiMocks.getDeviationExemptions.mockResolvedValue({
      as_of: '2026-12-24',
      exemptions: [{
        id: 5, asset_class: 'Cash', asset_class_cn: '现金', direction: 'overweight',
        max_exempt_drift_pp: 15, reason_code: 'dry_powder_deployment', reason_note: 'Staged buying',
        expires_on: '2027-03-31', is_expired: false, earmark_id: 12, earmark_lapsed: false,
        obligation_id: null, is_active: true, effective_state: 'active',
        created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
      }],
      candidate_classes: [{ name: 'Cash', name_cn: '现金' }],
    });

    render(<WatchDeskTab />);
    const obRow = await screen.findByTestId('obligation-row-1');
    fireEvent.click(within(obRow).getByRole('button', { name: 'Edit' }));
    let dialog = screen.getByRole('dialog');
    expect(within(dialog).getByTestId('obligation-more-toggle')).toHaveAttribute('aria-expanded', 'true');
    expect(within(dialog).getByLabelText(/Recurrence/)).toHaveValue(3);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    fireEvent.click(screen.getByTestId('watch-desk-section-exemptions'));
    const exRow = await screen.findByTestId('exemption-row-5');
    fireEvent.click(within(exRow).getByRole('button', { name: 'Edit' }));
    dialog = screen.getByRole('dialog');
    expect(within(dialog).getByTestId('exemption-more-toggle')).toHaveAttribute('aria-expanded', 'true');
    expect(within(dialog).getByLabelText(/Linked cash earmark/)).toHaveValue(12);
  });

  it('creates records with core fields only across all 4 modals using honest defaults', async () => {
    render(<WatchDeskTab />);

    // 1. Reminder (core only)
    const obEmpty = await screen.findByTestId('obligations-empty-state');
    fireEvent.click(within(obEmpty).getByRole('button', { name: /Add Reminder/ }));
    let dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Title'), { target: { value: 'Check bond maturity' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(apiMocks.createObligation).toHaveBeenCalledWith(
        expect.objectContaining({ title: 'Check bond maturity', category: 'hard_deadline', remind_days_before: 14 }),
      ),
    );

    // 2. Cash Earmark (core only -> category defaults to 'other')
    fireEvent.click(screen.getByTestId('watch-desk-section-earmarks'));
    const emEmpty = await screen.findByTestId('earmarks-empty-state');
    fireEvent.click(within(emEmpty).getByRole('button', { name: /Add Earmark/ }));
    dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: 'Tax reserve' } });
    fireEvent.change(within(dialog).getByLabelText('Purpose'), { target: { value: 'Annual tax payment' } });
    fireEvent.change(within(dialog).getByLabelText('Amount'), { target: { value: '20000' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(apiMocks.createCashEarmark).toHaveBeenCalledWith(
        expect.objectContaining({ name: 'Tax reserve', category: 'other', allocation_mode: 'fixed_amount', amount: 20000 }),
      ),
    );

    // 3. Asset Thesis (core only)
    fireEvent.click(screen.getByTestId('watch-desk-section-theses'));
    const thEmpty = await screen.findByTestId('theses-empty-state');
    fireEvent.click(within(thEmpty).getByRole('button', { name: /Add Thesis/ }));
    dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Asset'), { target: { value: 'DEMO_EQ_A' } });
    fireEvent.change(within(dialog).getByLabelText('Thesis summary'), { target: { value: 'Durable cash flows' } });
    fireEvent.change(within(dialog).getByLabelText('Invalidation criteria'), { target: { value: 'ROIC drops under 10%' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(apiMocks.upsertAssetThesis).toHaveBeenCalledWith(
        'DEMO_EQ_A',
        expect.objectContaining({ thesis_summary: 'Durable cash flows', invalidation_criteria: 'ROIC drops under 10%' }),
      ),
    );

    // 4. Planned Drift Exemption (core only -> reason_code defaults to 'other')
    fireEvent.click(screen.getByTestId('watch-desk-section-exemptions'));
    const exEmpty = await screen.findByTestId('exemptions-empty-state');
    fireEvent.click(within(exEmpty).getByRole('button', { name: /Add Exemption/ }));
    dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText(/Reason note/), { target: { value: 'Temporary cash buffer' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(apiMocks.createDeviationExemption).toHaveBeenCalledWith(
        expect.objectContaining({ asset_class: 'Cash', reason_code: 'other', reason_note: 'Temporary cash buffer', is_active: true }),
      ),
    );
  });

  it('handles localStorage read/write failures gracefully for the dismissible guide banner', async () => {
    const getSpy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('storage disabled');
    });
    const setSpy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('quota exceeded');
    });
    try {
      render(<WatchDeskTab />);
      expect(await screen.findByTestId('watch-desk-guide-banner')).toBeInTheDocument();
      fireEvent.click(screen.getByTestId('watch-desk-guide-dismiss'));
      expect(screen.queryByTestId('watch-desk-guide-banner')).toBeNull();
    } finally {
      getSpy.mockRestore();
      setSpy.mockRestore();
    }
  });
});

describe('Valuation Reviews not_assessed notice & friendly empty states', () => {
  it('renders not_assessed info notice with /valuation CTA and neutral empty state', async () => {
    render(<ValuationReviewsTab />);

    expect(await screen.findByTestId('valuation-not-assessed-pill')).toHaveTextContent('3 holdings not assessed');
    const notice = screen.getByTestId('valuation-not-assessed-notice');
    expect(notice).toHaveTextContent(/missing, unmapped, or older than 14 days/);
    expect(within(notice).getByTestId('valuation-not-assessed-cta')).toHaveAttribute('href', '/valuation');

    const empty = screen.getByTestId('valuation-reviews-empty');
    expect(empty).toHaveTextContent(/Nothing needs a decision right now/);
  });
});
