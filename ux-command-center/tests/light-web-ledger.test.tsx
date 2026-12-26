/** Phase 1D tests: Light Web Ledger UI (manual flows, Gold/RSU web entries, cut-over, archive export, integrations). */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import zhReports from '../src/i18n/locales/zh-CN/reports.json';
import zhSystem from '../src/i18n/locales/zh-CN/system.json';
import enSystem from '../src/i18n/locales/en/system.json';
import zhErrors from '../src/i18n/locales/zh-CN/errors.json';
import zhOperations from '../src/i18n/locales/zh-CN/operations.json';
import { ManualFlowsTab } from '../components/light-ledger/ManualFlowsTab';
import { GoldRsuEntryForm } from '../components/light-ledger/GoldRsuEntryForm';
import { CutoverManagerModal } from '../components/light-ledger/CutoverManagerModal';
import { LightLedgerModal } from '../components/light-ledger/LightLedgerModal';
import { LedgerToolbarActions } from '../components/light-ledger/LedgerToolbarActions';
import { ArchiveExportMenu } from '../components/light-ledger/ArchiveExportMenu';
import { LogPnlDialog } from '../components/wealthos/LogPnlDialog';
import { WealthOS } from '../pages/WealthOS';
import { TransactionBrowser } from '../pages/TransactionBrowser';
import { DataSourceManager } from '../components/settings/DataSourceManager';
import { lightLedgerApi } from '../src/services/api/lightLedger';
import { api, ManagementAPI, SettingsAPI, manualPnlApi } from '../src/services/api';
import { withServed } from '../src/services/servedCurrency';
import type {
  AuthorityStatusResponse,
  ManualFlowsResponse,
  SourceAuthorityStatus,
} from '../components/light-ledger/lightLedgerTypes';

function makeManualFlowsResponse(): ManualFlowsResponse {
  return {
    as_of: '2026-12-24',
    reporting_currency: 'CNY',
    assets: [
      {
        asset_id: 'BANK_WEALTH_01',
        asset_name: 'Demo Bank Wealth A',
        currency: 'CNY',
        can_log_flows: true,
        opening: {
          source: 'logged_cost',
          flow_id: null,
          date: '2026-01-01',
          amount: 100000,
          currency: 'CNY',
          realized_carried: 2500,
          realized_carried_currency: 'CNY',
        },
        flows: [
          {
            id: 11,
            asset_id: 'BANK_WEALTH_01',
            flow_date: '2026-06-15',
            direction: 'in',
            amount: 20000,
            currency: 'CNY',
            memo: 'Mid-year top up',
            created_at: '2026-06-15T08:00:00',
            updated_at: '2026-06-15T08:00:00',
            pending: false,
          },
          {
            id: 12,
            asset_id: 'BANK_WEALTH_01',
            flow_date: '2026-12-20',
            direction: 'in',
            amount: 10000,
            currency: 'CNY',
            memo: 'December deposit',
            created_at: '2026-12-20T08:00:00',
            updated_at: '2026-12-20T08:00:00',
            pending: true,
          },
        ],
        latest_balance_date: '2026-11-30',
        pnl: {
          currency: 'CNY',
          reason: null,
          market_value: 125000,
          opening_amount: 100000,
          total_in: 20000,
          total_out: 0,
          net_in: 120000,
          cost_basis: 120000,
          unrealized: 0,
          realized: 7500,
          lifetime_return: 7500,
        },
        pending_flows: {
          pending_flow_count: 1,
          currency: 'CNY',
          reason: null,
          pending_inflow: 10000,
          pending_outflow: 0,
        },
        anomalies: [
          {
            month: '2026-09',
            kind: 'likely_unlogged_in',
            currency: 'CNY',
            unexplained_amount: 18000,
            reason: null,
            share_of_opening_balance_pct: 18.0,
          },
        ],
        before_after_impact: {
          currency: 'CNY',
          opening_month: '2026-01',
          historical_tags_preserved: 4,
          replaced_months: ['2026-06'],
          prior_contribution_total: 40000,
          projected_contribution_total: 42000,
          reason: null,
        },
      },
    ],
  };
}

function makeAuthority(overrides?: {
  gold?: Partial<SourceAuthorityStatus>;
  rsu?: Partial<SourceAuthorityStatus>;
}): AuthorityStatusResponse {
  return {
    today: '2026-12-24',
    sources: [
      {
        source_system: 'Gold_Excel',
        mode: 'excel',
        cutover_date: null,
        cutover_at: null,
        note: null,
        historical_tx_count: 10,
        web_entry_count: 0,
        latest_historical_tx_date: '2026-11-30',
        ledger_qty: 100,
        current_holding_qty: 100,
        qty_mismatch: false,
        unsynced_upload_exists: false,
        current_holding_asset_ids: ['ALTS_Paper_Gold'],
        assets: [{ asset_id: 'ALTS_Paper_Gold', ledger_qty: 100, current_holding_qty: 100, difference: 0, qty_mismatch: false }],
        ...overrides?.gold,
      },
      {
        source_system: 'RSU_Excel',
        mode: 'web',
        cutover_date: '2026-11-30',
        cutover_at: '2026-12-01T10:00:00',
        note: 'Switched',
        historical_tx_count: 8,
        web_entry_count: 2,
        latest_historical_tx_date: '2026-11-15',
        ledger_qty: 120,
        current_holding_qty: 120,
        qty_mismatch: false,
        unsynced_upload_exists: false,
        current_holding_asset_ids: ['RSU_ACME'],
        assets: [{ asset_id: 'RSU_ACME', ledger_qty: 120, current_holding_qty: 120, difference: 0, qty_mismatch: false }],
        ...overrides?.rsu,
      },
    ],
  };
}

