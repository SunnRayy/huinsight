/** B74: CashFlowClassification rendering and untagging for manual_asset_flows and covered fs_cash_delta rows. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '../test-utils';
import i18n from '../src/i18n';
import { CashFlowClassification } from '../pages/CashFlowClassification';
import { api } from '../src/services/api';
import { withServed } from '../src/services/servedCurrency';

beforeEach(async () => {
  vi.restoreAllMocks();
  await i18n.changeLanguage('en');
});

afterEach(() => {
  vi.restoreAllMocks();
});

const cny = <T,>(data: T): T =>
  withServed(new Response(null, { headers: { 'X-Reporting-Currency': 'CNY' } }), data);

describe('CashFlowClassification: B74 manual_asset_flows & covered fs_cash_delta rows', () => {
  it.each([
    ['en', 'Bank flow (in)', 'Bank flow (out)', 'Dated cash flow'],
    ['zh-CN', '资金流水（转入）', '资金流水（转出）', '资金流水'],
  ])('renders manual_asset_flows labels, restricts Tag select to untag/internal, and untags cleanly (%s)', async (
    lang, inLabel, outLabel, sourceBadge,
  ) => {
    await i18n.changeLanguage(lang);
    vi.spyOn(api, 'getUnclassifiedFlows').mockResolvedValue(cny([]));
    vi.spyOn(api, 'getClassifiedFlows').mockResolvedValue(cny([
      {
        source_table: 'manual_asset_flows' as const,
        source_row_key: '101',
        classification: 'internal_transfer' as const,
        tagged_by: 'manual' as const,
        amount: 20000,
        flow_date: '2026-03-12',
        asset_id: 'Wealth_CMB',
        asset_name: 'CMB Wealth',
        transaction_type: 'manual_flow_in',
        rule_id: null,
        note: null,
        orphaned: false,
      },
      {
        source_table: 'manual_asset_flows' as const,
        source_row_key: '102',
        classification: 'internal_transfer' as const,
        tagged_by: 'manual' as const,
        amount: -5000,
        flow_date: '2026-03-20',
        asset_id: 'Wealth_CMB',
        asset_name: 'CMB Wealth',
        transaction_type: 'manual_flow_out',
        rule_id: null,
        note: null,
        orphaned: false,
      },
      {
        source_table: 'fs_cash_delta' as const,
        source_row_key: 'fscash:Wealth_CMB|2026-03',
        classification: 'internal_transfer' as const,
        tagged_by: 'manual' as const,
        amount: 15050,
        flow_date: '2026-03-01',
        asset_id: 'Wealth_CMB',
        transaction_type: 'cash_delta',
        rule_id: null,
        note: null,
        orphaned: false,
      },
    ]));
    const untagSpy = vi.spyOn(api, 'untagFlows').mockResolvedValue({ deleted: 1 });

    render(<CashFlowClassification />);

    // Switch to Classified tab
    const tabBtn = await screen.findByRole('button', { name: lang === 'en' ? /^Classified/ : /^已分类/ });
    fireEvent.click(tabBtn);

    expect(await screen.findByText(inLabel)).toBeInTheDocument();
    expect(screen.getByText(outLabel)).toBeInTheDocument();
    expect(screen.getAllByText(sourceBadge).length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText(/CMB Wealth \(Wealth_CMB\)/).length).toBe(2);

    // Row select for manual_asset_flows offers only untag + internal_transfer; untagging calls api.untagFlows.
    const selects = screen.getAllByRole('combobox');
    expect(selects[0].querySelectorAll('option')).toHaveLength(2);
    expect(selects[2].querySelectorAll('option')).toHaveLength(4);

    fireEvent.change(selects[0], { target: { value: '' } });
    await waitFor(() => expect(untagSpy).toHaveBeenCalledWith({
      items: [{ source_table: 'manual_asset_flows', source_row_key: '101' }],
    }));
  });
});