beforeEach(async () => {
  vi.restoreAllMocks();
  await i18n.changeLanguage('en');
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('ManualFlowsTab', () => {
  it('displays V86 bridge, pending badge, impact preview, anomalies, .money-value, typedNumber validation, and Add/Edit/Delete', async () => {
    const getSpy = vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(makeManualFlowsResponse());
    const createSpy = vi.spyOn(lightLedgerApi, 'createManualFlow').mockResolvedValue({
      flow: {
        id: 13,
        asset_id: 'BANK_WEALTH_01',
        flow_date: '2026-12-21',
        direction: 'in',
        amount: 50000,
        currency: 'CNY',
        memo: 'Top up',
        created_at: '2026-12-21T09:00:00',
        updated_at: '2026-12-21T09:00:00',
      },
      before_after_impact: null,
    });
    const updateSpy = vi.spyOn(lightLedgerApi, 'updateManualFlow').mockResolvedValue({
      flow: {
        id: 11,
        asset_id: 'BANK_WEALTH_01',
        flow_date: '2026-06-15',
        direction: 'in',
        amount: 25000,
        currency: 'CNY',
        memo: 'Updated',
        created_at: '2026-06-15T08:00:00',
        updated_at: '2026-12-24T08:00:00',
      },
      before_after_impact: null,
    });
    const deleteSpy = vi.spyOn(lightLedgerApi, 'deleteManualFlow').mockRejectedValueOnce(new Error('Opening required for remaining flows'));

    render(<ManualFlowsTab assetId="BANK_WEALTH_01" assetName="Demo Bank Wealth A" />);

    const bridge = await screen.findByTestId('manual-flows-v86-bridge');
    expect(bridge).toHaveTextContent('2026-01-01');
    expect(bridge.querySelectorAll('.money-value').length).toBeGreaterThanOrEqual(2);

    const pendingRow = screen.getByTestId('manual-flow-row-12');
    expect(pendingRow).toHaveTextContent('Pending');
    expect(pendingRow.querySelector('.money-value')).toBeTruthy();

    expect(screen.getByTestId('manual-flows-pending-notice')).toHaveTextContent('1 flow(s) dated after the latest balance');
    expect(screen.getByTestId('manual-flows-impact-banner')).toHaveTextContent('Historical tags preserved: 4');
    expect(screen.getByTestId('manual-flows-anomalies')).toHaveTextContent('2026-09');

    // Amount input has Demo Mode .money-value class and typedNumber rejects "50,000"
    const amountInput = screen.getByLabelText('Amount');
    expect(amountInput).toHaveClass('money-value');
    fireEvent.change(amountInput, { target: { value: '50,000' } });
    fireEvent.click(screen.getByRole('button', { name: /Save flow/i }));
    expect(await screen.findByTestId('manual-flows-inline-error')).toHaveTextContent('"50,000" is not a valid amount');
    expect(createSpy).not.toHaveBeenCalled();

    // Valid add succeeds
    fireEvent.change(amountInput, { target: { value: '50000' } });
    fireEvent.click(screen.getByRole('button', { name: /Save flow/i }));
    await waitFor(() =>
      expect(createSpy).toHaveBeenCalledWith(expect.objectContaining({
        asset_id: 'BANK_WEALTH_01',
        direction: 'in',
        amount: 50000,
        currency: 'CNY',
      })),
    );

    // Edit existing flow
    const row11 = screen.getByTestId('manual-flow-row-11');
    fireEvent.click(within(row11).getByRole('button', { name: 'Edit' }));
    fireEvent.change(amountInput, { target: { value: '25000' } });
    fireEvent.click(screen.getByRole('button', { name: /Update flow/i }));
    await waitFor(() => expect(updateSpy).toHaveBeenCalledWith(11, expect.objectContaining({ amount: 25000 })));

    // Delete failure shows inline error
    fireEvent.click(screen.getByTestId('delete-flow-11'));
    expect(await screen.findByTestId('manual-flows-inline-error')).toHaveTextContent('Opening required for remaining flows');
    expect(deleteSpy).toHaveBeenCalledWith(11);
    expect(getSpy).toHaveBeenCalled();
  });

  it.each([
    ['en', 'Counted', 'Not counted', 'Pending'],
    ['zh-CN', '已计入', '未计入', '待月末结算'],
  ])('labels a flow no figure uses as not counted (%s)', async (lang, counted, notCounted, pending) => {
    await i18n.changeLanguage(lang);
    const response = makeManualFlowsResponse();
    const [flow, pendingFlow] = response.assets[0].flows;
    response.assets[0].flows = [
      { ...flow, id: 21, counted: true },
      { ...flow, id: 22, counted: false },
      { ...pendingFlow, id: 23, counted: false },
    ];
    vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(response);

    render(<ManualFlowsTab assetId="BANK_WEALTH_01" />);

    expect(within(await screen.findByTestId('manual-flow-row-21')).getByText(counted)).toBeInTheDocument();
    expect(within(screen.getByTestId('manual-flow-row-22')).getByText(notCounted)).toBeInTheDocument();
    expect(within(screen.getByTestId('manual-flow-row-23')).getByText(pending)).toBeInTheDocument();
  });

  it.each([
    ['en', 'Counted', 'Internal transfer', 'not as new contributions'],
    ['zh-CN', '已计入', '内部转账', '不计入新增资金投入'],
  ])('marks a flow of an internal-transfer month as in the return and no contribution (%s)', async (lang, counted, label, note) => {
    await i18n.changeLanguage(lang);
    const response = makeManualFlowsResponse();
    const [flow] = response.assets[0].flows;
    response.assets[0].flows = [
      { ...flow, id: 41, counted: true, contribution_counted: false, contribution_reason: 'internal_transfer_tag' },
      { ...flow, id: 42, counted: true, contribution_counted: true, contribution_reason: null },
    ];
    vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(response);
    render(<ManualFlowsTab assetId="BANK_WEALTH_01" />);

    const internal = await screen.findByTestId('manual-flow-row-41');
    expect(within(internal).getByText(counted)).toBeInTheDocument();
    expect(within(internal).getByText(label)).toBeInTheDocument();
    expect(within(screen.getByTestId('manual-flow-row-42')).queryByText(label)).not.toBeInTheDocument();
    expect(screen.getByTestId('manual-flows-internal-note')).toHaveTextContent(note);
  });

  it.each([
    ['en', 'Mark internal', 'Untag internal', 'Untag month'],
    ['zh-CN', '标为内部转账', '取消内部转账', '取消当月标记'],
  ])('toggles per-flow and month internal-transfer tags on non-opening rows (%s)', async (lang, markLabel, untagFlowLabel, untagMonthLabel) => {
    await i18n.changeLanguage(lang);
    const response = makeManualFlowsResponse();
    const [base] = response.assets[0].flows;
    response.assets[0].flows = [
      { ...base, id: 50, direction: 'opening', flow_date: '2026-01-31', internal_tag_source: null },
      { ...base, id: 51, direction: 'in', flow_date: '2026-06-15', internal_tag_source: null },
      { ...base, id: 52, direction: 'in', flow_date: '2026-07-10', contribution_counted: false, contribution_reason: 'internal_transfer_tag', internal_tag_source: 'flow' },
      { ...base, id: 53, direction: 'out', flow_date: '2026-08-10', contribution_counted: false, contribution_reason: 'internal_transfer_tag', internal_tag_source: 'month' },
      { ...base, id: 54, direction: 'in', flow_date: '2026-09-10', contribution_counted: false, contribution_reason: 'superseded_by_reader_ledger', internal_tag_source: null },
    ];
    const getSpy = vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(response);
    const tagSpy = vi.spyOn(api, 'tagFlow').mockResolvedValue({
      source_table: 'manual_asset_flows', source_row_key: '51', classification: 'internal_transfer',
      tagged_by: 'manual', amount: 0, flow_date: '2026-06-15', note: null,
    });
    const untagSpy = vi.spyOn(api, 'untagFlows').mockResolvedValue({ deleted: 1 });

    render(<ManualFlowsTab assetId="BANK_WEALTH_01" />);

    await screen.findByTestId('manual-flow-row-50');
    expect(screen.queryByTestId('toggle-internal-50')).not.toBeInTheDocument();
    expect(screen.queryByTestId('toggle-internal-54')).not.toBeInTheDocument();

    const btn51 = screen.getByTestId('toggle-internal-51');
    const btn52 = screen.getByTestId('toggle-internal-52');
    const btn53 = screen.getByTestId('toggle-internal-53');
    expect(btn51).toHaveTextContent(markLabel);
    expect(btn52).toHaveTextContent(untagFlowLabel);
    expect(btn53).toHaveTextContent(untagMonthLabel);

    fireEvent.click(btn51);
    await waitFor(() => expect(tagSpy).toHaveBeenCalledWith({
      source_table: 'manual_asset_flows', source_row_key: '51', classification: 'internal_transfer',
    }));

    fireEvent.click(btn52);
    await waitFor(() => expect(untagSpy).toHaveBeenCalledWith({
      items: [{ source_table: 'manual_asset_flows', source_row_key: '52' }],
    }));

    fireEvent.click(btn53);
    await waitFor(() => expect(untagSpy).toHaveBeenCalledWith({
      items: [{ source_table: 'fs_cash_delta', source_row_key: 'fscash:BANK_WEALTH_01|2026-08' }],
    }));
    expect(getSpy.mock.calls.length).toBeGreaterThanOrEqual(4);
  });
});

describe('ManualFlowsTab: asset list and currency', () => {
  const BOND = { asset_id: 'BOND_DEMO_USD', asset_name: 'Demo Dollar Bond', currency: 'USD' as const };
  const FUND = { asset_id: 'FUND_DEMO_HKD', asset_name: 'Demo HK Product', currency: 'HKD' as const };
  const PENSION = { asset_id: 'PENSION_DEMO', asset_name: 'Demo Pension', currency: 'CNY' as const };
  const NEW_ASSET = { asset_id: 'BANK_NEW', asset_name: 'Demo New Product', currency: null };

  /** The list of all assets, none with a flow yet. */
  const listOf = (...eligible: NonNullable<ManualFlowsResponse['eligible_assets']>): ManualFlowsResponse =>
    ({ as_of: '2026-12-24', reporting_currency: 'CNY', assets: [], eligible_assets: eligible });

  /** One asset asked by id, without a flow. */
  const oneAsset = (currency: 'CNY' | 'USD'): ManualFlowsResponse => {
    const response = makeManualFlowsResponse();
    response.assets[0] = {
      ...response.assets[0], currency, opening: null, flows: [], anomalies: [], before_after_impact: null,
    };
    return response;
  };

  const saved = (currency: 'CNY' | 'USD' | 'HKD', assetId: string) => ({
    flow: {
      id: 31, asset_id: assetId, flow_date: '2026-12-24', direction: 'opening' as const, amount: 100, currency,
      memo: null, created_at: '2026-12-24T08:00:00', updated_at: '2026-12-24T08:00:00',
    },
    before_after_impact: null,
  });

  it.each(['USD', 'CNY'] as const)('starts in the currency of a %s asset and saves in it', async (currency) => {
    vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(oneAsset(currency));
    const createSpy = vi.spyOn(lightLedgerApi, 'createManualFlow').mockResolvedValue(saved(currency, 'BANK_WEALTH_01'));
    render(<ManualFlowsTab assetId="BANK_WEALTH_01" />);

    expect(await screen.findByLabelText('Currency')).toHaveValue(currency);
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '100' } });
    fireEvent.click(screen.getByRole('button', { name: /Save flow/i }));
    await waitFor(() => expect(createSpy).toHaveBeenCalledWith(expect.objectContaining({ currency })));
  });

  it('offers every recordable asset at once, and the currency follows the asset until the owner picks one', async () => {
    const getSpy = vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(listOf(BOND, FUND, PENSION));
    const createSpy = vi.spyOn(lightLedgerApi, 'createManualFlow').mockResolvedValue(saved('USD', BOND.asset_id));
    render(<ManualFlowsTab allowAssetSelect />);

    const asset = await screen.findByLabelText('Asset');
    const currency = screen.getByLabelText('Currency');
    expect(getSpy).toHaveBeenCalledTimes(1);
    expect(within(asset).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Choose a bank wealth, fixed-income or pension asset',
      'Demo Dollar Bond (BOND_DEMO_USD)', 'Demo HK Product (FUND_DEMO_HKD)', 'Demo Pension (PENSION_DEMO)',
    ]);

    for (const [picked, code] of [[BOND, 'USD'], [PENSION, 'CNY'], [FUND, 'HKD']] as const) {
      fireEvent.change(asset, { target: { value: picked.asset_id } });
      expect(currency).toHaveValue(code);
    }

    fireEvent.change(currency, { target: { value: 'CNY' } });           // by hand: kept when the asset changes
    fireEvent.change(asset, { target: { value: BOND.asset_id } });
    expect(currency).toHaveValue('CNY');
    fireEvent.change(currency, { target: { value: 'USD' } });

    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '100' } });
    fireEvent.click(screen.getByRole('button', { name: /Save flow/i }));
    await waitFor(() => expect(createSpy).toHaveBeenCalledWith(
      expect.objectContaining({ asset_id: BOND.asset_id, currency: 'USD' })));

    await waitFor(() => expect(screen.getByLabelText('Amount')).toHaveValue(''));
    fireEvent.change(asset, { target: { value: PENSION.asset_id } });   // saved: the next entry follows again
    expect(currency).toHaveValue('CNY');
  });

  it('asks for the currency when no source knows it, and knows a typed ID that is in the list', async () => {
    vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(listOf(BOND, NEW_ASSET));
    const createSpy = vi.spyOn(lightLedgerApi, 'createManualFlow').mockResolvedValue(saved('HKD', NEW_ASSET.asset_id));
    render(<ManualFlowsTab allowAssetSelect />);

    fireEvent.change(await screen.findByLabelText('Asset'), { target: { value: NEW_ASSET.asset_id } });
    expect(screen.getByLabelText('Currency')).toHaveValue('');
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '100' } });
    fireEvent.click(screen.getByRole('button', { name: /Save flow/i }));
    expect(await screen.findByTestId('manual-flows-inline-error')).toHaveTextContent('Choose the currency');
    expect(createSpy).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('Not in the list? Enter the asset ID'), { target: { value: BOND.asset_id } });
    expect(screen.getByLabelText('Currency')).toHaveValue('USD');
  });

  it('goes back to the currency of the asset after an edit is cancelled or left', async () => {
    const response = makeManualFlowsResponse();
    response.assets[0].flows[0].currency = 'HKD';
    response.eligible_assets = [{ asset_id: 'BANK_WEALTH_01', asset_name: 'Demo Bank Wealth A', currency: 'CNY' }, BOND];
    vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(response);
    render(<ManualFlowsTab allowAssetSelect />);

    const row = await screen.findByTestId('manual-flow-row-11');
    const currency = screen.getByLabelText('Currency');
    fireEvent.click(within(row).getByRole('button', { name: 'Edit' }));
    expect(currency).toHaveValue('HKD');
    fireEvent.click(screen.getByRole('button', { name: 'Cancel edit' }));
    expect(currency).toHaveValue('CNY');

    fireEvent.click(within(row).getByRole('button', { name: 'Edit' }));
    fireEvent.change(screen.getByLabelText('Asset'), { target: { value: BOND.asset_id } });
    expect(currency).toHaveValue('USD');
  });

  it('says when the list cannot be loaded, loads it on a second try, and says when it is empty', async () => {
    const getSpy = vi.spyOn(lightLedgerApi, 'getManualFlows')
      .mockRejectedValueOnce(new Error('Network down'))
      .mockResolvedValueOnce(listOf(BOND))
      .mockResolvedValue(listOf());
    const { unmount } = render(<ManualFlowsTab allowAssetSelect />);
    expect(await screen.findByText('Network down')).toBeInTheDocument();
    expect(screen.queryByTestId('manual-flows-no-assets')).not.toBeInTheDocument();       // failed is not empty
    fireEvent.click(screen.getByRole('button', { name: /Try again/i }));
    expect(await screen.findByRole('option', { name: /Demo Dollar Bond/ })).toBeInTheDocument();
    expect(screen.queryByText('Network down')).not.toBeInTheDocument();
    expect(getSpy).toHaveBeenCalledTimes(2);
    unmount();

    render(<ManualFlowsTab allowAssetSelect />);
    expect(await screen.findByTestId('manual-flows-no-assets')).toBeInTheDocument();
  });
});

describe('GoldRsuEntryForm', () => {
  it('shows Excel-mode prompt with Cut-Over CTA when source is in excel mode', () => {
    const onOpenCutover = vi.fn();
    render(
      <GoldRsuEntryForm
        sourceSystem="Gold_Excel"
        authority={makeAuthority().sources[0]}
        onChanged={vi.fn()}
        onOpenCutover={onOpenCutover}
      />,
    );

    expect(screen.getByTestId('excel-mode-prompt-Gold_Excel')).toHaveTextContent(/Excel mode/i);
    fireEvent.click(screen.getByTestId('open-cutover-from-Gold_Excel'));
    expect(onOpenCutover).toHaveBeenCalledTimes(1);
  });

  it('supports Gold interest 0-price mode, live grams preview with .money-value, typedNumber check, and inline error', async () => {
    vi.spyOn(lightLedgerApi, 'listEntries').mockResolvedValue({ entries: [] });
    const createSpy = vi.spyOn(lightLedgerApi, 'createEntry').mockRejectedValueOnce(new Error('Entry must be after cutover date'));

    const goldWeb = makeAuthority({ gold: { mode: 'web', cutover_date: '2026-11-30', ledger_qty: 100 } }).sources[0];
    render(
      <GoldRsuEntryForm
        sourceSystem="Gold_Excel"
        authority={goldWeb}
        onChanged={vi.fn()}
        onOpenCutover={vi.fn()}
      />,
    );

    expect(await screen.findByTestId('preview-current-qty')).toHaveClass('money-value');
    expect(screen.getByTestId('preview-current-qty')).toHaveTextContent('100');

    // Switch type to interest -> locks price, gross, fee to 0
    fireEvent.change(screen.getByLabelText('Type'), { target: { value: 'interest' } });
    expect(screen.getByLabelText(/Unit price/i)).toBeDisabled();
    expect(screen.getByLabelText(/Unit price/i)).toHaveValue('0');
    expect(screen.getByLabelText(/Gross amount/i)).toBeDisabled();
    expect(screen.getByLabelText(/Gross amount/i)).toHaveValue('0');

    // Mistyped quantity "10g" rejected by typedNumber
    const qtyInput = screen.getByLabelText(/Quantity/i);
    expect(qtyInput).toHaveClass('money-value');
    fireEvent.change(screen.getByLabelText('Transaction date'), { target: { value: '2026-12-10' } });
    fireEvent.change(qtyInput, { target: { value: '10g' } });
    fireEvent.click(screen.getByRole('button', { name: /Save entry/i }));
    expect(await screen.findByTestId('web-ledger-inline-error')).toHaveTextContent('"10g" is not a valid number');
    expect(createSpy).not.toHaveBeenCalled();

    // Valid quantity updates live preview (100 -> 102.5) and surfaces backend error inline
    fireEvent.change(qtyInput, { target: { value: '2.5' } });
    expect(screen.getByTestId('preview-after-qty')).toHaveTextContent('102.5');
    expect(screen.getByTestId('preview-after-qty')).toHaveClass('money-value');

    fireEvent.click(screen.getByRole('button', { name: /Save entry/i }));
    await waitFor(() =>
      expect(createSpy).toHaveBeenCalledWith(expect.objectContaining({
        source_system: 'Gold_Excel',
        asset_id: 'ALTS_Paper_Gold',
        transaction_type: 'interest',
        quantity: 2.5,
        unit_price: 0,
        gross_amount: 0,
        commission_fee: 0,
      })),
    );
    expect(await screen.findByTestId('web-ledger-inline-error')).toHaveTextContent('Entry must be after cutover date');
  });
});

describe('CutoverManagerModal', () => {
  it('enforces qty mismatch ack, blocks on unsynced upload, and requires confirm checkbox before revert', async () => {
    vi.spyOn(lightLedgerApi, 'getAuthority').mockResolvedValue(
      makeAuthority({
        gold: {
          mode: 'excel',
          ledger_qty: 100,
          current_holding_qty: 98,
          qty_mismatch: true,
          unsynced_upload_exists: false,
        },
        rsu: {
          mode: 'web',
          web_entry_count: 2,
          cutover_date: '2026-11-30',
        },
      }),
    );
    const cutoverSpy = vi.spyOn(lightLedgerApi, 'cutoverSource').mockResolvedValue(makeAuthority({ gold: { mode: 'web' } }).sources[0]);
    const revertSpy = vi.spyOn(lightLedgerApi, 'revertSource').mockResolvedValue(makeAuthority({ rsu: { mode: 'excel', web_entry_count: 0 } }).sources[1]);

    render(<CutoverManagerModal onClose={vi.fn()} onChanged={vi.fn()} />);

    const goldCard = await screen.findByTestId('authority-card-Gold_Excel');
    const switchBtn = within(goldCard).getByRole('button', { name: /Switch to Web Mode/i });
    expect(switchBtn).toBeDisabled();

    fireEvent.click(screen.getByTestId('cutover-ack-mismatch-Gold_Excel'));
    expect(switchBtn).toBeEnabled();
    fireEvent.click(switchBtn);
    await waitFor(() =>
      expect(cutoverSpy).toHaveBeenCalledWith('Gold_Excel', expect.objectContaining({
        cutover_date: '2026-11-30',
        acknowledge_mismatch: true,
      })),
    );

    // RSU revert requires confirmation checkbox when web_entry_count > 0
    const rsuCard = screen.getByTestId('authority-card-RSU_Excel');
    const revertBtn = within(rsuCard).getByRole('button', { name: /Revert to Excel Mode/i });
    expect(revertBtn).toBeDisabled();

    fireEvent.click(screen.getByTestId('revert-confirm-drop-RSU_Excel'));
    expect(revertBtn).toBeEnabled();
    fireEvent.click(revertBtn);
    await waitFor(() =>
      expect(revertSpy).toHaveBeenCalledWith('RSU_Excel', expect.objectContaining({
        confirm_drop_web_projection: true,
      })),
    );
  });

  it('blocks Switch to Web Mode with warning when unsynced_upload_exists is true', async () => {
    vi.spyOn(lightLedgerApi, 'getAuthority').mockResolvedValue(
      makeAuthority({ gold: { mode: 'excel', unsynced_upload_exists: true } }),
    );
    render(<CutoverManagerModal onClose={vi.fn()} onChanged={vi.fn()} />);

    const warning = await screen.findByTestId('unsynced-warning-Gold_Excel');
    expect(warning).toHaveTextContent(/not been synced yet/i);
    const goldCard = screen.getByTestId('authority-card-Gold_Excel');
    expect(within(goldCard).getByRole('button', { name: /Switch to Web Mode/i })).toBeDisabled();
  });

  it('wraps parity diff and per-asset mismatch details in .money-value even when multi-ticker offsets sum to 0', async () => {
    vi.spyOn(lightLedgerApi, 'getAuthority').mockResolvedValue(
      makeAuthority({
        rsu: {
          mode: 'excel',
          ledger_qty: 100,
          current_holding_qty: 100,
          qty_mismatch: true,
          assets: [
            { asset_id: 'RSU_ALPHA', ledger_qty: 60, current_holding_qty: 50, difference: 10, qty_mismatch: true },
            { asset_id: 'RSU_BETA', ledger_qty: 40, current_holding_qty: 50, difference: -10, qty_mismatch: true },
          ],
        },
      }),
    );
    render(<CutoverManagerModal onClose={vi.fn()} onChanged={vi.fn()} />);

    const diffSpan = await screen.findByTestId('parity-diff-RSU_Excel');
    expect(diffSpan).toHaveClass('money-value');
    const detail = screen.getByTestId('parity-asset-mismatches-RSU_Excel');
    expect(detail).toHaveTextContent('RSU_ALPHA');
    expect(detail).toHaveTextContent('RSU_BETA');
    expect(detail.querySelectorAll('.money-value').length).toBeGreaterThanOrEqual(6);
  });
});

describe('ArchiveExportMenu', () => {
  it('calls authFetch with /api/light-ledger/export?scope=... and shows inline error on non-OK response', async () => {
    const blob = new Blob(['xlsx-bytes'], {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
    let exportCalls = 0;
    const fetchSpy = vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/api/light-ledger/export')) {
        exportCalls += 1;
        if (exportCalls === 1) {
          return new Response(blob, {
            status: 200,
            headers: { 'Content-Disposition': 'attachment; filename="Gold_transactions_archive_20261224.xlsx"' },
          });
        }
        return new Response(JSON.stringify({ error: { code: 'ERR_EXPORT', message: 'Archive build failed' } }), { status: 500 });
      }
      return new Response(JSON.stringify({ reporting_currency: 'CNY' }), { status: 200 });
    });
    const createUrlSpy = vi.fn().mockReturnValue('blob:mock-xlsx');
    const revokeUrlSpy = vi.fn();
    Object.defineProperty(URL, 'createObjectURL', { value: createUrlSpy, configurable: true, writable: true });
    Object.defineProperty(URL, 'revokeObjectURL', { value: revokeUrlSpy, configurable: true, writable: true });
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    render(<ArchiveExportMenu />);
    fireEvent.click(screen.getByTestId('archive-export-trigger'));
    fireEvent.click(screen.getByTestId('archive-export-gold'));

    await waitFor(() => expect(fetchSpy).toHaveBeenCalledWith(expect.stringContaining('/api/light-ledger/export?scope=gold'), expect.any(Object)));
    await waitFor(() => expect(revokeUrlSpy).toHaveBeenCalledWith('blob:mock-xlsx'));
    expect(createUrlSpy).toHaveBeenCalled();
    expect(clickSpy).toHaveBeenCalled();

    // Non-OK export shows inline error banner next to trigger
    fireEvent.click(screen.getByTestId('archive-export-trigger'));
    fireEvent.click(screen.getByTestId('archive-export-rsu'));
    expect(await screen.findByTestId('archive-export-error')).toHaveTextContent('Archive build failed');
  });
});

describe('Integrations: LogPnlDialog, TransactionBrowser, DataSourceManager, and zh-CN ruled terms', () => {
  it('LogPnlDialog defaults to Cash Flows tab and shows Superseded by cash flows notice on Legacy tab', async () => {
    vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(makeManualFlowsResponse());
    vi.spyOn(manualPnlApi, 'saveManualPnl').mockResolvedValue({} as never);

    render(
      <LogPnlDialog
        assetId="BANK_WEALTH_01"
        assetName="Demo Bank Wealth A"
        existing={{
          asset_id: 'BANK_WEALTH_01',
          cost_basis_cny: 100000,
          realized_pnl_cny: 2500,
          as_of_date: '2026-01-01',
          memo: null,
          created_at: null,
          updated_at: null,
          cost_affects_unrealized: false,
          superseded: false,
          superseded_by_flows: true,
          market_value_at_log: 100000,
          current_market_value: 125000,
          value_move_pct: 25,
          value_looks_stale: false,
        }}
        onClose={vi.fn()}
        onSaved={vi.fn()}
      />,
    );

    expect(await screen.findByTestId('manual-flows-tab')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('log-pnl-tab-legacy'));
    expect(await screen.findByTestId('log-pnl-superseded-by-flows')).toHaveTextContent(/Superseded by cash flows/i);
  });

  it('TransactionBrowser renders + Log Entry, Source Mode Pill, and Export Archive controls', async () => {
    vi.spyOn(ManagementAPI, 'getTransactionFilters').mockResolvedValue({
      sources: ['Gold_Excel'],
      raw_types: [],
      normalized_types: ['buy'],
      accounts: [],
    });
    vi.spyOn(ManagementAPI, 'searchTransactions').mockResolvedValue({ transactions: [] } as never);
    vi.spyOn(lightLedgerApi, 'getAuthority').mockResolvedValue(makeAuthority());

    render(<TransactionBrowser />);

    const pill = await screen.findByTestId('source-mode-pill');
    await waitFor(() => expect(pill).toHaveTextContent('Gold: Excel · RSU: Web'));
    expect(screen.getByTestId('archive-export-trigger')).toBeInTheDocument();
    expect(screen.getByTestId('log-entry-trigger')).toHaveTextContent('+ Log Entry');

    fireEvent.click(within(screen.getByTestId('log-entry-trigger')).getByRole('button'));
    expect(await screen.findByTestId('light-ledger-modal')).toBeInTheDocument();
  });

  it('DataSourceManager renders Web-managed pill and surfaces ERR_SOURCE_IN_WEB_MODE cleanly on 409 upload', async () => {
    vi.spyOn(SettingsAPI, 'getSources').mockResolvedValue({
      fallback_dir: '/data',
      sources: [
        {
          key: 'gold',
          enabled: true,
          reader: 'gold_reader',
          data_dir: null,
          file_patterns: { workbook: '*.xlsx' },
          asset_prefixes: [],
          resolved_dir: '/data/gold',
          fallback_active: false,
          file_found: true,
          file_path: '/data/gold/gold.xlsx',
          file_size_bytes: 1024,
          file_modified: '2026-11-30T00:00:00Z',
          label: 'Gold Ledger',
          authority: 'authoritative',
          authority_note: null,
          format: 'xlsx',
          can_fetch: false,
          last_update: null,
          unmapped_count: null,
          data_through: '2026-12-10',
          age_days: 14,
          threshold_days: 46,
          default_threshold_days: 46,
          custom_threshold_days: null,
          freshness_exempt: false,
          stale_status: 'exempt',
          file_stale: false,
          web_managed: true,
        },
      ],
    });
    vi.spyOn(SettingsAPI, 'getSourceHealth').mockResolvedValue({ last_sync_at: null, all_healthy: true, sources: [] });
    vi.spyOn(SettingsAPI, 'getMarketDataStatus').mockResolvedValue({ providers: [], staleness: 'fresh', last_refresh: null });
    vi.spyOn(SettingsAPI, 'getRefreshSchedule').mockResolvedValue({ enabled: false, interval_minutes: 60 });
    vi.spyOn(SettingsAPI, 'getImportAdapters').mockResolvedValue({ adapters: [] });
    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      if (String(input).includes('/api/settings/sources/upload/')) {
        return new Response(JSON.stringify({ error: { code: 'ERR_SOURCE_IN_WEB_MODE', message: 'Web managed' } }), { status: 409 });
      }
      return new Response(JSON.stringify({ reporting_currency: 'CNY' }), { status: 200 });
    });

    render(<DataSourceManager />);

    expect(await screen.findByTestId('web-managed-pill-gold')).toHaveTextContent('Web-managed');
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(fileInput, { target: { files: [new File(['x'], 'gold.xlsx')] } });
    expect(await screen.findByText(/currently web-managed/i)).toBeInTheDocument();
  });

  it('applies owner-ruled Chinese terminology and includes intake.checks.webManagedLedger in both locales', () => {
    expect(enSystem.intake.checks.webManagedLedger).toBeTruthy();
    expect(zhSystem.intake.checks.webManagedLedger).toBeTruthy();

    expect(zhReports.riskMatrix.basis.model).toBe('按经验推算');
    expect(zhReports.riskMatrix.basedOnCorrelation).toContain('按经验推算');
    expect(JSON.stringify(zhReports)).not.toContain('经验估算');

    expect(zhSystem.intake.report.heading).toBe('导入前检查');
    expect(zhSystem.intake.recheck).toBe('重新检查');
    expect(zhSystem.intake.checking).toBe('检查中…');
    expect(zhSystem.freshness.thresholdLabel).toContain('提醒更新天数');
    expect(zhOperations.lightLedger.export.button).toBe('导出账本存档（.xlsx）');
    // Owner ruling 2026-12-24: 网页记账 / 切换至网页记账 / 账本存档; 期初本金 and 待月末结算 stay.
    expect(zhSystem.dataSourceManager.webManaged).toBe('网页记账');
    expect(zhOperations.lightLedger.cutover.switchToWeb).toBe('切换至网页记账');
    expect(zhOperations.lightLedger.manualFlows.dirOpening).toBe('期初本金');
    expect(zhOperations.lightLedger.manualFlows.statusPending).toBe('待月末结算');
    for (const text of [zhOperations.lightLedger, zhErrors.lightLedger, zhSystem]) {
      expect(JSON.stringify(text)).not.toContain('台账');
    }
    expect(JSON.stringify(zhSystem)).not.toContain('入库预检');
    expect(JSON.stringify(zhSystem)).not.toContain('预检');
    expect(JSON.stringify(zhSystem)).not.toContain('过期阈值');
    expect(JSON.stringify(zhErrors)).not.toContain('入库预检');
    expect(JSON.stringify(zhErrors)).not.toContain('过期阈值');
  });

  it('Pre-audit regressions: WealthOS keeps LogPnlDialog mounted on silent save, USD impact respects currency, ManualFlows resets stale edit, LightLedgerModal avoids Excel flash', async () => {
    // 1. WealthOS silent reload keeps LogPnlDialog open after saving a flow
    vi.spyOn(api, 'getWealthOSAssets').mockResolvedValue({
      assets: [{
        name: 'Demo Bank Wealth A', code: 'BANK_WEALTH_01', type: 'Bank Wealth',
        period: '1y', status: 'ACTIVE', invested: null, cur: 125000, pl: null, ret: null,
        can_log_manual_pnl: true, has_manual_data: false,
      }],
      non_rebalanceable_assets: [],
    } as never);
    vi.spyOn(api, 'getWealthOSSummary').mockResolvedValue({
      total_lifetime_gain: 0, remaining_cost_basis: 0, annualized_return: null,
      active_asset_count: 1, total_asset_count: 1,
    } as never);
    vi.spyOn(manualPnlApi, 'listManualPnl').mockResolvedValue([]);
    vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(makeManualFlowsResponse());
    vi.spyOn(lightLedgerApi, 'createManualFlow').mockResolvedValue({
      flow: {
        id: 21, asset_id: 'BANK_WEALTH_01', flow_date: '2026-12-22', direction: 'in',
        amount: 5000, currency: 'CNY', memo: null, created_at: '2026-12-22', updated_at: '2026-12-22',
      },
      before_after_impact: null,
    });

    const { unmount } = render(<WealthOS />);
    fireEvent.click(await screen.findByRole('button', { name: 'Log P&L' }));
    expect(await screen.findByTestId('manual-flows-tab')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '5000' } });
    fireEvent.click(screen.getByRole('button', { name: /Save flow/i }));
    await waitFor(() => expect(api.getWealthOSAssets).toHaveBeenCalledTimes(2));
    // Dialog stays mounted and does NOT flash loading screen
    expect(screen.getByTestId('manual-flows-tab')).toBeInTheDocument();
    unmount();

    // 2. CNY before_after_impact in USD view formats with ¥ (CNY) instead of $
    const usdPayload = withServed(
      new Response('{}', { headers: { 'X-Reporting-Currency': 'USD' } }),
      {
        ...makeManualFlowsResponse(),
        reporting_currency: 'USD' as const,
        assets: [{
          ...makeManualFlowsResponse().assets[0],
          before_after_impact: {
            currency: 'CNY' as const,
            opening_month: '2026-01',
            historical_tags_preserved: 2,
            replaced_months: ['2026-06'],
            prior_contribution_total: 40000,
            projected_contribution_total: 42000,
            reason: null,
          },
        }],
      },
    );
    vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValueOnce(usdPayload);
    const { unmount: unmountUsd } = render(<ManualFlowsTab assetId="BANK_WEALTH_01" />);
    const impactBanner = await screen.findByTestId('manual-flows-impact-banner');
    expect(impactBanner.textContent).toContain('¥40,000.00');
    expect(impactBanner.textContent).not.toContain('$40,000.00');
    unmountUsd();

    // 3. Switching assets in ManualFlowsTab clears stale edit state
    const twoAssets: ManualFlowsResponse = {
      ...makeManualFlowsResponse(),
      assets: [
        makeManualFlowsResponse().assets[0],
        { ...makeManualFlowsResponse().assets[0], asset_id: 'BANK_WEALTH_02', asset_name: 'Demo Bank Wealth B', flows: [] },
      ],
    };
    vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(twoAssets);
    const { unmount: unmountSwitch } = render(<ManualFlowsTab allowAssetSelect />);
    const row11 = await screen.findByTestId('manual-flow-row-11');
    fireEvent.click(within(row11).getByRole('button', { name: 'Edit' }));
    expect(screen.getByRole('button', { name: /Update flow/i })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Asset'), { target: { value: 'BANK_WEALTH_02' } });
    expect(screen.getByRole('button', { name: /Save flow/i })).toBeInTheDocument();
    expect(screen.getByLabelText('Amount')).toHaveValue('');
    unmountSwitch();

    // 4. LightLedgerModal shows loading state while authority is pending (never flashes Excel warning)
    let resolveAuth!: (v: AuthorityStatusResponse) => void;
    vi.spyOn(lightLedgerApi, 'getAuthority').mockImplementationOnce(
      () => new Promise<AuthorityStatusResponse>((r) => { resolveAuth = r; }),
    );
    render(<LightLedgerModal initialTab="gold" onClose={vi.fn()} onChanged={vi.fn()} onOpenCutover={vi.fn()} />);
    expect(screen.getByTestId('authority-loading')).toBeInTheDocument();
    expect(screen.queryByTestId('excel-mode-prompt-Gold_Excel')).not.toBeInTheDocument();
    resolveAuth(makeAuthority({ gold: { mode: 'web', cutover_date: '2026-11-30' } }));
    expect(await screen.findByTestId('web-ledger-form-Gold_Excel')).toBeInTheDocument();
  });

  it('Opus diff review #1: WealthOS renders clickable Logged badge and translated pl_reason tooltip on null P&L row', async () => {
    vi.spyOn(api, 'getWealthOSAssets').mockResolvedValue({
      assets: [{
        name: 'Bank Wealth New Opening', code: 'BANK_NEW_01', type: 'Bank Wealth',
        period: '1m', status: 'ACTIVE', invested: 50000, cur: 50000, pl: null,
        pl_reason: 'no_balance_since_opening', ret: null,
        can_log_manual_pnl: true, has_manual_data: true,
      }],
      non_rebalanceable_assets: [],
    } as never);
    vi.spyOn(api, 'getWealthOSSummary').mockResolvedValue({
      total_lifetime_gain: 0, remaining_cost_basis: 50000, annualized_return: null,
      active_asset_count: 1, total_asset_count: 1,
    } as never);
    vi.spyOn(manualPnlApi, 'listManualPnl').mockResolvedValue([]);
    vi.spyOn(lightLedgerApi, 'getManualFlows').mockResolvedValue(makeManualFlowsResponse());

    render(<WealthOS />);
    const loggedBtn = await screen.findByRole('button', { name: 'Logged' });
    expect(loggedBtn).toBeEnabled();
    expect(screen.getByTitle(/No balance snapshot since the opening date/i)).toBeInTheDocument();

    fireEvent.click(loggedBtn);
    expect(await screen.findByTestId('manual-flows-tab')).toBeInTheDocument();
  });

  it('Opus diff review #3: localizes ERR_* refusals and unknown P&L reasons in zh-CN', async () => {
    await i18n.changeLanguage('zh-CN');
    expect(i18n.t('common:money.unknown.no_balance_since_opening')).toBe('期初日后尚无余额快照，待月末入账后计算。');
    expect(i18n.t('common:money.unknown.opening_required')).toBe('请先记录期初本金。');
    expect(i18n.t('common:money.unknown.no_flows')).toBe('尚未记录资金流水。');
    expect(i18n.t('common:money.unknown.superseded_by_reader_ledger')).toBe('已由交易账本接管。');

    const fetchSpy = vi.spyOn(window, 'fetch');
    for (const [code, expectedZh] of [
      ['ERR_INSUFFICIENT_QUANTITY', '持仓数量不足'],
      ['ERR_FUTURE_DATE', '日期不能晚于今天'],
      ['ERR_SOURCE_NOT_IN_WEB_MODE', '当前仍处于 Excel 模式'],
    ] as const) {
      fetchSpy.mockResolvedValueOnce(
        new Response(JSON.stringify({ error: { code, message: 'Raw English message' } }), { status: 422 }),
      );
      await expect(
        lightLedgerApi.createEntry({
          source_system: 'Gold_Excel', asset_id: 'ALTS_Paper_Gold', transaction_date: '2026-12-24',
          transaction_type: 'sell', quantity: 10, unit_price: 500, gross_amount: 5000, currency: 'CNY',
        }),
      ).rejects.toThrow(expectedZh);
    }
  });

  it('Opus diff review #4: LedgerToolbarActions shows — while loading and explicit error on failure (never Excel)', async () => {
    let resolveAuth!: (v: AuthorityStatusResponse) => void;
    vi.spyOn(lightLedgerApi, 'getAuthority').mockImplementationOnce(
      () => new Promise<AuthorityStatusResponse>((r) => { resolveAuth = r; }),
    );
    const { unmount } = render(<LedgerToolbarActions onLedgerChanged={vi.fn()} />);
    const loadingPill = screen.getByTestId('source-mode-pill');
    expect(loadingPill).toHaveAttribute('data-state', 'loading');
    expect(loadingPill).toHaveTextContent('Gold: — · RSU: —');
    expect(loadingPill.textContent).not.toContain('Excel');
    resolveAuth(makeAuthority());
    await waitFor(() => expect(loadingPill).toHaveTextContent('Gold: Excel · RSU: Web'));
    unmount();

    vi.spyOn(lightLedgerApi, 'getAuthority').mockRejectedValueOnce(new Error('Network down'));
    render(<LedgerToolbarActions onLedgerChanged={vi.fn()} />);
    const errorPill = await screen.findByTestId('source-mode-pill');
    await waitFor(() => expect(errorPill).toHaveAttribute('data-state', 'error'));
    expect(errorPill).toHaveTextContent('Ledger mode unavailable');
    expect(errorPill.textContent).not.toContain('Excel');
  });
});
